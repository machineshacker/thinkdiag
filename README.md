# Think-Diag

A diagnostic tool for the **Think City** electric car that runs in your web
browser. Plug a cheap USB-CAN adapter into the car, open the page, and see
live decoded CAN data, faults, gauges and charts. It can also clear latched
BMS and CDCM faults. It needs no install and no drivers: it talks to the
adapter directly over
[Web Serial](https://developer.mozilla.org/docs/Web/API/Web_Serial_API).

**Use it now: <https://machineshacker.github.io/thinkdiag/>**

No car? Open one of the example traces in [`trc/`](trc/) to see the tool at
work on real recordings.

---

> [!CAUTION]
> ## ⚠ DANGER: HIGH VOLTAGE ⚠
>
> **The Think City traction battery runs at several hundred volts DC. That can
> kill you, and a contact does not need to be long to do it.** HVDC does not let go,
> stored energy stays in capacitors after shutdown, and a damaged pack can
> catch fire.
>
> - **Reading data is passive. The reset functions are not.** *Reset BMS* and
>   *Reset CDCM + BMS* tell the battery management system that it may close
>   the main contactors again, which puts full pack voltage back on the HV
>   cables, PCU, charger and heater.
> - **A latched fault is usually the car protecting itself.** Find and fix
>   the cause (isolation fault, blown HV fuse, damaged cable or connector,
>   cell or heater fault) **before** you reset. Resetting over a real fault
>   can cause electric shock, fire or a destroyed pack.
> - **Nobody may be touching or working on any HV component when you press
>   reset.** Keep the HV covers on and the orange cables connected and
>   undamaged.
> - **Only work on high-voltage systems if you are trained to**, with rated
>   PPE and insulated tools, and follow proper lock-out / tag-out and
>   verify-zero-voltage procedures.
>
> **If you are unsure, do not press reset.** Take the car to someone qualified.

## Disclaimer

This is an independent hobby project, provided **as is, with no warranty of
any kind** (see [LICENSE](LICENSE)). You use it entirely at your own risk.
The author is not liable for any injury, damage to your vehicle or other loss.

Think-Diag is **not affiliated with, endorsed by or supported by Think
Global** or any of its successors. Think Global went bankrupt in 2011. There
has been no manufacturer support for these cars since then, and the CAN
database and fault logic here come from reverse engineering and owner
experience, not from official documentation. "Think" and "Think City" are
used only to say which vehicle this tool is for.

## What you need

- **A desktop browser with Web Serial:** Chrome, Edge or Opera. Firefox and
  Safari can still open `.trc` files but cannot connect to an adapter.
- **A USB-CAN adapter:** tested with CH340-based "CANable"-style USB-CAN
  analyzers (binary `AA…55` protocol). SLCAN adapters also work. The tool
  detects which protocol the adapter speaks.
- **A connection to the car's CAN bus**, normally through the OBD-II port.

## Example traces

[`trc/`](trc/) holds PCAN-View `.trc` recordings made with this tool on a
real car:

| Trace | What it shows |
|---|---|
| `think-diag-20261202-140652-CDCM-reset-noHV.trc` | PTC heater "HV missing" latch (contactor code 43): fault mode, CDCM reasons and a reset attempt, still latched at the end |
| `think-diag-CDCM-reset-success.trc` | The same fault cleared by *Reset CDCM + BMS*, with the car coming back to "Conditions OK" |
| `think-diag-L1-Charging.trc` | A long L1 (120 V) charging session: pack current, voltage, charger data |
| `think-diag-2026….trc` | Short captures of the car at rest (no faults) |

Click **Open trace** and pick one to play it back with seek and 0.25–8× speed. Every view (table, faults, gauges,
charts, fault status) works on a trace just as it does live. Resets stay
disabled, because they need a live adapter.

## Run it locally

The hosted page above is the easy way. To run your own copy, install
Node 22+ from https://nodejs.org, then run

- macOS / Linux: `./start.sh`
- Windows: double-click `start.cmd`

It installs or repairs dependencies when needed, starts the dev server and
opens the tool in your browser.

Manual commands:

```sh
npm start          # same as start.sh / start.cmd
npm run dev        # http://localhost:5173
npm test           # vitest: parity with cantools, protocols, trc, player, UI smoke
npm run build      # static site in dist/ (host anywhere with HTTPS)
```

## Look

LCARS-style (Next Generation era), matching what started in the TUI: elbow frame, a rail of
blocks for actions and views, pill controls, condensed uppercase type. It
is dark only. The Antonio font (SIL OFL) is bundled from
`@fontsource/antonio`, so the page needs no network for fonts. Theme
tokens are at the top of `src/style.css`. Status colours (Yellow warning,
deep red critical, green OK) are reserved for the car's state. faults,
warnings, gauge zones, fault mode — and kept at least 15 OKLab ΔE from
every frame colour, so the two never blend. App messages use blue (notice)
or frame orange (error); recording is blue with a dot; stored faults use
chrome colours (latched lilac, history teal). Red and green are not
distinguishable for common colour blindness, so every status use also
has a label or symbol (▲, ✓, ✗).

## What works

- **Connect adapter** : CH340 "CANable" analyzers. Auto-detects the binary
  `AA…55` protocol vs SLCAN the same way `can.detect_bus_protocol` does.
  Baud defaults to 4 Mbaud; change it under *Adapter settings*.
- **Signal table** — every ID seen, decoded against `ThinkCAN.dbc`, with
  count and period. Narrow it with the LCARS button block: pick a system
  (BMS, PCU, VCU…, grouped by DBC sender), then optionally one or more of
  its messages, labelled by hex ID or name (HEX ID / NAME switch). The text
  filter (ID, message or signal name) combines with the buttons. Raw frames
  fold away under the table.
- **Faults / warnings** : same signal selection as the TUI. Choice labels
  such as "No error" / "Error not present" are treated as all-clear. A
  warning shows only when its label names a problem ("Error present",
  "Missing sensor", "Very Low (RED)"); normal states like "Light On" or
  "Waiting driver" are suppressed. See `src/can/faults.ts` for the rules and
  why they differ from the TUI.
  Signals listed in `src/can/ignored.ts` (front demist, not fitted to North
  American cars; charger rectifier ID fields) never raise alerts but still
  decode in the table.
- **Latched faults / fault history** : stored faults get their own sidebar
  sections instead of appearing under live faults/warnings. Latched: BMS
  `Latched_Flt_*` (0x722), held until cleared. History, grouped by source:
  VCU stored short and open circuits (0x443/0x444) and BMS `History_Flt_*`
  (0x723). Both are configured in `src/can/stored.ts`.
- **Gauges** : state of charge , speed, power reserve , pack voltage, LVDC, PCU temp, battery temp,
  charger temp  and charge power, with warning/critical zones, out-of-range and
  "no data" states. Status is spelled out in text, not only colour.
- **Charts** : Performance and Charge/discharge groups, one panel per
  selected signal on a shared time axis,
  windows 30 s–6 h , hover crosshair with values,
  and click-to-seek during trace playback. Live history is kept at 4 Hz
  for 6 h.
- **Fault status** : a rail button that blinks red (steady if the OS asks
  for reduced motion) when the car is in fault mode: the BMS reports a
  Service or Key-cycle contactor fault, needs a service reset, or the CDCM
  PTC "HV missing" latch is set. Its view shows the EDL_Data00 codes with
  their category, the CDCM latch reasons, and BMS/CDCM faults, plus the two
  resets ported from the TUI:
  - **Reset BMS**: TX 0x61E `04 11 00…`, expects 0x61F `04 11 AA 00…`.
  - **Reset CDCM + BMS**: TX 0x776 `03 14 FF 00…` (KWP2000
    ClearDiagnosticInformation), expects 0x77E `03 54 FF 00`, then the BMS
    reset. See [`cdcm/docs/CDCM_firmware.md`](https://github.com/machineshacker/thinkdiag/blob/tui-bt/cdcm/docs/CDCM_firmware.md) on the `tui-bt` branch.

  Same gating the early TUI used. (BMS: service fault; CDCM: latch present), live
  adapter only, and two presses: the first names the frame, the second
  sends. Unlike the TUI, a BMS reset with no ack fails after 3 s instead of
  waiting forever. Transmitted frames go in the raw log and any recording
  as `Tx`.
- **Open trace** : PCAN-View `.trc` playback with seek and 0.25–8× speed.
- **Record** : live traffic saved as a `.trc` download (TUI-compatible).

Not yet ported todos: the TUI's other filtered views (TPMS, ABS, RCM…), ELM327,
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

This tool is a port of the legacy Python think-diag: the command-line tool
on the [`cli`](https://github.com/machineshacker/thinkdiag/tree/cli) branch
and the terminal UI on the
[`tui-bt`](https://github.com/machineshacker/thinkdiag/tree/tui-bt) branch.
The paths below (`../.venv`, `doc/ThinkCAN.dbc`, `can.py`, `cdcm/`) refer
to a checkout of that project next to this one. You only need them to
regenerate the data files. Building and testing the web tool does not.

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

## License

[MIT](LICENSE) © 2026 Sedat Guillot. The bundled Antonio font is under the
SIL Open Font License.

If this tool helped you keep a Think on the road, you can buy me a coffee
at [ko-fi.com/machineshacker](https://ko-fi.com/machineshacker).
