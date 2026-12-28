Skywave SDR is a receive-only SDR program for RTL-SDR dongles on Windows and Linux.

## Downloads
| File | For |
|---|---|
| `SkywaveSDR-1.9.1-Setup.exe` | Windows 10/11 (64-bit) installer, unsigned: click **More info → Run anyway** |
| `skywave-sdr_1.9.1-1_amd64.deb` | Ubuntu 22.04+, Debian, Mint |
| `SkywaveSDR-1.9.1-x86_64.AppImage` | Any 64-bit Linux |
| `Skywave-SDR-1.8.1-User-Manual.pdf` | The user manual (from 1.8.1; the 1.9 features are described below and in the changelog) |

## What's new in 1.9.1
- **Better Auto gain:** Skywave now sets the gain itself, just below the point where the strongest signal clips, so strong FM broadcast stations shouldn't overload it. Unticking Auto goes back to your own setting.
- **Clearer overload warnings:** they show how much is clipped, and say so plainly if the signal is still too strong at the lowest gain.
- **Windows:** Skywave now gets the higher process priority it was always meant to have, which helps it keep up.
- **Decode tab:** explains what it decodes. FM voice, including GMRS, carries no callsigns.
- Overload and gain changes are now in the log and in "Report a bug…".

1.9.1 includes everything in 1.9.0 (D-STAR decoder, overload warning, UTC clock and more). Settings and bookmarks are kept.

See [CHANGELOG.md](CHANGELOG.md) for details.
