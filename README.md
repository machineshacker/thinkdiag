# think-diag web

Browser version of think-diag. Talks to the USB-CAN adapter directly over
[Web Serial](https://developer.mozilla.org/docs/Web/API/Web_Serial_API) — no
Python or drivers on the viewing machine. Static files only; host anywhere
with HTTPS (or `localhost`).

**Browser support:** desktop Chrome, Edge or Opera. Firefox/Safari can still
open `.trc` files but cannot connect an adapter.

## Run

Quick start: install Node 22+ from https://nodejs.org, then run

- macOS / Linux: `./start.sh`
- Windows: double-click `start.cmd`

It installs or repairs dependencies when needed, starts the dev server and
opens the tool in your browser. Use Chrome or Edge (Web Serial).

Manual commands:

```sh
npm start          # same as start.sh / start.cmd
npm run dev        # http://localhost:5173
npm test           # vitest: parity with cantools, protocols, trc, player, UI smoke
npm run build      # static site in web/dist/
```

## Look

LCARS-style (Next Generation era), matching the TUI: elbow frame, a rail of
blocks for actions and views, pill controls, condensed uppercase type. It
is dark only. The Antonio font (SIL OFL) is bundled from
`@fontsource/antonio`, so the page needs no network for fonts. Theme
tokens are at the top of `src/style.css`. Status colours (lemon warning,
deep red critical, green OK) are reserved for the car's state — faults,
warnings, gauge zones, fault mode — and kept at least 15 OKLab ΔE from
every frame colour, so the two never blend. App messages use blue (notice)
or frame orange (error); recording is blue with a dot; stored faults use
chrome colours (latched lilac, history teal). Red and green are not
distinguishable for red-green colour blindness, so every status use also
has a label or symbol (▲, ✓, ✗).

## What works

- **Connect adapter** — CH340 "CANable" analyzers. Auto-detects the binary
  `AA…55` protocol vs SLCAN the same way `can.detect_bus_protocol` does.
  Baud defaults to 2 Mbaud; change it under *Adapter settings*.
- **Signal table** — every ID seen, decoded against `ThinkCAN.dbc`, with
  count and period. Narrow it with the LCARS button block: pick a system
  (BMS, PCU, VCU…, grouped by DBC sender), then optionally one or more of
  its messages, labelled by hex ID or name (HEX ID / NAME switch). The text
  filter (ID, message or signal name) combines with the buttons. Raw frames
  fold away under the table.
- **Faults / warnings** — same signal selection as the TUI. Choice labels
  such as "No error" / "Error not present" are treated as all-clear. A
  warning shows only when its label names a problem ("Error present",
  "Missing sensor", "Very Low (RED)"); normal states like "Light On" or
  "Waiting driver" are suppressed. See `src/can/faults.ts` for the rules and
  why they differ from the TUI.
  Signals listed in `src/can/ignored.ts` (front demist, not fitted to North
  American cars; charger rectifier ID fields) never raise alerts but still
  decode in the table.
- **Latched faults / fault history** — stored faults get their own sidebar
  sections instead of appearing under live faults/warnings. Latched: BMS
  `Latched_Flt_*` (0x722), held until cleared. History, grouped by source:
  VCU stored short and open circuits (0x443/0x444) and BMS `History_Flt_*`
  (0x723). Both are configured in `src/can/stored.ts`.
- **Gauges** — state of charge (100 − DOD), speed, power reserve (reads
  up to 120% while charging), pack voltage, LVDC, PCU temp, battery temp,
  charger temp (with charger in/out underneath) and charge power (nominal
  W × available %), with warning/critical zones, out-of-range and
  "no data" states. Status is spelled out in text, not only colour.
- **Charts** — Performance and Charge/discharge groups, one panel per
  selected signal on a shared time axis (mean line over a min–max band),
  windows 30 s–6 h (plus "All" for traces), hover crosshair with values,
  and click-to-seek during trace playback. Live history is kept at 4 Hz
  for 6 h.
- **Fault status** — a rail button that blinks red (steady if the OS asks
  for reduced motion) when the car is in fault mode: the BMS reports a
  Service or Key-cycle contactor fault, needs a service reset, or the CDCM
  PTC "HV missing" latch is set. Its view shows the EDL_Data00 codes with
  their category, the CDCM latch reasons, and BMS/CDCM faults, plus the two
  resets ported from the TUI:
  - **Reset BMS**: TX 0x61E `04 11 00…`, expects 0x61F `04 11 AA 00…`.
  - **Reset CDCM + BMS**: TX 0x776 `03 14 FF 00…` (KWP2000
    ClearDiagnosticInformation), expects 0x77E `03 54 FF 00`, then the BMS
    reset. See `cdcm/docs/CDCM_firmware.md`.

  Same gating as the TUI (BMS: service fault; CDCM: latch present), live
  adapter only, and two presses: the first names the frame, the second
  sends. Unlike the TUI, a BMS reset with no ack fails after 3 s instead of
  waiting forever. Transmitted frames go in the raw log and any recording
  as `Tx`.
- **Open trace** — PCAN-View `.trc` playback with seek and 0.25–8× speed.
- **Record** — live traffic saved as a `.trc` download (TUI-compatible).

Not yet ported: the TUI's other filtered views (TPMS, ABS, RCM…), ELM327,
and the simulator as a connection option.

## Layout

```
src/can/dbc.ts          DBC decoder (Motorola/Intel, signed, 64-bit, choices)
src/can/protocols.ts    Binary + SLCAN codecs and protocol detection (no I/O)
src/can/trc.ts          .trc parse / record
src/can/faults.ts       is_signal_faulted / is_warning_active ports
src/can/format.ts       format_value port (%.4g)
src/charts/series.ts    SignalHistory, binSeries, niceAxis (charting.py port)
src/charts/recorder.ts  per-signal history (live throttled / whole trace)
src/charts/panel.ts     chart panel geometry (pure)
src/dashboard/config.ts gauge config + model, chart groups
src/ui/gauges.ts        SVG gauges
src/ui/charts.ts        chart view
src/serial/webserial.ts Web Serial transport
src/state/store.ts      latest-value store, dirty tracking, active alerts
src/state/player.ts     trace playback on a virtual clock
src/ui/signalTable.ts   in-place table rendering
src/ui/messageFilter.ts system/message button block
src/faults/             BMS codes, CDCM latch, fault mode, reset sequences
src/ui/faultPanel.ts    fault status view
src/main.ts             wiring
src/generated/          thinkcan.json (generated — do not edit)
test/golden/            cantools decode fixtures (generated)
tools/                  Python exporters for the two generated dirs
```

## Keeping in sync with the Python side

The DBC is converted at build time instead of parsed in the browser, and
fault/warning signal lists are computed by the Python functions themselves.
After changing `doc/ThinkCAN.dbc` or the fault rules in `can.py`:

```sh
npm run gen        # uses ../.venv; rewrites src/generated and test/golden
npm test
```

`src/can/dbc.test.ts` decodes every golden frame and compares with cantools
output, so a decoder divergence fails the suite.
`src/faults/bmsCodes.test.ts` does the same for the BMS code tables and
reset frames (`test/golden/bms_codes.json`).

`test/sim.integration.test.ts` runs the reset sequences against the TUI's
simulated car (`tools/sim_bridge.py` → `think_diag.sim`, which runs the real
CDCM firmware in an emulator). It is skipped when `../.venv` or
`../cdcm/cdcm.hex` is missing.
