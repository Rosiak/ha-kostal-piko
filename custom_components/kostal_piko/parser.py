"""Pure-stdlib HTML parsers and derived metric calculations for Kostal PIKO."""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
import math
import re

from .const import (
    MAX_VALID_EFFICIENCY,
    MIN_DC_POWER_FOR_EFFICIENCY,
    PRODUCING_STATUSES,
    STANDBY_STATUSES,
    STATUS_ERROR,
    STATUS_FEED_IN,
    STATUS_FEED_IN_MPP,
    STATUS_FEED_IN_REGULATED,
    STATUS_IDLE,
    STATUS_OFF,
    STATUS_STARTING,
    STATUS_UNKNOWN,
)

_BASE_INDICES: dict[str, int] = {
    "current_power": 0,
    "total_energy": 1,
    "daily_energy": 2,
    "string1_voltage": 3,
    "l1_voltage": 4,
    "string1_current": 5,
    "l1_power": 6,
}

_LAYOUT_BY_VALUE_COUNT: dict[int, tuple[int, int, dict[str, int]]] = {
    7: (1, 1, dict(_BASE_INDICES)),
    9: (
        2,
        1,
        {
            **_BASE_INDICES,
            "string2_voltage": 7,
            "string2_current": 8,
        },
    ),
    11: (
        2,
        2,
        {
            **_BASE_INDICES,
            "string2_voltage": 7,
            "l2_voltage": 8,
            "string2_current": 9,
            "l2_power": 10,
        },
    ),
    13: (
        2,
        3,
        {
            **_BASE_INDICES,
            "string2_voltage": 7,
            "l2_voltage": 8,
            "string2_current": 9,
            "l2_power": 10,
            "l3_voltage": 11,
            "l3_power": 12,
        },
    ),
    15: (
        3,
        3,
        {
            **_BASE_INDICES,
            "string2_voltage": 7,
            "l2_voltage": 8,
            "string2_current": 9,
            "l2_power": 10,
            "string3_voltage": 11,
            "l3_voltage": 12,
            "string3_current": 13,
            "l3_power": 14,
        },
    ),
}

_STATUS_LABELS: frozenset[str] = frozenset(
    {
        "status",
        "statut",
        "betriebszustand",
        "bedrijfstoestand",
        "driftsstatus",
        "driftstilstand",
        "état",
        "etat",
        "stato",
        "estado",
        "tilstand",
    }
)

_NUMBER_RE = re.compile(r"[-+]?\d+(?:[.,]\d+)?")
_VERSION_RE = re.compile(r"\bver\.?\s*([0-9]+(?:\.[0-9]+)*)", re.IGNORECASE)
_IDLE_WORD_RE = re.compile(r"\b(?:wait|waiting|vent|venter)\b")
_OFF_WORD_RE = re.compile(r"\b(?:aus|off|uit)\b")
_INFO_FW_RE = re.compile(r"\b(?:fw|firmware|software|ui)\b")
_INFO_HW_RE = re.compile(r"\b(?:hw|hardware)\b")


@dataclass(slots=True)
class PikoDeviceInfo:
    """Static metadata discovered from the inverter web interface."""

    serial_number: str | None
    model: str | None
    name: str | None
    sw_version: str | None
    hw_version: str | None
    string_count: int
    phase_count: int
    has_ba_sensor: bool
    model_id: str | None = None


@dataclass(slots=True)
class Solar2Info:
    """Metadata parsed from /Solar2.fhtml."""

    serial_number: str | None
    model: str | None
    sw_version: str | None
    model_id: str | None


@dataclass(slots=True)
class PikoBAData:
    """Optional Kostal PIKO BA (battery/consumption sensor) readings."""

    solar_generator_power: float | None
    consumption_phase_1: float | None
    consumption_phase_2: float | None
    consumption_phase_3: float | None
    consumption_total: float | None
    battery_soc: float | None = None
    battery_voltage: float | None = None
    battery_current: float | None = None
    battery_temperature: float | None = None
    battery_cycles: int | None = None
    battery_power: float | None = None
    grid_power: float | None = None


