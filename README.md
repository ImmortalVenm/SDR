# Skywave SDR

A desktop receiver for RTL-SDR dongles (built for the Nooelec NESDR Mini / R820T). It runs on **Windows 10/11** and **Linux**, written in Python with PyQt6.

**Download:** the latest Windows installer, Linux .deb and AppImage, and the user manual are on the [Releases page](https://github.com/ImmortalVenm/SDR/releases/latest).

## Features

**Receiving**
- **Channel and fine-tune knobs**: endless 24-click knobs. Channel steps by the Step size; Fine steps 10 Hz to 1 kHz depending on mode.
- Spectrum and waterfall display. Click to tune, drag VFOs, and drag the passband edges to set bandwidth. **Zoom** with the − / + buttons or the span list (Full … 50 kHz) in the tab row, Ctrl+wheel, or the **level bar** beside the spectrum (Zoom, Range, Offset and waterfall Contrast sliders); when zoomed in, the display follows the tuning line. Four spectrum styles, and optional **peak markers** that label the strongest signals. The waterfall has time stamps, and the band plan and bookmarks are drawn on the spectrum.
- WFM with a real stereo decoder (~30 dB separation) and **RDS/RBDS**, which shows the station name, RadioText, programme type and **K/W call sign**. Also NFM, AM, USB, LSB and CW.
- **Up to 8 VFOs** inside the sampled bandwidth. Each one has its own mode, bandwidth, squelch, volume, pan, AGC, noise reduction, tone squelch and decoder. A new VFO goes on the next free channel and copies the squelch and tone of the VFO you're on. **VFO presets** save a whole set of VFOs and load it back in one click.
- **Audio DSP:**
  - Noise reduction with Light, Medium and Strong settings
  - An automatic notch that removes whistles and heterodynes
  - AGC with Fast, Medium, Slow or Off
  - An impulse noise blanker
  - A filter that removes the low CTCSS hum from NFM audio
- **CTCSS detection and tone squelch**. It shows the tone a repeater or FRS user is sending, and can open the squelch only for that tone.
- Squelch based on SNR, so it follows the noise floor and you don't need to readjust it when gain changes.

**Finding signals**
- **Parallel scanner**: it checks every channel in the 2.4 MHz window at once, so a full 118–137 MHz airband sweep takes about 2.5 s. It has presets, lockouts, hold, an activity log, and optional per-hit recordings.
- **Band selector** (Spectrum tab row) with per-band memory, including HF bands.
- **HF (100 kHz–24 MHz)** on dongles with direct sampling such as the RTL-SDR Blog V3: switched automatically below 24 MHz. **Bias tee** switch for LNAs (Radio tab).
- **Weather alerts (SAME)**: decode NOAA Weather Radio alerts; banner + list + log, filtered to your counties.
- **★ Favorites**: one click (or Ctrl+Shift+D) adds the current frequency; *★ Favorites only* filters the list.
- Bookmarks with groups and search; they remember the squelch and tone squelch. You can import from **SDR#** (`frequencies.xml`), **Gqrx** (`bookmarks.csv`), **SDR++** (`frequency_manager_config.json`) or CSV.

**Recording and replay**
- Audio WAV recording, optionally written only while the squelch is open, with a built-in **▶ Play** button. Raw IQ recording (16-bit, or 8-bit at half the size) that you can play back and tune around in later; long recordings continue in a new file every 4 GB. A **Back to radio** bar takes you from playback to the live dongle.
- **Time-shift**: the last 30 s to 10 min of audio is always kept in memory, so you can press **⟲ Save last 30 s** after you hear something interesting.
- **Recording scheduler**: runs once, daily, on weekdays or on weekends. It tunes and records audio and/or IQ.

**Decoding and integration**
- **APRS / AX.25 packet decoder** (1200 baud) that understands Mic-E, compressed and plain positions, objects and weather. Put a VFO on 144.390 MHz and choose *Decoder → APRS*.
- **D-STAR decoder**: callsigns, the 20-character text message and GPS position of each D-STAR transmission (no voice: D-STAR voice uses the AMBE codec, which isn't included). D-PRS positions go on the APRS Map.
- **Overload warning** with a one-click **Lower RF gain**, and a scanner that ignores the phantom signals an overloaded dongle shows.
- **APRS Map** (Ctrl+M): stations drawn by type on OpenStreetMap, with tracks for moving stations, your home location with range rings, distance and bearing, click-for-details, and a filterable station list. The map cache works offline, and stations are kept between sessions.
- **UDP audio streaming** compatible with Gqrx, for multimon-ng (POCSAG pagers, EAS), direwolf, dsd and similar decoders.
- **rigctl server** (Hamlib NET rigctl, port 4532), which works with gpredict satellite Doppler tracking, WSJT-X and fldigi.
- **Sources**:
  - Local USB dongle
  - **rtl_tcp** over the network
  - IQ WAV files
  - A built-in **simulator**, so you can try everything without hardware

**Displays**
- **Zoom panel**: the audio spectrum, a close-up of the tuned channel with the filter edges, or (WFM) the **FM MPX** baseband showing the 19 kHz stereo pilot, 38 kHz stereo and 57 kHz RDS.
- A **hint bar** that explains silence (Mute on, a muted VFO, volume at 0, tone squelch blocking a signal, a decoder in the wrong mode) with a one-click fix.
- **Signal history** graph with CSV logging.
- **S-meter** that shows either SNR and dBFS, or S-units and dBm. It can be calibrated, and the calibration follows RF gain changes.

## Install

### Windows 11 — installer
1. Run `SkywaveSDR-x.y.z-Setup.exe` (see *Building installers* below).
2. **First time with the dongle on this PC:** run **Zadig** (Start menu → Skywave SDR → *RTL-SDR USB driver setup*). Go to Options → List all devices → *Bulk-In, Interface (Interface 0)* → WinUSB → Replace Driver.

### Ubuntu / Debian — .deb
```bash
sudo apt install ./skywave-sdr_1.8.2-1_amd64.deb
```
This installs the app to `/opt/skywave-sdr`, adds a menu entry and the `skywave` command, adds a **udev rule** so you don't need root to use the dongle, and blacklists the DVB-T TV driver.

### Any Linux — AppImage
```bash
chmod +x SkywaveSDR-1.8.2-x86_64.AppImage && ./SkywaveSDR-1.8.2-x86_64.AppImage
```
An AppImage can't install udev rules. Either install the `rtl-sdr` package (it ships them) or use the .deb.

### From source (any OS)
`run_windows.bat` or `./run_linux.sh` creates a virtual environment and starts the app. Alternatively: `pip install -r requirements.txt` then `python -m skywave`.

## Building installers
| Target | Command | Output |
|---|---|---|
| Windows installer | `packaging\build_windows.bat` (needs Python + [Inno Setup 6](https://jrsoftware.org/isinfo.php)) | `dist\installer\SkywaveSDR-x.y.z-Setup.exe` |
| Linux .deb + AppImage | `bash packaging/build_linux.sh` | `dist/deb/*.deb`, `dist/*.AppImage` |
| Both, automatically | Push to GitHub. `.github/workflows/build.yml` tests, builds and self-tests both, and attaches them to a release when you push a `v*` tag | GitHub Actions artifacts / Releases |

Every build runs `skywave --selftest`. This starts the app headless with the simulator and checks that the spectrum, RDS and APRS decoding all work.

Notes:
- A .deb built on Ubuntu 24.04 needs 24.04 or newer. The CI builds on 22.04 so the result runs on more distros.
- The version number lives in `skywave/version.py`.

## Using the dongle on the Dell (rtl_tcp)
Stop dump1090 first, because only one program can use the dongle at a time. Then run `sudo apt install rtl-sdr && rtl_tcp -a <the Dell's LAN IP> -p 1234` (rtl_tcp has no password, so only do this on your home network and never forward port 1234 on your router). In Skywave go to Radio → Source → *rtl_tcp*, enter the Dell's IP, and click *Apply & restart*.

Over **Wi-Fi**, set *Sample rate* to **1.024 Msps** (about 16 Mbit/s; 2.4 Msps needs about 38 Mbit/s non-stop) and turn off Wi-Fi power saving on the Dell (`sudo iw dev <wlan> set power_save off`). The status bar shows a network meter (how much of the stream is arriving, and the backlog); Skywave keeps at most about half a second of backlog and reconnects by itself if the link drops.

## Recipes
- **APRS in the background:** Ctrl+N to add a VFO, put it on 144.390 NFM, and set *Decoder* to APRS. Keep listening on another VFO in the same 2.4 MHz window, e.g. 146.520.
- **Pagers (POCSAG):** in the Radio tab, enable UDP streaming. Then run `nc -lu 7355 | sox -t raw -esigned-integer -b16 -r48000 - -esigned-integer -b16 -r22050 -t raw - | multimon-ng -t raw -a POCSAG512 -a POCSAG1200 -a POCSAG2400 -`
- **ISS Doppler with gpredict:** in the Radio tab, start the rigctl server. In gpredict, add a radio with host `localhost`, port `4532`, type RX only. Then use Radio Control.
- **Record the NOAA weather broadcast every morning:** in the Record tab, choose Scheduler → *Add*, set Repeat to Daily, and set the frequency to 162.550 NFM.

## APRS map
1. Tune a VFO to **144.390 MHz NFM** and set *Decoder* to **APRS**. Use a second VFO if you want to listen to something else in the same window.
2. Press **Ctrl+M**, or click the *APRS Map* tab.
3. Right-click the map where you are and choose **Set my home location here**. This turns on range rings and distances.
4. Click a station or its row in the list to see its details. *Follow selected* keeps a moving station centred, and *Fit all* zooms to show everything.

Map tiles come from openstreetmap.org and are cached in the settings folder. You can switch tile servers under *Map ▾ → Tile server…*. Please keep to the [OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/): normal browsing is fine, but don't do bulk downloads.

## Keyboard
| Key | Action | Key | Action |
|---|---|---|---|
| ← / → (Shift ×10) | Tune by step | Tab | Next VFO |
| Space | Start/stop radio | Ctrl+N | Add VFO |
| M | Mute | Ctrl+D | Bookmark frequency |
| PgUp / PgDn | Next/previous bookmark | Ctrl+R | Record audio |
| F5 / Shift+F5 | Scan, pause, resume / stop scanning | Home | Show/hide waterfall |
| Ctrl+0 | Zoom: full width | F11 | Fullscreen |
| Ctrl+= / Ctrl+− | Zoom in / out on the VFO | Ctrl+Shift+D | ★ Favorite on/off |
| Ctrl+M | Spectrum ⇄ APRS Map | +/− (on map) | Zoom map |
| F2 | Type a frequency | Double-click frequency | Type a frequency |

## Files
Settings, bookmarks, the activity log, `packets.log` and `skywave.log` are stored in:
- `%APPDATA%\Skywave` on Windows
- `~/.config/skywave` on Linux

Older `~/.skywave` settings are migrated automatically. Recordings go to `~/Skywave Recordings`.

## Troubleshooting
- **Choppy audio**: lower *Display → Display rate*, make the window smaller, or hide the Audio spectrum / Signal history panels. With rtl_tcp over Wi-Fi, see the rtl_tcp section above.
- **"usb_claim_interface error"**: another program (dump1090, rtl_tcp, or the DVB driver) has the dongle.
- **`undefined symbol: rtlsdr_set_dithering`**: your copy is missing the bundled RTL-SDR driver. Install the 1.5.0-2 or newer .deb, or when running from source run `pip install pyrtlsdrlib`.
- **No sound**: check the orange hint bar under the controls; it names the cause (Mute, VFO muted, tone squelch…) and has a fix button. If it says there's no sound device, on Linux install `libportaudio2`.
- **GMRS radios sound distorted**: use 20 kHz bandwidth (the FRS/GMRS bookmarks and band do this from 1.8.0).
- **Tone squelch** needs about 1–2 s to recognise a tone, so the first moment of each transmission is muted. Use *Save last 30 s* if you missed it.
- **Crashes** are written to `skywave.log`. Use Radio tab → *Open settings/log folder*.

## Credits
SDR++, SDR#, Gqrx, SDRangel, SDR Console and HDSDR were used as **feature references**. Skywave contains none of their code; everything was written independently.

## Layout
```
skywave/            the application package (python -m skywave)
  dsp.py            filters, demodulators, stereo, spectrum, AGC, squelch, noise blanker
  audioproc.py      noise reduction, automatic notch, CTCSS detector
  rds.py            RDS/RBDS decoder (+ encoder for the simulator)
  packet.py         AFSK1200 / AX.25 decoder (+ encoder)
  aprs.py           APRS parsing: Mic-E, compressed, objects, weather (+ encoders)
  dstar.py          D-STAR header, slow-data text and GPS decoder (+ encoder for tests)
  bugreport.py      "Report a bug…" text and dialog
  aprsdb.py         station database, tracks, persistence
  mapview.py        OpenStreetMap tile map widget
  player.py         plays audio recordings
  recorder.py       WAV recorders (audio, IQ 8/16-bit, 4 GB split)
  sources.py        RTL-SDR (async), rtl_tcp, IQ file, simulator
  engine.py         DSP thread: VFOs, mixing, time-shift, UDP, decoders
  scanner.py        spectrum-parallel scanner
  scheduler.py      recording scheduler
  importers.py      SDR# / Gqrx / SDR++ / CSV bookmark import
  rigctl.py         Hamlib-compatible rigctl server
  app.py, panels.py, spectrum_view.py, widgets.py   user interface
packaging/          PyInstaller spec, Inno Setup script, .deb/AppImage scripts
tests/              python tests/run_all.py
```
