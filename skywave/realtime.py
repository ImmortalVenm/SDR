"""Ask the OS to treat Skywave like the real-time audio program it is.

Windows 11 throttles programs to save power (slower cores, coarse timers), which can starve a
receiver that must process millions of samples a second without a break. Everything here is
best-effort: any failure is logged and ignored, and nothing runs on other platforms except the
thread-priority nudge where the OS allows it.
"""
from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)


def tune_process():
    """Call once at start-up."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        # 1. Opt out of power throttling (EcoQoS) and keep precise timers in the background.
        class PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG),
                        ("StateMask", wintypes.ULONG)]
        ProcessPowerThrottling = 4
        EXECUTION_SPEED, IGNORE_TIMER_RESOLUTION = 0x1, 0x4
        st = PROCESS_POWER_THROTTLING_STATE(1, EXECUTION_SPEED | IGNORE_TIMER_RESOLUTION, 0)
        k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        ok = k32.SetProcessInformation(k32.GetCurrentProcess(), ProcessPowerThrottling,
                                       ctypes.byref(st), ctypes.sizeof(st))
        log.info("power throttling opt-out: %s", "ok" if ok else f"failed ({ctypes.get_last_error()})")

        # 2. 1 ms timer resolution (sleeps and audio timing stay accurate).
        try:
            ctypes.WinDLL("winmm").timeBeginPeriod(1)
        except Exception as e:                      # pragma: no cover - Windows only
            log.info("timeBeginPeriod failed: %s", e)

        # 3. Slightly higher process priority than ordinary desktop programs.
        ABOVE_NORMAL_PRIORITY_CLASS = 0x8000
        k32.SetPriorityClass(k32.GetCurrentProcess(), ABOVE_NORMAL_PRIORITY_CLASS)
    except Exception as e:                          # pragma: no cover - Windows only
        log.warning("could not apply real-time process settings: %s", e)


def boost_current_thread():
    """Call at the top of the DSP/engine thread."""
    try:
        if sys.platform == "win32":
            import ctypes
            k32 = ctypes.WinDLL("kernel32")
            THREAD_PRIORITY_HIGHEST = 2
            k32.SetThreadPriority(k32.GetCurrentThread(), THREAD_PRIORITY_HIGHEST)
        else:
            import os
            try:
                os.nice(-5)                         # only works with permission; harmless if not
            except (PermissionError, OSError):
                pass
    except Exception as e:                          # pragma: no cover
        log.info("thread priority unchanged: %s", e)
