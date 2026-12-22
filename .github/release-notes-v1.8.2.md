Skywave SDR is a receive-only SDR program for RTL-SDR dongles on Windows and Linux.

## Downloads
| File | For |
|---|---|
| `SkywaveSDR-1.8.2-Setup.exe` | Windows 10/11 (64-bit) installer, unsigned: click **More info → Run anyway** |
| `skywave-sdr_1.8.2-1_amd64.deb` | Ubuntu 22.04+, Debian, Mint |
| `SkywaveSDR-1.8.2-x86_64.AppImage` | Any 64-bit Linux |
| `Skywave-SDR-1.8.1-User-Manual.pdf` | The user manual (unchanged since 1.8.1) |

## What's fixed in 1.8.2
- **The scanner stops on the right channel on 2 m.** It used to stop 5–10 kHz below the station, which made voices rough. FRS/GMRS, Shortwave 31 m and very strong 70 cm signals had the same fault and are fixed too.
- **Skip and Lock out take one press** instead of up to five.
- **The scanner keeps up on busy PCs:** it looks at every spectrum update, not just the ones drawn on screen.
- **The 70 cm preset scans in 5 kHz steps**, so channels such as 445.240 are tuned exactly.

1.8.2 includes everything in 1.8.1. Settings and bookmarks are kept.

See [CHANGELOG.md](CHANGELOG.md) for details.
