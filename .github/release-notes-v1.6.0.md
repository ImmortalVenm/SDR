Skywave SDR is a receive-only SDR program for RTL-SDR dongles on Windows and Linux. This release fixes everything found while testing 1.5.0.

## Downloads
| File | For |
|---|---|
| `SkywaveSDR-1.6.0-Setup.exe` | Windows 10/11 (64-bit) installer, unsigned: click **More info → Run anyway** |
| `skywave-sdr_1.6.0-1_amd64.deb` | Ubuntu 24.04+, Debian, Mint |
| `SkywaveSDR-1.6.0-x86_64.AppImage` | Any 64-bit Linux |
| `Skywave-SDR-1.6.0-User-Manual.pdf` | The user manual |

## Highlights
- **Smoother audio.** Drawing now takes about 60% less CPU, so the audio no longer chops while the window is in front.
- **rtl_tcp over Wi-Fi:**
  - Short backlog.
  - Reconnects by itself if the link drops.
  - A network meter in the status bar.
  - Suggests 1.024 Msps when the link is too slow.
- **Scanner** goes up the band in order, and no longer stops on false signals from the centre spike or mirror images.
- **Zoom bar** on the spectrum, and the display follows the tuning line when you're zoomed in.
- **★ Favorites** and **VFO presets**. Bookmarks now remember squelch and tone.
- **VFO fixes:** a new VFO goes on a free channel and copies your squelch.
- **Typing box:** the frequency typing box closes when you tune another way.
- **Side panel** fits small screens.

See [CHANGELOG.md](CHANGELOG.md) for details.
