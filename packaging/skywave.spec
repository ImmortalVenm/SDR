# PyInstaller spec for Skywave SDR (Windows and Linux).  Build with:
#   pyinstaller --noconfirm packaging/skywave.spec
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
sys.path.insert(0, ROOT)
from skywave.version import __version__  # noqa: E402

datas = collect_data_files("pyqtgraph")
datas += [(os.path.join(ROOT, "skywave", "resources"), "skywave/resources")]
binaries = []
hiddenimports = ["rtlsdr", "sounddevice", "scipy.signal", "scipy.io.wavfile"]

# Bundled librtlsdr + libusb from pyrtlsdrlib, on Windows AND Linux. Ubuntu's own librtlsdr
# lacks rtlsdr_set_dithering, so relying on it makes Start fail ("undefined symbol").
try:
    d, b, h = collect_all("pyrtlsdrlib")
    datas += d
    binaries += b
    hiddenimports += h
except Exception as e:
    raise SystemExit(f"pyrtlsdrlib is required for a working build: pip install pyrtlsdrlib ({e})")

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "PyQt5", "PySide2", "PySide6", "OpenGL", "pyqtgraph.opengl",
              "IPython", "pandas", "pytest", "yaml",
              # Qt modules Skywave never uses (keeps the install ~100 MB smaller)
              "PyQt6.QtQml", "PyQt6.QtQuick", "PyQt6.QtQuickWidgets", "PyQt6.QtQuick3D", "PyQt6.QtPdf",
              "PyQt6.QtPdfWidgets", "PyQt6.QtMultimedia", "PyQt6.QtMultimediaWidgets", "PyQt6.QtBluetooth",
              "PyQt6.QtNfc", "PyQt6.QtPositioning", "PyQt6.QtSensors", "PyQt6.QtSerialPort", "PyQt6.QtSql",
              "PyQt6.QtTest", "PyQt6.QtWebChannel", "PyQt6.QtWebSockets", "PyQt6.QtDesigner", "PyQt6.QtHelp",
              "PyQt6.QtSpatialAudio", "PyQt6.QtTextToSpeech", "PyQt6.Qt3DCore", "PyQt6.Qt3DRender",
              "PyQt6.QtRemoteObjects", "PyQt6.QtNetworkAuth"],
    noarchive=False,
)
pyz = PYZ(a.pure)
icon = os.path.join(ROOT, "skywave", "resources", "skywave.ico" if sys.platform == "win32" else "skywave.png")
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="skywave",
    console=False,          # windowed app; errors go to the log file + a dialog
    icon=icon,
    version=os.path.join(SPECPATH, "windows", "version_info.txt") if sys.platform == "win32" else None,
)
# drop Qt shared libraries / plugins for the excluded modules that PyInstaller still drags in
_drop = ("Qt6Qml", "Qt6Quick", "Qt6Pdf", "Qt6Multimedia", "Qt6WebEngine", "Qt6Designer", "Qt6Bluetooth",
         "Qt6Positioning", "Qt6Sensors", "Qt6SerialPort", "Qt6Sql", "Qt6Test", "Qt6VirtualKeyboard",
         "Qt63D", "Qt6ShaderTools", "Qt6Help", "Qt6RemoteObjects", "Qt6SpatialAudio", "Qt6TextToSpeech",
         "qmltooling", "/qml/", "\\qml\\", "sqldrivers", "multimedia", "virtualkeyboard", "position")
a.binaries = [b for b in a.binaries if not any(k in b[0] or k in b[1] for k in _drop)]
a.datas = [d for d in a.datas if not any(k in d[0].replace("\\", "/") for k in ("/qml/", "Qt6/translations/"))]
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="skywave")