@dataclass(slots=True)
class PikoData:
    """Parsed and derived telemetry from Kostal PIKO."""

    current_power: int | None
    total_energy: float | None
    daily_energy: float | None
    status: str
    raw_status: str | None
    string_count: int
    phase_count: int
    string1_voltage: int | None
    string1_current: float | None
    string1_power: float | None
    string2_voltage: int | None
    string2_current: float | None
    string2_power: float | None
    string3_voltage: int | None
    string3_current: float | None
    string3_power: float | None
    l1_voltage: int | None
    l1_power: int | None
    l1_current: float | None
    l2_voltage: int | None
    l2_power: int | None
    l2_current: float | None
    l3_voltage: int | None
    l3_power: int | None
    l3_current: float | None
    dc_power: float | None
    efficiency: float | None
    producing: bool
    has_problem: bool
    model: str | None = None
    inverter_name: str | None = None
    ba_link_present: bool | None = None
    ba: PikoBAData | None = None


def _collapse_ws(text: str) -> str:
    return " ".join(text.split())


def normalize_status(raw_status: str | None) -> str:
    """Normalize multilingual Kostal PIKO status text to a canonical enum key."""
    if not raw_status:
        return STATUS_UNKNOWN

    cleaned = _collapse_ws(raw_status).casefold()
    if not cleaned:
        return STATUS_UNKNOWN

    if any(
        token in cleaned
        for token in (
            "störung",
            "stoerung",
            "fehler",
            "error",
            "fault",
            "storing",
            "fejl",
            "erreur",
            "errore",
            "guasto",
            "fallo",
        )
    ):
        return STATUS_ERROR

    if any(
        token in cleaned
        for token in (
            "abgeregelt",
            "regulated",
            "derat",
            "begrenzt",
            "limited",
            "geregeld",
            "begrænset",
            "reguleret",
            "limité",
            "limite",
            "régulé",
            "regule",
            "limitato",
            "regolato",
            "limitado",
            "regulado",
        )
    ):
        return STATUS_FEED_IN_REGULATED

    if "mpp" in cleaned:
        return STATUS_FEED_IN_MPP

    if any(
        token in cleaned
        for token in (
            "einspeisen",
            "einspeisung",
            "supply",
            "feed in",
            "feed-in",
            "toevoer",
            "invoeden",
            "terugleveren",
            "indfødning",
            "indfoedning",
            "produktion",
            "injection",
            "immissione",
            "inyección",
            "inyeccion",
        )
    ):
        return STATUS_FEED_IN

    if any(
        token in cleaned
        for token in (
            "anfahren",
            "start",
            "démarrage",
            "demarrage",
            "avvio",
            "arranque",
            "isolationsmessung",
            "isolation measurement",
            "isolation test",
            "insulation measurement",
            "insulation test",
            "isolatiemeting",
            "mesure d'isolation",
            "isolationsmåling",
            "isolationsmaaling",
        )
    ):
        return STATUS_STARTING

    if _IDLE_WORD_RE.search(cleaned) or any(
        token in cleaned
        for token in (
            "leerlauf",
            "idle",
            "standby",
            "wachten",
            "nullast",
            "tomgang",
            "attente",
            "marche à vide",
            "marche a vide",
            "attesa",
            "vuoto",
            "espera",
            "vacío",
            "vacio",
        )
    ):
        return STATUS_IDLE

    if _OFF_WORD_RE.search(cleaned) or any(
        token in cleaned
        for token in (
            "slukket",
            "arrêt",
            "arret",
            "spento",
            "apagado",
        )
    ):
        return STATUS_OFF

    return STATUS_UNKNOWN


def parse_numeric(raw: str | None) -> float | None:
    """Parse a Kostal numeric string, treating 'x x x' or '---' as None."""
    if raw is None:
        return None
    cleaned = _collapse_ws(raw)
    if not cleaned:
        return None
    lowered = cleaned.casefold()
    if "x x x" in lowered or "xxx" in lowered or "---" in lowered or cleaned == "-":
        return None
    match = _NUMBER_RE.search(cleaned)
    if not match:
        return None
    token = match.group(0).replace(",", ".")
    try:
        val = float(token)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    return val


