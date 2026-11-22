"""File logging + a crash handler. Installed (windowed) builds have no console, so
uncaught exceptions are written to skywave.log and shown in a dialog."""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import threading
import traceback

from . import store
from .version import __version__

log = logging.getLogger("skywave")
LOG_PATH = os.path.join(store.HOME, "skywave.log")


def setup():
    os.makedirs(store.HOME, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    fh.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(fh)
    if sys.stderr is not None:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
    log.info("Skywave SDR %s starting (Python %s, %s, frozen=%s)", __version__, sys.version.split()[0],
             sys.platform, getattr(sys, "frozen", False))

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        log.error("Uncaught exception:\n%s", text)
        try:
            from PyQt6.QtWidgets import QApplication, QMessageBox
            if QApplication.instance() is not None:
                QMessageBox.critical(None, "Skywave SDR — unexpected error",
                                     f"{value}\n\nDetails were written to:\n{LOG_PATH}")
        except Exception:
            pass

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)
