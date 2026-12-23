Skywave SDR is a receive-only SDR program for RTL-SDR dongles on Windows and Linux.

## Downloads
| File | For |
|---|---|
| `SkywaveSDR-1.9.0-Setup.exe` | Windows 10/11 (64-bit) installer, unsigned: click **More info → Run anyway** |
| `skywave-sdr_1.9.0-1_amd64.deb` | Ubuntu 22.04+, Debian, Mint |
| `SkywaveSDR-1.9.0-x86_64.AppImage` | Any 64-bit Linux |
| `Skywave-SDR-1.8.1-User-Manual.pdf` | The user manual (from 1.8.1; the new 1.9.0 features are described below and in the changelog) |

## What's new in 1.9.0
- **Overload warning:** when a strong signal (like a handheld next to the antenna) swamps the dongle, a warning appears with a **Lower RF gain** button, and the scanner won't stop on the phantom signals it causes.
- **D-STAR decoder:** callsigns, the 20-character text message and GPS (D-PRS positions go on the APRS Map). No voice: D-STAR voice uses the AMBE codec, which isn't included.
- **My callsigns:** your own calls in gold on the map and in the lists.
- **UTC clock** in the status bar.
- **Report a bug…** button: a report to paste into a GitHub issue. Nothing is sent automatically.
- **Use the scan step for tuning:** a new Scanner option, off by default.
- **2 m and 70 cm now use 16 kHz bandwidth**, which suits 5 kHz-deviation ham FM.

1.9.0 includes everything in 1.8.2. Settings and bookmarks are kept.

See [CHANGELOG.md](CHANGELOG.md) for details.
