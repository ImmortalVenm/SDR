"""Help → Report a bug: a plain-text summary of the setup and the end of the log, to copy
into a GitHub issue. Nothing is sent anywhere by Skywave itself.

Left out on purpose: your home location, your callsigns, network addresses and the
full settings file."""
from __future__ import annotations

import os
import platform
import sys
import time

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices, QFont, QGuiApplication
from PyQt6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

from . import logsetup, store
from .version import __version__

ISSUES_URL = "https://github.com/ImmortalVenm/SDR/issues/new"
LOG_LINES = 80


def _versions():
    out = []
    for name in ("numpy", "scipy", "PyQt6.QtCore", "pyqtgraph", "sounddevice", "rtlsdr"):
        try:
            mod = __import__(name, fromlist=["x"])
            v = getattr(mod, "__version__", None) or getattr(mod, "PYQT_VERSION_STR", None) or "?"
            out.append(f"{name.split('.')[0]} {v}")
        except Exception:
            out.append(f"{name.split('.')[0]} (not found)")
    try:
        from PyQt6.QtCore import QT_VERSION_STR
        out.append(f"Qt {QT_VERSION_STR}")
    except Exception:
        pass
    return ", ".join(out)


def _log_tail(path=None, n=LOG_LINES):
    path = path or logsetup.LOG_PATH
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-n:]
    except OSError:
        return "(no log file yet)"
    home = os.path.expanduser("~")
    return "".join(lines).replace(home, "~").rstrip() or "(log is empty)"


def build_report(win) -> str:
    """Report text for the main window `win` (any attribute it lacks is skipped)."""
    g = lambda f, d="?": _safe(f, d)
    eng = win.engine
    src = eng.source
    lines = [
        f"Skywave SDR {__version__}" + (" (installed build)" if getattr(sys, "frozen", False) else " (from source)"),
        f"OS: {platform.platform()} ({platform.machine()})",
        f"Python {sys.version.split()[0]}; {_versions()}",
        f"Time: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}",
        "",
        "## Radio",
        f"Source: {src.name if src else 'stopped'}" + (f" — {g(lambda: src.status())}" if src else ""),
        f"Sample rate: {eng.fs / 1e6:.3f} Msps · centre {eng.center / 1e6:.4f} MHz",
        f"RF gain: {g(lambda: win.gain_lbl.text())} ({'Auto' if g(lambda: win.gain_auto.isChecked()) is True else 'manual'})"
        f" · PPM {g(lambda: win.ppm.value())}",
        f"Tuned: {win.vfo / 1e6:.4f} MHz {win.mode} · bandwidth {win.bw[win.mode] / 1e3:.1f} kHz · "
        f"step {win.step[win.mode] / 1e3:g} kHz",
        f"VFOs: {len(getattr(win, 'vfo_list', {}))} · decoder on active VFO: {g(lambda: win.av.decoder)}",
        f"DSP load {eng.load * 100:.0f}% · audio buffer {g(lambda: f'{eng.audio.latency_ms:.0f}')} ms · "
        f"audio device open: {g(lambda: eng.audio.available)}",
        f"Last overload: {g(lambda: _ago(win._ovl_t), 'never')}"
        + (f" ({win._ovl_clip * 100:.1f}% of samples clipped)" if getattr(win, "_ovl_t", -1) > 0 else ""),
        "",
        "## Scanner",
        f"Active: {win.scanner.active} · paused: {win.scanner.paused} · state {win.scanner.state}",
        f"Range {g(lambda: win.scan_start.value())}–{g(lambda: win.scan_stop.value())} MHz · "
        f"step {g(lambda: win.scan_step.value())} kHz · {g(lambda: win.scan_mode.currentText())} "
        f"{g(lambda: win.scan_bw.value())} kHz",
        f"Trigger {g(lambda: win.scan_thr.value())} dB · dwell {g(lambda: win.scan_dwell.value())} ms · "
        f"hang {g(lambda: win.scan_hang.value())} s · passband {g(lambda: win.scan_ratio.value())} % · "
        f"scan step used for tuning: {g(lambda: win.scan_tune_step.isChecked())}",
        f"Status: {g(lambda: win.scan_status.text())}",
        "",
        f"## Last {LOG_LINES} log lines ({os.path.basename(logsetup.LOG_PATH)})",
        _log_tail(),
    ]
    return "\n".join(lines)


def _safe(f, d):
    try:
        v = f()
        return d if v is None else v
    except Exception:
        return d


def _ago(t):
    if not t:
        return None
    if t < 0:
        return None
    s = time.monotonic() - t
    return f"{s:.0f} s ago" if s < 120 else f"{s / 60:.0f} min ago"


class BugReportDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.setWindowTitle("Report a bug")
        self.resize(760, 560)
        v = QVBoxLayout(self)
        tip = QLabel("1. Copy this report.  2. Open the GitHub issues page and click “New issue”.  "
                     "3. Say what you did and what went wrong, then paste the report below it.\n"
                     "Nothing is sent automatically. Your home location, callsigns and network addresses "
                     "are left out; log lines can include folder names — check before you post.")
        tip.setWordWrap(True)
        tip.setObjectName("dim")
        v.addWidget(tip)
        self.text = QPlainTextEdit(build_report(win))
        self.text.setReadOnly(True)
        self.text.setFont(QFont("monospace", 9))
        v.addWidget(self.text, 1)
        h = QHBoxLayout()
        copy = QPushButton("Copy report")
        copy.clicked.connect(self._copy)
        save = QPushButton("Save as text file…")
        save.clicked.connect(self._save)
        gh = QPushButton("Open GitHub issues page")
        gh.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(ISSUES_URL)))
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        for b in (copy, save, gh):
            h.addWidget(b)
        h.addStretch(1)
        h.addWidget(close)
        v.addLayout(h)
        self.status = QLabel("")
        self.status.setObjectName("dim")
        v.addWidget(self.status)

    def _copy(self):
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.status.setText("Copied — paste it into the GitHub issue.")

    def _save(self):
        name = time.strftime("skywave-bug-report-%Y%m%d-%H%M%S.txt")
        path, _ = QFileDialog.getSaveFileName(self, "Save bug report", os.path.join(store.HOME, name),
                                              "Text files (*.txt)")
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.text.toPlainText() + "\n")
            self.status.setText(f"Saved to {path}")
