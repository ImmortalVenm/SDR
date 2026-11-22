"""rigctl server: limits, junk input, and normal commands."""
import os, socket, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PyQt6.QtCore import QCoreApplication
from skywave.rigctl import RigctlServer, MAX_CLIENTS, is_local_host

app = QCoreApplication.instance() or QCoreApplication([])
assert is_local_host("127.0.0.1") and is_local_host("localhost") and not is_local_host("0.0.0.0")
r = RigctlServer(); got = []
r.setFrequency.connect(got.append)
r.start("127.0.0.1", 45320)
def conn():
    c = socket.create_connection(("127.0.0.1", 45320), timeout=2); return c
try:
    c = conn()
    for junk in (b"+\n", b";\n", b"|\n", b"\\\n", b"M FM inf\n"):
        c.sendall(junk); time.sleep(0.05)
    c.sendall(b"F 146520000\nf\n"); time.sleep(0.3)
    data = c.recv(4096)
    assert b"146520000" in data, data
    # flood without newline gets cut off
    f = conn(); f.sendall(b"A" * 5000); time.sleep(1.5)
    f.settimeout(2)
    try:
        assert f.recv(10) == b"", "flood client should be dropped"
    except ConnectionResetError:
        pass                                    # reset also means dropped
    # client limit
    extra = [conn() for _ in range(MAX_CLIENTS + 2)]; time.sleep(1)
    assert r.clients <= MAX_CLIENTS, r.clients
    for e in extra: e.close()
    c.close(); f.close()
    print("rigctl hardening OK")
finally:
    r.stop()
    time.sleep(1.5)                             # let client threads finish before exit
