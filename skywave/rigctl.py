"""Minimal Hamlib rigctld-compatible TCP server (default port 4532).

Lets gpredict (satellite Doppler tracking), WSJT-X/fldigi (Hamlib model "NET rigctl"),
or any rigctl client read and set the active VFO's frequency and mode.
"""
from __future__ import annotations

import socket
import threading

from PyQt6.QtCore import QObject, pyqtSignal

MODE_TO_HAMLIB = {"WFM": "WFM", "NFM": "FM", "AM": "AM", "USB": "USB", "LSB": "LSB", "CW": "CW"}
HAMLIB_TO_MODE = {"WFM": "WFM", "FM": "NFM", "FMN": "NFM", "AM": "AM", "USB": "USB", "LSB": "LSB",
                  "CW": "CW", "CWR": "CW", "PKTUSB": "USB", "PKTLSB": "LSB", "PKTFM": "NFM"}

DUMP_STATE = """0
2
2
24000000.000000 1766000000.000000 0x1ff -1 -1 0x10000003 0x3
0 0 0 0 0 0 0
0 0 0 0 0 0 0
0x1ff 1
0x1ff 0
0 0
0x1e 2800
0x2 500
0x1 8000
0x20 12500
0x40 180000
0 0
0
0
0
0
0
0
0
0x0
0x0
0x0
0x0
0x0
0x0
"""


MAX_CLIENTS = 4          # gpredict + WSJT-X + a spare is plenty
MAX_LINE = 1024          # rigctl commands are a few dozen bytes


def is_local_host(host):
    """True if binding to `host` only accepts connections from this computer."""
    h = (host or "").strip().lower()
    return h in ("", "localhost", "::1") or h.startswith("127.")


class RigctlServer(QObject):
    setFrequency = pyqtSignal(float)
    setMode = pyqtSignal(str, float)
    status = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.freq = 100e6
        self.mode = "WFM"
        self.bw = 180e3
        self.sock = None
        self._run = False
        self.clients = 0

    @property
    def running(self):
        return self._run

    def start(self, host="127.0.0.1", port=4532):
        self.stop()
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, int(port)))
        s.listen(4)
        s.settimeout(0.5)
        self.sock = s
        self._run = True
        threading.Thread(target=self._accept, daemon=True, name="rigctl").start()
        self.status.emit(f"Listening on {host}:{port}")

    def stop(self):
        self._run = False
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def _accept(self):
        while self._run:
            try:
                conn, addr = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            if self.clients >= MAX_CLIENTS:
                try:
                    conn.close()
                finally:
                    self.status.emit(f"Refused {addr[0]} (already {MAX_CLIENTS} clients)")
                continue
            self.clients += 1
            threading.Thread(target=self._client, args=(conn, addr), daemon=True).start()

    def _client(self, conn, addr):
        self.status.emit(f"Client connected: {addr[0]}")
        buf = b""
        try:
            conn.settimeout(1.0)
            while self._run:
                try:
                    data = conn.recv(4096)
                except socket.timeout:
                    continue
                if not data:
                    break
                buf += data
                if len(buf) > MAX_LINE and b"\n" not in buf:
                    break                       # not a rigctl client — drop it
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        reply = self.handle(line[:MAX_LINE].decode(errors="ignore").strip())
                    except Exception:           # never let one odd command kill the connection
                        reply = "RPRT -1\n"
                    if reply is None:
                        return
                    if reply:
                        conn.sendall(reply.encode())
        except OSError:
            pass
        finally:
            conn.close()
            self.clients -= 1
            try:
                self.status.emit("Client disconnected" if self._run else "Stopped")
            except RuntimeError:                # app already shutting down
                pass

    def handle(self, line):
        """Return the reply text, '' for none, or None to close the connection."""
        if not line:
            return ""
        if line.startswith("+") or line.startswith(";") or line.startswith("|"):
            line = line[1:].strip()
            if not line:
                return ""
        if line.startswith("\\"):
            parts = line[1:].split()
            long_map = {"get_freq": "f", "set_freq": "F", "get_mode": "m", "set_mode": "M",
                        "get_vfo": "v", "set_vfo": "V", "get_ptt": "t", "set_ptt": "T",
                        "get_split_vfo": "s", "set_split_vfo": "S"}
            cmd = parts[0] if parts else ""
            if cmd == "dump_state":
                return DUMP_STATE
            if cmd == "chk_vfo":
                return "0\n"
            if cmd == "get_powerstat":
                return "1\n"
            if cmd in long_map:
                parts[0] = long_map[cmd]
            else:
                return "RPRT 0\n"
        else:
            parts = line.split()
        c, args = parts[0], parts[1:]
        try:
            if c == "f":
                return f"{int(round(self.freq))}\n"
            if c == "F" and args:
                f = float(args[0])
                self.freq = f
                self.setFrequency.emit(f)
                return "RPRT 0\n"
            if c == "m":
                return f"{MODE_TO_HAMLIB.get(self.mode, 'FM')}\n{int(self.bw)}\n"
            if c == "M" and args:
                mode = HAMLIB_TO_MODE.get(args[0].upper())
                if mode is None:
                    return "RPRT -1\n"
                pb = float(args[1]) if len(args) > 1 and float(args[1]) > 0 else 0.0
                self.mode = mode
                self.setMode.emit(mode, pb)
                return "RPRT 0\n"
            if c == "v":
                return "VFOA\n"
            if c == "t":
                return "0\n"
            if c == "s":
                return "0\nVFOA\n"
            if c in ("q", "Q"):
                return None
            if c == "_":
                return "Skywave SDR\n"
            return "RPRT 0\n"   # V, T, S, AOS/LOS from gpredict, etc.
        except ValueError:
            return "RPRT -1\n"