class _HeaderFontHTMLParser(HTMLParser):
    """Base HTMLParser tracking Kostal <font size="+3"> model / <font size="+1"> name headers."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.model: str | None = None
        self.inverter_name: str | None = None
        self._font_depth = 0
        self._in_header_font = False
        self._header_font_depth = 0
        self._in_sub_font = False
        self._sub_font_depth = 0
        self._model_buf: list[str] = []
        self._name_buf: list[str] = []

    def _handle_font_start(self, attr_map: dict[str, str]) -> None:
        self._font_depth += 1
        size = attr_map.get("size", "").strip()
        if self.model is None and not self._in_header_font and size == "+3":
            self._in_header_font = True
            self._header_font_depth = self._font_depth
            self._model_buf = []
            self._name_buf = []
        elif (
            self._in_header_font
            and not self._in_sub_font
            and self.inverter_name is None
            and size == "+1"
        ):
            self._in_sub_font = True
            self._sub_font_depth = self._font_depth
            self._name_buf = []

    def _handle_font_end(self) -> None:
        if self._font_depth <= 0:
            return
        if self._in_sub_font and self._font_depth == self._sub_font_depth:
            name_text = _collapse_ws("".join(self._name_buf))
            if name_text:
                self.inverter_name = name_text
            self._in_sub_font = False
            self._name_buf = []
        if self._in_header_font and self._font_depth == self._header_font_depth:
            model_text = _collapse_ws("".join(self._model_buf))
            if model_text:
                self.model = model_text
            self._in_header_font = False
            self._model_buf = []
        self._font_depth -= 1

    def _handle_font_data(self, data: str) -> None:
        if self._in_sub_font:
            self._name_buf.append(data)
        elif self._in_header_font:
            self._model_buf.append(data)


@dataclass(slots=True)
class _IndexTableFrame:
    """Active row/cell state for one level of <table> nesting in index.fhtml."""

    current_row: list[str] | None = None
    in_cell: bool = False
    cell_is_white: bool = False
    cell_buf: list[str] = field(default_factory=list)


class _IndexHTMLParser(_HeaderFontHTMLParser):
    """Extract value cells, table rows, BA link status, and header model/name."""

    def __init__(self) -> None:
        super().__init__()
        self.white_values: list[str] = []
        self.rows: list[list[str]] = []
        self.ba_link_present: bool | None = None

        self._table_stack: list[_IndexTableFrame] = []

        self._in_ba_anchor = False
        self._ba_anchor_buf: list[str] = []

    def _flush_cell(self, frame: _IndexTableFrame) -> None:
        if not frame.in_cell or frame.current_row is None:
            return
        text = _collapse_ws("".join(frame.cell_buf))
        frame.current_row.append(text)
        if frame.cell_is_white:
            self.white_values.append(text)
        frame.in_cell = False
        frame.cell_is_white = False
        frame.cell_buf = []

    def _flush_row(self, frame: _IndexTableFrame) -> None:
        self._flush_cell(frame)
        if frame.current_row is not None:
            if frame.current_row:
                self.rows.append(frame.current_row)
            frame.current_row = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if tag_l == "table":
            self._table_stack.append(_IndexTableFrame())
        elif tag_l == "tr":
            if not self._table_stack:
                self._table_stack.append(_IndexTableFrame())
            frame = self._table_stack[-1]
            self._flush_row(frame)
            frame.current_row = []
        elif tag_l in ("td", "th") and self._table_stack:
            frame = self._table_stack[-1]
            if frame.current_row is not None:
                self._flush_cell(frame)
                frame.in_cell = True
                frame.cell_is_white = (
                    tag_l == "td"
                    and attr_map.get("bgcolor", "").strip().upper() == "#FFFFFF"
                )
                frame.cell_buf = []
        elif tag_l == "a":
            href = attr_map.get("href", "").strip().lower()
            if href.endswith("ba.fhtml"):
                self._in_ba_anchor = True
                self._ba_anchor_buf = []
        elif tag_l == "font":
            self._handle_font_start(attr_map)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in ("td", "th") and self._table_stack:
            self._flush_cell(self._table_stack[-1])
        elif tag_l == "tr" and self._table_stack:
            self._flush_row(self._table_stack[-1])
        elif tag_l == "table" and self._table_stack:
            frame = self._table_stack.pop()
            self._flush_row(frame)
        elif tag_l == "a" and self._in_ba_anchor:
            link_text = _collapse_ws("".join(self._ba_anchor_buf))
            self.ba_link_present = bool(self.ba_link_present or link_text)
            self._in_ba_anchor = False
            self._ba_anchor_buf = []
        elif tag_l == "font":
            self._handle_font_end()

    def handle_data(self, data: str) -> None:
        if self._table_stack and self._table_stack[-1].in_cell:
            self._table_stack[-1].cell_buf.append(data)
        if self._in_ba_anchor:
            self._ba_anchor_buf.append(data)
        self._handle_font_data(data)

    def close(self) -> None:
        super().close()
        while self._table_stack:
            self._flush_row(self._table_stack.pop())


def _extract_status_from_rows(rows: list[list[str]]) -> str | None:
    for row in rows:
        for idx, cell in enumerate(row):
            if cell.strip().rstrip(":").strip().casefold() in _STATUS_LABELS:
                for candidate in row[idx + 1 :]:
                    cleaned = _collapse_ws(candidate)
                    if cleaned:
                        return cleaned
    return None


def _compute_string_power(voltage: int | None, current: float | None) -> float | None:
    if voltage is None or current is None:
        return None
    return round(voltage * current, 1)


def _compute_phase_current(power: int | None, voltage: int | None) -> float | None:
    if power is None:
        return None
    if power == 0:
        return 0.0
    if voltage is None or voltage <= 0:
        return None
    return round(power / voltage, 2)


def parse_index_html(html_text: str) -> PikoData:
    """Parse /index.fhtml into structured PikoData with derived metrics."""
    parser = _IndexHTMLParser()
    parser.feed(html_text)
    parser.close()

    values = parser.white_values
    layout = _LAYOUT_BY_VALUE_COUNT.get(len(values))
    if layout is None:
        raise ValueError(
            f"Unsupported index.fhtml layout with {len(values)} value cells"
        )

    string_count, phase_count, indices = layout
    raw_status = _extract_status_from_rows(parser.rows)
    status = normalize_status(raw_status)
    is_standby = status in STANDBY_STATUSES

    def raw_at(key: str) -> float | None:
        idx = indices.get(key)
        if idx is None or idx >= len(values):
            return None
        return parse_numeric(values[idx])

    def parse_power(key: str) -> int | None:
        if key not in indices:
            return None
        val = raw_at(key)
        if val is None:
            return 0 if is_standby else None
        return int(round(val))

    def parse_string_voltage(key: str) -> int | None:
        if key not in indices:
            return None
        val = raw_at(key)
        if val is None:
            return 0 if status == STATUS_OFF else None
        return int(round(val))

    def parse_string_current(key: str) -> float | None:
        if key not in indices:
            return None
        val = raw_at(key)
        if val is None:
            return 0.0 if is_standby else None
        return round(val, 2)

    def parse_ac_voltage(key: str) -> int | None:
        if key not in indices:
            return None
        val = raw_at(key)
        if val is None or (status == STATUS_OFF and val <= 0):
            return None
        return int(round(val))

    total_raw = raw_at("total_energy")
    total_energy = (
        round(total_raw, 2) if total_raw is not None and total_raw > 0 else None
    )

    daily_raw = raw_at("daily_energy")
    daily_energy = (
        round(daily_raw, 2) if daily_raw is not None and daily_raw >= 0 else None
    )

    current_power = parse_power("current_power")

    s1_v = parse_string_voltage("string1_voltage")
    s1_c = parse_string_current("string1_current")
    s1_p = _compute_string_power(s1_v, s1_c) if string_count >= 1 else None

    s2_v = parse_string_voltage("string2_voltage")
    s2_c = parse_string_current("string2_current")
    s2_p = _compute_string_power(s2_v, s2_c) if string_count >= 2 else None

    s3_v = parse_string_voltage("string3_voltage")
    s3_c = parse_string_current("string3_current")
    s3_p = _compute_string_power(s3_v, s3_c) if string_count >= 3 else None

    l1_v = parse_ac_voltage("l1_voltage")
    l1_p = parse_power("l1_power")
    l1_c = _compute_phase_current(l1_p, l1_v) if phase_count >= 1 else None

    l2_v = parse_ac_voltage("l2_voltage")
    l2_p = parse_power("l2_power")
    l2_c = _compute_phase_current(l2_p, l2_v) if phase_count >= 2 else None

    l3_v = parse_ac_voltage("l3_voltage")
    l3_p = parse_power("l3_power")
    l3_c = _compute_phase_current(l3_p, l3_v) if phase_count >= 3 else None

    present_string_powers = [p for p in (s1_p, s2_p, s3_p) if p is not None]
    dc_power = (
        round(sum(present_string_powers), 1) if present_string_powers else None
    )

    efficiency: float | None = None
    if (
        current_power is not None
        and dc_power is not None
        and dc_power >= MIN_DC_POWER_FOR_EFFICIENCY
        and current_power >= 0
    ):
        ratio = (current_power / dc_power) * 100.0
        if ratio <= MAX_VALID_EFFICIENCY:
            efficiency = round(min(ratio, 100.0), 1)

    producing = (status in PRODUCING_STATUSES) or (
        current_power is not None and current_power > 0
    )
    has_problem = status == STATUS_ERROR

    return PikoData(
        current_power=current_power,
        total_energy=total_energy,
        daily_energy=daily_energy,
        status=status,
        raw_status=raw_status,
        string_count=string_count,
        phase_count=phase_count,
        string1_voltage=s1_v,
        string1_current=s1_c,
        string1_power=s1_p,
        string2_voltage=s2_v,
        string2_current=s2_c,
        string2_power=s2_p,
        string3_voltage=s3_v,
        string3_current=s3_c,
        string3_power=s3_p,
        l1_voltage=l1_v,
        l1_power=l1_p,
        l1_current=l1_c,
        l2_voltage=l2_v,
        l2_power=l2_p,
        l2_current=l2_c,
        l3_voltage=l3_v,
        l3_power=l3_p,
        l3_current=l3_c,
        dc_power=dc_power,
        efficiency=efficiency,
        producing=producing,
        has_problem=has_problem,
        model=parser.model,
        inverter_name=parser.inverter_name,
        ba_link_present=parser.ba_link_present,
    )


@dataclass(slots=True)
class _TableFrame:
    """Active table/row/cell state for one level of <table> nesting."""

    rows: list[list[str]] = field(default_factory=list)
    current_row: list[str] | None = None
    in_cell: bool = False
    cell_buf: list[str] = field(default_factory=list)


class _TableCollectorParser(_HeaderFontHTMLParser):
    """Collect tables, rows of cell text, and header model from Kostal .fhtml pages."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._table_stack: list[_TableFrame] = []

    def _flush_cell(self, frame: _TableFrame) -> None:
        if not frame.in_cell or frame.current_row is None:
            return
        frame.current_row.append(_collapse_ws("".join(frame.cell_buf)))
        frame.in_cell = False
        frame.cell_buf = []

    def _flush_row(self, frame: _TableFrame) -> None:
        self._flush_cell(frame)
        if frame.current_row is not None:
            if any(frame.current_row):
                frame.rows.append(frame.current_row)
            frame.current_row = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_l == "table":
            frame = _TableFrame()
            self.tables.append(frame.rows)
            self._table_stack.append(frame)
        elif tag_l == "tr" and self._table_stack:
            frame = self._table_stack[-1]
            self._flush_row(frame)
            frame.current_row = []
        elif tag_l in ("td", "th") and self._table_stack:
            frame = self._table_stack[-1]
            if frame.current_row is not None:
                self._flush_cell(frame)
                frame.in_cell = True
                frame.cell_buf = []
        elif tag_l == "font":
            self._handle_font_start(attr_map)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in ("td", "th") and self._table_stack:
            self._flush_cell(self._table_stack[-1])
        elif tag_l == "tr" and self._table_stack:
            self._flush_row(self._table_stack[-1])
        elif tag_l == "table" and self._table_stack:
            frame = self._table_stack.pop()
            self._flush_row(frame)
        elif tag_l == "font":
            self._handle_font_end()

    def handle_data(self, data: str) -> None:
        if self._table_stack and self._table_stack[-1].in_cell:
            self._table_stack[-1].cell_buf.append(data)
        self._handle_font_data(data)

    def close(self) -> None:
        super().close()
        while self._table_stack:
            self._flush_row(self._table_stack.pop())


