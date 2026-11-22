Skywave SDR is a receiver for RTL-SDR USB dongles on Windows and Linux. It's built and tested with the Nooelec NESDR Mini. It has a live spectrum and waterfall, and you tune by clicking. It receives FM, AM and SSB, scans for activity, records, and decodes APRS onto a map. **Receive only**: it never transmits.

## Downloads
| File | For |
|---|---|
| `SkywaveSDR-1.5.0-Setup.exe` | Windows 10/11 (64-bit) installer |
| `skywave-sdr_1.5.0-2_amd64.deb` | Ubuntu 24.04+, Debian, Mint |
| `SkywaveSDR-1.5.0-x86_64.AppImage` | Any 64-bit Linux, no install |
| `Skywave-SDR-1.5.0-User-Manual.pdf` | The full user manual |

**Windows:** run the installer. Windows SmartScreen may warn that the installer isn't code-signed; click **More info → Run anyway**. Then use **Start → Skywave SDR → RTL-SDR USB driver setup (Zadig)** once, to install the dongle driver.

**Ubuntu:** `sudo apt install ./skywave-sdr_1.5.0-2_amd64.deb`, then unplug and replug the dongle.

## What's new in 1.5.0
- **One button to scan and pause.** F5 cycles Scan → Pause → Resume. **Shift+F5** or **Stop** ends the scan, and the SCAN light blinks while paused.
- **Channel and Fine-tune knobs** (new in 1.4.0) for tuning.
- **Security hardening:**
  - The rigctl server accepts at most 4 clients, drops junk input, and warns before listening beyond this PC.
  - The rtl_tcp help no longer suggests exposing the dongle to the whole network.
  - The APRS packet log now rolls over at 5 MB.
- **Linux fix (1.5.0-2):** the .deb and AppImage now include their own RTL-SDR driver. This fixes the `undefined symbol: rtlsdr_set_dithering` error on Start. Run `skywave --check-driver` to confirm.

See [CHANGELOG.md](CHANGELOG.md) for every change.
