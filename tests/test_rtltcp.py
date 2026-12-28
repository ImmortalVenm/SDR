"""rtl_tcp client against a fake rtl_tcp server: backlog cap, network meter, auto-reconnect
after a dropped or frozen link, slow-link warning, and the engine staying up through it all."""
import os, socket, struct, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from skywave.sources import RtlTcpSource, SourceWarning, SourceError


class FakeRtlTcp:
    """Streams u8 IQ like rtl_tcp. speed=1.0 is real time. Can drop or freeze the link."""
    def __init__(self, speed=1.0):
        self.speed = speed
        self.srv = socket.socket(); self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0)); self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.rate = 240_000; self.freqs = []; self.accepts = 0
        self.drop_now = False; self.freeze_s = 0.0; self.alive = True
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while self.alive:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            self.accepts += 1
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        c.sendall(b"RTL0" + struct.pack(">II", 5, 29))
        stop = [False]
        def cmds():
            while not stop[0]:
                try:
                    b = c.recv(5)
                except OSError:
                    return
                if len(b) < 5:
                    return
                cmd, val = struct.unpack(">Bi", b)
                if cmd == 1: self.freqs.append(val)
                if cmd == 2: self.rate = val
        threading.Thread(target=cmds, daemon=True).start()
        chunk = 8192
        try:
            while self.alive:
                if self.drop_now:
                    self.drop_now = False
                    c.close(); return
                if self.freeze_s:
                    f, self.freeze_s = self.freeze_s, 0.0
                    time.sleep(f)                 # link alive but silent
                c.sendall(np.random.randint(100, 156, chunk, np.uint8).tobytes())
                time.sleep(chunk / 2 / self.rate / self.speed)
        except OSError:
            pass
        finally:
            stop[0] = True

    def close(self):
        self.alive = False; self.srv.close()


def drain(src, secs):
    """Read like the engine does for `secs`; return (#blocks, warnings, error)."""
    n, warns, err = 0, [], None
    t_end = time.time() + secs
    while time.time() < t_end:
        try:
            src.read(timeout=0.2); n += 1
        except SourceWarning as e:
            warns.append(str(e))
        except SourceError as e:
            err = str(e); break
        except Exception:
            pass
    return n, warns, err

# 1) normal streaming + network meter
srv = FakeRtlTcp()
src = RtlTcpSource("127.0.0.1", srv.port); src.sample_rate = 240_000; src.center_freq = 146_000_000
src.open()
n, warns, err = drain(src, 3.0)
assert n > 10 and err is None, (n, err)
assert src.rx_ratio > 0.85, src.rx_ratio
print("1. streaming OK:", src.status())

# 2) backlog stays capped at ~0.5 s when the program can't keep up for a while
time.sleep(3.0)                                          # nobody reading
assert src.q.qsize() <= src.q.maxsize and src.q.maxsize <= 16, src.q.qsize()
assert src.dropped > 0, "old data should have been dropped, not queued for seconds"
print(f"2. backlog capped: {src.q.qsize()} blocks queued (max {src.q.maxsize}), {src.dropped} stale blocks dropped")
src.flush()

# 3) server drops the connection -> reconnects by itself and sends the frequency again
src.set_center_freq(147_000_000); time.sleep(0.3)
srv.drop_now = True
n, warns, err = drain(src, 6.0)
assert err is None, err
assert any("reconnecting" in w for w in warns) and any("reconnected" in w for w in warns), warns
assert srv.accepts >= 2 and srv.freqs[-1] == 147_000_000, (srv.accepts, srv.freqs[-3:])
assert n > 5, "data should flow again after reconnecting"
print("3. dropped link -> reconnected:", src.status())

# 4) server freezes (no data, connection open) longer than the timeout -> reconnect, no crash
srv.freeze_s = src.RECV_TIMEOUT_S + 1.5
n, warns, err = drain(src, src.RECV_TIMEOUT_S + 8)
assert err is None, err
assert any("reconnected" in w for w in warns), warns
print("4. frozen link -> reconnected after timeout OK")
src.close(); srv.close()

# 5) link too slow for the sample rate -> one clear warning suggesting 1.024 Msps
srv = FakeRtlTcp(speed=0.7)
src = RtlTcpSource("127.0.0.1", srv.port); src.sample_rate = 240_000
src.open()
n, warns, err = drain(src, 20.0)        # warning needs ~2 s to fall below 92 % + 5 s; slow CI needs room
assert any("can't keep up" in w and "1.024 Msps" in w for w in warns), (warns, src.rx_ratio)
print(f"5. slow link warning OK (receiving {src.rx_ratio*100:.0f}%)")
src.close(); srv.close()

# 6) the engine keeps running through a reconnect (it used to stop with an error)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QCoreApplication
app = QCoreApplication.instance() or QCoreApplication([])
from skywave.engine import Engine
srv = FakeRtlTcp()
eng = Engine(); failed, warned, frames = [], [], [0]
eng.failed.connect(failed.append); eng.warning.connect(warned.append)
eng.frame.connect(lambda fr: frames.__setitem__(0, frames[0] + 1))
src = RtlTcpSource("127.0.0.1", srv.port)
eng.fs = 240_000; src.sample_rate = 240_000
eng.start(src)
def pump(t):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
pump(2.0); f0 = frames[0]
srv.drop_now = True
pump(6.0)
assert not failed, failed
assert frames[0] > f0 + 10, "frames should keep coming after the reconnect"
assert any("reconnected" in w for w in warned), warned
eng.stop(); srv.close()
print("6. engine stays up through a reconnect OK")
