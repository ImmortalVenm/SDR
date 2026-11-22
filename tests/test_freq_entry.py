"""Keyboard frequency entry on the big display."""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"; sys.path.insert(0, '.')
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtTest import QTest
from skywave.widgets import FreqDisplay, parse_freq
app = QApplication([])
from skywave.app import style
app.setStyleSheet(style())          # the real app style sheet: the typing box must stay big under it
for txt, want in (("162.55", 162.55e6), ("162.550.000", 162.55e6), ("0.146.577.963", 146577963), ("7200k", 7.2e6),
                  ("1090M", 1090e6), ("146520000", 146.52e6), ("146,520,000", 146.52e6), ("1.09G", 1.09e9)):
    assert abs(parse_freq(txt) - want) < 0.5, (txt, parse_freq(txt))
fd = FreqDisplay(); fd.resize(340, 54); fd.show(); fd.setValue(100e6)
got = []; fd.changed.connect(got.append); errs = []; fd.error = errs.append
app.processEvents()
# 1) click the display, type digits, Enter
QTest.mouseClick(fd, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(5, 5))   # outside digits: focus only
QTest.keyClicks(fd, "1")                     # first digit opens the editor
assert fd.edit.isVisible(), "editor should open on typing"
assert fd.edit.font().pointSizeF() >= 22, f"typing box font is {fd.edit.font().pointSizeF()} pt"
QTest.keyClicks(fd.edit, "46.52")
QTest.keyClick(fd.edit, Qt.Key.Key_Return)
assert fd.value == 146.52e6 and got[-1] == 146.52e6, (fd.value, got)
# 2) double-click: no stray step, editor prefilled with MHz and selected, replace with typing
r, pw = fd._rects[4]                        # some digit
QTest.mouseDClick(fd, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center().toPoint())
assert fd.edit.isVisible() and fd.value == 146.52e6, fd.value
assert fd.edit.text() == "146.52" and fd.edit.selectedText() == "146.52", fd.edit.text()
QTest.keyClicks(fd.edit, "162.550.000"); QTest.keyClick(fd.edit, Qt.Key.Key_Return)
assert fd.value == 162.55e6, fd.value
# 3) Escape cancels
QTest.keyClick(fd, Qt.Key.Key_F2); QTest.keyClicks(fd.edit, "999"); QTest.keyClick(fd.edit, Qt.Key.Key_Escape)
assert not fd.edit.isVisible() and fd.value == 162.55e6
# 4) bad entry reports an error and keeps the frequency
QTest.keyClick(fd, Qt.Key.Key_Return); fd.edit.setText("abc"); QTest.keyClick(fd.edit, Qt.Key.Key_Return)
assert errs and fd.value == 162.55e6
# 5) arrow keys: choose digit, step it
fd.sel = 3; QTest.keyClick(fd, Qt.Key.Key_Up); assert fd.value == 162.551e6
QTest.keyClick(fd, Qt.Key.Key_Left); QTest.keyClick(fd, Qt.Key.Key_Down); assert fd.value == 162.541e6, fd.value
print("frequency entry OK")
