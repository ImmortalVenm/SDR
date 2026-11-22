@echo off
setlocal
rem Build the Windows installer locally (needs Python 3.10+ and Inno Setup 6 installed).
cd /d "%~dp0\.."
if not exist skywave\version.py (
  echo Run this from the packaging folder of the Skywave source.
  goto :err
)
if not exist buildenv (
  py -3 -m venv buildenv || python -m venv buildenv
  buildenv\Scripts\python -m pip install --upgrade pip
  buildenv\Scripts\pip install -r requirements.txt "pyrtlsdr[lib]" pyinstaller
)
for /f %%v in ('buildenv\Scripts\python -c "from skywave.version import __version__; print(__version__)"') do set VER=%%v
buildenv\Scripts\python packaging\windows\make_version_info.py
buildenv\Scripts\python -m PyInstaller --noconfirm packaging\skywave.spec || goto :err

rem --- find Inno Setup's compiler (all-users, per-user, or on PATH)
set "ISCC="
for %%p in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe") do (
  if exist %%p set "ISCC=%%~p"
)
if not defined ISCC for /f "delims=" %%i in ('where iscc 2^>nul') do set "ISCC=%%i"
if not defined ISCC (
  echo.
  echo The app was built in dist\skywave, but Inno Setup 6 was not found.
  echo Install it from https://jrsoftware.org/isdl.php and run this script again.
  goto :err
)
echo Using Inno Setup: %ISCC%
"%ISCC%" /DMyAppVersion=%VER% packaging\windows\skywave.iss || goto :err
echo.
echo Installer: dist\installer\SkywaveSDR-%VER%-Setup.exe
pause
exit /b 0
:err
echo Build failed.
pause
exit /b 1
