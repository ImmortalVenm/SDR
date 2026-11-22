"""Writes version_info.txt (Windows EXE file properties) from skywave/version.py."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from skywave.version import __version__  # noqa: E402

nums = (__version__.split(".") + ["0", "0", "0"])[:3] + ["0"]
t = ", ".join(nums)
open(os.path.join(os.path.dirname(__file__), "version_info.txt"), "w").write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({t}), prodvers=({t}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Skywave SDR'),
      StringStruct('FileDescription', 'Skywave SDR receiver'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('ProductName', 'Skywave SDR'),
      StringStruct('ProductVersion', '{__version__}'),
      StringStruct('OriginalFilename', 'skywave.exe')])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
""")
print("version_info.txt for", __version__)
