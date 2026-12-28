<p align="center">
  <img src="https://raw.githubusercontent.com/Rosiak/ha-kostal-piko/main/custom_components/kostal_piko/brand/logo.png" alt="KOSTAL" width="260">
</p>

# Kostal PIKO for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)

Local Home Assistant integration for classic **Kostal PIKO** solar inverters with the `.fhtml` web interface (PIKO 3.0–10.1 and BA models).

> For newer Plenticore / PIKO IQ models, use Home Assistant's built-in **Kostal Plenticore** integration instead.

## Features

- **100% local & zero external dependencies** — polls the inverter directly over HTTP with no cloud or extra packages.
- **Auto-detects inverter layout** — 1–3 PV strings, 1–3 AC phases, firmware metadata, and optional BA battery/consumption module.
- **Extra derived sensors** — per-string DC power (`W`), total DC power (`W`), daily peak power (`W`) & peak time, inverter efficiency (`%`), per-phase AC current (`A`), normalized `status` enum, and `producing` / `problem` binary sensors.
- **Gentle & reliable** — adaptive night polling (`30s` day / `300s` night when off), state restoration across restarts, and spike/glitch protection for the Energy Dashboard.
- **Full UI setup** — automatic DHCP discovery (with automatic IP updates), Config Flow, Options Flow, Reconfigure, Reauth, Diagnostics (with host, credentials, serial number, and device/inverter names redacted, including inside error messages), dynamic icons, and English + Danish translations.

## Installation

Requires **Home Assistant 2025.8.0 or newer**.

### HACS (recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Rosiak&repository=ha-kostal-piko&category=integration)

Or manually in HACS:

1. Open **HACS → ⋮ → Custom repositories**.
2. Add `https://github.com/Rosiak/ha-kostal-piko` as **Integration** and download **Kostal PIKO**.
3. Restart Home Assistant.

### Manual

Copy `custom_components/kostal_piko` into your Home Assistant `config/custom_components/` directory and restart Home Assistant.

## Setup

If your inverter is on the same network as Home Assistant, it will normally be **discovered automatically** via DHCP under **Settings → Devices & Services**.

Otherwise, go to **Settings → Devices & Services → Add Integration → Kostal PIKO** and enter:

- **Host:** Inverter IP address or URL (e.g. `192.168.1.50`)
- **Username / Password:** Web interface login (defaults: `pvserver` / `pvwr`)
- **Device name (optional):** Custom name for the inverter (auto-detected if left blank)

Polling intervals and timeout can be adjusted anytime under **Configure**.

## Entities

- **Primary:** AC power, DC power, daily peak power & time, daily energy, total energy, status, per-string power (`String 1–3`), and `Producing` binary sensor.
- **Diagnostic:** Inverter efficiency, per-string voltage & current, per-phase voltage & power (plus per-phase current, disabled by default), and `Problem` binary sensor.
- **BA models (auto-detected):** Solar generator power, grid power, home consumption (total & per-phase), and battery SoC, power, voltage, current, temperature & battery cycles.

## Energy Dashboard

Add **either** `Daily energy` or `Total energy` as Solar Production (not both):

- **`Daily energy` (recommended):** `0.01 kWh` resolution gives smooth hourly graphs, even in winter.
- **`Total energy`:** `1 kWh` integer resolution directly from the inverter's lifetime counter.

## Tests

```sh
python3 -m unittest discover -s tests -v
```