def parse_solar2_html(html_text: str) -> Solar2Info:
    """Extract serial number, model, firmware version, and item number from /Solar2.fhtml."""
    collector = _TableCollectorParser()
    collector.feed(html_text)
    collector.close()

    serial_number: str | None = None
    model: str | None = collector.model
    sw_version: str | None = None
    model_id: str | None = None

    serial_labels = (
        "s no",
        "s.no",
        "s/n",
        "s.-nr",
        "s.nr",
        "s-nr",
        "s nr",
        "serien",
        "serial",
        "série",
        "serie",
    )
    item_labels = (
        "item number",
        "item no",
        "artikelnummer",
        "artikel-nr",
        "art.-nr",
        "article",
    )

    for table in collector.tables:
        # 1. Key-value row layout (live Kostal PIKO Solar2.fhtml)
        for row in table:
            non_empty = [cell for cell in row if cell]
            for cell in non_empty:
                if sw_version is None:
                    ver_match = _VERSION_RE.search(cell)
                    if ver_match:
                        sw_version = ver_match.group(1)

            if len(non_empty) < 2:
                continue

            for idx, label in enumerate(non_empty[:-1]):
                label_l = label.casefold().rstrip(":").strip()
                val = non_empty[idx + 1].strip()
                if not val or val.endswith(":"):
                    continue
                if serial_number is None and any(k in label_l for k in serial_labels):
                    serial_number = val
                elif model_id is None and any(k in label_l for k in item_labels):
                    model_id = val

        # 2. Legacy 2-row header-column table layout
        if (serial_number is None or model is None) and len(table) >= 2:
            headers = [cell.casefold() for cell in table[0]]
            row = table[1]
            has_known_header = any(
                any(
                    k in h
                    for k in (
                        "serien",
                        "serial",
                        "série",
                        "serie",
                        "modell",
                        "model",
                        "typ",
                        "type",
                    )
                )
                for h in headers
            )
            if has_known_header:
                for idx, header in enumerate(headers):
                    if idx >= len(row):
                        continue
                    val = row[idx].strip()
                    if not val or val.endswith(":"):
                        continue
                    if serial_number is None and any(
                        k in header for k in ("serien", "serial", "série", "serie")
                    ):
                        serial_number = val
                    elif model is None and any(
                        k in header for k in ("modell", "model", "typ", "type")
                    ):
                        model = val

    return Solar2Info(
        serial_number=serial_number,
        model=model,
        sw_version=sw_version,
        model_id=model_id,
    )


