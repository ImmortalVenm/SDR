# Changelog

## 1.5.0 — 2026-11-18
**Fixed (Linux packages 1.5.0-2, 2026-11-21)**
- **Start no longer fails on Ubuntu with `undefined symbol: rtlsdr_set_dithering`.** The .deb and AppImage now include their own RTL-SDR driver, as the Windows build always did. They no longer rely on the distro's `librtlsdr`, which lacks that function.
- New `skywave --check-driver` option reports which RTL-SDR driver loaded and how many dongles it sees.

**Changed**
- **One button to scan and pause.** F5, or the Scan button, now cycles **Scan → Pause → Resume → Pause…**
  - Pausing stays on the current frequency. If a signal is being logged, it keeps logging.
  - The SCAN light blinks while paused.
  - **■ Stop**, Shift+F5, or tuning by hand ends the scan.
  - **Skip** and **Lock out** also resume a paused scan.
  - The old Hold button is gone; Pause replaces it.
- The scanner buttons are on two rows so their labels fit the side panel. "Hang after signal" is now "Hang time", with a tooltip.

**Security hardening**
- **rigctl server:**
  - Accepts at most 4 clients.
  - Drops any connection that sends over 1 KB without a newline.
  - A malformed command (a bare `+` or `;`) no longer kills the connection.
  - Asks for confirmation before listening on anything other than this PC (127.0.0.1).
- **rtl_tcp help:** the text no longer suggests `-a 0.0.0.0`, and warns that rtl_tcp has no password.
- **`packets.log`:** rolls over to `packets.log.1` at 5 MB instead of growing forever.

## 1.4.0 — 2026-11-16
**Added**
- **Two tuning knobs** next to the Step box:
  - **Channel** moves one Step per click. It lands back on the channel grid if you're between channels.
  - **Fine tune** moves 10 Hz on SSB/CW, 100 Hz on NFM/AM, or 1 kHz on WFM per click. Double-click it to snap back onto the channel.
  - Both rotate endlessly with 24 clicks per turn. Drag around them like a real dial, scroll over them (Shift = ×10), or click one and use the arrow keys or PgUp/PgDn.

**Changed**
- **The window fits a 1280-pixel-wide screen** (1366 laptops included). The top rows are more compact, the mode buttons are slimmer, and long status or station-count text no longer forces the window wider. The source name moved from beside Start into the status bar and the Start button's tooltip.

## 1.3.1 — 2026-11-12
**Fixed**
- Typing a frequency into the big display showed small text. The app-wide 10 pt style was overriding the entry box's font. It now types at the same size as the display.

## 1.3.0 — 2026-11-12
Fixes from hands-on testing on Windows 11.

**Added**
- **Type a frequency into the big display.** Click it and start typing, or double-click it, or press F2. Then press Enter (Esc cancels). It accepts `162.55`, `162.550.000`, `7200k`, `1090M` and `146520000`. When the display is selected, ←/→ choose a digit and ↑/↓ change it.
- **Audio output panel** (Radio tab):
  - Pick any output device, or System default.
  - **Test tone** to check your speakers or headset.
  - **Reconnect** after plugging in or switching a headset.
  - Automatic reconnection if the device disappears.
  - A live status line showing the device, buffer and underruns.
  - Devices that can't run at 48 kHz are resampled automatically.
- **Grab handles** (▲▼) on the VFO line. Dragging anywhere on, or right next to, the active passband now moves the VFO, on both the spectrum and the waterfall.
- **"Radio stopped" message** on the spectrum while the radio isn't running.
- **Error dialog buttons:** "Use Simulator" (and "Driver help (Zadig)" on Windows) when the radio can't start.

**Fixed**
- **Narrow VFOs (NFM 12.5 kHz) were hard to drag:** the invisible bandwidth handles sat on top of the VFO line and stole the drag. Those handles now only appear when the passband is wide enough on screen. Zoom in with Ctrl+wheel to use them.
- **Dragging a VFO landed between channels** (e.g. 146.577963 MHz). It now snaps to the step, like clicking.
- **Bandwidth box text was cramped** against the left edge and its arrows were invisible. It now reads "12.5 kHz" (no padded zeros), right-aligned, with visible arrows. The same style applies to every number box.
- **USB start errors are clearer:** `LIBUSB_ERROR_IO` and similar now explain the likely cause on Windows (Zadig/WinUSB driver for that USB port, or another program holding the dongle) or on Linux. The dongle is also closed properly if a setting fails right after opening.
- **Small problems no longer stop the radio:** a decoder hiccup or one bad block of samples now shows in the status bar and log, instead of stopping the whole radio.
- **Audio after underruns:** the buffer cushion now grows slightly after each underrun, so a busy PC stops crackling.

