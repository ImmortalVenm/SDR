# Changelog

## 1.9.1 — 2026-12-28
**Changed**
- **Auto gain is now Skywave's own.** The dongle's built-in gain control is made for TV signals and often left the gain too high, so strong signals (like local FM broadcast stations) overloaded it. Auto now chooses the gain itself:
  - it steps the gain down as soon as samples clip;
  - it slowly steps back up while peaks stay well below the limit (never above 42.1 dB);
  - the slider moves to show where it is, and the gain reads "auto 28.0 dB";
  - each new start begins where it settled last time.
  Auto only acts on a real dongle (RTL-SDR or rtl_tcp), not the simulator or recordings.
- **Unticking Auto goes back to your own gain setting**, not to the slider's last position.
- **Clearer overload warnings.**
  - The warning says how much is clipped (for example "3.4% of samples clipped").
  - With Auto on, there's no warning: Auto deals with it.
  - At the lowest gain the warning says it's still overloaded and suggests a broadcast-FM stop filter or a shorter antenna, without a button that can't help.
- **Decode tab explains what it's for.** Decoders read the digital data some signals carry (APRS, weather alerts, D-STAR), not voice. The My callsigns help now says that FM voice, including GMRS and FRS, carries no callsign.

**Fixed**
- **Windows: Skywave never got its higher process priority** (since 1.6.0). The log showed "could not apply real-time process settings… OverflowError". The call now passes the process handle correctly, and the Windows build's self-test checks that it works.
- **rtl_tcp "can't keep up" warning** never appeared in the first two minutes after the computer started. This also made one automatic test fail at random on GitHub's build machines.

**Added**
- **The log records overload** (when it starts, how much is clipped, at what gain and frequency, and when it clears) and **every gain change**, so "Report a bug…" shows them. The report also shows whether the gain is on Auto.