def parse_info_html(html_text: str) -> tuple[str | None, str | None]:
    """Best-effort parser for /Info.fhtml returning (sw_version, hw_version)."""
    collector = _TableCollectorParser()
    collector.feed(html_text)
    collector.close()

    sw_version: str | None = None
    hw_version: str | None = None

    fw_parts: list[str] = []
    for table in collector.tables:
        for row in table:
            non_empty = [cell for cell in row if cell]
            if len(non_empty) < 2:
                continue
            for idx, label in enumerate(non_empty[:-1]):
                label_l = label.casefold()
                val = non_empty[idx + 1].strip()
                if not val:
                    continue
                if _INFO_FW_RE.search(label_l) and any(ch.isdigit() for ch in val):
                    if val not in fw_parts:
                        fw_parts.append(val)
                elif _INFO_HW_RE.search(label_l) and hw_version is None:
                    if any(ch.isdigit() for ch in val):
                        hw_version = val

    if fw_parts:
        sw_version = " / ".join(fw_parts[:2])

    return sw_version, hw_version


class _BoldCollectorParser(HTMLParser):
    """Collect text inside <b> tags from BA.fhtml."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.bold_texts: list[str] = []
        self._in_b = False
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "b":
            self._in_b = True
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "b" and self._in_b:
            self.bold_texts.append(_collapse_ws("".join(self._buf)))
            self._in_b = False
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_b:
            self._buf.append(data)


def parse_ba_html(
    html_text: str, *, require_non_zero: bool = False
) -> PikoBAData | None:
    """Parse /BA.fhtml into PikoBAData, or None if no BA sensor data is present."""
    parser = _BoldCollectorParser()
    parser.feed(html_text)
    parser.close()

    if len(parser.bold_texts) < 11:
        return None

    parsed_values = [parse_numeric(text) for text in parser.bold_texts[:11]]
    if all(v is None for v in parsed_values):
        return None

    if require_non_zero and not any(v is not None and v != 0.0 for v in parsed_values):
        return None

    battery_soc = parsed_values[0]
    battery_voltage = parsed_values[1]
    battery_current = parsed_values[2]
    battery_temperature = parsed_values[3]
    battery_cycles = (
        int(round(parsed_values[4])) if parsed_values[4] is not None else None
    )
    solar_gen = parsed_values[5]
    battery_power = parsed_values[6]
    grid_power = parsed_values[7]
    c_p1 = parsed_values[8]
    c_p2 = parsed_values[9]
    c_p3 = parsed_values[10]

    if solar_gen is None and c_p1 is None and c_p2 is None and c_p3 is None:
        return None

    phases = [v for v in (c_p1, c_p2, c_p3) if v is not None]
    c_total = round(sum(phases), 1) if phases else None

    return PikoBAData(
        solar_generator_power=solar_gen,
        consumption_phase_1=c_p1,
        consumption_phase_2=c_p2,
        consumption_phase_3=c_p3,
        consumption_total=c_total,
        battery_soc=battery_soc,
        battery_voltage=battery_voltage,
        battery_current=battery_current,
        battery_temperature=battery_temperature,
        battery_cycles=battery_cycles,
        battery_power=battery_power,
        grid_power=grid_power,
    )