## 1.2.0 — 2026-11-11
Version numbers now start from 1.2.0. This release has everything from 0.4.x, delivered as one complete package instead of a patch.

**Fixed**
- The waterfall could be dragged sideways out of line with the spectrum. It is now locked. It still follows the spectrum's zoom and pan, and clicking or scrolling on it still tunes.

## 0.4.0 — 2026-11-11
**APRS map**
- New **APRS Map** tab next to Spectrum (Ctrl+M). It uses OpenStreetMap tiles drawn natively with no web engine. Tiles are cached on disk so areas you've already viewed work offline, and there's a lat/lon grid when no tiles are available.
- Stations are drawn by type:
  - Vehicles as arrows pointing in their direction of travel
  - Houses as squares
  - Digipeaters and gateways as triangles
  - Weather stations as diamonds
  - Objects with a ring around them
- Older stations fade out, and moving stations leave **tracks**.
- **Home location** with range rings, plus distance and bearing to every station.
- Click a station for details: comment, speed, heading, altitude, weather readings, path and last heard.
- Station list with filtering by time (30 min to everything), search, Fit all, and Follow selected.
- Stations and tracks are saved between sessions. If no saved stations exist, the map is rebuilt from the last 24 h of packets.log. You can export stations to CSV.
- Double-click a packet in the Decode tab to jump to that station on the map.

**Decoder**
- The APRS parser now handles **Mic-E** (Kenwood/Yaesu radios), **compressed** positions (most trackers), timestamped positions, objects (including deleting them), items, course/speed, altitude, weather and Kenwood radio-type markers.
- The simulator now sends 7 different stations using every position format, 3 of them moving.

## 0.3.0 — 2026-11-11
These features were added after comparing Skywave with SDR++, SDR#, Gqrx, SDRangel, SDR Console and HDSDR.

**Added**
- Noise reduction (Light/Medium/Strong) and an automatic notch filter (from HDSDR, SDR#, SDR Console)
- AGC speed: Fast, Medium, Slow, or Off to hold the current gain (from Gqrx, SDR#, HDSDR)
- CTCSS tone detection and tone squelch (from the SDR# CTCSS plugin)
- APRS / AX.25 1200-baud packet decoder, which can run on any VFO (from SDRangel and Gqrx)
- UDP audio streaming for multimon-ng, direwolf and dsd (from Gqrx)
- Time-shift buffer with "Save last 30 s" (from the SDR# Time Shift plugin)
- Recording scheduler: once, daily, weekdays or weekends (from HDSDR and SDR Console)
- Audio spectrum and waterfall panel (from HDSDR and Gqrx)
- Signal history graph with CSV logging (from SDR Console Signal History and the SDR# SNR Logger)
- S-meter in S-units and dBm, with calibration that follows RF gain changes (from HDSDR and SDR Console)
- Time stamps on the waterfall (from HDSDR and SDRuno)
- Bookmark import from SDR#, Gqrx and SDR++
- Settings for each VFO: AGC, noise reduction, notch, tone squelch, decoder
- Warning when a VFO is outside the current window

**Packaging**
- Settings now live in each platform's standard folder (`%APPDATA%\Skywave`, `~/.config/skywave`). Old `~/.skywave` settings are migrated.
- Log file and crash dialog
- App icon, About box, `python -m skywave`, `pyproject.toml`
- PyInstaller spec, Inno Setup installer, .deb (with udev rule and DVB blacklist), AppImage
- `--selftest` headless check, test suite (`tests/run_all.py`), GitHub Actions for Windows and Linux builds

**Changed**
- The DSP load figure now measures real CPU time.

## 0.2.0
Multi-VFO, RDS, noise blanker, rigctl server, FFT hold decay, scanner passband ratio.

## 0.1.0
First release: spectrum and waterfall, WFM stereo, NFM, AM, SSB, CW, parallel scanner, bookmarks, recording, rtl_tcp, simulator.
