"""Start-failure paths for every source type, and recovery via 'Use Simulator'."""
import os, sys, tempfile
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["SKYWAVE_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, '.')
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import QTimer
app = QApplication([])
from skywave.app import MainWindow, style
app.setStyleSheet(style())
seen = []
def fake_exec(box):                      # record the dialog and press "Use Simulator" if offered
    seen.append((box.windowTitle(), box.text(), [b.text() for b in box.buttons()]))
    sim = [b for b in box.buttons() if b.text() == "Use Simulator"]
    box._clicked = sim[0] if (sim and fake_exec.press_sim) else None
    return 0
fake_exec.press_sim = False
QMessageBox.exec = fake_exec
QMessageBox.clickedButton = lambda box: getattr(box, "_clicked", None)
w = MainWindow(); w.no_save = True; w.show(); app.processEvents()
w.stop_radio()
cases = [("RTL-SDR (USB)", {}), ("rtl_tcp (network)", {"host": "127.0.0.1", "port": 1}), ("IQ file", {"path": "/nope.wav"})]
for src, opt in cases:
    w.src_combo.setCurrentText(src)
    if "host" in opt:
        w.tcp_host.setText(opt["host"]); w.tcp_port.setValue(opt["port"])
    if "path" in opt:
        w.iq_path.setText(opt["path"])
    seen.clear(); w.start_radio(); app.processEvents()
    title, text, buttons = seen[-1]
    print(f"{src:20s} -> '{title}': {text.splitlines()[0][:70]!r}  buttons={buttons}")
    assert not w.engine.running and "Use Simulator" in buttons
    assert "Radio not started" in w.view.stopped_text.toPlainText()
fake_exec.press_sim = True
w.src_combo.setCurrentText("rtl_tcp (network)"); w.start_radio(); app.processEvents()
print("after 'Use Simulator': running =", w.engine.running, "source =", w.src_combo.currentText(),
      "overlay =", repr(w.view.stopped_text.toPlainText()))
assert w.engine.running and w.src_combo.currentText() == "Simulator" and w.view.stopped_text.toPlainText() == ""
# non-fatal engine warnings must not stop the radio
w.engine.warning.emit("Decoder error (decoder turned off): test"); app.processEvents()
assert w.engine.running
w.close(); print("GUI source paths OK")
