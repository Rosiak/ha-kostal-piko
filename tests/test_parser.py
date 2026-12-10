"""Unit tests for Kostal PIKO HTML parsing and derived metrics."""

from __future__ import annotations

import unittest

from tests._loader import FIXTURES_DIR, ensure_component_package

ensure_component_package()

from custom_components.kostal_piko.const import (  # noqa: E402
    STATUS_ERROR,
    STATUS_FEED_IN,
    STATUS_FEED_IN_MPP,
    STATUS_FEED_IN_REGULATED,
    STATUS_IDLE,
    STATUS_OFF,
    STATUS_STARTING,
    STATUS_UNKNOWN,
)
from custom_components.kostal_piko.parser import (  # noqa: E402
    normalize_status,
    parse_ba_html,
    parse_index_html,
    parse_info_html,
    parse_numeric,
    parse_solar2_html,
)


def _build_synthetic_index(values: list[str], status_text: str) -> str:
    cells = "\n".join(f'<tr><td bgcolor="#FFFFFF">{val}</td></tr>' for val in values)
    return (
        "<html><body><table>"
        f"{cells}"
        f'<tr><td>Status</td><td colspan="4">{status_text}</td></tr>'
        "</table></body></html>"
    )


class TestIndexHtmlParser(unittest.TestCase):
    """Test parsing of real and synthetic /index.fhtml documents."""

    def test_real_piko_55_german_fixture(self) -> None:
        html_text = (FIXTURES_DIR / "index55_de.html").read_text(encoding="iso-8859-1")
        data = parse_index_html(html_text)

        self.assertEqual(data.model, "PIKO 5.5")
        self.assertEqual(data.inverter_name, "Namenlos (255)")
        self.assertEqual(data.string_count, 3)
        self.assertEqual(data.phase_count, 3)
        self.assertEqual(data.current_power, 112)
        self.assertEqual(data.total_energy, 9290.0)
        self.assertEqual(data.daily_energy, 19.83)
        self.assertEqual(data.status, STATUS_FEED_IN_MPP)
        self.assertEqual(data.raw_status, "Einspeisen MPP")
        self.assertTrue(data.producing)
        self.assertFalse(data.has_problem)

        self.assertEqual(data.string1_voltage, 384)
        self.assertEqual(data.string1_current, 0.2)
        self.assertEqual(data.string1_power, 76.8)
        self.assertEqual(data.string2_voltage, 278)
        self.assertEqual(data.string2_current, 0.21)
        self.assertEqual(data.string2_power, 58.4)
        self.assertEqual(data.string3_voltage, 0)
        self.assertEqual(data.string3_current, 0.0)
        self.assertEqual(data.string3_power, 0.0)

        self.assertEqual(data.l1_voltage, 230)
        self.assertEqual(data.l1_power, 0)
        self.assertEqual(data.l1_current, 0.0)
        self.assertEqual(data.l2_voltage, 232)
        self.assertEqual(data.l2_power, 112)
        self.assertEqual(data.l2_current, 0.48)
        self.assertEqual(data.l3_voltage, 230)
        self.assertEqual(data.l3_power, 0)
        self.assertEqual(data.l3_current, 0.0)

        self.assertEqual(data.dc_power, 135.2)
        self.assertEqual(data.efficiency, 82.8)

    def test_real_piko_55_dutch_nested_html_fixture(self) -> None:
        html_text = (FIXTURES_DIR / "index55_nl.html").read_text(encoding="iso-8859-1")
        data = parse_index_html(html_text)

        self.assertEqual(data.model, "PIKO 5.5")
        self.assertEqual(data.inverter_name, "PV (255)")
        self.assertEqual(data.string_count, 3)
        self.assertEqual(data.phase_count, 3)
        self.assertEqual(data.current_power, 3126)
        self.assertEqual(data.total_energy, 41801.0)
        self.assertEqual(data.daily_energy, 13.46)
        self.assertEqual(data.status, STATUS_FEED_IN_MPP)
        self.assertEqual(data.raw_status, "toevoer MPP")
        self.assertTrue(data.producing)

        self.assertEqual(data.string1_voltage, 275)
        self.assertEqual(data.string1_current, 6.27)
        self.assertEqual(data.string1_power, 1724.2)
        self.assertEqual(data.string2_voltage, 247)
        self.assertEqual(data.string2_current, 6.47)
        self.assertEqual(data.string2_power, 1598.1)
        self.assertEqual(data.string3_voltage, 0)
        self.assertEqual(data.string3_current, 0.0)
        self.assertEqual(data.string3_power, 0.0)

        self.assertEqual(data.l1_voltage, 247)
        self.assertEqual(data.l1_power, 1032)
        self.assertEqual(data.l1_current, 4.18)
        self.assertEqual(data.l2_voltage, 241)
        self.assertEqual(data.l2_power, 1027)
        self.assertEqual(data.l2_current, 4.26)
        self.assertEqual(data.l3_voltage, 246)
        self.assertEqual(data.l3_power, 1069)
        self.assertEqual(data.l3_current, 4.35)

        self.assertEqual(data.dc_power, 3322.3)
        self.assertEqual(data.efficiency, 94.1)

    def test_real_piko_36_english_fixture(self) -> None:
        html_text = (FIXTURES_DIR / "index36_en.html").read_text(encoding="iso-8859-1")
        data = parse_index_html(html_text)

        self.assertEqual(data.model, "PIKO 3.6")
        self.assertEqual(data.inverter_name, "VS7 (255)")
        self.assertEqual(data.string_count, 2)
        self.assertEqual(data.phase_count, 1)
        self.assertEqual(data.current_power, 2336)
        self.assertEqual(data.total_energy, 33523.0)
        self.assertEqual(data.daily_energy, 11.71)
        self.assertEqual(data.status, STATUS_FEED_IN_MPP)
        self.assertEqual(data.raw_status, "supply MPP")
        self.assertEqual(data.string1_voltage, 338)
        self.assertEqual(data.string1_current, 3.88)
        self.assertEqual(data.string1_power, 1311.4)
        self.assertEqual(data.string2_voltage, 336)
        self.assertEqual(data.string2_current, 3.97)
        self.assertEqual(data.string2_power, 1333.9)
        self.assertIsNone(data.string3_voltage)
        self.assertIsNone(data.string3_power)
        self.assertEqual(data.l1_voltage, 236)
        self.assertEqual(data.l1_power, 2336)
        self.assertEqual(data.l1_current, 9.9)
        self.assertIsNone(data.l2_voltage)
        self.assertEqual(data.dc_power, 2645.3)
        self.assertEqual(data.efficiency, 88.3)

    def test_night_xxx_behavior_zeroes_power_never_total_energy(self) -> None:
        html_text = (FIXTURES_DIR / "index55_night.html").read_text(encoding="iso-8859-1")
        data = parse_index_html(html_text)

        self.assertEqual(data.status, STATUS_OFF)
        self.assertFalse(data.producing)
        self.assertFalse(data.has_problem)
        self.assertEqual(data.current_power, 0)
        self.assertEqual(data.l1_power, 0)
        self.assertEqual(data.l2_power, 0)
        self.assertEqual(data.l3_power, 0)
        self.assertEqual(data.string1_voltage, 0)
        self.assertEqual(data.string1_current, 0.0)
        self.assertEqual(data.string1_power, 0.0)
        self.assertEqual(data.dc_power, 0.0)
        # AC mains voltage must not fabricate 0 V when unknown
        self.assertIsNone(data.l1_voltage)
        # Total energy must NEVER become 0 when 'x x x' is shown
        self.assertIsNone(data.total_energy)
        self.assertEqual(data.daily_energy, 0.0)
        # Low DC power -> efficiency is None
        self.assertIsNone(data.efficiency)

    def test_other_topologies_1s1p_2s2p_2s3p(self) -> None:
        # 1 string, 1 phase (7 values)
        d1 = parse_index_html(
            _build_synthetic_index(["1200", "5000", "4.5", "300", "230", "4.2", "1200"], "Einspeisen")
        )
        self.assertEqual((d1.string_count, d1.phase_count), (1, 1))
        self.assertEqual(d1.status, STATUS_FEED_IN)
        self.assertEqual(d1.string1_power, 1260.0)
        self.assertIsNone(d1.string2_power)

        # 2 strings, 2 phases (11 values)
        d2 = parse_index_html(
            _build_synthetic_index(
                ["2000", "8000", "7.1", "310", "230", "3.5", "1000", "305", "231", "3.4", "1000"],
                "Feed in",
            )
        )
        self.assertEqual((d2.string_count, d2.phase_count), (2, 2))
        self.assertEqual(d2.l2_power, 1000)
        self.assertIsNone(d2.l3_power)

        # 2 strings, 3 phases (13 values)
        d3 = parse_index_html(
            _build_synthetic_index(
                ["3000", "9000", "8.2", "320", "230", "5.0", "1000", "320", "230", "5.0", "1000", "230", "1000"],
                "Einspeisen abgeregelt",
            )
        )
        self.assertEqual((d3.string_count, d3.phase_count), (2, 3))
        self.assertEqual(d3.status, STATUS_FEED_IN_REGULATED)
        self.assertEqual(d3.l3_power, 1000)

    def test_efficiency_edge_cases(self) -> None:
        # Slight rounding > 100% but <= 105% caps at 100.0%
        capped = parse_index_html(
            _build_synthetic_index(["1020", "5000", "1.0", "250", "230", "4.0", "1020"], "Einspeisen")
        )
        self.assertEqual(capped.dc_power, 1000.0)
        self.assertEqual(capped.efficiency, 100.0)

        # Implausible > 105% yields None
        bogus = parse_index_html(
            _build_synthetic_index(["1200", "5000", "1.0", "250", "230", "4.0", "1200"], "Einspeisen")
        )
        self.assertIsNone(bogus.efficiency)

    def test_invalid_layout_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            parse_index_html("<html><body><table><tr><td bgcolor='#FFFFFF'>1</td></tr></table></body></html>")

    def test_off_zero_ac_voltage_maps_to_none(self) -> None:
        off_zero_ac = parse_index_html(
            _build_synthetic_index(["0", "42000", "1.64", "0", "0", "0.00", "0"], "off")
        )
        self.assertEqual(off_zero_ac.status, STATUS_OFF)
        self.assertIsNone(off_zero_ac.l1_voltage)
        self.assertEqual(off_zero_ac.current_power, 0)

    def test_status_label_with_colon_and_error_sets_has_problem(self) -> None:
        cells = "\n".join(
            f'<tr><td bgcolor="#FFFFFF">{val}</td></tr>'
            for val in ("0", "5000", "1.0", "0", "230", "0.0", "0")
        )
        html_text = (
            "<html><body><table>"
            f"{cells}"
            '<tr><td>Status:</td><td colspan="4">Störung</td></tr>'
            "</table></body></html>"
        )
        data = parse_index_html(html_text)
        self.assertEqual(data.raw_status, "Störung")
        self.assertEqual(data.status, STATUS_ERROR)
        self.assertTrue(data.has_problem)
        self.assertFalse(data.producing)

    def test_duplicate_header_font_and_second_empty_ba_anchor(self) -> None:
        cells = "\n".join(
            f'<tr><td bgcolor="#FFFFFF">{val}</td></tr>'
            for val in ("1200", "5000", "4.5", "300", "230", "4.2", "1200")
        )
        html_text = (
            "<html><body>"
            '<font size="+3">PIKO 5.5</font><font size="+3">Extra Header</font>'
            '<a href="BA.fhtml">BA sensor</a><a href="BA.fhtml"></a>'
            f"<table>{cells}"
            '<tr><td>Status</td><td colspan="4">Einspeisen</td></tr>'
            "</table></body></html>"
        )
        data = parse_index_html(html_text)
        self.assertEqual(data.model, "PIKO 5.5")
        self.assertIs(data.ba_link_present, True)

    def test_insulation_measurement_is_starting_not_error(self) -> None:
        base_values = ["0", "5000", "1.0", "250", "230", "0.0", "0"]
        for raw in (
            "Isolationsmessung",
            "Isolation measurement",
            "Isolation test",
            "Insulation measurement",
            "Insulation test",
            "Isolatiemeting",
            "Mesure d'isolation",
            "Isolationsmåling",
            "Isolationsmaaling",
        ):
            with self.subTest(raw=raw):
                data = parse_index_html(_build_synthetic_index(base_values, raw))
                self.assertEqual(data.status, STATUS_STARTING)
                self.assertFalse(data.has_problem)
                self.assertFalse(data.producing)

    def test_insulation_fault_is_error_with_has_problem(self) -> None:
        base_values = ["0", "5000", "1.0", "0", "230", "0.0", "0"]
        for raw in (
            "Isolationsfehler",
            "Isolation fault",
            "Isolatiestoring",
            "Erreur d'isolation",
            "Guasto isolamento",
        ):
            with self.subTest(raw=raw):
                data = parse_index_html(_build_synthetic_index(base_values, raw))
                self.assertEqual(data.status, STATUS_ERROR)
                self.assertTrue(data.has_problem)
                self.assertFalse(data.producing)

    def test_french_statut_label_and_german_einspeisung(self) -> None:
        values = ("1200", "5000", "4.5", "300", "230", "4.2", "1200")
        cells = "\n".join(f'<tr><td bgcolor="#FFFFFF">{val}</td></tr>' for val in values)
        fr_html = (
            "<html><body><table>"
            f"{cells}"
            '<tr><td>Statut</td><td colspan="4">Injection</td></tr>'
            "</table></body></html>"
        )
        fr_data = parse_index_html(fr_html)
        self.assertEqual(fr_data.raw_status, "Injection")
        self.assertEqual(fr_data.status, STATUS_FEED_IN)
        self.assertTrue(fr_data.producing)
        self.assertFalse(fr_data.has_problem)

        de_data = parse_index_html(_build_synthetic_index(list(values), "Einspeisung"))
        self.assertEqual(de_data.raw_status, "Einspeisung")
        self.assertEqual(de_data.status, STATUS_FEED_IN)
        self.assertTrue(de_data.producing)
        self.assertFalse(de_data.has_problem)

    def test_huge_numeric_overflow_returns_none_without_error(self) -> None:
        huge = "9" * 400
        data = parse_index_html(
            _build_synthetic_index([huge, huge, huge, huge, huge, huge, huge], "Einspeisen")
        )
        self.assertIsNone(data.current_power)
        self.assertIsNone(data.total_energy)
        self.assertIsNone(data.daily_energy)
        self.assertIsNone(data.string1_voltage)
        self.assertIsNone(data.string1_current)
        self.assertIsNone(data.l1_voltage)
        self.assertIsNone(data.l1_power)
        self.assertIsNone(data.dc_power)
        self.assertIsNone(data.efficiency)

    def test_html4_unclosed_cells_rows_and_nested_table_in_index(self) -> None:
        unclosed_html = (
            "<html><body><table>"
            '<tr><td bgcolor="#FFFFFF">1200<td bgcolor="#FFFFFF">5000<td bgcolor="#FFFFFF">4.5'
            '<tr><td bgcolor="#FFFFFF">300<td bgcolor="#FFFFFF">230'
            '<td bgcolor="#FFFFFF">4.2<td bgcolor="#FFFFFF">1200'
            '<tr><td>Status<td colspan="4">Einspeisung'
            "</table></body></html>"
        )
        data = parse_index_html(unclosed_html)
        self.assertEqual((data.string_count, data.phase_count), (1, 1))
        self.assertEqual(data.current_power, 1200)
        self.assertEqual(data.total_energy, 5000.0)
        self.assertEqual(data.daily_energy, 4.5)
        self.assertEqual(data.string1_voltage, 300)
        self.assertEqual(data.l1_voltage, 230)
        self.assertEqual(data.string1_current, 4.2)
        self.assertEqual(data.l1_power, 1200)
        self.assertEqual(data.raw_status, "Einspeisung")
        self.assertEqual(data.status, STATUS_FEED_IN)

        nested_html = (
            "<html><body><table>"
            '<tr><td bgcolor="#FFFFFF">1200</td>'
            "<td><table><tr><td>Nested A</td><td>Nested B</td></tr></table></td>"
            '<td bgcolor="#FFFFFF">5000</td></tr>'
            '<tr><td bgcolor="#FFFFFF">4.5</td><td bgcolor="#FFFFFF">300</td>'
            '<td bgcolor="#FFFFFF">230</td></tr>'
            '<tr><td bgcolor="#FFFFFF">4.2</td><td bgcolor="#FFFFFF">1200</td></tr>'
            "<tr><td>Status</td>"
            "<td><table><tr><td>Inner label</td><td>Inner val</td></tr></table></td>"
            '<td colspan="4">Einspeisen MPP</td></tr>'
            "</table></body></html>"
        )
        nested = parse_index_html(nested_html)
        self.assertEqual(nested.current_power, 1200)
        self.assertEqual(nested.total_energy, 5000.0)
        self.assertEqual(nested.daily_energy, 4.5)
        self.assertEqual(nested.l1_power, 1200)
        self.assertEqual(nested.raw_status, "Einspeisen MPP")
        self.assertEqual(nested.status, STATUS_FEED_IN_MPP)


