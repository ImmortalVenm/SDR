Skywave SDR is a receive-only SDR program for RTL-SDR dongles on Windows and Linux.

## Downloads
| File | For |
|---|---|
| `SkywaveSDR-1.8.0-Setup.exe` | Windows 10/11 (64-bit) installer, unsigned: click **More info → Run anyway** |
| `skywave-sdr_1.8.0-1_amd64.deb` | Ubuntu 22.04+, Debian, Mint |
| `SkywaveSDR-1.8.0-x86_64.AppImage` | Any 64-bit Linux |
| `Skywave-SDR-1.8.0-User-Manual.pdf` | The user manual |

## What's new
- **Zoom panel:** the audio spectrum, a close-up of the tuned channel with its filter edges, or the FM stereo **MPX** view (pilot, stereo and RDS).
- **Level bar** beside the spectrum: Zoom, Range, Offset and Contrast sliders.
- **Spectrum styles** and **peak markers** that label the strongest signals.
- **8-bit IQ recording** at half the size, and long IQ recordings split every 4 GB.
- **Play recordings** inside Skywave, and a **Back to radio** bar after IQ playback.
- **Hint bar** that explains silence (Mute, muted VFO, volume 0, tone squelch, decoder mode) with a one-click fix.

## Fixed
- Audio recordings no longer play as IQ, and Scan no longer gets stuck on a recording.
- IQ recordings no longer stop after about 7½ minutes.
- Decoders switch to NFM automatically.
- GMRS radios use 20 kHz and sound clean; FRS/GMRS channels are named and ordered 1–22.
- The APRS map explains why it's empty.

See [CHANGELOG.md](CHANGELOG.md) for details.