## 1.9.0 — 2026-12-23
**Added**
- **Overload warning.** A very strong signal, such as a handheld transmitting right next to the antenna, swamps the dongle and makes phantom signals appear on other frequencies. Skywave now spots this (too many samples at the limit of the dongle's 8-bit converter) and:
  - shows a warning in the bar under the controls, with a **Lower RF gain** button (switches to manual gain at about 20 dB, or about 10 dB lower if it's already manual);
  - adds "⚠ OVERLOAD" to the status line;
  - stops the scanner from stopping on anything while it lasts, so it can't stop on a phantom.
- **D-STAR decoder** (Decoder → D-STAR). Shows the callsigns from each transmission (from, to, repeaters), its 20-character text message and its GPS position (D-PRS or NMEA). D-PRS positions appear on the APRS Map. Each transmission is one row in the new D-STAR list on the Decode tab, and is logged to `dstar.log`. Voice isn't played: it uses the AMBE codec, which Skywave doesn't include.
- **My callsigns** (Decode tab). Your own calls are shown in gold on the APRS Map and in bold gold in the packet and D-STAR lists. -SSIDs and D-STAR modules count too, so KN6GWB matches KN6GWB-9 and "KN6GWB B".
- **UTC clock** at the right of the status bar, with the date and local time in its tooltip.
- **Report a bug…** (Radio tab, next to About). Makes a plain-text report of your setup and the last 80 log lines to copy or save and paste into a GitHub issue. Nothing is sent automatically, and your home location, callsigns and network addresses are left out.
- **Use the scan step for tuning** (Scanner tab, off by default). When on, starting a scan sets the tuning step to the scan's step and keeps it after you stop. This is how the SDR# scanner plugin treats it: the scan step and the tuning step are separate unless you ask.

**Changed**
- **2 m and 70 cm FM use 16 kHz bandwidth** instead of 12.5 kHz: band buttons, scan presets and the default Ham bookmarks. Ham FM uses 5 kHz deviation, about 16 kHz wide, so 12.5 kHz clipped loud voices. If the 2 m or 70 cm band button remembered 12.5 kHz, it moves to 16 kHz once. Bookmarks you already have and any width you chose yourself are left alone.

**Notes**
- The scanner's **Passband** setting (Scanner tab, default 60%) already does what SDR++ calls "passband ratio": only the middle of each channel is checked for a signal.


## 1.8.2 — 2026-12-21
**Fixed**
- **The scanner stopped 5–10 kHz below the station on 2 m**, so voices sounded rough. An FM signal is wider than the 5 kHz scan step, and the scan stopped on the first channel at the signal's edge. It now stops on the channel in the middle of the signal. This also fixes FRS/GMRS and Shortwave 31 m, and 70 cm on very strong signals.
- **Skip and Lock out needed several presses on 2 m**, because the next channel up was still the same station. One press is now enough.
- A strong station at the seam between two slices of the sweep is no longer at risk of being reported on a channel beside it.
- **The scanner now sees every spectrum update**, not only the ones the display has time to draw, so on a busy or slow PC it still gets its full look at each part of the band before moving on.

**Changed**
- **70 cm scan preset** uses 5 kHz steps instead of 12.5 kHz, so channels such as 445.240 are tuned exactly.


## 1.8.1 — 2026-12-18
**Fixed**
- **The side panel was cut off on the right** at some window sizes, with a sideways scroll bar: a long sound-device name or other wide content made its pages wider than the panel. Pages now always fit the panel's width (long text wraps, long lists shorten; their drop-downs still open wide enough to read every entry).
- **The window keeps its proportions at any size**, from a laptop to a 49-inch ultrawide: the side panel stays the same share of the width (25% unless you drag the divider, which is remembered), but never narrower than its row of tab names.
- A window saved on a bigger or disconnected monitor now opens fully on screen.


## 1.8.0 — 2026-12-14
**Added**
- **Zoom panel** (below the spectrum, like SDR#'s Zoom FFT). Pick what it shows:
  - *Audio*: the sound you hear, as before.
  - *Channel (IF)*: a close-up of the tuned channel before the channel filter, with the filter edges drawn as dashed lines.
  - *FM MPX (WFM)*: the FM broadcast baseband, with the 19 kHz stereo pilot, the 38 kHz stereo sub-channel and 57 kHz RDS marked.
- **Level bar** beside the spectrum: four slim sliders for **Z**oom, **R**ange (dB from top to bottom), **O**ffset (top of the scale) and waterfall **C**ontrast. They stay in step with the Display tab and the zoom buttons.
- **Spectrum styles** (Display tab): line + light fill, line only, gradient fill, solid fill.
- **Peak markers** (Display tab): labels the strongest signals in view with their frequency.
- **8-bit IQ recording** (Record tab → IQ format): half the size of 16-bit, at the dongle's own resolution.
- **▶ Play / ■ Stop** in the Record tab. Audio recordings play inside Skywave; IQ recordings become the radio's source. Double-clicking a recording plays it.
- **Hint bar** under the controls. When something silently stops the sound it says what and offers a one-click fix: Mute on (the M key toggles it), volume at 0, the VFO muted, **tone squelch blocking a signal** (it shows the tone the signal actually has), a decoder outside NFM, no sound device, or IQ playback (**Back to radio**).

**Fixed**
- **"Play selected IQ" accepted audio recordings** and played noise or silence. Audio recordings are now recognised and played as sound; a 48 kHz file of unknown type asks which it is.
- **Stuck on an IQ recording:** Scan showed "needs a tunable source" again and again. It now offers to switch back to the radio and scan. Skywave no longer starts on last session's recording.
- **IQ recordings stopped with an error after about 7½ minutes** at 2.4 Msps, because a WAV file can't pass 4 GB. Long recordings now continue in `…_part2.wav`, `…_part3.wav` and so on.
- **Decoders did nothing outside NFM.** Choosing a decoder now switches to NFM.
- **GMRS radios sounded distorted.** GMRS uses 20 kHz channels (±5 kHz deviation) on channels 1–7 and 15–22, but Skywave used 12.5 kHz everywhere. The FRS/GMRS bookmarks, band and scan preset now use 20 kHz there (12.5 kHz on 8–14). Existing bookmarks are updated if you haven't changed them.
- **FRS/GMRS bookmarks** were named inconsistently ("FRS 1"… / "FRS/GMRS 15"…) and sorted by frequency, so channels 1–14 looked missing. They're now "FRS/GMRS 1"–"FRS/GMRS 22", in channel order (MURS and NOAA too).
- **APRS map looked blank.** It now explains when no stations have been decoded yet (and how to decode them), and when the street map can't be downloaded (with the reason).
- With *Auto-level waterfall* off, the waterfall colours now follow the spectrum's range instead of a fixed −110…−40 dB.


## 1.7.0 — 2026-11-30
**Added**
- **HF reception** for dongles with direct sampling, such as the **RTL-SDR Blog V3**. Below 24 MHz Skywave switches the dongle to direct sampling (Q branch) automatically and back above 24 MHz, over USB and rtl_tcp alike. You can now tune down to 100 kHz. You need an HF antenna (long wire); the V3's dipole is for VHF/UHF.
- **Bias tee** setting (Radio tab) to power an LNA or active antenna. It's off by default and asks for confirmation; dongles without a bias tee ignore it.
- **Band selector** in the Spectrum tab row. It covers AM broadcast, 80/40/20/10 m, 49/31/25 m shortwave, WWV, CB, FM, Airband, 2 m, Marine, NOAA, 70 cm and FRS/GMRS. Each band remembers your last frequency, mode, bandwidth and step, and the selector follows you as you tune.
- **HF band plan:** labels and automatic mode (LSB below 10 MHz, USB above, AM for broadcast) for the US amateur bands and the shortwave broadcast bands. New scan presets: CB, AM broadcast and 31 m shortwave.
- **Weather alerts (SAME):** decodes NOAA Weather Radio alert headers.
  - How to use it: set a VFO's Decoder to *Weather alerts (SAME)*.
  - What it shows: a red banner (blue for tests), a list in the Decode tab, and a log in `weather_alerts.csv`.
  - Filtering: a *My counties* setting (FIPS codes, e.g. 06083 Santa Barbara, 06079 San Luis Obispo) limits the banner to your area; other alerts are still listed.
  - Accuracy: the three copies of each header are merged by majority vote, and the bit clock is tracked.

**Changed**
- **Zoom controls** moved from the spectrum's corner up to the Spectrum / APRS Map tab row, so they no longer cover the station name and song title. Long RadioText is shortened with "…".
- **Scan presets** tune the radio as soon as you pick one. Picking a different preset while scanning switches the scan straight to that range, with no Stop needed.
- **Skip** with no signal goes to the next channel on the list, wrapping round, and scanning carries on from there.


## 1.6.0 — 2026-11-25
Fixes for everything found in testing 1.5.0, plus the requested features.

**Fixed**
- **Choppy audio while the window is visible.** Drawing the spectrum, waterfall and graphs used about 75% of a CPU core at full-screen size and blocked the audio for up to 20 ms at a time. Now it's about 30%:
  - Axes are cached, curves are thinned to screen resolution, and labels are cached.
  - The waterfall adds a line instead of rebuilding the picture each frame.
  - Stale frames are dropped instead of queuing up.
  - The audio hand-off is twice as long (43 ms).
  - On Windows, Skywave asks not to be power-throttled and runs its DSP thread at a higher priority.
- **rtl_tcp:**
  - Backlog is capped at about 0.5 s, down from about 3 s.
  - A dropped or frozen link reconnects automatically instead of stopping with "timed out", and scanning carries on.
  - About 0.25 s of old-frequency data is discarded after each retune, so the scanner no longer acts on the previous frequency.
  - The status bar has a network meter.
  - There's a warning (and a Radio-tab hint) when the sample rate is too high for the link. Use 1.024 Msps on Wi-Fi.
- **Scan order:**
  - Each sweep goes up the band in order, like a hardware scanner. It used to jump to the loudest signal.
  - After a stop it carries on up the same window instead of skipping to the next one.
  - Windows are no longer centred on a channel, so the dongle's centre spike no longer causes false stops.
  - Mirror images of strong signals are ignored.
- **New VFOs:**
  - A new VFO no longer lands on top of an existing one, which made that one look "wiped out". It goes on the next free channel up.
  - It copies the squelch, tone squelch, AGC and noise reduction of the VFO you're on, so the squelch no longer jumps to Off.
- **Typing box:** the frequency typing box closes when you tune some other way, so it can't show an old frequency or send you back to it with Enter.
- **Display follows tuning when zoomed:** the knobs, wheel and arrow keys no longer run off the edge of the screen when zoomed in.
- **Side panel shrinks with the window:** the Radio tab (and Scan, Record, Bookmarks) no longer cut off on the right. The long labels are shorter, and the full text is in tooltips.

**Added**
- **Zoom bar** in the spectrum's top-right corner: −, a span list (Full, 1 MHz, 500, 200, 100, 50 kHz) and +, centred on the VFO. Ctrl+= / Ctrl+− / Ctrl+0 also work. The zoom is remembered between sessions.
- **★ Favorites:** the star next to *Go to* (or Ctrl+Shift+D) adds or removes the current frequency, and *★ Favorites only* filters the Bookmarks tab.
- **Bookmarks remember squelch and tone squelch.** Older bookmarks leave them as they are.
- **VFO presets** (VFOs tab): save the current set of VFOs under a name and load it back with every VFO's frequency, mode, bandwidth, squelch, tone, volume and pan.
- **Display rate** setting (Display tab, default 20 per second).
- `skywave --check-driver` (added in 1.5.0-2) reports which RTL-SDR driver loaded.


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