class TestAuxParsersAndHelpers(unittest.TestCase):
    """Test Solar2, Info, BA, numeric, and status normalization."""

    def test_normalize_status_multilingual(self) -> None:
        self.assertEqual(normalize_status("Aus"), STATUS_OFF)
        self.assertEqual(normalize_status("Off"), STATUS_OFF)
        self.assertEqual(normalize_status("Uit"), STATUS_OFF)
        self.assertEqual(normalize_status("Slukket"), STATUS_OFF)
        self.assertEqual(normalize_status("Leerlauf"), STATUS_IDLE)
        self.assertEqual(normalize_status("Idle"), STATUS_IDLE)
        self.assertEqual(normalize_status("Tomgang"), STATUS_IDLE)
        self.assertEqual(normalize_status("Anfahren"), STATUS_STARTING)
        self.assertEqual(normalize_status("start"), STATUS_STARTING)
        self.assertEqual(normalize_status("Starting"), STATUS_STARTING)
        self.assertEqual(normalize_status("Opstarten"), STATUS_STARTING)
        self.assertEqual(normalize_status("Isolationsmessung"), STATUS_STARTING)
        self.assertEqual(normalize_status("Isolation measurement"), STATUS_STARTING)
        self.assertEqual(normalize_status("Isolation test"), STATUS_STARTING)
        self.assertEqual(normalize_status("Isolatiemeting"), STATUS_STARTING)
        self.assertEqual(normalize_status("Mesure d'isolation"), STATUS_STARTING)
        self.assertEqual(normalize_status("Isolationsmåling"), STATUS_STARTING)
        self.assertEqual(normalize_status("Einspeisen"), STATUS_FEED_IN)
        self.assertEqual(normalize_status("Einspeisung"), STATUS_FEED_IN)
        self.assertEqual(normalize_status("Einspeisen MPP"), STATUS_FEED_IN_MPP)
        self.assertEqual(normalize_status("toevoer MPP"), STATUS_FEED_IN_MPP)
        self.assertEqual(normalize_status("supply MPP"), STATUS_FEED_IN_MPP)
        self.assertEqual(normalize_status("Einspeisen abgeregelt"), STATUS_FEED_IN_REGULATED)
        self.assertEqual(normalize_status("MPP abgeregelt"), STATUS_FEED_IN_REGULATED)
        self.assertEqual(normalize_status("MPP limited"), STATUS_FEED_IN_REGULATED)
        self.assertEqual(normalize_status("Begrænset"), STATUS_FEED_IN_REGULATED)
        self.assertEqual(normalize_status("Reguleret"), STATUS_FEED_IN_REGULATED)
        self.assertEqual(normalize_status("Störung"), STATUS_ERROR)
        self.assertEqual(normalize_status("Error 123"), STATUS_ERROR)
        self.assertEqual(normalize_status("Isolationsfehler"), STATUS_ERROR)
        self.assertEqual(normalize_status("Isolation fault"), STATUS_ERROR)
        self.assertEqual(normalize_status("Isolatiestoring"), STATUS_ERROR)
        self.assertEqual(normalize_status("Erreur d'isolation"), STATUS_ERROR)
        self.assertEqual(normalize_status("Guasto isolamento"), STATUS_ERROR)
        self.assertNotEqual(normalize_status("event"), STATUS_IDLE)
        self.assertEqual(normalize_status("event"), STATUS_UNKNOWN)
        self.assertNotEqual(normalize_status("pause"), STATUS_OFF)
        self.assertEqual(normalize_status("pause"), STATUS_UNKNOWN)
        self.assertEqual(normalize_status("Completely Unknown XYZ"), STATUS_UNKNOWN)
        self.assertEqual(normalize_status(None), STATUS_UNKNOWN)

    def test_parse_numeric(self) -> None:
        self.assertEqual(parse_numeric("123.45"), 123.45)
        self.assertEqual(parse_numeric("123,45 W"), 123.45)
        self.assertIsNone(parse_numeric("9" * 400))
        self.assertIsNone(parse_numeric("-" + "9" * 400))
        self.assertIsNone(parse_numeric("x x x"))
        self.assertIsNone(parse_numeric("---"))
        self.assertIsNone(parse_numeric(""))
        self.assertIsNone(parse_numeric(None))

    def test_parse_solar2_html(self) -> None:
        html_text = (FIXTURES_DIR / "solar2.html").read_text(encoding="iso-8859-1")
        s2 = parse_solar2_html(html_text)
        self.assertEqual(s2.serial_number, "9050500000123")
        self.assertEqual(s2.model, "PIKO 5.5")

        fr_html = (
            "<html><body><table>"
            "<tr><td>Numéro de série:</td><td>9012345678901</td></tr>"
            "</table></body></html>"
        )
        self.assertEqual(parse_solar2_html(fr_html).serial_number, "9012345678901")

        sn_html = (
            "<html><body><table>"
            "<tr><td>S/N:</td><td>9098765432100</td></tr>"
            "</table></body></html>"
        )
        self.assertEqual(parse_solar2_html(sn_html).serial_number, "9098765432100")

        de_snr_dash = (
            "<html><body><table>"
            "<tr><td>S.-Nr.:</td><td>9011122233344</td></tr>"
            "</table></body></html>"
        )
        self.assertEqual(parse_solar2_html(de_snr_dash).serial_number, "9011122233344")

        de_snr_dot = (
            "<html><body><table>"
            "<tr><td>S.Nr.</td><td>9055566677788</td></tr>"
            "</table></body></html>"
        )
        self.assertEqual(parse_solar2_html(de_snr_dot).serial_number, "9055566677788")

    def test_table_collector_html4_unclosed_and_nested_tables(self) -> None:
        unclosed_solar2 = (
            "<html><body><table>"
            "<tr><td>S.-Nr.<td>9011223344556"
            "<tr><td>Artikelnummer<td>10107003"
            "</table></body></html>"
        )
        s2_unclosed = parse_solar2_html(unclosed_solar2)
        self.assertEqual(s2_unclosed.serial_number, "9011223344556")
        self.assertEqual(s2_unclosed.model_id, "10107003")

        unclosed_info = "<html><body><table><tr><td>UI<td>05.44<tr><td>HW<td>01.10"
        self.assertEqual(parse_info_html(unclosed_info), ("05.44", "01.10"))

        nested_solar2 = (
            "<html><body><table>"
            "<tr><td>S.Nr.</td>"
            "<td><table><tr><td>Nested</td><td>Noise</td></tr></table></td>"
            "<td>9066554433221</td></tr>"
            "</table></body></html>"
        )
        self.assertEqual(parse_solar2_html(nested_solar2).serial_number, "9066554433221")

        nested_info = (
            "<html><body><table>"
            "<tr><td>UI</td>"
            "<td><table><tr><td>Inner</td></tr></table></td>"
            "<td>05.44</td></tr>"
            "<tr><td>HW</td>"
            "<td><table><tr><td>Inner</td></tr></table></td>"
            "<td>01.20</td></tr>"
            "</table></body></html>"
        )
        self.assertEqual(parse_info_html(nested_info), ("05.44", "01.20"))

    def test_live_piko_55_english_and_aux_fixtures(self) -> None:
        index_html = (FIXTURES_DIR / "index55_en_live.html").read_text(
            encoding="iso-8859-1"
        )
        data = parse_index_html(index_html)
        self.assertEqual(data.model, "PIKO 5.5")
        self.assertEqual(data.inverter_name, "Namenlos (255)")
        self.assertEqual(data.current_power, 194)
        self.assertEqual(data.total_energy, 42000.0)
        self.assertEqual(data.daily_energy, 7.16)
        self.assertEqual(data.status, STATUS_FEED_IN_MPP)
        self.assertEqual(data.raw_status, "feed in (MPP)")
        self.assertEqual(data.string1_voltage, 262)
        self.assertEqual(data.string1_current, 0.46)
        self.assertEqual(data.string1_power, 120.5)
        self.assertEqual(data.string2_voltage, 267)
        self.assertEqual(data.string2_current, 0.4)
        self.assertEqual(data.string2_power, 106.8)
        self.assertEqual(data.string3_power, 0.0)
        self.assertEqual(data.dc_power, 227.3)
        self.assertEqual(data.efficiency, 85.3)
        self.assertEqual(data.l1_voltage, 229)
        self.assertEqual(data.l1_power, 70)
        self.assertEqual(data.l1_current, 0.31)
        self.assertEqual(data.l2_voltage, 229)
        self.assertEqual(data.l2_power, 65)
        self.assertEqual(data.l2_current, 0.28)
        self.assertEqual(data.l3_voltage, 229)
        self.assertEqual(data.l3_power, 59)
        self.assertEqual(data.l3_current, 0.26)
        self.assertIs(data.ba_link_present, False)

        solar2_html = (FIXTURES_DIR / "solar2_live.html").read_text(
            encoding="iso-8859-1"
        )
        s2 = parse_solar2_html(solar2_html)
        self.assertEqual(s2.serial_number, "90000XX000000")
        self.assertEqual(s2.model, "PIKO 5.5")
        self.assertEqual(s2.sw_version, "5.44")
        self.assertEqual(s2.model_id, "10107003")

        info_html = (FIXTURES_DIR / "info_live.html").read_text(encoding="iso-8859-1")
        sw, hw = parse_info_html(info_html)
        self.assertIsNone(sw)
        self.assertIsNone(hw)

        ba_empty_html = (FIXTURES_DIR / "ba_empty_live.html").read_text(
            encoding="iso-8859-1"
        )
        self.assertIsNone(parse_ba_html(ba_empty_html, require_non_zero=True))
        ba_zero = parse_ba_html(ba_empty_html, require_non_zero=False)
        self.assertIsNotNone(ba_zero)
        assert ba_zero is not None
        self.assertEqual(ba_zero.battery_soc, 0.0)
        self.assertEqual(ba_zero.battery_voltage, 0.0)
        self.assertEqual(ba_zero.battery_current, 0.0)
        self.assertEqual(ba_zero.battery_temperature, 0.0)
        self.assertEqual(ba_zero.battery_cycles, 0)
        self.assertEqual(ba_zero.solar_generator_power, 0.0)
        self.assertEqual(ba_zero.battery_power, 0.0)
        self.assertEqual(ba_zero.grid_power, 0.0)
        self.assertEqual(ba_zero.consumption_phase_1, 0.0)
        self.assertEqual(ba_zero.consumption_phase_2, 0.0)
        self.assertEqual(ba_zero.consumption_phase_3, 0.0)
        self.assertEqual(ba_zero.consumption_total, 0.0)

    def test_parse_info_html(self) -> None:
        html_text = (FIXTURES_DIR / "info.html").read_text(encoding="iso-8859-1")
        sw_version, hw_version = parse_info_html(html_text)
        self.assertEqual(sw_version, "05.35 / 06.04")
        self.assertEqual(hw_version, "01.10")

        non_ui_html = (
            "<html><body><table>"
            "<tr><td>Circuit:</td><td>01.02</td></tr>"
            "<tr><td>Uitgang:</td><td>03.04</td></tr>"
            "<tr><td>Build:</td><td>05.06</td></tr>"
            "</table></body></html>"
        )
        self.assertEqual(parse_info_html(non_ui_html), (None, None))

    def test_parse_ba_html(self) -> None:
        html_text = (FIXTURES_DIR / "ba.html").read_text(encoding="iso-8859-1")
        ba = parse_ba_html(html_text)
        self.assertIsNotNone(ba)
        assert ba is not None
        self.assertEqual(ba.battery_soc, 100.0)
        self.assertEqual(ba.battery_voltage, 200.0)
        self.assertEqual(ba.battery_current, 300.0)
        self.assertEqual(ba.battery_temperature, 400.0)
        self.assertEqual(ba.battery_cycles, 50)
        self.assertEqual(ba.solar_generator_power, 3450.0)
        self.assertEqual(ba.battery_power, 1200.0)
        self.assertEqual(ba.grid_power, 100.0)
        self.assertEqual(ba.consumption_phase_1, 420.0)
        self.assertEqual(ba.consumption_phase_2, 0.0)
        self.assertEqual(ba.consumption_phase_3, 815.0)
        self.assertEqual(ba.consumption_total, 1235.0)

        realistic_ba = (
            "<html><body><table>"
            "<tr><td>charging status:</td><td><b>82.5%</b></td></tr>"
            "<tr><td>voltage:</td><td><b>51V</b></td></tr>"
            "<tr><td>charging:</td><td><b>12.40A</b></td></tr>"
            "<tr><td>temperature:</td><td><b>24.5°C</b></td></tr>"
            "<tr><td>charge cycles:</td><td><b>312</b></td></tr>"
            "<tr><td>solar generator:</td><td><b>3450.0W</b></td></tr>"
            "<tr><td>battery:</td><td><b>630.5W</b></td></tr>"
            "<tr><td>grid:</td><td><b>-150.0W</b></td></tr>"
            "<tr><td>phase 1:</td><td><b>420.0W</b></td></tr>"
            "<tr><td>phase 2:</td><td><b>110.5W</b></td></tr>"
            "<tr><td>phase 3:</td><td><b>815.0W</b></td></tr>"
            "</table></body></html>"
        )
        ba_full = parse_ba_html(realistic_ba, require_non_zero=True)
        self.assertIsNotNone(ba_full)
        assert ba_full is not None
        self.assertEqual(ba_full.battery_soc, 82.5)
        self.assertEqual(ba_full.battery_voltage, 51.0)
        self.assertEqual(ba_full.battery_current, 12.4)
        self.assertEqual(ba_full.battery_temperature, 24.5)
        self.assertEqual(ba_full.battery_cycles, 312)
        self.assertEqual(ba_full.solar_generator_power, 3450.0)
        self.assertEqual(ba_full.battery_power, 630.5)
        self.assertEqual(ba_full.grid_power, -150.0)
        self.assertEqual(ba_full.consumption_phase_1, 420.0)
        self.assertEqual(ba_full.consumption_phase_2, 110.5)
        self.assertEqual(ba_full.consumption_phase_3, 815.0)
        self.assertEqual(ba_full.consumption_total, 1345.5)

        self.assertIsNone(parse_ba_html("<html><body>Not a BA page</body></html>"))
