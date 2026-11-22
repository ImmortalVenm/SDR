"""rtl_tcp protocol + IQ record/playback round trip."""
import sys, os, socket, struct, threading, time, tempfile, numpy as np
sys.path.insert(0, '.')
from PyQt6.QtCore import QCoreApplication
from skywave.sources import RtlTcpSource, IQFileSource, SimulatorSource, guess_center_from_name
from skywave.engine import Engine
from skywave.recorder import iq_filename
app = QCoreApplication([])

# --- fake rtl_tcp server
cmds = []
def server(sock):
    conn, _ = sock.accept()
    conn.sendall(b"RTL0" + struct.pack(">II", 5, 29))
    conn.setblocking(False)
    sim = SimulatorSource(); sim.center_freq = 162_000_000
    t_end = time.time() + 2
    while time.time() < t_end:
        try:
            data = conn.recv(5)
            while data:
                cmds.append(struct.unpack(">Bi", data[:5])); data = data[5:]
        except BlockingIOError:
            pass
        iq = sim._generate(80_000)
        b = np.empty(len(iq)*2, np.uint8)
        b[0::2] = np.clip(iq.real*128+127.4, 0, 255); b[1::2] = np.clip(iq.imag*128+127.4, 0, 255)
        try:
            conn.setblocking(True); conn.sendall(b.tobytes()); conn.setblocking(False)
        except OSError:
            break
        time.sleep(0.03)
    conn.close()
ls = socket.socket(); ls.bind(("127.0.0.1", 0)); ls.listen(1); port = ls.getsockname()[1]
threading.Thread(target=server, args=(ls,), daemon=True).start()
src = RtlTcpSource("127.0.0.1", port); src.center_freq = 162_000_000; src.gain = 33.8; src.open()
iq = src.read(2); src.set_center_freq(162_100_000); time.sleep(0.2)
print("rtl_tcp: tuner", src.tuner, "block", len(iq), "cmds", cmds)
src.close()

# --- IQ record + playback through the engine
tmp = tempfile.mkdtemp()
eng = Engine(); eng.fs = 1_200_000; eng.center = 162_300_000; eng.vfo = 162_550_000
eng.start(SimulatorSource()); eng.set_demod(mode="NFM", bw=12_500)
path = iq_filename(tmp, eng.center, eng.fs)
eng.start_iq_rec(path); time.sleep(1.5); res=[]; eng.stop_iq_rec(res.append); time.sleep(0.3); eng.stop()
print("IQ rec:", os.path.basename(res[0][0]), f"{res[0][1]:.2f}s", os.path.getsize(path)//1e6, "MB; center guess", guess_center_from_name(path))
frames = []
eng2 = Engine(); eng2.frame.connect(frames.append); eng2.vfo = 162_550_000
eng2.start(IQFileSource(path)); eng2.set_demod(mode="NFM", bw=12_500)
t=time.time()
while time.time()-t < 1.2: app.processEvents(); time.sleep(0.02)
eng2.shutdown(); eng.shutdown()
f = frames[-1]
print(f"playback: fs={f['fs']} center={f['center']} level={f['level']:.1f} snr={f['snr']:.1f} frames={len(frames)}")

assert f["snr"] > 30 and guess_center_from_name(path) == 162_300_000
