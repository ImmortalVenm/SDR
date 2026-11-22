@echo off
cd /d "%~dp0"
if not exist venv (
  py -3 -m venv venv || python -m venv venv
  venv\Scripts\python -m pip install --upgrade pip
  venv\Scripts\pip install -r requirements.txt
  venv\Scripts\pip install "pyrtlsdr[lib]"
)
venv\Scripts\python.exe skywave.py
if errorlevel 1 pause
