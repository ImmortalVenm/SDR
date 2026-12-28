"""Skywave SDR — main window."""
from __future__ import annotations

import csv
import datetime as dt
import logging
from dataclasses import dataclass, field
import os
import sys
import time

from PyQt6.QtCore import QByteArray, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton,
    QInputDialog, QRadioButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QSplitter, QStatusBar, QTableWidget, QTableWidgetItem, QTabWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import logsetup, store
from .aprs import compass, is_mine, parse_callsigns
from .aprsdb import StationDB
from .audio import list_output_devices
from .audioproc import CTCSS_TONES, NR_LEVELS
from .mapview import DEFAULT_TILES, TileMap, ago
from .importers import import_any
from .panels import AudioView, HistoryView
from .scheduler import REPEATS, ScheduleEntry
from .version import __version__
from .bandplan import BAND_SELECT, HF_BAND_NAMES, SCAN_PRESETS, band_at, select_band_at
from .dsp import MODE_DEFAULTS, MODES, SAMPLE_RATES
from .dstar import DECODER_NAME as DSTAR_DECODER
from .engine import Engine
from .recorder import audio_filename, iq_filename
from .rigctl import RigctlServer
from .scanner import Channel, Scanner
from .sources import (IQFileSource, RtlSdrSource, RtlTcpSource, SimulatorSource, SourceError, R820T_GAINS,
                      is_audio_recording, wav_info)
from .player import WavPlayer
from .spectrum_view import SpectrumView
from .widgets import FreqDisplay, KHzSpin, Led, SignalMeter, TuneKnob, fmt_freq, parse_freq

SOURCES = ["Simulator", "RTL-SDR (USB)", "rtl_tcp (network)", "IQ file"]
pg_color = QColor
RESOURCES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources")
DECODERS = ["None", "APRS / AX.25 (1200 baud)", "Weather alerts (SAME)", DSTAR_DECODER]
SAME_LOG = os.path.join(store.HOME, "weather_alerts.csv")
log = logging.getLogger("skywave.app")
STEPS = [10, 50, 100, 500, 1_000, 2_500, 5_000, 6_250, 8_330, 10_000, 12_500, 15_000, 25_000,
         50_000, 100_000, 200_000, 1_000_000]
ACTIVITY_LOG = os.path.join(store.HOME, "activity.csv")
VFO_COLORS = ["#ff5a5a", "#5cf2b0", "#ffb347", "#c792ea", "#4fa3ff", "#f78c6c", "#ffe68a", "#38d6c7"]


MIN_FREQ = 100e3          # below 24 MHz the dongle switches to direct sampling (HF, e.g. RTL-SDR Blog V3)
HF_LIMIT = 24e6


@dataclass
class VfoUi:
    id: int
    name: str
    freq: float
    mode: str
    color: str
    bw: dict = field(default_factory=lambda: {m: d["bw"] for m, d in MODE_DEFAULTS.items()})
    volume: int = 100
    pan: int = 0
    muted: bool = False
    squelch: int = 0
    agc: str = "Medium"
    nr: str = "Off"
    anf: bool = False
    tone: float | None = None
    decoder: str = "None"


def step_label(s):
    return f"{s/1e6:g} MHz" if s >= 1e6 else (f"{s/1e3:g} kHz" if s >= 1000 else f"{s} Hz")


class BookmarkDialog(QDialog):
    def __init__(self, parent, bm: store.Bookmark, groups):
        super().__init__(parent)
        self.setWindowTitle("Bookmark")
        f = QFormLayout(self)
        self.name = QLineEdit(bm.name)
        self.freq = QLineEdit(f"{bm.freq/1e6:.6f}")
        self.mode = QComboBox()
        self.mode.addItems(MODES)
        self.mode.setCurrentText(bm.mode)
        self.bw = QDoubleSpinBox(decimals=2, minimum=0.1, maximum=250, suffix=" kHz")
        self.bw.setValue(bm.bw / 1e3)
        self.group = QComboBox(editable=True)
        self.group.addItems(sorted(set(groups) | {bm.group}))
        self.group.setCurrentText(bm.group)
        self.notes = QLineEdit(bm.notes)
        self.sq = QSpinBox(minimum=-1, maximum=40, suffix=" dB")
        self.sq.setSpecialValueText("Leave as is")
        self.sq.setValue(-1 if bm.squelch is None else int(bm.squelch))
        self.sq.setToolTip("Squelch to set when you open this bookmark (0 = off)")
        self.tone = QComboBox()
        self.tone.addItem("Leave as is", None)
        self.tone.addItem("Off", 0.0)
        for t in CTCSS_TONES:
            self.tone.addItem(f"{t:.1f} Hz", float(t))
        i = self.tone.findData(bm.tone) if bm.tone is not None else 0
        self.tone.setCurrentIndex(max(i, 0))
        for lbl, w in (("Name", self.name), ("Frequency (MHz)", self.freq), ("Mode", self.mode),
                       ("Bandwidth", self.bw), ("Squelch", self.sq), ("Tone squelch", self.tone),
                       ("Group", self.group), ("Notes", self.notes)):
            f.addRow(lbl, w)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def result_bookmark(self):
        return store.Bookmark(self.name.text().strip() or "Untitled", parse_freq(self.freq.text()),
                              self.mode.currentText(), self.bw.value() * 1e3,
                              self.group.currentText().strip() or "General", self.notes.text(),
                              squelch=None if self.sq.value() < 0 else self.sq.value(),
                              tone=self.tone.currentData())


class MainWindow(QMainWindow):
    recFinished = pyqtSignal(object)

    # the main controls always act on the active VFO
    vfo = property(lambda self: self.av.freq, lambda self, v: setattr(self.av, "freq", float(v)))
    mode = property(lambda self: self.av.mode, lambda self, v: setattr(self.av, "mode", v))
    bw = property(lambda self: self.av.bw)

    def __init__(self):
        super().__init__()
        # RF gain / overload state (set up before the controls that use it)
        self._autogain = None             # skywave.autogain.AutoGain while Auto is ticked
        self._manual_idx = 0              # your own slider position, kept while Auto runs
        self._auto_db = 28.0              # where Auto starts (where it settled last time)
        self._ovl_t = -1e9                # last overloaded frame (monotonic s)
        self._ovl_clip = 0.0
        self._ovl_active = False
        self._gain_log_timer = QTimer(self, singleShot=True, interval=1500)
        self._gain_log_timer.timeout.connect(self._log_manual_gain)
        self.setWindowTitle(f"Skywave SDR {__version__}")
        self.setWindowIcon(QIcon(os.path.join(RESOURCES, "skywave.png")))
        self.s = store.load_settings()
        self.bookmarks = store.load_bookmarks()
        self.engine = Engine()
        # draw only the newest frame: if drawing ever falls behind, stale frames are dropped
        # instead of queueing up (a queue would keep the screen — and Python — busy forever)
        self._pending_frame = None
        self._frame_timer = QTimer(self, singleShot=True, interval=0, timeout=self._draw_pending_frame)
        self.engine.frame.connect(self._frame_in)
        self.engine.failed.connect(self._on_failed)
        self.engine.warning.connect(lambda m: self.statusBar().showMessage("⚠ " + m, 8000))
        self.engine.packet.connect(self._on_packet)
        self.packets = []
        self.aprs = StationDB(os.path.join(store.HOME, "aprs_stations.json"))
        if self.aprs.load() == 0:
            self.aprs.import_log(os.path.join(store.HOME, "packets.log"))
        self.schedule = []
        self._sched_run = None
        self.recFinished.connect(self._add_recording)
        self.scanner = Scanner(self._scan_tune)
        self.scanner.on_status = lambda t: self.scan_status.setText(t)
        self.scanner.on_hit_start = self._hit_start
        self.scanner.on_hit_end = self._hit_end
        self.hits = []
        first = VfoUi(self.engine.active, "VFO 1", float(self.s["vfo"]), self.s["mode"], VFO_COLORS[0])
        first.bw.update({k: float(v) for k, v in self.s.get("bw", {}).items()})
        first.squelch = int(self.s.get("squelch", 0))
        self.vfo_list = {first.id: first}
        self.av = first
        self.rig = RigctlServer()
        self.rig.setFrequency.connect(lambda f: self.tune(f))
        self.rig.setMode.connect(self._rig_mode)
        self.step = {m: d["step"] for m, d in MODE_DEFAULTS.items()}
        self.step.update({k: int(v) for k, v in self.s.get("step", {}).items()})
        self._band = band_at(self.vfo)
        self._last_frame_t = 0
        self._manual_rec = False

        self._build_ui()
        self._apply_settings_to_ui()
        self.engine.fs = int(self.s["sample_rate"])
        self.engine.center = int(self.vfo - self.engine.fs / 4)
        self.engine.vfo = self.vfo
        self._apply_demod()
        self.engine.set_vfo_audio(first.id, squelch=first.squelch)
        for d in self.s.get("vfos", []):
            try:
                self.add_vfo(d["freq"], d["mode"], d["bw"], name=d.get("name"), volume=d.get("volume", 100),
                             pan=d.get("pan", 0), muted=d.get("muted", False), squelch=d.get("squelch", 0),
                             select=False)
            except Exception:
                pass
        for vu, d in zip(self.vfo_list.values(), self.s.get("vfo_dsp", [])):
            vu.agc, vu.nr, vu.anf = d.get("agc", "Medium"), d.get("nr", "Off"), bool(d.get("anf", False))
            vu.tone, vu.decoder = d.get("tone"), d.get("decoder", "None")
            self._apply_vfo_dsp(vu)
        self._sync_dsp_controls()
        self._refresh_vfo_table()
        self._update_tuning_ui()
        if self.s.get("rig_autostart"):
            QTimer.singleShot(500, lambda: self.rig_btn.click())
        if self.s.get("geometry"):
            self.restoreGeometry(QByteArray.fromHex(self.s["geometry"].encode()))
        else:
            self.resize(1500, 920)
        self._fit_to_screen()
        if self.s["source"] == "Simulator":
            QTimer.singleShot(200, self.start_radio)
        else:
            self.statusBar().showMessage("Press ▶ (or Space) to start the radio", 8000)
            self.view.set_stopped(True)

    # ================================================================ UI
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 6, 8, 4)
        root.setSpacing(6)

        # --- row 1: power, frequency, modes, bandwidth, step
        r1 = QHBoxLayout()
        self.power_btn = QPushButton("▶  Start")
        self.power_btn.setCheckable(True)
        self.power_btn.setMinimumWidth(96)
        self.power_btn.setObjectName("power")
        self.power_btn.clicked.connect(self._power_clicked)
        r1.addWidget(self.power_btn)
        self.source_lbl = QLabel()
        self.source_lbl.setObjectName("dim")
        # (the source name is shown in the status bar; the label is kept for the Start button's tooltip)
        r1.addSpacing(4)
        self.freq_disp = FreqDisplay()
        self.freq_disp.changed.connect(lambda f: self.tune(f))
        self.freq_disp.error = lambda m: self.statusBar().showMessage(m, 5000)
        r1.addWidget(self.freq_disp)
        r1.addSpacing(4)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        for m in MODES:
            b = QPushButton(m)
            b.setCheckable(True)
            b.setObjectName("mode")
            b.setFixedWidth(40)
            self.mode_group.addButton(b)
            b.clicked.connect(lambda _, m=m: self.set_mode(m, user=True))
            r1.addWidget(b)
        r1.addSpacing(4)
        g = QGridLayout()
        g.addWidget(QLabel("Bandwidth"), 0, 0)
        self.bw_spin = KHzSpin()
        self.bw_spin.setSingleStep(0.5)
        self.bw_spin.setToolTip("Receive bandwidth. You can also drag the edges of the shaded passband "
                                "(zoom in with Ctrl+wheel first if it's narrow).")
        self.bw_spin.setKeyboardTracking(False)
        self.bw_spin.valueChanged.connect(self._bw_changed)
        g.addWidget(self.bw_spin, 1, 0)
        g.addWidget(QLabel("Step"), 0, 1)
        self.step_combo = QComboBox()
        for st in STEPS:
            self.step_combo.addItem(step_label(st), st)
        self.step_combo.currentIndexChanged.connect(self._step_changed)
        g.addWidget(self.step_combo, 1, 1)
        r1.addLayout(g)
        r1.addSpacing(4)
        self.knob_ch = TuneKnob("CHANNEL", "#5cf2b0")
        self.knob_ch.setToolTip("Channel knob: one click = one Step (the Step box).\n"
                                "Drag around it, scroll over it (Shift = ×10), or click it and use the arrow keys.")
        self.knob_ch.turned.connect(self._knob_channel)
        self.knob_fine = TuneKnob("FINE TUNE", "#ffb347")
        self.knob_fine.setToolTip("Fine-tune knob: 10 Hz (SSB/CW), 100 Hz (NFM/AM) or 1 kHz (WFM) per click.\n"
                                  "Double-click to snap back onto the channel grid.")
        self.knob_fine.turned.connect(self._knob_fine)
        self.knob_fine.doubleClicked.connect(lambda: self.tune(self._snap(self.vfo)))
        r1.addWidget(self.knob_ch)
        r1.addWidget(self.knob_fine)
        r1.addStretch(1)
        self.goto = QLineEdit()
        self.goto.setPlaceholderText("Go to…  162.55 · 1090M · 7200k")
        self.goto.setMaximumWidth(230)
        self.goto.setMinimumWidth(50)
        self.goto.returnPressed.connect(self._goto)
        self.fav_btn = QPushButton("☆")
        self.fav_btn.setObjectName("fav")
        self.fav_btn.setCheckable(True)
        self.fav_btn.setFixedWidth(34)
        self.fav_btn.clicked.connect(self.toggle_favourite)
        r1.addWidget(self.fav_btn)
        r1.addWidget(self.goto)
        root.addLayout(r1)

        # --- row 2: gain, volume, squelch, meter, indicators
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("RF Gain"))
        self.gain_auto = QCheckBox("Auto")
        self.gain_auto.setToolTip("Skywave sets the gain: just below the point where the strongest signal\n"
                                  "clips the dongle. Untick to go back to your own setting.")
        self.gain_auto.toggled.connect(self._gain_auto_toggled)
        r2.addWidget(self.gain_auto)
        self.gain_slider = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=len(R820T_GAINS) - 1)
        self.gain_slider.setMinimumWidth(80)
        self.gain_slider.setMaximumWidth(140)
        self.gain_slider.valueChanged.connect(self._gain_changed)
        r2.addWidget(self.gain_slider)
        self.gain_lbl = QLabel("—")
        self.gain_lbl.setMinimumWidth(56)
        r2.addWidget(self.gain_lbl)
        r2.addSpacing(6)
        r2.addWidget(QLabel("Volume"))
        self.vol_slider = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=100)
        self.vol_slider.setMinimumWidth(70)
        self.vol_slider.setMaximumWidth(110)
        self.vol_slider.valueChanged.connect(self._vol_changed)
        r2.addWidget(self.vol_slider)
        self.mute_btn = QPushButton("Mute")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setObjectName("mute")
        self.mute_btn.setToolTip("Mute all sound (M key)")
        self.mute_btn.toggled.connect(lambda on: (setattr(self.engine.audio, "muted", on), self._update_hint()))
        r2.addWidget(self.mute_btn)
        r2.addSpacing(6)
        r2.addWidget(QLabel("Squelch"))
        self.sq_slider = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=40)
        self.sq_slider.setMinimumWidth(70)
        self.sq_slider.setMaximumWidth(120)
        self.sq_slider.setToolTip("Opens when the channel is this many dB above the measured noise floor.\n"
                                  "Tracks the noise floor automatically — no re-adjusting when gain changes.")
        self.sq_slider.valueChanged.connect(self._sq_changed)
        r2.addWidget(self.sq_slider)
        self.sq_lbl = QLabel("Off")
        self.sq_lbl.setMinimumWidth(44)
        r2.addWidget(self.sq_lbl)
        r2.addSpacing(6)
        self.meter = SignalMeter()
        r2.addWidget(self.meter, 1)
        self.led_sq = Led("SIGNAL", "#5cf2b0")
        self.led_st = Led("STEREO", "#4fa3ff")
        self.led_rec = Led("REC", "#ff4d4d")
        self.led_scan = Led("SCAN", "#ffb347")
        self.led_rds = Led("RDS", "#9fe6ff")
        for l in (self.led_sq, self.led_st, self.led_rds, self.led_rec, self.led_scan):
            r2.addWidget(l)
        root.addLayout(r2)

        # --- row 3: per-VFO audio DSP + decoder
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("AGC"))
        self.agc_combo = QComboBox()
        self.agc_combo.addItems(["Fast", "Medium", "Slow", "Off"])
        self.agc_combo.setToolTip("AM/SSB/CW AGC release speed. Off holds the current gain.")
        self.agc_combo.currentTextChanged.connect(lambda t: self._vfo_dsp(agc=t))
        r3.addWidget(self.agc_combo)
        r3.addSpacing(8)
        r3.addWidget(QLabel("Noise reduction"))
        self.nr_combo = QComboBox()
        self.nr_combo.addItems(list(NR_LEVELS))
        self.nr_combo.setToolTip("Spectral noise reduction on the audio (AM, NFM, SSB, CW)")
        self.nr_combo.currentTextChanged.connect(lambda t: self._vfo_dsp(nr=t))
        r3.addWidget(self.nr_combo)
        self.anf_cb = QCheckBox("Auto notch")
        self.anf_cb.setToolTip("Removes steady whistles/heterodynes (carriers beating in SSB/AM)")
        self.anf_cb.toggled.connect(lambda on: self._vfo_dsp(anf=on))
        r3.addWidget(self.anf_cb)
        r3.addSpacing(8)
        r3.addWidget(QLabel("Tone squelch"))
        self.tone_combo = QComboBox()
        self.tone_combo.addItem("Off", None)
        for t in CTCSS_TONES:
            self.tone_combo.addItem(f"{t:.1f} Hz", t)
        self.tone_combo.setToolTip("NFM: only open the squelch when this CTCSS tone is present")
        self.tone_combo.currentIndexChanged.connect(lambda: self._vfo_dsp(tone=self.tone_combo.currentData()))
        r3.addWidget(self.tone_combo)
        self.ctcss_lbl = QLabel("")
        self.ctcss_lbl.setMinimumWidth(110)
        self.ctcss_lbl.setToolTip("Detected CTCSS tone (NFM)")
        r3.addWidget(self.ctcss_lbl)
        r3.addSpacing(8)
        r3.addWidget(QLabel("Decoder"))
        self.dec_combo = QComboBox()
        self.dec_combo.addItems(DECODERS)
        self.dec_combo.setToolTip("Decode data on this VFO (NFM). Results appear in the Decode tab.")
        self.dec_combo.currentTextChanged.connect(lambda t: self._vfo_dsp(decoder=t))
        r3.addWidget(self.dec_combo)
        r3.addStretch(1)
        self.ts_btn = QPushButton("⟲ Save last 30 s")
        self.ts_btn.setToolTip("Time-shift: save the audio you just heard (buffer length in Record tab)")
        self.ts_btn.clicked.connect(lambda: self.save_timeshift(30))
        r3.addWidget(self.ts_btn)
        root.addLayout(r3)
        self._build_alert_banner(root)
        self._build_hint_bar(root)

        # --- main area
        split = QSplitter(Qt.Orientation.Horizontal)
        self.view = SpectrumView()
        self.view.tuneRequested.connect(lambda f: self.tune(self._snap(f)))
        self.view.wheelTune.connect(self._wheel_tune)
        self.view.contextRequested.connect(self._spectrum_menu)
        self.view.vfoSelected.connect(self.select_vfo)
        self.view.vfoDragged.connect(self._vfo_dragged)
        self.view.bwDragged.connect(self._bw_dragged)
        self._zoom_sync_timer = QTimer(self, singleShot=True, interval=250, timeout=self._zoom_changed)
        self.view.vb1.sigXRangeChanged.connect(lambda *a: self._zoom_sync_timer.start())
        self._zoom_restored = False
        self.vsplit = QSplitter(Qt.Orientation.Vertical)
        specw = QWidget()
        sh = QHBoxLayout(specw)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.setSpacing(2)
        sh.addWidget(self.view, 1)
        sh.addWidget(self._build_level_bar())
        self.vsplit.addWidget(specw)
        self.bottom = QSplitter(Qt.Orientation.Horizontal)
        self.audio_view = AudioView()
        self.audio_view.viewChanged.connect(self.engine.set_tap)
        self.history = HistoryView()
        self.history.log_btn.toggled.connect(self._history_log)
        self.history.export_btn.clicked.connect(self._history_export)
        self.bottom.addWidget(self.audio_view)
        self.bottom.addWidget(self.history)
        self.vsplit.addWidget(self.bottom)
        self.vsplit.setStretchFactor(0, 4)
        self.vsplit.setStretchFactor(1, 1)
        self.vsplit.setSizes([700, 190])
        self.main_tabs = QTabWidget()
        self.main_tabs.setObjectName("main")
        self.main_tabs.addTab(self.vsplit, "Spectrum")
        self.main_tabs.addTab(self._build_map_page(), "APRS Map")
        self._build_zoom_bar()
        split.addWidget(self.main_tabs)
        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(420)
        self.tabs.addTab(self._build_bookmarks_tab(), "Bookmarks")
        self.tabs.addTab(self._build_vfo_tab(), "VFOs")
        self.tabs.addTab(self._build_scanner_tab(), "Scan")
        self.tabs.addTab(self._scroll(self._build_record_tab()), "Record")
        self.tabs.addTab(self._build_decode_tab(), "Decode")
        self.tabs.addTab(self._build_display_tab(), "Display")
        self.tabs.addTab(self._scroll(self._build_radio_tab()), "Radio")
        split.addWidget(self.tabs)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([1100, 400])
        # keep the side panel the same share of the width whatever the window size
        self.hsplit = split
        self._side_frac = float(self.s.get("side_frac") or 0.25)
        split.splitterMoved.connect(self._side_moved)
        self._fit_side_widgets()
        root.addWidget(split, 1)

        sb = QStatusBar()
        self.setStatusBar(sb)
        self.stat_lbl = QLabel()
        self.stat_lbl.setObjectName("dim")
        # long status text must never force the window wider than the screen
        self.stat_lbl.setMinimumWidth(1)
        from PyQt6.QtWidgets import QSizePolicy
        self.stat_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sb.addPermanentWidget(self.stat_lbl)
        # UTC clock (what logbooks, nets and APRS use); local time in the tooltip
        self.utc_lbl = QLabel()
        self.utc_lbl.setObjectName("utc")
        sb.addPermanentWidget(self.utc_lbl)
        self._clock = QTimer(self, interval=1000, timeout=self._tick_clock)
        self._clock.start()
        self._tick_clock()

        # shortcuts
        QShortcut(QKeySequence("Ctrl+D"), self, activated=self.bookmark_current)
        QShortcut(QKeySequence("Ctrl+Shift+D"), self, activated=self.toggle_favourite)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=lambda: self.rec_audio_btn.click())
        QShortcut(QKeySequence("Ctrl+0"), self, activated=lambda: self._zoom_preset(0))
        QShortcut(QKeySequence("Ctrl+="), self, activated=lambda: self._zoom_step(0.5))
        QShortcut(QKeySequence("Ctrl++"), self, activated=lambda: self._zoom_step(0.5))
        QShortcut(QKeySequence("Ctrl+-"), self, activated=lambda: self._zoom_step(2.0))
        QShortcut(QKeySequence("F5"), self, activated=self._scan_button)
        QShortcut(QKeySequence("Shift+F5"), self, activated=lambda: self._scan_toggle(False))
        QShortcut(QKeySequence("F11"), self, activated=lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen())
        QShortcut(QKeySequence("Home"), self, activated=lambda: self.wf_toggle.toggle())
        QShortcut(QKeySequence("Ctrl+N"), self, activated=lambda: self.add_vfo())
        QShortcut(QKeySequence("F2"), self, activated=lambda: self.freq_disp.start_edit())
        QShortcut(QKeySequence("Ctrl+M"), self,
                  activated=lambda: self.main_tabs.setCurrentIndex(1 - self.main_tabs.currentIndex()))
        QShortcut(QKeySequence("Tab"), self, activated=lambda: self._cycle_vfo(1))

    def keyPressEvent(self, ev):
        k = ev.key()
        mult = 10 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            self.tune(self.vfo - self.step[self.mode] * mult)
        elif k in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            self.tune(self.vfo + self.step[self.mode] * mult)
        elif k == Qt.Key.Key_Space:
            self.power_btn.click()
        elif k == Qt.Key.Key_M:
            self.mute_btn.toggle()
        elif k in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self._jump_bookmark(1 if k == Qt.Key.Key_PageUp else -1)
        else:
            super().keyPressEvent(ev)

    # ---------------------------------------------------------------- tabs
    def _build_vfo_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        hint = QLabel("Listen to several frequencies inside the same window at once. The main controls act on "
                      "the selected VFO. Click a VFO's passband on the spectrum to select it, drag its line to "
                      "move it. Tab cycles VFOs · Ctrl+N adds one.")
        hint.setWordWrap(True)
        hint.setObjectName("dim")
        v.addWidget(hint)
        self.vfo_table = QTableWidget(0, 6)
        self.vfo_table.setHorizontalHeaderLabels(["VFO", "MHz", "Mode", "Volume", "Pan", "Mute"])
        hh = self.vfo_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.vfo_table.verticalHeader().setVisible(False)
        self.vfo_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.vfo_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.vfo_table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked)
        self.vfo_table.itemSelectionChanged.connect(self._vfo_table_selected)
        self.vfo_table.itemChanged.connect(self._vfo_renamed)
        v.addWidget(self.vfo_table, 1)
        h = QHBoxLayout()
        a = QPushButton("Add VFO")
        a.clicked.connect(lambda: self.add_vfo())
        r = QPushButton("Remove")
        r.clicked.connect(self.remove_active_vfo)
        h.addWidget(a)
        h.addWidget(r)
        h.addStretch(1)
        v.addLayout(h)
        pg = QGroupBox("Presets")
        pl = QHBoxLayout(pg)
        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumWidth(60)
        self.preset_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.preset_combo.setToolTip("Saved sets of VFOs (frequency, mode, bandwidth, squelch, tone, volume…)")
        pl.addWidget(self.preset_combo, 1)
        for txt, fn, tip in (("Load", self._preset_load, "Replace your VFOs with this preset"),
                             ("Save…", self._preset_save, "Save the VFOs you have now as a preset"),
                             ("Delete", self._preset_delete, "Delete this preset")):
            b = QPushButton(txt)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            pl.addWidget(b)
        v.addWidget(pg)
        self._refresh_presets()
        return w

    # ---------------------------------------------------------------- VFO presets
    def _vfo_to_dict(self, vu):
        return dict(name=vu.name, freq=vu.freq, mode=vu.mode, bw=vu.bw[vu.mode], volume=vu.volume, pan=vu.pan,
                    muted=vu.muted, squelch=vu.squelch, agc=vu.agc, nr=vu.nr, anf=vu.anf, tone=vu.tone)

    def _refresh_presets(self, select=None):
        cur = select or self.preset_combo.currentText()
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        names = sorted(self.s.get("vfo_presets", {}), key=str.lower)
        self.preset_combo.addItems(names)
        if cur in names:
            self.preset_combo.setCurrentText(cur)
        self.preset_combo.blockSignals(False)

    def save_vfo_preset(self, name):
        presets = self.s.setdefault("vfo_presets", {})
        presets[name] = [self._vfo_to_dict(v) for v in self.vfo_list.values()]
        self._refresh_presets(select=name)
        store.save_settings(self._collect_settings())
        return len(presets[name])

    def _preset_save(self):
        name, ok = QInputDialog.getText(self, "Save VFO preset", "Name for this set of VFOs:",
                                        text=self.preset_combo.currentText() or "My VFOs")
        name = name.strip()
        if not ok or not name:
            return
        if name in self.s.get("vfo_presets", {}) and QMessageBox.question(
                self, "Save VFO preset", f"Replace the preset “{name}”?") != QMessageBox.StandardButton.Yes:
            return
        n = self.save_vfo_preset(name)
        self.statusBar().showMessage(f"Saved {n} VFOs as “{name}”", 4000)

    def _preset_delete(self):
        name = self.preset_combo.currentText()
        if not name or QMessageBox.question(self, "Delete VFO preset", f"Delete the preset “{name}”?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.s.get("vfo_presets", {}).pop(name, None)
        self._refresh_presets()
        store.save_settings(self._collect_settings())

    def load_vfo_preset(self, name):
        vfos = self.s.get("vfo_presets", {}).get(name)
        if not vfos:
            return False
        if self.scanner.active:
            self._scan_toggle(False)
        first_id = next(iter(self.vfo_list))
        for vid in list(self.vfo_list)[1:]:
            self.engine.remove_vfo(vid)
            del self.vfo_list[vid]
        self.select_vfo(first_id)
        d = vfos[0]
        vu = self.vfo_list[first_id]
        vu.name = d.get("name", "VFO 1")
        self.bw[d["mode"]] = float(d["bw"])
        self.mode = d["mode"]
        self._apply_demod()
        self.tune(float(d["freq"]))
        vu.volume, vu.pan, vu.muted = d.get("volume", 100), d.get("pan", 0), d.get("muted", False)
        vu.agc, vu.nr, vu.anf, vu.tone = d.get("agc", vu.agc), d.get("nr", vu.nr), d.get("anf", vu.anf), d.get("tone")
        self.engine.set_vfo_audio(vu.id, volume=(vu.volume / 100) ** 2, pan=vu.pan / 100, muted=vu.muted)
        self._apply_vfo_dsp(vu)
        self.sq_slider.setValue(int(d.get("squelch", 0)))
        for d in vfos[1:]:
            vid = self.add_vfo(float(d["freq"]), d["mode"], float(d["bw"]), name=d.get("name"),
                               volume=d.get("volume", 100), pan=d.get("pan", 0), muted=d.get("muted", False),
                               squelch=int(d.get("squelch", 0)), select=False)
            if vid is not None:
                x = self.vfo_list[vid]
                x.agc, x.nr, x.anf, x.tone = d.get("agc", x.agc), d.get("nr", x.nr), d.get("anf", x.anf), d.get("tone")
                self._apply_vfo_dsp(x)
        self.select_vfo(first_id)
        self._sync_dsp_controls()
        self._refresh_vfo_table()
        self.statusBar().showMessage(f"Loaded preset “{name}” ({len(vfos)} VFOs)", 4000)
        return True

    def _preset_load(self):
        name = self.preset_combo.currentText()
        if name:
            self.load_vfo_preset(name)

    # ---------------------------------------------------------------- favourites (★)
    FAV_GROUP = "Favorites"

    def _favourite_at(self, f):
        return next((b for b in self.bookmarks if b.group == self.FAV_GROUP and abs(b.freq - f) < 500), None)

    def toggle_favourite(self):
        b = self._favourite_at(self.vfo)
        if b:
            self.bookmarks.remove(b)
            msg = f"Removed {b.name} from Favorites"
        else:
            band = band_at(self.vfo)
            name = f"{self.vfo/1e6:.4f} MHz" + (f" {band.name}" if band else "")
            self.bookmarks.append(store.Bookmark(name, self.vfo, self.mode, self.bw[self.mode], self.FAV_GROUP,
                                                 squelch=self.av.squelch, tone=self.av.tone or 0.0))
            msg = f"★ Added {self.vfo/1e6:.4f} MHz to Favorites (rename it in the Bookmarks tab)"
        store.save_bookmarks(self.bookmarks)
        self._refresh_bookmarks()
        self._update_fav_button()
        self.statusBar().showMessage(msg, 4000)

    def _update_fav_button(self):
        if not hasattr(self, "fav_btn"):
            return
        on = self._favourite_at(self.vfo) is not None
        self.fav_btn.setText("★" if on else "☆")
        self.fav_btn.setChecked(on)
        self.fav_btn.setToolTip("Remove from Favorites (Ctrl+Shift+D)" if on else "Add to Favorites (Ctrl+Shift+D)")

    def _free_vfo_freq(self, mode, bw):
        """Next channel up (then down) from the active VFO that no other VFO is sitting on
        and that is inside the spectrum the dongle is showing."""
        fs, c = self.engine.fs, self.engine.center
        st = max(float(self.step.get(mode, 0) or 0), bw, 5e3)
        base = self._snap(self.vfo)
        lim = fs * 0.45 - bw / 2
        taken = [(v.freq, max(v.bw[v.mode], bw)) for v in self.vfo_list.values()]
        def free(f):
            return all(abs(f - tf) >= tb * 0.9 for tf, tb in taken) and abs(f - c) <= lim
        for sign in (1, -1):                   # prefer the next free channel up, then down
            for k in range(1, 400):
                f = base + sign * k * st
                if abs(f - c) > lim:
                    break
                if free(f):
                    return f
        return c - fs / 8

    def add_vfo(self, freq=None, mode=None, bw=None, name=None, volume=100, pan=0, muted=False, squelch=None,
                select=True):
        if len(self.vfo_list) >= 8:
            self.statusBar().showMessage("Up to 8 VFOs", 3000)
            return
        inherit = freq is None or squelch is None      # added by hand: copy the VFO you're on
        src = self.av if self.vfo_list else None
        mode = mode or self.mode
        bw = bw or self.bw.get(mode, MODE_DEFAULTS[mode]["bw"])
        if freq is None:
            freq = self._free_vfo_freq(mode, bw)
        if squelch is None:
            squelch = src.squelch if src else 0
        vid = self.engine.add_vfo(freq, mode, bw)
        used = {x.color for x in self.vfo_list.values()}
        color = next((c for c in VFO_COLORS if c not in used), VFO_COLORS[len(self.vfo_list) % len(VFO_COLORS)])
        nums = {int(x.name.split()[-1]) for x in self.vfo_list.values() if x.name.startswith("VFO ") and x.name.split()[-1].isdigit()}
        n = next(i for i in range(1, 20) if i not in nums)
        vu = VfoUi(vid, name or f"VFO {n}", float(freq), mode, color, volume=volume, pan=pan, muted=muted,
                   squelch=squelch)
        vu.bw[mode] = bw
        if inherit and src is not None:
            vu.agc, vu.nr, vu.anf, vu.tone = src.agc, src.nr, src.anf, src.tone
        self.vfo_list[vid] = vu
        if inherit and src is not None:
            self._apply_vfo_dsp(vu)
        self.engine.set_vfo_audio(vid, volume=(volume / 100) ** 2, pan=pan / 100, muted=muted, squelch=squelch)
        self._refresh_vfo_table()
        if select:
            self.select_vfo(vid)
        else:
            self._update_tuning_ui()
        return vid

    def remove_active_vfo(self):
        if len(self.vfo_list) <= 1:
            return
        if self.scanner.active:
            self._scan_toggle(False)
        vid = self.av.id
        self.engine.remove_vfo(vid)
        del self.vfo_list[vid]
        self.select_vfo(next(iter(self.vfo_list)))
        self._refresh_vfo_table()

    def select_vfo(self, vid):
        if vid not in self.vfo_list:
            return
        if self.scanner.active and vid != self.av.id:
            self._scan_toggle(False)
        self.av = self.vfo_list[vid]
        self.engine.set_active(vid)
        self._band = band_at(self.vfo)
        self._apply_demod()
        self.sq_slider.blockSignals(True)
        self.sq_slider.setValue(self.av.squelch)
        self.sq_slider.blockSignals(False)
        self.sq_lbl.setText("Off" if self.av.squelch == 0 else f"{self.av.squelch} dB")
        self._sync_dsp_controls()
        for r in range(self.vfo_table.rowCount()):
            it = self.vfo_table.item(r, 0)
            if it and it.data(Qt.ItemDataRole.UserRole) == vid and self.vfo_table.currentRow() != r:
                self.vfo_table.blockSignals(True)
                self.vfo_table.selectRow(r)
                self.vfo_table.blockSignals(False)
        self._update_tuning_ui()

    def _cycle_vfo(self, d):
        ids = list(self.vfo_list)
        self.select_vfo(ids[(ids.index(self.av.id) + d) % len(ids)])

    def _vfo_dragged(self, vid, f):
        if vid != self.av.id:
            self.select_vfo(vid)
        self.tune(self._snap(f))   # dragging lands on the channel grid (step), like clicking

    def _bw_dragged(self, bw):
        lo, hi = MODE_DEFAULTS[self.mode]["limits"]
        bw = float(min(max(bw, lo), hi))
        self.bw_spin.setValue(bw / 1e3)

    def _refresh_vfo_table(self):
        t = self.vfo_table
        t.blockSignals(True)
        t.setRowCount(len(self.vfo_list))
        for r, vu in enumerate(self.vfo_list.values()):
            it = QTableWidgetItem(vu.name)
            it.setData(Qt.ItemDataRole.UserRole, vu.id)
            it.setForeground(pg_color(vu.color))
            t.setItem(r, 0, it)
            for c, txt in ((1, f"{vu.freq/1e6:.4f}"), (2, vu.mode)):
                ci = QTableWidgetItem(txt)
                ci.setFlags(ci.flags() & ~Qt.ItemFlag.ItemIsEditable)
                t.setItem(r, c, ci)
            vol = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=100, value=vu.volume)
            vol.valueChanged.connect(lambda val, vid=vu.id: self._vfo_audio(vid, volume=val))
            pan = QSlider(Qt.Orientation.Horizontal, minimum=-100, maximum=100, value=vu.pan)
            pan.setFixedWidth(70)
            pan.setToolTip("Pan left/right — put each VFO in a different ear")
            pan.valueChanged.connect(lambda val, vid=vu.id: self._vfo_audio(vid, pan=val))
            mute = QCheckBox()
            mute.setChecked(vu.muted)
            mute.toggled.connect(lambda on, vid=vu.id: self._vfo_audio(vid, muted=on))
            t.setCellWidget(r, 3, vol)
            t.setCellWidget(r, 4, pan)
            t.setCellWidget(r, 5, mute)
            if vu.id == self.av.id:
                t.selectRow(r)
        t.blockSignals(False)

    def _update_vfo_rows(self):
        for r in range(self.vfo_table.rowCount()):
            it = self.vfo_table.item(r, 0)
            vu = self.vfo_list.get(it.data(Qt.ItemDataRole.UserRole)) if it else None
            if vu:
                out = not getattr(self, "_inband", {}).get(vu.id, True)
                self.vfo_table.item(r, 1).setText(f"{vu.freq/1e6:.4f}" + ("  (outside window — silent)" if out else ""))
                self.vfo_table.item(r, 2).setText(vu.mode)

    def _vfo_audio(self, vid, volume=None, pan=None, muted=None):
        vu = self.vfo_list[vid]
        if volume is not None:
            vu.volume = volume
        if pan is not None:
            vu.pan = pan
        if muted is not None:
            vu.muted = muted
        self.engine.set_vfo_audio(vid, volume=(vu.volume / 100) ** 2, pan=vu.pan / 100, muted=vu.muted)

    def _vfo_table_selected(self):
        r = self.vfo_table.currentRow()
        it = self.vfo_table.item(r, 0) if r >= 0 else None
        if it:
            self.select_vfo(it.data(Qt.ItemDataRole.UserRole))

    def _vfo_renamed(self, it):
        if it.column() == 0:
            vu = self.vfo_list.get(it.data(Qt.ItemDataRole.UserRole))
            if vu:
                vu.name = it.text().strip() or vu.name
                self._update_tuning_ui()

    def _rig_toggle(self, on):
        if on:
            from .rigctl import is_local_host
            host = self.rig_host.text().strip() or "127.0.0.1"
            if not is_local_host(host) and QMessageBox.warning(
                    self, "rigctl — open to the network?",
                    f"With Host set to <b>{host}</b>, other computers on your network can connect "
                    "and change Skywave's frequency and mode. The rigctl protocol has no password.<br><br>"
                    "Only do this on a network you trust, and never forward this port on your router.<br><br>"
                    "Use <b>127.0.0.1</b> if the programs that need it run on this PC.",
                    QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Ok:
                self.rig_btn.setChecked(False)
                return
            try:
                self.rig.start(self.rig_host.text().strip() or "127.0.0.1", self.rig_port.value())
                self.rig_btn.setText("Stop server")
            except OSError as e:
                self.rig_btn.setChecked(False)
                QMessageBox.warning(self, "rigctl", f"Couldn't start server: {e}")
        else:
            self.rig.stop()
            self.rig_btn.setText("Start server")
            self.rig_status.setText("Stopped")

    def _rig_mode(self, mode, pb):
        if pb > 0:
            lo, hi = MODE_DEFAULTS[mode]["limits"]
            self.bw[mode] = float(min(max(pb, lo), hi))
        self.set_mode(mode)

    def _build_bookmarks_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.bm_filter = QLineEdit(placeholderText="Filter bookmarks…")
        self.bm_filter.textChanged.connect(self._refresh_bookmarks)
        self.bm_fav_only = QCheckBox("★ Favorites only")
        self.bm_fav_only.toggled.connect(self._refresh_bookmarks)
        fr = QHBoxLayout()
        fr.addWidget(self.bm_filter, 1)
        fr.addWidget(self.bm_fav_only)
        v.addLayout(fr)
        self.bm_tree = QTreeWidget()
        self.bm_tree.setHeaderLabels(["Name", "MHz", "Mode", "BW"])
        self.bm_tree.setRootIsDecorated(True)
        self.bm_tree.setAlternatingRowColors(True)
        self.bm_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.bm_tree.itemDoubleClicked.connect(self._bm_activate)
        self.bm_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.bm_tree.customContextMenuRequested.connect(self._bm_menu)
        v.addWidget(self.bm_tree, 1)
        h = QHBoxLayout()
        h2 = QHBoxLayout()
        for txt, fn, row in (("Add current", self.bookmark_current, h), ("Edit", self._bm_edit, h),
                             ("Delete", self._bm_delete, h), ("Import…", self._bm_import, h2),
                             ("Export…", self._bm_export, h2)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            row.addWidget(b)
        h2.addStretch(1)
        v.addLayout(h)
        v.addLayout(h2)
        hint = QLabel("Double-click to tune · Ctrl+D bookmarks the current frequency · PgUp/PgDn steps through bookmarks")
        hint.setWordWrap(True)
        hint.setObjectName("dim")
        v.addWidget(hint)
        self._refresh_bookmarks()
        return w

    def _build_scanner_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        src = QGroupBox("What to scan")
        sg = QGridLayout(src)
        self.scan_range_rb = QRadioButton("Frequency range")
        self.scan_bm_rb = QRadioButton("Bookmark groups")
        self.scan_range_rb.setChecked(True)
        sg.addWidget(self.scan_range_rb, 0, 0, 1, 2)
        self.scan_preset = QComboBox()
        self.scan_preset.addItem("— Preset —")
        for p in SCAN_PRESETS:
            self.scan_preset.addItem(p[0], p)
        self.scan_preset.currentIndexChanged.connect(self._scan_preset)
        sg.addWidget(self.scan_preset, 1, 0, 1, 4)
        self.scan_start = QDoubleSpinBox(decimals=4, minimum=0.1, maximum=1766, suffix=" MHz", value=162.4)
        self.scan_stop = QDoubleSpinBox(decimals=4, minimum=0.1, maximum=1766, suffix=" MHz", value=162.55)
        self.scan_step = QDoubleSpinBox(decimals=3, minimum=0.1, maximum=1000, suffix=" kHz", value=25)
        self.scan_mode = QComboBox()
        self.scan_mode.addItems(MODES)
        self.scan_mode.setCurrentText("NFM")
        self.scan_bw = QDoubleSpinBox(decimals=2, minimum=0.1, maximum=220, suffix=" kHz", value=12.5)
        for i, (lbl, wd) in enumerate((("From", self.scan_start), ("To", self.scan_stop), ("Step", self.scan_step),
                                       ("Mode", self.scan_mode), ("BW", self.scan_bw))):
            sg.addWidget(QLabel(lbl), 2 + i // 2, (i % 2) * 2)
            sg.addWidget(wd, 2 + i // 2, (i % 2) * 2 + 1)
        for wd in (self.scan_start, self.scan_stop, self.scan_step, self.scan_mode, self.scan_bw):
            wd.setMinimumWidth(72)                # let the side panel shrink on small screens
        self.scan_preset.setMinimumWidth(120)
        sg.addWidget(self.scan_bm_rb, 5, 0, 1, 2)
        self.scan_groups = QListWidget()
        self.scan_groups.setMaximumHeight(90)
        sg.addWidget(self.scan_groups, 6, 0, 1, 4)
        v.addWidget(src)

        opt = QGroupBox("Behaviour")
        og = QGridLayout(opt)
        self.scan_thr = QDoubleSpinBox(decimals=1, minimum=2, maximum=40, suffix=" dB", singleStep=1)
        self.scan_dwell = QSpinBox(minimum=50, maximum=3000, suffix=" ms", singleStep=50)
        self.scan_hang = QDoubleSpinBox(decimals=1, minimum=0, maximum=30, suffix=" s")
        self.scan_hang.setToolTip("How long to stay on a channel after its signal drops, before moving on")
        self.scan_autorec = QCheckBox("Record each hit to a WAV")
        self.scan_ratio = QSpinBox(minimum=10, maximum=100, suffix=" %", singleStep=10)
        self.scan_ratio.setToolTip("Share of the channel bandwidth checked for a signal. Lower values reject\n"
                                   "splatter from strong signals on adjacent channels.")
        for wd in (self.scan_thr, self.scan_dwell, self.scan_hang, self.scan_ratio):
            wd.setMinimumWidth(64)
        og.addWidget(QLabel("Trigger (SNR)"), 0, 0)
        og.addWidget(self.scan_thr, 0, 1)
        og.addWidget(QLabel("Dwell"), 0, 2)
        og.addWidget(self.scan_dwell, 0, 3)
        og.addWidget(QLabel("Hang time"), 1, 0)
        og.addWidget(self.scan_hang, 1, 1)
        og.addWidget(QLabel("Passband"), 1, 2)
        og.addWidget(self.scan_ratio, 1, 3)
        og.addWidget(self.scan_autorec, 2, 0, 1, 4)
        self.scan_tune_step = QCheckBox("Use the scan step for tuning")
        self.scan_tune_step.setToolTip("When scanning starts, set the tuning step (top row) to the scan's Step,\n"
                                       "and keep it after you stop. Off: your tuning step is never changed.")
        og.addWidget(self.scan_tune_step, 3, 0, 1, 4)
        v.addWidget(opt)

        h = QHBoxLayout()
        self.scan_btn = QPushButton("▶ Scan  (F5)")
        self.scan_btn.setCheckable(True)
        self.scan_btn.setObjectName("power")
        self.scan_btn.setToolTip("F5: start scanning, then pause / resume on the same key")
        self.scan_btn.clicked.connect(self._scan_button)
        self.scan_stop_btn = QPushButton("■ Stop")
        self.scan_stop_btn.setToolTip("Stop scanning (Shift+F5). Tuning by hand also stops it.")
        self.scan_stop_btn.clicked.connect(lambda: self._scan_toggle(False))
        self.scan_stop_btn.setEnabled(False)
        skip = QPushButton("Skip")
        skip.setToolTip("Move on to the next channel (resumes if paused)")
        skip.clicked.connect(self._scan_skip)
        lock = QPushButton("Lock out")
        lock.setToolTip("Never stop on the current frequency again (this session)")
        lock.clicked.connect(self._lockout)
        self.unlock_btn = QPushButton("Clear lockouts")
        self.unlock_btn.clicked.connect(self._clear_lockouts)
        h.addWidget(self.scan_btn, 3)
        h.addWidget(self.scan_stop_btn, 1)
        v.addLayout(h)
        h2 = QHBoxLayout()
        for b in (skip, lock, self.unlock_btn):
            h2.addWidget(b)
        v.addLayout(h2)
        self.scan_status = QLabel("Idle")
        self.scan_status.setObjectName("dim")
        v.addWidget(self.scan_status)

        v.addWidget(QLabel("Activity log"))
        self.hit_table = QTableWidget(0, 6)
        self.hit_table.setHorizontalHeaderLabels(["Time", "MHz", "Label", "Mode", "Peak", "Dur"])
        hh = self.hit_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.hit_table.verticalHeader().setVisible(False)
        self.hit_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.hit_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.hit_table.cellDoubleClicked.connect(self._hit_activate)
        v.addWidget(self.hit_table, 1)
        h2 = QHBoxLayout()
        b = QPushButton("Export CSV…")
        b.clicked.connect(self._export_hits)
        c = QPushButton("Clear")
        c.clicked.connect(lambda: (self.hits.clear(), self.hit_table.setRowCount(0)))
        h2.addWidget(b)
        h2.addWidget(c)
        h2.addStretch(1)
        v.addLayout(h2)
        return w

    def _build_record_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        f = QHBoxLayout()
        self.rec_dir = QLineEdit()
        f.addWidget(self.rec_dir, 1)
        b = QPushButton("…")
        b.setFixedWidth(30)
        b.clicked.connect(self._choose_rec_dir)
        f.addWidget(b)
        v.addWidget(QLabel("Folder"))
        v.addLayout(f)
        self.rec_audio_btn = QPushButton("●  Record audio  (Ctrl+R)")
        self.rec_audio_btn.setCheckable(True)
        self.rec_audio_btn.setObjectName("rec")
        self.rec_audio_btn.clicked.connect(self._rec_audio)
        self.rec_iq_btn = QPushButton("●  Record raw IQ")
        self.rec_iq_btn.setCheckable(True)
        self.rec_iq_btn.setObjectName("rec")
        self.rec_iq_btn.setToolTip("Records the full sampled bandwidth: at 2.4 Msps about 9.6 MB per second\n"
                                   "(16-bit) or 4.8 MB per second (8-bit). Long recordings continue in a new\n"
                                   "file (…_part2.wav) every 4 GB. Play it back with “Play selected IQ”.")
        self.rec_iq_btn.clicked.connect(self._rec_iq)
        v.addWidget(self.rec_audio_btn)
        self.rec_gate = QCheckBox("Audio: skip dead air")
        self.rec_gate.setToolTip("Audio recordings: only write while the squelch is open (skips dead air)")
        self.rec_gate.toggled.connect(lambda on: setattr(self.engine, "rec_gate", on))
        v.addWidget(self.rec_gate)
        v.addWidget(self.rec_iq_btn)
        fq = QHBoxLayout()
        fq.addWidget(QLabel("IQ format"))
        self.iq_bits = QComboBox()
        self.iq_bits.addItem("16-bit (best quality)", 16)
        self.iq_bits.addItem("8-bit (half the size)", 8)
        self.iq_bits.setToolTip("8-bit is the RTL-SDR's own resolution, so it loses very little and\n"
                                "halves the file size. 16-bit keeps more detail after the DSP.")
        fq.addWidget(self.iq_bits, 1)
        v.addLayout(fq)
        self.rec_info = QLabel("")
        self.rec_info.setObjectName("dim")
        v.addWidget(self.rec_info)
        v.addWidget(QLabel("Recordings this session"))
        self.rec_list = QListWidget()
        self.rec_list.setToolTip("Double-click to play. Audio recordings play here; IQ recordings replace the\n"
                                 "radio until you press “Back to radio”.")
        self.rec_list.itemDoubleClicked.connect(lambda it: self._play_recording(it.data(Qt.ItemDataRole.UserRole)))
        v.addWidget(self.rec_list, 1)
        h = QHBoxLayout()
        o = QPushButton("Open folder")
        o.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.rec_dir.text())))
        self.play_btn = QPushButton("▶  Play")
        self.play_btn.setToolTip("Play the selected recording (or pick a file).\n"
                                 "Audio recordings play here; IQ recordings are tuned like a live radio.")
        self.play_btn.clicked.connect(self._play_clicked)
        self.play_stop_btn = QPushButton("■  Stop")
        self.play_stop_btn.clicked.connect(self._stop_playback)
        self.play_stop_btn.setEnabled(False)
        h.addWidget(o)
        h.addWidget(self.play_btn)
        h.addWidget(self.play_stop_btn)
        v.addLayout(h)
        self.play_info = QLabel("")
        self.play_info.setObjectName("dim")
        v.addWidget(self.play_info)

        ts = QGroupBox("Time-shift (instant replay)")
        tg = QGridLayout(ts)
        tip = QLabel("Skywave always keeps the last few minutes of audio in memory, so a call you just "
                     "heard can still be saved.")
        tip.setWordWrap(True)
        tip.setObjectName("dim")
        tg.addWidget(tip, 0, 0, 1, 4)
        tg.addWidget(QLabel("Keep"), 1, 0)
        self.ts_len = QComboBox()
        for name, sec in (("Off", 0), ("30 s", 30), ("1 min", 60), ("2 min", 120), ("5 min", 300), ("10 min", 600)):
            self.ts_len.addItem(name, sec)
        self.ts_len.currentIndexChanged.connect(lambda: self.engine.timeshift.resize(self.ts_len.currentData()))
        tg.addWidget(self.ts_len, 1, 1)
        for i, (lbl, sec) in enumerate((("Save 30 s", 30), ("Save 2 min", 120), ("Save all", 10_000))):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _, sec=sec: self.save_timeshift(sec))
            tg.addWidget(b, 2, i)
        v.addWidget(ts)

        sc = QGroupBox("Recording scheduler")
        sv = QVBoxLayout(sc)
        self.sched_table = QTableWidget(0, 5)
        self.sched_table.setHorizontalHeaderLabels(["Name", "Next run", "Min", "MHz", "Repeat"])
        hh = self.sched_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.sched_table.verticalHeader().setVisible(False)
        self.sched_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.sched_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sched_table.setMinimumHeight(110)
        self.sched_table.cellDoubleClicked.connect(lambda r, c: self._sched_edit())
        sv.addWidget(self.sched_table)
        sh = QHBoxLayout()
        for txt, fn in (("Add (current freq)…", self._sched_add), ("Edit…", self._sched_edit),
                        ("Delete", self._sched_delete)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            sh.addWidget(b)
        sv.addLayout(sh)
        self.sched_status = QLabel("No scheduled recordings")
        self.sched_status.setObjectName("dim")
        self.sched_status.setWordWrap(True)
        sv.addWidget(self.sched_status)
        v.addWidget(sc)
        self._sched_timer = QTimer(self, interval=1000, timeout=self._sched_tick)
        self._sched_timer.start()
        return w

    def _scroll(self, w):
        """Side-panel page that always fits the panel's width: no sideways scrolling, so nothing is
        cut off on the right; long text wraps and wide lists shorten instead."""
        sa = QScrollArea()
        w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sa.setWidget(w)
        sa.setWidgetResizable(True)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sa.setFrameShape(QScrollArea.Shape.NoFrame)
        return sa

    # ---------------------------------------------------------------- window sizing
    def _fit_side_widgets(self):
        """Lists in the side panel size to the panel, not to their longest entry (a sound device
        name can be 70 characters); the drop-down still opens wide enough to read every entry."""
        from PyQt6.QtWidgets import QComboBox
        for cb in self.tabs.findChildren(QComboBox):
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(6)
            m = cb.model()
            fit = (lambda c: lambda *_: c.view().setMinimumWidth(
                max([c.fontMetrics().horizontalAdvance(c.itemText(i)) for i in range(c.count())] or [0]) + 40))(cb)
            m.rowsInserted.connect(fit)
            m.modelReset.connect(fit)
            fit()

    def _side_moved(self, *_):
        sizes = self.hsplit.sizes()
        tot = sum(sizes)
        if tot > 0 and not getattr(self, "_applying_split", False):
            self._side_frac = sizes[1] / tot

    def _apply_side_frac(self):
        sizes = self.hsplit.sizes()
        tot = sum(sizes)
        if tot <= 0:
            return
        tb = self.tabs.tabBar()          # never narrower than its row of tab names
        tabs_w = sum(tb.tabRect(i).width() for i in range(tb.count())) + 12
        side_min = max(self.tabs.minimumSizeHint().width(), self.tabs.minimumWidth(), tabs_w)
        side = int(round(tot * self._side_frac))
        side = max(side_min, min(side, int(tot * 0.5)))
        self._applying_split = True
        self.hsplit.setSizes([tot - side, side])
        self._applying_split = False

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if hasattr(self, "hsplit"):
            self._apply_side_frac()

    def showEvent(self, ev):
        super().showEvent(ev)
        if hasattr(self, "hsplit"):
            QTimer.singleShot(0, self._apply_side_frac)

    def _fit_to_screen(self):
        """A saved size from a bigger monitor (or a monitor that's gone) must not leave the
        window hanging off the screen: shrink it to the screen and bring it back on."""
        scr = self.screen() or QApplication.primaryScreen()
        if scr is None or self.isMaximized() or self.isFullScreen():
            return
        av = scr.availableGeometry()
        fr = self.frameGeometry()
        extra_w, extra_h = fr.width() - self.width(), fr.height() - self.height()
        w = min(self.width(), av.width() - extra_w)
        h = min(self.height(), av.height() - extra_h)
        if (w, h) != (self.width(), self.height()):
            self.resize(w, h)
        fr = self.frameGeometry()
        x = min(max(fr.x(), av.x()), av.right() - fr.width() + 1)
        y = min(max(fr.y(), av.y()), av.bottom() - fr.height() + 1)
        if (x, y) != (fr.x(), fr.y()):
            self.move(x, y)

    def _build_map_page(self):
        from PyQt6.QtWidgets import QToolButton
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 4, 0, 0)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Show"))
        self.map_age = QComboBox()
        for name, sec in (("last 30 min", 1800), ("last hour", 3600), ("last 3 hours", 10800),
                          ("last 12 hours", 43200), ("last 24 hours", 86400), ("everything", 0)):
            self.map_age.addItem(name, sec)
        self.map_age.currentIndexChanged.connect(self._map_refresh)
        bar.addWidget(self.map_age)
        self.map_filter = QLineEdit(placeholderText="Find station…")
        self.map_filter.setMaximumWidth(160)
        self.map_filter.setMinimumWidth(80)
        self.map_filter.textChanged.connect(self._map_refresh)
        self.map_filter.returnPressed.connect(self._map_find)
        bar.addWidget(self.map_filter)
        self.map_tracks = QCheckBox("Tracks")
        self.map_labels = QCheckBox("Labels")
        self.map_rings = QCheckBox("Rings")
        self.map_follow = QCheckBox("Follow")
        self.map_follow.setToolTip("Keep the selected (moving) station centred")
        for cb in (self.map_tracks, self.map_labels, self.map_rings, self.map_follow):
            cb.setChecked(cb is not self.map_follow)
            cb.toggled.connect(self._map_opts)
            bar.addWidget(cb)
        fit = QPushButton("Fit all")
        fit.clicked.connect(self._map_fit)
        bar.addWidget(fit)
        homeb = QPushButton("Home")
        homeb.setToolTip("Centre on your home location (right-click the map to set it)")
        homeb.clicked.connect(self._map_go_home)
        bar.addWidget(homeb)
        bar.addStretch(1)
        self.map_count = QLabel("")
        self.map_count.setObjectName("dim")
        from PyQt6.QtWidgets import QSizePolicy
        self.map_count.setMinimumWidth(1)          # growing counts must not widen the window
        self.map_count.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.map_count)
        more = QToolButton()
        more.setText("Map ▾")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        mm = QMenu(more)
        self.map_dim_actions = {}
        for name, val in (("Bright map", 0), ("Dimmed map", 80), ("Dark map", 150)):
            a = mm.addAction(name, lambda val=val: self._map_set_dim(val))
            a.setCheckable(True)
            self.map_dim_actions[val] = a
        mm.addSeparator()
        mm.addAction("Set home location…", self._map_set_home_dialog)
        mm.addAction("Tile server…", self._map_tile_server)
        mm.addAction("Clear tile cache", lambda: self.map.clear_cache())
        mm.addSeparator()
        mm.addAction("Export stations (CSV)…", self._map_export)
        mm.addAction("Forget all stations", self._map_clear)
        more.setMenu(mm)
        bar.addWidget(more)
        v.addLayout(bar)

        sp = QSplitter(Qt.Orientation.Horizontal)
        self.map = TileMap(os.path.join(store.HOME, "tiles"))
        self.map.dist_brg = self.aprs.dist_brg
        self.map.stationClicked.connect(self._map_station_clicked)
        self.map.homeRequested.connect(self._map_set_home)
        sp.addWidget(self.map)
        self.st_table = QTableWidget(0, 7)
        self.st_table.setHorizontalHeaderLabels(["Station", "Heard", "Type", "Dist", "Speed", "Pkts", "Comment"])
        hh = self.st_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.st_table.verticalHeader().setVisible(False)
        self.st_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.st_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.st_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.st_table.setSortingEnabled(False)
        self.st_table.cellClicked.connect(self._st_row_clicked)
        self.st_table.cellDoubleClicked.connect(self._st_row_dbl)
        sp.addWidget(self.st_table)
        sp.setStretchFactor(0, 3)
        sp.setStretchFactor(1, 2)
        sp.setSizes([700, 420])
        v.addWidget(sp, 1)
        self._map_timer = QTimer(self, interval=5000, timeout=self._map_refresh)
        self._map_timer.start()
        self._map_soon = QTimer(self, singleShot=True, interval=300, timeout=self._map_refresh)
        self._map_save_timer = QTimer(self, interval=60_000, timeout=lambda: self.aprs.save())
        self._map_save_timer.start()
        return w

    # ---------------------------------------------------------------- APRS map
    def _map_visible(self):
        age = self.map_age.currentData() or None
        flt = self.map_filter.text().strip().upper()
        sts = self.aprs.visible(age)
        if flt:
            sts = [s for s in sts if flt in s.key.upper() or flt in s.src.upper() or flt in s.comment.upper()]
        return sts

    def _map_refresh(self):
        sts = self._map_visible()
        self.map.set_stations(sts, self.map_age.currentData() or None)
        if self.map_follow.isChecked() and self.map.selected:
            st = self.aprs.stations.get(self.map.selected)
            if st:
                self.map.set_view(st.lat, st.lon)
        now = time.time()
        sts = sorted(sts, key=lambda s: -s.last)
        t = self.st_table
        sel = self.map.selected
        t.blockSignals(True)
        t.setRowCount(len(sts))
        for r, st in enumerate(sts):
            d, b = self.aprs.dist_brg(st)
            spd = f"{st.speed_mph:.0f} mph {compass(st.course)}" if st.speed_mph and st.speed_mph > 1 and st.course is not None else ""
            vals = [st.key, ago(now - st.last), st.symbol_name or st.symbol,
                    "" if d is None else f"{d:.1f} mi {compass(b)}", spd, str(st.count), st.comment]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, st.key)
                    from .mapview import CAT_COLORS
                    it.setForeground(QColor(CAT_COLORS.get(st.category, "#b0bec5")))
                t.setItem(r, c, it)
            if st.key == sel:
                t.selectRow(r)
        t.blockSignals(False)
        total = len(self.aprs.stations)
        moving = sum(1 for s in sts if s.moving())
        self.map_count.setText(f"{len(sts)} shown · {moving} moving · {total} known")

    def _map_opts(self, *_):
        self.map.show_tracks = self.map_tracks.isChecked()
        self.map.show_labels = self.map_labels.isChecked()
        self.map.show_rings = self.map_rings.isChecked()
        self._map_refresh()

    def _map_set_dim(self, val):
        self.map.dim = val
        for v, a in self.map_dim_actions.items():
            a.setChecked(v == val)
        self.map.update()

    def _map_fit(self):
        pts = [(s.lat, s.lon) for s in self._map_visible()]
        if self.aprs.home:
            pts.append(self.aprs.home)
        if pts:
            self.map.fit(pts)

    def _map_go_home(self):
        if self.aprs.home:
            self.map.set_view(*self.aprs.home, max(self.map.zoom, 10))
        else:
            QMessageBox.information(self, "Home location", "Right-click the map where you are and choose "
                                    "“Set my home location here” (or use Map ▾ → Set home location…).")

    def _map_set_home(self, lat, lon):
        self.aprs.home = (lat, lon)
        self.map.home = (lat, lon)
        self._map_refresh()
        self.statusBar().showMessage(f"Home set to {lat:.5f}, {lon:.5f}", 4000)

    def _map_set_home_dialog(self):
        from PyQt6.QtWidgets import QInputDialog
        cur = self.aprs.home or (self.map.lat, self.map.lon)
        txt, ok = QInputDialog.getText(self, "Home location", "Latitude, longitude (decimal degrees):",
                                       text=f"{cur[0]:.5f}, {cur[1]:.5f}")
        if ok:
            try:
                la, lo = (float(x) for x in txt.replace(";", ",").split(",")[:2])
                if not (-90 <= la <= 90 and -180 <= lo <= 180):
                    raise ValueError
            except ValueError:
                QMessageBox.warning(self, "Home location", "Enter it like: 34.95300, -120.43570")
                return
            self._map_set_home(la, lo)
            self.map.set_view(la, lo, max(self.map.zoom, 9))

    def _map_tile_server(self):
        from PyQt6.QtWidgets import QInputDialog
        txt, ok = QInputDialog.getText(
            self, "Tile server", "Tile URL template ({z}/{x}/{y}).\nDefault is OpenStreetMap; tiles are cached "
            "on disk so areas you've viewed work offline.", text=self.map.url)
        if ok:
            self.map.url = txt.strip() or DEFAULT_TILES
            self.map.tiles.clear()
            self.map.failed.clear()
            self.map.update()

    def _map_station_clicked(self, key):
        self._map_refresh()

    def _st_row_clicked(self, r, c):
        it = self.st_table.item(r, 0)
        if it:
            key = it.data(Qt.ItemDataRole.UserRole)
            st = self.aprs.stations.get(key)
            self.map.select(key)
            if st:
                self.map.set_view(st.lat, st.lon)

    def _st_row_dbl(self, r, c):
        it = self.st_table.item(r, 0)
        st = self.aprs.stations.get(it.data(Qt.ItemDataRole.UserRole)) if it else None
        if st:
            self.map.select(st.key)
            self.map.set_view(st.lat, st.lon, max(self.map.zoom, 13))

    def _map_find(self):
        sts = self._map_visible()
        if sts:
            st = max(sts, key=lambda s: s.last)
            self.map.select(st.key)
            self.map.set_view(st.lat, st.lon, max(self.map.zoom, 12))

    def show_station(self, key):
        st = self.aprs.stations.get(key)
        if not st:
            return False
        self.main_tabs.setCurrentIndex(1)
        if self.map_age.currentData() and time.time() - st.last > self.map_age.currentData():
            self.map_age.setCurrentIndex(self.map_age.count() - 1)
        self.map.select(st.key)
        self.map.set_view(st.lat, st.lon, max(self.map.zoom, 12))
        self._map_refresh()
        return True

    def _map_export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export APRS stations", "aprs_stations.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            wr = csv.writer(fh)
            wr.writerow(["station", "sent_by", "last_heard", "lat", "lon", "type", "speed_mph", "course",
                         "alt_ft", "packets", "dist_mi", "comment"])
            for st in sorted(self.aprs.stations.values(), key=lambda s: -s.last):
                d, _ = self.aprs.dist_brg(st)
                wr.writerow([st.key, st.src, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.last)),
                             f"{st.lat:.6f}", f"{st.lon:.6f}", st.symbol_name, st.speed_mph or "", st.course or "",
                             st.alt_ft or "", st.count, "" if d is None else f"{d:.2f}", st.comment])

    def _map_clear(self):
        if QMessageBox.question(self, "Forget stations",
                                "Remove all APRS stations and tracks from the map?") == QMessageBox.StandardButton.Yes:
            self.aprs.clear()
            self.aprs.save()
            self.map.select(None)
            self._map_refresh()

    def _build_decode_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        intro = QLabel("Decoders read the <b>digital data</b> some signals carry — not voice. Pick one in a VFO's "
                       "<b>Decoder</b> box (Radio controls) and tune a frequency that carries that data: "
                       "APRS positions (144.390 MHz in North America) for the Map, weather alerts (NOAA "
                       "Weather Radio, 162.40–162.55 MHz) or D-STAR callsigns and messages. Plain FM voice, "
                       "including GMRS and FRS radios, has no data to decode.")
        intro.setWordWrap(True)
        intro.setObjectName("dim")
        v.addWidget(intro)
        v.addWidget(self._build_alerts_group())
        mc = QHBoxLayout()
        mc.addWidget(QLabel("My callsigns"))
        self.my_calls_edit = QLineEdit()
        self.my_calls_edit.setPlaceholderText("e.g. N0CALL — your ham callsign, shown in gold on the map and in the lists")
        self.my_calls_edit.setToolTip("Your own calls, separated by commas. -SSIDs and D-STAR modules count too\n"
                                      "(N0CALL matches N0CALL-9 and \"N0CALL B\").\n"
                                      "Only digital signals carry callsigns (APRS, D-STAR). FM voice — including\n"
                                      "GMRS and FRS radios — doesn't, so a GMRS call will never show up here.")
        self.my_calls_edit.editingFinished.connect(self._set_my_calls)
        mc.addWidget(self.my_calls_edit, 1)
        v.addLayout(mc)
        v.addWidget(self._build_dstar_group())
        hint = QLabel("APRS: set a VFO's Decoder (toolbar) to APRS, e.g. on 144.390 MHz NFM. Add a second VFO to "
                      "decode in the background while you listen elsewhere.")
        hint.setWordWrap(True)
        hint.setObjectName("dim")
        v.addWidget(hint)
        self.pkt_table = QTableWidget(0, 7)
        self.pkt_table.setHorizontalHeaderLabels(["Time", "From", "To / path", "Type", "Lat", "Lon", "Info"])
        hh = self.pkt_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.pkt_table.verticalHeader().setVisible(False)
        self.pkt_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.pkt_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pkt_table.cellDoubleClicked.connect(self._pkt_show_on_map)
        v.addWidget(self.pkt_table, 1)
        h = QHBoxLayout()
        self.pkt_count = QLabel("0 packets")
        self.pkt_count.setObjectName("dim")
        h.addWidget(self.pkt_count)
        h.addStretch(1)
        ex = QPushButton("Export…")
        ex.clicked.connect(self._export_packets)
        cl = QPushButton("Clear")
        cl.clicked.connect(lambda: (self.packets.clear(), self.pkt_table.setRowCount(0),
                                    self.pkt_count.setText("0 packets")))
        h.addWidget(ex)
        h.addWidget(cl)
        v.addLayout(h)
        tip = QLabel("Double-click a packet to show the station on the APRS Map (Ctrl+M). Every packet is also "
                     "appended to packets.log in the settings folder (TNC2 format, readable by most APRS tools).")
        tip.setWordWrap(True)
        tip.setObjectName("dim")
        v.addWidget(tip)
        return w

    # ---------------------------------------------------------------- D-STAR
    def _build_dstar_group(self):
        g = QGroupBox("D-STAR — callsigns, text message and GPS (no voice)")
        v = QVBoxLayout(g)
        hint = QLabel("Set a VFO's Decoder to D-STAR and tune a D-STAR simplex, repeater or hotspot frequency "
                      "(NFM). Voice can't be played: D-STAR voice uses the AMBE codec, which Skywave doesn't include.")
        hint.setWordWrap(True)
        hint.setObjectName("dim")
        v.addWidget(hint)
        self.dstar_table = QTableWidget(0, 6)
        self.dstar_table.setHorizontalHeaderLabels(["Time", "From", "To", "Via", "Message", "GPS"])
        hh = self.dstar_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.dstar_table.verticalHeader().setVisible(False)
        self.dstar_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.dstar_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.dstar_table.setMinimumHeight(90)
        self.dstar_table.setMaximumHeight(170)
        self.dstar_table.cellDoubleClicked.connect(self._dstar_show_on_map)
        v.addWidget(self.dstar_table)
        self.dstar_calls = []                     # newest first, one per transmission
        return g

    def _set_my_calls(self):
        self.my_calls = parse_callsigns(self.my_calls_edit.text())
        if hasattr(self, "map"):
            self.map.mine = self.my_calls
            self.map.update()

    def _mark_mine(self, table, row, call):
        if not is_mine(call, getattr(self, "my_calls", set())):
            return
        for c in range(table.columnCount()):
            it = table.item(row, c)
            if it is not None:
                f = it.font()
                f.setBold(True)
                it.setFont(f)
                it.setForeground(QColor("#ffc400"))

    def _on_dstar(self, vid, ev):
        """One row per transmission: the header makes it, text and GPS fill it in."""
        key = (vid, ev.get("started"))
        row = next((i for i, c in enumerate(self.dstar_calls) if c["key"] == key), None)
        if row is None:
            if ev["event"] == "end" and not (ev.get("my") or ev.get("text")):
                return
            self.dstar_calls.insert(0, dict(key=key, my="", text="", gps="", lat=None, lon=None))
            self.dstar_table.insertRow(0)
            for c in range(6):
                self.dstar_table.setItem(0, c, QTableWidgetItem(""))
            self.dstar_table.item(0, 0).setText(time.strftime("%H:%M:%S", time.localtime(ev["time"])))
            row = 0
            if self.dstar_table.rowCount() > 1000:
                self.dstar_table.removeRow(self.dstar_table.rowCount() - 1)
                self.dstar_calls.pop()
        c = self.dstar_calls[row]
        t = self.dstar_table
        if ev.get("my"):
            c["my"] = ev["my"]
            t.item(row, 1).setText(ev["my"] + (f" / {ev['my2']}" if ev.get("my2") else ""))
            t.item(row, 2).setText(ev.get("ur", ""))
            via = " → ".join(x for x in (ev.get("rpt1"), ev.get("rpt2")) if x and x != "DIRECT")
            t.item(row, 3).setText(via or "direct")
        if ev.get("text"):
            c["text"] = ev["text"]
            t.item(row, 4).setText(ev["text"])
        if ev["event"] == "gps":
            c["gps"] = ev.get("gps", "")
            if ev.get("lat") is not None:
                c["lat"], c["lon"] = ev["lat"], ev["lon"]
                t.item(row, 5).setText(f"{ev['lat']:.4f}, {ev['lon']:.4f}")
            else:
                t.item(row, 5).setText(c["gps"][:40])
            t.item(row, 5).setToolTip(c["gps"])
        self._mark_mine(t, row, c["my"])
        if ev["event"] in ("header", "text"):
            msg = f"D-STAR {c['my'] or '?'}"
            if ev.get("ur"):
                msg += f" → {ev['ur']}"
            if c["text"]:
                msg += f": {c['text']}"
            self.statusBar().showMessage(msg, 6000)
        if ev["event"] in ("header", "text", "gps"):
            try:
                log_path = os.path.join(store.HOME, "dstar.log")
                if os.path.exists(log_path) and os.path.getsize(log_path) > 5_000_000:
                    os.replace(log_path, log_path + ".1")
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + f"{ev['event']:6s} MY={ev.get('my', '')}"
                             f"/{ev.get('my2', '')} UR={ev.get('ur', '')} RPT1={ev.get('rpt1', '')} "
                             f"RPT2={ev.get('rpt2', '')} TEXT={ev.get('text', '')!r}"
                             + (f" GPS={ev.get('gps', '')!r}" if ev["event"] == "gps" else "") + "\n")
            except OSError:
                pass

    def _dstar_show_on_map(self, row, col):
        c = self.dstar_calls[row]
        if not c["my"] or not self.show_station(c["my"].split()[0]):
            self.statusBar().showMessage("No D-PRS position from this station yet", 4000)

    # ---------------------------------------------------------------- weather alerts (SAME)
    def _build_alerts_group(self):
        g = QGroupBox("Weather alerts (NOAA Weather Radio / SAME)")
        v = QVBoxLayout(g)
        hint = QLabel("Tune a NOAA Weather channel (162.400–162.550 MHz, NFM) and set its Decoder to "
                      "<b>Weather alerts (SAME)</b>. A second VFO can watch it while you listen elsewhere.")
        hint.setWordWrap(True)
        hint.setObjectName("dim")
        v.addWidget(hint)
        self.alert_table = QTableWidget(0, 5)
        self.alert_table.setHorizontalHeaderLabels(["Received", "Alert", "Areas", "Until", "From"])
        hh = self.alert_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.alert_table.verticalHeader().setVisible(False)
        self.alert_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.alert_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.alert_table.setMinimumHeight(90)
        v.addWidget(self.alert_table)
        f = QFormLayout()
        self.alert_counties = QLineEdit()
        self.alert_counties.setPlaceholderText("blank = all areas")
        self.alert_counties.setToolTip(
            "Only pop up for alerts covering these counties: FIPS codes separated by commas.\n"
            "Santa Barbara County, CA = 06083   San Luis Obispo County, CA = 06079\n"
            "(Find yours by searching 'FIPS code' and your county.) Other alerts are still listed.")
        f.addRow("My counties", self.alert_counties)
        v.addLayout(f)
        h = QHBoxLayout()
        self.alert_tests = QCheckBox("Pop up for tests too")
        self.alert_tests.setToolTip("Required Weekly / Monthly Tests are always listed; tick this to get the "
                                    "banner for them as well (handy to check reception).")
        h.addWidget(self.alert_tests)
        self.alert_sound = QCheckBox("Beep")
        self.alert_sound.setChecked(True)
        h.addWidget(self.alert_sound)
        h.addStretch(1)
        clr = QPushButton("Clear list")
        clr.clicked.connect(lambda: self.alert_table.setRowCount(0))
        h.addWidget(clr)
        v.addLayout(h)
        return g

    def _build_hint_bar(self, root):
        """One-line notice under the controls for things that silently stop the sound
        (mute, a muted VFO, tone squelch, IQ playback…), with a button that fixes it."""
        from PyQt6.QtWidgets import QFrame
        self.hint_bar = QFrame()
        self.hint_bar.setObjectName("hintbar")
        h = QHBoxLayout(self.hint_bar)
        h.setContentsMargins(10, 3, 6, 3)
        self.hint_lbl = QLabel()
        self.hint_lbl.setTextFormat(Qt.TextFormat.PlainText)
        h.addWidget(self.hint_lbl, 1)
        self.hint_btn = QPushButton()
        self.hint_btn.clicked.connect(self._hint_action)
        h.addWidget(self.hint_btn)
        self._hint_fix = None
        self._hint_key = None
        self.hint_bar.hide()
        root.addWidget(self.hint_bar)

    def _current_hint(self, fr=None):
        """(key, text, button text, fix) for the most important problem, or None."""
        src = self.engine.source
        if self.engine.running and src is not None and not src.tunable and src.name == "IQ file":
            name = os.path.basename(getattr(src, "path", "") or "")
            return ("iq", f"▶ Playing a recording: {name} — you can tune inside it, but not scan.",
                    "Back to radio", self.back_to_radio)
        if not self.engine.running:
            return None
        if not self.engine.audio.available:
            return ("dev", "⚠ No sound device is open — pick one in Radio → Audio output.", "Open Radio tab",
                    lambda: self._show_side_tab("Radio"))
        if time.monotonic() - self._ovl_t < 3.0:
            pct = self._ovl_clip * 100
            if self._at_gain_floor():
                return ("overload", f"⚠ Still overloaded at the lowest gain ({pct:.1f}% of samples clipped): "
                        "a signal here is extremely strong. A broadcast-FM stop filter (88–108 MHz), a "
                        "shorter antenna or moving the antenna away from the transmitter helps.", None, None)
            if not self._autogain:
                return ("overload", f"⚠ Overload: {pct:.1f}% of samples clipped — a very strong signal is "
                        "swamping the dongle, so phantom signals can appear. Lower the RF gain, or tick Auto.",
                        "Lower RF gain", self._lower_gain)
        if self.mute_btn.isChecked():
            return ("mute", "🔇 All sound is muted. (The M key turns Mute on and off.)", "Unmute",
                    lambda: self.mute_btn.setChecked(False))
        if self.vol_slider.value() == 0:
            return ("vol", "🔈 The volume is at 0.", "Volume up", lambda: self.vol_slider.setValue(60))
        vu = self.av
        if vu.muted:
            return ("vfomute", f"🔇 {vu.name} is muted (VFOs tab).", f"Unmute {vu.name}",
                    lambda: (self._vfo_audio(vu.id, muted=False), self._update_vfo_rows()))
        dec = getattr(vu, "decoder", "None")
        if dec and dec != "None" and self.mode != "NFM":
            return ("decmode", f"The {dec.split(' (')[0]} decoder only works in NFM — it's idle in {self.mode}.",
                    "Switch to NFM", lambda: self.set_mode("NFM", user=True))
        if fr is not None and vu.tone and self.mode == "NFM" and fr.get("snr", 0) > 12:
            got = fr.get("ctcss")
            if not got or abs(got - vu.tone) > 0.5:
                has = f"its tone is {got:.1f} Hz" if got else "it has no tone"
                return ("tone", f"Tone squelch {vu.tone:.1f} Hz is blocking this signal — {has}.",
                        "Turn tone squelch off", lambda: self.tone_combo.setCurrentIndex(0))
        return None

    def _update_hint(self, fr=None):
        if not hasattr(self, "hint_bar"):
            return
        h = self._current_hint(fr)
        if h is None:
            # the tone hint needs a signal to judge; keep it up a few seconds after the signal drops
            if self._hint_key == "tone" and time.monotonic() - getattr(self, "_hint_tone_t", 0) < 4:
                return
            self._hint_key, self._hint_fix = None, None
            self.hint_bar.hide()
            return
        key, text, btn, fix = h
        if key == "tone":
            self._hint_tone_t = time.monotonic()
        self._hint_key, self._hint_fix = key, fix
        self.hint_lbl.setText(text)
        self.hint_btn.setVisible(bool(btn))
        if btn:
            self.hint_btn.setText(btn)
        self.hint_bar.setProperty("warn", "true" if key in ("mute", "vfomute", "vol", "tone", "dev", "overload") else "false")
        self.hint_bar.style().unpolish(self.hint_bar)
        self.hint_bar.style().polish(self.hint_bar)
        self.hint_bar.show()

    def _hint_action(self):
        fix = self._hint_fix
        if fix:
            fix()
        self._update_hint()

    def _show_side_tab(self, name):
        t = getattr(self, "tabs", None)
        if t is None:
            return
        for i in range(t.count()):
            if t.tabText(i) == name:
                t.setCurrentIndex(i)
                return

    def _build_alert_banner(self, root):
        from PyQt6.QtWidgets import QFrame
        self.alert_banner = QFrame()
        self.alert_banner.setObjectName("alertbanner")
        h = QHBoxLayout(self.alert_banner)
        h.setContentsMargins(10, 4, 6, 4)
        self.alert_banner_lbl = QLabel()
        self.alert_banner_lbl.setWordWrap(True)
        self.alert_banner_lbl.setTextFormat(Qt.TextFormat.PlainText)   # text comes off the air
        h.addWidget(self.alert_banner_lbl, 1)
        b = QPushButton("Dismiss")
        b.clicked.connect(self.alert_banner.hide)
        h.addWidget(b)
        self.alert_banner.hide()
        root.addWidget(self.alert_banner)

    def _on_same(self, vid, a):
        if a.get("kind") == "end":
            self.statusBar().showMessage("Weather alert: end of message", 5000)
            return
        local = lambda t: t.astimezone().strftime("%I:%M %p").lstrip("0")
        areas = ", ".join(a["areas"])
        wanted = [c for c in self.alert_counties.text().replace(";", ",").split(",") if c.strip()]
        from .same import matches_counties
        mine = matches_counties(a, wanted)
        t = self.alert_table
        t.insertRow(0)
        vals = [time.strftime("%H:%M:%S"), a["event_name"] + (" (test)" if a["test"] else ""), areas,
                local(a["expires"]), f"{a['station']} · {a['org_name']}"]
        for c, val in enumerate(vals):
            it = QTableWidgetItem(val)
            it.setToolTip(a["raw"])
            if not mine:
                it.setForeground(QColor("#7a8b99"))
            t.setItem(0, c, it)
        if t.rowCount() > 500:
            t.removeRow(t.rowCount() - 1)
        try:
            new = not os.path.exists(SAME_LOG)
            with open(SAME_LOG, "a", encoding="utf-8") as fh:
                if new:
                    fh.write("received,event,event_name,areas,issued_utc,expires_utc,station,raw\n")
                fh.write(",".join([time.strftime("%Y-%m-%d %H:%M:%S"), a["event"], a["event_name"],
                                   '"' + areas + '"', a["issued"].isoformat(), a["expires"].isoformat(),
                                   a["station"], '"' + a["raw"] + '"']) + "\n")
        except OSError as e:
            log.warning("could not write %s: %s", SAME_LOG, e)
        msg = f"{a['event_name']} — {areas} — until {local(a['expires'])} ({a['station']})"
        self.statusBar().showMessage("Weather alert: " + msg, 15000)
        if mine and (not a["test"] or self.alert_tests.isChecked()):
            self.alert_banner.setProperty("test", bool(a["test"]))
            self.alert_banner.style().unpolish(self.alert_banner)
            self.alert_banner.style().polish(self.alert_banner)
            self.alert_banner_lbl.setText("⚠  " + msg.upper() if not a["test"] else "ℹ  " + msg)
            self.alert_banner.show()
            if self.alert_sound.isChecked():
                QApplication.beep()

    def _build_display_tab(self):
        w = QWidget()
        f = QFormLayout(w)
        self.fft_combo = QComboBox()
        for n in (1024, 2048, 4096, 8192, 16384):
            self.fft_combo.addItem(f"{n}", n)
        self.fft_combo.currentIndexChanged.connect(
            lambda: self.engine.set_fft(size=self.fft_combo.currentData()))
        f.addRow("FFT size", self.fft_combo)
        self.avg_slider = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=95)
        self.avg_slider.valueChanged.connect(lambda v: self.engine.set_fft(avg=v / 100))
        f.addRow("Averaging", self.avg_slider)
        self.db_min = QSpinBox(minimum=-160, maximum=0, suffix=" dB")
        self.db_max = QSpinBox(minimum=-150, maximum=20, suffix=" dB")
        self.db_min.valueChanged.connect(self._db_changed)
        self.db_max.valueChanged.connect(self._db_changed)
        f.addRow("Spectrum floor", self.db_min)
        f.addRow("Spectrum top", self.db_max)
        self.wf_auto = QCheckBox("Auto-level waterfall to noise floor")
        self.wf_auto.toggled.connect(lambda on: setattr(self.view, "wf_auto", on))
        f.addRow(self.wf_auto)
        self.cmap = QComboBox()
        self.cmap.addItems(["inferno", "viridis", "plasma", "magma", "CET-L4", "CET-R4", "CET-L17"])
        self.cmap.currentTextChanged.connect(self.view.set_colormap)
        f.addRow("Waterfall colours", self.cmap)
        self.show_bands = QCheckBox("Show band plan")
        self.show_bands.toggled.connect(lambda on: self.view.set_overlays(bands=on))
        self.show_bms = QCheckBox("Show bookmarks on spectrum")
        self.show_bms.toggled.connect(lambda on: self.view.set_overlays(bookmarks=on))
        self.peak_hold = QCheckBox("Peak hold")
        self.peak_hold.toggled.connect(self.view.set_peak_hold)
        self.spec_style = QComboBox()
        for name, key in self.view.STYLES:
            self.spec_style.addItem(name, key)
        self.spec_style.currentIndexChanged.connect(lambda: self.view.set_style(self.spec_style.currentData()))
        f.addRow("Spectrum style", self.spec_style)
        self.peak_marks = QCheckBox("Mark the strongest signals (frequency labels)")
        self.peak_marks.toggled.connect(self.view.set_peak_marks)
        f.addRow(self.peak_marks)
        self.wf_toggle = QCheckBox("Show waterfall  (Home)")
        self.wf_toggle.setChecked(True)
        self.wf_toggle.toggled.connect(self.view.set_waterfall_visible)
        for c in (self.show_bands, self.show_bms, self.wf_toggle, self.peak_hold):
            f.addRow(c)
        self.tmarks = QCheckBox("Waterfall time stamps")
        self.tmarks.toggled.connect(lambda on: setattr(self.view, "time_marks", on))
        f.addRow(self.tmarks)
        self.show_audio = QCheckBox("Zoom panel (audio / channel / FM MPX)")
        self.show_audio.toggled.connect(self._bottom_panels)
        self.show_hist = QCheckBox("Signal history panel")
        self.show_hist.toggled.connect(self._bottom_panels)
        f.addRow(self.show_audio)
        f.addRow(self.show_hist)
        self.meter_mode = QComboBox()
        self.meter_mode.addItem("SNR + dBFS", "snr")
        self.meter_mode.addItem("S-units + dBm", "s")
        self.meter_mode.currentIndexChanged.connect(
            lambda: setattr(self.meter, "mode", self.meter_mode.currentData()))
        f.addRow("Signal meter", self.meter_mode)
        cal = QPushButton("Calibrate S-meter…")
        cal.setToolTip("Tune a signal of known strength (e.g. from a signal generator) and enter its level")
        cal.clicked.connect(self._calibrate_meter)
        f.addRow(cal)
        self.peak_decay = QDoubleSpinBox(decimals=1, minimum=0, maximum=10, suffix=" dB/frame", singleStep=0.1)
        self.peak_decay.setToolTip("How fast the peak-hold trace falls back (0 = hold forever)")
        self.peak_decay.valueChanged.connect(lambda v: setattr(self.view, "peak_decay", v))
        f.addRow("Peak decay", self.peak_decay)
        self.fps_combo = QComboBox()
        for n in (10, 15, 20, 25, 30):
            self.fps_combo.addItem(f"{n} per second", n)
        self.fps_combo.setToolTip("How often the spectrum and waterfall are redrawn. Lower uses less CPU and\n"
                                  "leaves more time for the audio; the waterfall also scrolls a little slower.")
        self.fps_combo.currentIndexChanged.connect(lambda: setattr(self.engine, "fps", self.fps_combo.currentData()))
        f.addRow("Display rate", self.fps_combo)
        clr = QPushButton("Clear waterfall")
        clr.clicked.connect(self.view.clear_waterfall)
        zm = QPushButton("Reset zoom  (Ctrl+0)")
        zm.clicked.connect(self.view.reset_zoom)
        f.addRow(clr)
        f.addRow(zm)
        hint = QLabel("Mouse: click to tune · drag the red line · wheel tunes by step "
                      "(Shift ×10) · Ctrl+wheel zooms · drag to pan · right-click for menu")
        hint.setWordWrap(True)
        hint.setObjectName("dim")
        f.addRow(hint)
        return w

    @staticmethod
    def _natural_buttons(page, min_w=120):
        """Buttons at their natural width, left-aligned, instead of stretched across the panel."""
        for b in page.findChildren(QPushButton):
            if len(b.text()) <= 2:            # small icon buttons like "…" keep their size
                continue
            b.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            b.setMinimumWidth(min(min_w, b.sizeHint().width() + 24))
            par = b.parentWidget()
            lay = par.layout() if par is not None else None
            if lay is not None:
                lay.setAlignment(b, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def _build_radio_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        g = QGroupBox("Source")
        f = QFormLayout(g)
        self.src_combo = QComboBox()
        self.src_combo.addItems(SOURCES)
        self.src_combo.currentTextChanged.connect(self._source_fields)
        f.addRow("Type", self.src_combo)
        self.dev_idx = QSpinBox(minimum=0, maximum=8)
        f.addRow("USB device #", self.dev_idx)
        self.tcp_host = QLineEdit()
        self.tcp_port = QSpinBox(minimum=1, maximum=65535)
        f.addRow("rtl_tcp host", self.tcp_host)
        f.addRow("rtl_tcp port", self.tcp_port)
        fh = QHBoxLayout()
        self.iq_path = QLineEdit()
        bb = QPushButton("…")
        bb.setFixedWidth(30)
        bb.clicked.connect(self._choose_iq)
        fh.addWidget(self.iq_path)
        fh.addWidget(bb)
        f.addRow("IQ file", fh)
        self.rate_combo = QComboBox()
        for r in SAMPLE_RATES:
            self.rate_combo.addItem(f"{r/1e6:.3f} Msps", r)
        f.addRow("Sample rate", self.rate_combo)
        self.rate_hint = QLabel()
        self.rate_hint.setWordWrap(True)
        self.rate_hint.setObjectName("dim")
        f.addRow(self.rate_hint)
        self.rate_combo.currentIndexChanged.connect(lambda: self._update_rate_hint())
        self.ppm = QSpinBox(minimum=-200, maximum=200, suffix=" ppm")
        self.ppm.valueChanged.connect(lambda p: self.engine.set_ppm(p))
        f.addRow("Freq correction", self.ppm)
        self.bias_cb = QCheckBox("Bias tee (antenna power)")
        self.bias_cb.setToolTip("Sends 4.5 V up the antenna cable to power an LNA or active antenna.\n"
                                "Only for dongles that have one (e.g. RTL-SDR Blog V3). Leave it off\n"
                                "with a normal antenna.")
        self.bias_cb.clicked.connect(self._bias_clicked)
        f.addRow(self.bias_cb)
        ap = QPushButton("Apply && restart source")
        ap.clicked.connect(self.restart_radio)
        f.addRow(ap)
        v.addWidget(g)
        self._src_rows = (self.dev_idx, self.tcp_host, self.tcp_port, self.iq_path)

        d = QGroupBox("Demodulator")
        df = QFormLayout(d)
        self.auto_mode = QCheckBox("Auto mode from band plan")
        self.auto_mode.setToolTip("Pick mode, bandwidth and step automatically from the band plan when you tune")
        df.addRow(self.auto_mode)
        self.stereo = QCheckBox("FM stereo decoding")
        self.stereo.toggled.connect(lambda on: self.engine.set_demod(stereo=on))
        df.addRow(self.stereo)
        self.deemph = QComboBox()
        self.deemph.addItem("75 µs (Americas)", 75)
        self.deemph.addItem("50 µs (Europe/elsewhere)", 50)
        self.deemph.currentIndexChanged.connect(lambda: self.engine.set_demod(deemph_us=self.deemph.currentData()))
        df.addRow("FM de-emphasis", self.deemph)
        self.tone_filter = QCheckBox("NFM: filter sub-audible tones")
        self.tone_filter.setToolTip("NFM: filter out CTCSS/DCS sub-audible tones so you don't hear the low hum")
        self.tone_filter.toggled.connect(lambda on: self.engine.set_demod(tone_filter=on))
        df.addRow(self.tone_filter)
        self.rds_cb = QCheckBox("WFM: decode RDS")
        self.rds_cb.setToolTip("WFM: decode RDS — station name, RadioText and call sign")
        self.rds_cb.toggled.connect(lambda on: self.engine.set_demod(rds=on))
        df.addRow(self.rds_cb)
        self.nb_combo = QComboBox()
        self.nb_combo.addItems(["Off", "Light", "Medium", "Strong", "Aggressive"])
        self.nb_combo.setToolTip("Blanks short impulses (ignition, power-line clicks) before the channel filter.\n"
                                 "Works on AM, USB, LSB and CW.")
        self.nb_combo.currentIndexChanged.connect(
            lambda i: self.engine.set_demod(nb_level=[0, 14, 9, 6, 4][i]))
        df.addRow("Noise blanker", self.nb_combo)
        v.addWidget(d)

        rg = QGroupBox("rigctl server")
        rg.setToolTip("Lets gpredict, WSJT-X, fldigi and similar programs read and set the frequency")
        rf = QGridLayout(rg)
        self.rig_host = QLineEdit()
        self.rig_port = QSpinBox(minimum=1, maximum=65535)
        self.rig_btn = QPushButton("Start server")
        self.rig_btn.setCheckable(True)
        self.rig_btn.setObjectName("power")
        self.rig_btn.clicked.connect(self._rig_toggle)
        self.rig_status = QLabel("Stopped")
        self.rig_status.setObjectName("dim")
        self.rig.status.connect(self.rig_status.setText)
        rf.addWidget(QLabel("Host"), 0, 0)
        rf.addWidget(self.rig_host, 0, 1)
        rf.addWidget(QLabel("Port"), 0, 2)
        rf.addWidget(self.rig_port, 0, 3)
        rf.addWidget(self.rig_btn, 1, 0, 1, 2)
        rf.addWidget(self.rig_status, 1, 2, 1, 2)
        v.addWidget(rg)

        ag = QGroupBox("Audio output")
        agl = QGridLayout(ag)
        self.audio_dev = QComboBox()
        self.audio_dev.setToolTip("Where Skywave plays sound. 'System default' follows Windows/Linux sound settings.")
        agl.addWidget(QLabel("Device"), 0, 0)
        agl.addWidget(self.audio_dev, 0, 1, 1, 3)
        b1 = QPushButton("Test tone")
        b1.setToolTip("Play a 1-second beep on the selected device")
        b1.clicked.connect(lambda: self.engine.audio.test_tone())
        b2 = QPushButton("Reconnect / refresh list")
        b2.setToolTip("Use after plugging in or switching a headset")
        b2.clicked.connect(self._audio_refresh)
        brow = QHBoxLayout()
        brow.addWidget(b1)
        brow.addWidget(b2)
        brow.addStretch(1)
        agl.addLayout(brow, 1, 0, 1, 4)
        self.audio_status = QLabel("")
        self.audio_status.setObjectName("dim")
        self.audio_status.setWordWrap(True)
        agl.addWidget(self.audio_status, 2, 0, 1, 4)
        v.addWidget(ag)
        self._fill_audio_devices()
        self.audio_dev.currentIndexChanged.connect(self._audio_dev_changed)
        self._audio_timer = QTimer(self, interval=2000, timeout=self._audio_tick)
        self._audio_timer.start()

        ug = QGroupBox("UDP audio streaming")
        ug.setToolTip("Send the audio to decoders such as multimon-ng, direwolf or dsd")
        uf = QGridLayout(ug)
        self.udp_host = QLineEdit()
        self.udp_port = QSpinBox(minimum=1, maximum=65535)
        self.udp_stereo = QCheckBox("Stereo")
        self.udp_btn = QPushButton("Start streaming")
        self.udp_btn.setCheckable(True)
        self.udp_btn.setObjectName("power")
        self.udp_btn.clicked.connect(self._udp_toggle)
        uf.addWidget(QLabel("Host"), 0, 0)
        uf.addWidget(self.udp_host, 0, 1)
        uf.addWidget(QLabel("Port"), 0, 2)
        uf.addWidget(self.udp_port, 0, 3)
        uf.addWidget(self.udp_stereo, 1, 0)
        uf.addWidget(self.udp_btn, 1, 1, 1, 3)
        utip = QLabel("48 kHz signed 16-bit, same as Gqrx. Example (POCSAG pagers):<br>"
                      "<code>nc -lu 7355 | sox -t raw -esigned-integer -b16 -r48000 - -esigned-integer "
                      "-b16 -r22050 -t raw - | multimon-ng -t raw -a POCSAG1200 -</code>")
        utip.setWordWrap(True)
        utip.setTextFormat(Qt.TextFormat.RichText)
        utip.setObjectName("dim")
        uf.addWidget(utip, 2, 0, 1, 4)
        v.addWidget(ug)

        ab = QHBoxLayout()
        about = QPushButton("About Skywave")
        about.clicked.connect(self._about)
        logs = QPushButton("Open settings/log folder")
        logs.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(store.HOME)))
        bug = QPushButton("Report a bug…")
        bug.setToolTip("Make a report of your setup and the recent log to paste into a GitHub issue")
        bug.clicked.connect(self._bug_report)
        ab.addWidget(about)
        ab.addWidget(bug)
        ab.addWidget(logs)
        ab.addStretch(1)
        v.addLayout(ab)
        tip = QLabel(
            "<b>Tips</b><br>• dump1090 and this app can't share one dongle — stop dump1090 first.<br>"
            "• Remote dongle: on the machine it's plugged into run <code>rtl_tcp -a &lt;its LAN IP&gt;</code>, "
            "then pick rtl_tcp here and enter that IP. rtl_tcp has no password: use it only on your "
            "home network and never forward its port (1234) on your router.<br>"
            "• Use a strong known signal (NOAA weather) to set ppm: zoom in and nudge until the carrier "
            "sits on the red line.")
        tip.setWordWrap(True)
        tip.setObjectName("dim")
        tip.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(tip)
        v.addStretch(1)
        self._natural_buttons(w)
        return w

    # ---------------------------------------------------------------- settings
    def _apply_settings_to_ui(self):
        s = self.s
        self._live_source = s.get("live_source") or "RTL-SDR (USB)"
        if s["source"] == "IQ file":      # playback is temporary: start on the radio again
            self.src_combo.setCurrentText(self._live_source)
        else:
            self.src_combo.setCurrentText(s["source"])
        self.dev_idx.setValue(int(s["device_index"]))
        self.tcp_host.setText(s["tcp_host"])
        self.tcp_port.setValue(int(s["tcp_port"]))
        self.iq_path.setText(s["iq_file"])
        i = self.rate_combo.findData(int(s["sample_rate"]))
        self.rate_combo.setCurrentIndex(i if i >= 0 else self.rate_combo.findData(2_400_000))
        self.ppm.setValue(int(s["ppm"]))
        self.bias_cb.setChecked(bool(s.get("bias_tee", False)))
        self.alert_counties.setText(s.get("alert_counties", ""))
        self.alert_tests.setChecked(bool(s.get("alert_tests", False)))
        self.alert_sound.setChecked(bool(s.get("alert_beep", True)))
        # "gain" is your manual setting in dB (None in settings from before 1.9.1 = Auto was on)
        auto = bool(s.get("gain_auto", s.get("gain") is None))
        self._manual_idx = self._gain_index(s["gain"] if s.get("gain") is not None else 28.0)
        self._auto_db = float(s.get("gain_auto_db", 28.0))
        self.gain_slider.blockSignals(True)
        self.gain_slider.setValue(self._manual_idx)
        self.gain_slider.blockSignals(False)
        self.gain_auto.blockSignals(True)
        self.gain_auto.setChecked(auto)
        self.gain_auto.blockSignals(False)
        self._gain_auto_toggled(auto, log_it=False)
        self.vol_slider.setValue(int(s["volume"]))
        self.sq_slider.setValue(int(s["squelch"]))
        self.fft_combo.setCurrentIndex(max(self.fft_combo.findData(int(s["fft_size"])), 0))
        self.avg_slider.setValue(int(float(s["fft_avg"]) * 100))
        self.db_min.setValue(int(s["db_min"]))
        self.db_max.setValue(int(s["db_max"]))
        self.wf_auto.setChecked(bool(s["wf_auto"]))
        self.cmap.setCurrentText(s["colormap"])
        self.show_bands.setChecked(bool(s["show_bands"]))
        self.show_bms.setChecked(bool(s["show_bookmarks"]))
        self.peak_hold.setChecked(bool(s["peak_hold"]))
        self.auto_mode.setChecked(bool(s["auto_mode"]))
        self.stereo.setChecked(bool(s["stereo"]))
        self.deemph.setCurrentIndex(0 if int(s["deemph"]) == 75 else 1)
        self.tone_filter.setChecked(bool(s["tone_filter"]))
        self.rec_dir.setText(s["rec_dir"])
        self.rec_gate.setChecked(bool(s["rec_gate"]))
        self.iq_bits.setCurrentIndex(max(0, self.iq_bits.findData(int(s.get("iq_bits", 16)))))
        self.engine.rec_gate = bool(s["rec_gate"])
        self.scan_thr.setValue(float(s["scan_threshold"]))
        self.scan_dwell.setValue(int(s["scan_dwell_ms"]))
        self.scan_hang.setValue(float(s["scan_hang_s"]))
        self.scan_autorec.setChecked(bool(s["scan_autorec"]))
        self.scan_ratio.setValue(int(s.get("scan_ratio", 60)))
        self.scan_tune_step.setChecked(bool(s.get("scan_tune_step", False)))
        self.my_calls_edit.setText(s.get("my_callsigns", ""))
        self._set_my_calls()
        self.nb_combo.setCurrentIndex(int(s.get("nb_level", 0)))
        self.rds_cb.setChecked(bool(s.get("rds", True)))
        self.rig_host.setText(s.get("rig_host", "127.0.0.1"))
        self.rig_port.setValue(int(s.get("rig_port", 4532)))
        self.peak_decay.setValue(float(s.get("peak_decay", 0.3)))
        i = self.fps_combo.findData(int(s.get("display_fps", 20)))
        self.fps_combo.setCurrentIndex(i if i >= 0 else self.fps_combo.findData(20))
        self.engine.fps = self.fps_combo.currentData()
        self.wf_toggle.setChecked(bool(s.get("waterfall", True)))
        self.tmarks.setChecked(bool(s.get("time_marks", True)))
        self.show_audio.setChecked(bool(s.get("audio_panel", True)))
        self.spec_style.setCurrentIndex(max(0, self.spec_style.findData(s.get("spec_style", "fill"))))
        self.peak_marks.setChecked(bool(s.get("peak_marks", False)))
        self.contrast_sl.setValue(int(s.get("wf_contrast", 50)))
        self.audio_view.set_kind(s.get("zoom_view"))
        self.show_hist.setChecked(bool(s.get("history_panel", True)))
        self._bottom_panels()
        self.meter_mode.setCurrentIndex(1 if s.get("meter_mode") == "s" else 0)
        self.meter.cal_k = float(s.get("meter_cal_k", -8.0))
        i = self.ts_len.findData(int(s.get("timeshift", 120)))
        self.ts_len.setCurrentIndex(i if i >= 0 else 3)
        dev = s.get("audio_device")
        if dev:
            i = self.audio_dev.findData(dev)
            if i >= 0:
                self.audio_dev.setCurrentIndex(i)   # opens it
        self.udp_host.setText(s.get("udp_host", "127.0.0.1"))
        self.udp_port.setValue(int(s.get("udp_port", 7355)))
        self.udp_stereo.setChecked(bool(s.get("udp_stereo", False)))
        self.schedule = []
        for d in s.get("schedule", []):
            try:
                self.schedule.append(ScheduleEntry.from_dict(d))
            except Exception:
                log.warning("bad schedule entry %r", d)
        self._sched_refresh()
        home = s.get("map_home")
        if home:
            self.aprs.home = tuple(home)
            self.map.home = tuple(home)
        mv = s.get("map_view")
        if mv:
            self.map.set_view(mv[0], mv[1], mv[2])
        elif home:
            self.map.set_view(home[0], home[1], 9)
        i = self.map_age.findData(int(s.get("map_age", 10800)))
        self.map_age.setCurrentIndex(i if i >= 0 else 2)
        self.map_tracks.setChecked(bool(s.get("map_tracks", True)))
        self.map_labels.setChecked(bool(s.get("map_labels", True)))
        self.map_rings.setChecked(bool(s.get("map_rings", True)))
        self.map.url = s.get("map_tiles", DEFAULT_TILES)
        self._map_set_dim(int(s.get("map_dim", 80)))
        if not mv and not home and self.aprs.stations:
            QTimer.singleShot(300, self._map_fit)
        self._map_refresh()
        self._refresh_bookmarks()
        self.engine.set_demod(stereo=self.stereo.isChecked(), deemph_us=self.deemph.currentData(),
                              tone_filter=self.tone_filter.isChecked(), rds=self.rds_cb.isChecked(),
                              nb_level=[0, 14, 9, 6, 4][self.nb_combo.currentIndex()])
        self._source_fields(self.src_combo.currentText())

    def _collect_settings(self):
        s = self.s
        s.update(
            source=self.src_combo.currentText(), live_source=getattr(self, "_live_source", "RTL-SDR (USB)"),
            device_index=self.dev_idx.value(),
            tcp_host=self.tcp_host.text().strip(), tcp_port=self.tcp_port.value(), iq_file=self.iq_path.text(),
            sample_rate=self.rate_combo.currentData(), ppm=self.ppm.value(), bias_tee=self.bias_cb.isChecked(),
            alert_counties=self.alert_counties.text(), alert_tests=self.alert_tests.isChecked(),
            alert_beep=self.alert_sound.isChecked(),
            gain=self._gains_list()[min(self._manual_idx, len(self._gains_list()) - 1)],
            gain_auto=self.gain_auto.isChecked(),
            gain_auto_db=(self._gains_list()[self._autogain.idx] if self._autogain else self._auto_db),
            vfo=self._first().freq, mode=self._first().mode, bw=self._first().bw, step=self.step,
            volume=self.vol_slider.value(), squelch=self._first().squelch, fft_size=self.fft_combo.currentData(),
            fft_avg=self.avg_slider.value() / 100, db_min=self.db_min.value(), db_max=self.db_max.value(),
            wf_auto=self.wf_auto.isChecked(), colormap=self.cmap.currentText(),
            show_bands=self.show_bands.isChecked(), show_bookmarks=self.show_bms.isChecked(),
            peak_hold=self.peak_hold.isChecked(), auto_mode=self.auto_mode.isChecked(),
            stereo=self.stereo.isChecked(), deemph=self.deemph.currentData(),
            tone_filter=self.tone_filter.isChecked(), rec_dir=self.rec_dir.text(),
            rec_gate=self.rec_gate.isChecked(), iq_bits=self.iq_bits.currentData(), scan_threshold=self.scan_thr.value(),
            vfos=[dict(name=v.name, freq=v.freq, mode=v.mode, bw=v.bw[v.mode], volume=v.volume, pan=v.pan,
                       muted=v.muted, squelch=v.squelch) for v in list(self.vfo_list.values())[1:]],
            nb_level=self.nb_combo.currentIndex(), rds=self.rds_cb.isChecked(),
            rig_host=self.rig_host.text(), rig_port=self.rig_port.value(), rig_autostart=self.rig.running,
            peak_decay=self.peak_decay.value(), display_fps=self.fps_combo.currentData(), waterfall=self.wf_toggle.isChecked(),
            scan_ratio=self.scan_ratio.value(), time_marks=self.tmarks.isChecked(),
            map_home=list(self.aprs.home) if self.aprs.home else None,
            map_view=[self.map.lat, self.map.lon, self.map.zoom], map_age=self.map_age.currentData(),
            map_tracks=self.map_tracks.isChecked(), map_labels=self.map_labels.isChecked(),
            map_rings=self.map_rings.isChecked(), map_tiles=self.map.url, map_dim=self.map.dim,
            audio_panel=self.show_audio.isChecked(), zoom_view=self.audio_view.kind,
            spec_style=self.spec_style.currentData(), peak_marks=self.peak_marks.isChecked(),
            wf_contrast=self.contrast_sl.value(), history_panel=self.show_hist.isChecked(),
            meter_mode=self.meter_mode.currentData(), meter_cal_k=self.meter.cal_k,
            timeshift=self.ts_len.currentData(), audio_device=self.audio_dev.currentData(), udp_host=self.udp_host.text(), udp_port=self.udp_port.value(),
            udp_stereo=self.udp_stereo.isChecked(), schedule=[e.to_dict() for e in self.schedule],
            vfo_dsp=[dict(agc=v.agc, nr=v.nr, anf=v.anf, tone=v.tone, decoder=v.decoder)
                     for v in self.vfo_list.values()],
            scan_dwell_ms=self.scan_dwell.value(), scan_hang_s=self.scan_hang.value(),
            scan_autorec=self.scan_autorec.isChecked(), scan_tune_step=self.scan_tune_step.isChecked(),
            my_callsigns=self.my_calls_edit.text().strip(),
            geometry=bytes(self.saveGeometry().toHex()).decode(), side_frac=round(self._side_frac, 4),
        )
        return s

    def _first(self):
        return next(iter(self.vfo_list.values()))

    def closeEvent(self, ev):
        if self.scanner.active:
            self.scanner.stop()
        try:
            if not getattr(self, "no_save", False):
                self.aprs.save()
                store.save_settings(self._collect_settings())
                store.save_bookmarks(self.bookmarks)
        except Exception as e:
            print("Could not save settings:", e, file=sys.stderr)
        self.rig.stop()
        if hasattr(self, "player"):
            self.player.stop()
        self.engine.shutdown()
        ev.accept()

    # ================================================================ radio control
    def _make_source(self):
        t = self.src_combo.currentText()
        if t == "Simulator":
            return SimulatorSource()
        if t == "RTL-SDR (USB)":
            return RtlSdrSource(device_index=self.dev_idx.value())
        if t == "rtl_tcp (network)":
            return RtlTcpSource(self.tcp_host.text().strip() or "127.0.0.1", self.tcp_port.value())
        path = self.iq_path.text().strip()
        if not path or not os.path.exists(path):
            raise SourceError("Choose an IQ WAV file first (Radio tab).")
        return IQFileSource(path)

    def _power_clicked(self):
        if self.engine.running:
            self.stop_radio()
        else:
            self.start_radio()

    def start_radio(self):
        try:
            src = self._make_source()
            if src.tunable:
                self.engine.fs = self.rate_combo.currentData()
            src.gain = self._gains_list()[min(self.gain_slider.value(), len(self._gains_list()) - 1)]
            src.ppm = self.ppm.value()
            src.bias_tee = self.bias_cb.isChecked()
            self.engine.vfo = self.vfo
            self.engine.start(src)
        except Exception as e:
            log.warning("start failed: %s", e)
            self.power_btn.setChecked(False)
            self._set_power_text()
            self.view.set_stopped(True, "Radio not started — see the message, or switch to Simulator")
            self._start_error(str(e))
            return
        if not src.tunable:
            self.vfo = self.engine.vfo
        elif self.src_combo.currentText() != "IQ file":
            self._live_source = self.src_combo.currentText()
        self._populate_gains(src.gains())
        self.source_lbl.setText(src.name)
        self.power_btn.setToolTip(f"Source: {src.name}")
        self.power_btn.setChecked(True)
        self._set_power_text()
        self.view.set_stopped(False)
        self._apply_demod()
        self._update_tuning_ui()

    def stop_radio(self):
        if self.scanner.active:
            self._scan_toggle(False)
        self.engine.stop()
        self.power_btn.setChecked(False)
        self._set_power_text()
        self.rec_audio_btn.setChecked(False)
        self.rec_iq_btn.setChecked(False)
        self.led_rec.set(False)
        self.source_lbl.setText("stopped")
        self.view.set_stopped(True)

    def restart_radio(self):
        self.stop_radio()
        self.start_radio()

    def _set_power_text(self):
        self.power_btn.setText("■  Stop" if self.power_btn.isChecked() else "▶  Start")

    def _on_failed(self, msg):
        self.stop_radio()
        self._start_error(msg, title="Radio stopped")

    def _start_error(self, msg, title="Couldn't start radio"):
        """Error dialog with one-click ways out: switch to the simulator, or open driver help."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(msg)
        sim = box.addButton("Use Simulator", QMessageBox.ButtonRole.AcceptRole) \
            if self.src_combo.currentText() != "Simulator" else None
        drv = None
        if self.src_combo.currentText() == "RTL-SDR (USB)" and sys.platform == "win32":
            drv = box.addButton("Driver help (Zadig)", QMessageBox.ButtonRole.HelpRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if sim is not None and box.clickedButton() is sim:
            self.src_combo.setCurrentText("Simulator")
            self.start_radio()
        elif drv is not None and box.clickedButton() is drv:
            QDesktopServices.openUrl(QUrl("https://zadig.akeo.ie/"))

    def _gains_list(self):
        return getattr(self, "_gains", None) or R820T_GAINS

    def _gain_index(self, db):
        g = self._gains_list()
        return min(range(len(g)), key=lambda k: abs(g[k] - float(db)))

    def _populate_gains(self, gains):
        old = self._gains_list()
        manual_db = old[min(getattr(self, "_manual_idx", 0), len(old) - 1)]
        self._gains = list(gains) or R820T_GAINS
        self._manual_idx = self._gain_index(manual_db)
        self.gain_slider.blockSignals(True)
        self.gain_slider.setMaximum(len(self._gains) - 1)
        self.gain_slider.blockSignals(False)
        if self._autogain:
            self._auto_db = old[min(self._autogain.idx, len(old) - 1)]
        self._gain_auto_toggled(self.gain_auto.isChecked(), log_it=False)

    def _gain_auto_toggled(self, on, log_it=True):
        """Auto on: Skywave's own gain control takes over the slider (it moves by itself).
        Auto off: back to your own last setting."""
        from .autogain import AutoGain
        gains = self._gains_list()
        self.gain_slider.setEnabled(not on)
        if on:
            self._autogain = AutoGain(gains, self._gain_index(getattr(self, "_auto_db", 28.0)))
            idx = self._autogain.idx
        else:
            if self._autogain:
                self._auto_db = gains[self._autogain.idx]
            self._autogain = None
            idx = min(self._manual_idx, len(gains) - 1)
        self._apply_gain_idx(idx)
        if log_it:
            log.info("RF gain: %s", f"Auto (starting at {gains[idx]:.1f} dB)" if on else f"manual {gains[idx]:.1f} dB")

    def _apply_gain_idx(self, idx):
        gains = self._gains_list()
        idx = max(0, min(int(idx), len(gains) - 1))
        self.gain_slider.blockSignals(True)
        self.gain_slider.setValue(idx)
        self.gain_slider.blockSignals(False)
        g = float(gains[idx])
        self.gain_lbl.setText(f"auto {g:.1f} dB" if self._autogain else f"{g:.1f} dB")
        self.meter.rf_gain = g
        self.engine.set_gain(g)

    def _gain_changed(self, *_):
        """You moved the slider (only possible with Auto off)."""
        if self._autogain:
            return
        self._manual_idx = self.gain_slider.value()
        self._apply_gain_idx(self._manual_idx)
        self._gain_log_timer.start()

    def _log_manual_gain(self):
        if not self._autogain:
            log.info("RF gain: manual %.1f dB", self._gains_list()[self._manual_idx])

    def _auto_gain_step(self, fr, now):
        """Called for every spectrum frame: let Auto react to clipping and peak level."""
        ag = self._autogain
        src = self.engine.source
        if ag is None or not isinstance(src, (RtlSdrSource, RtlTcpSource)):
            return
        new = ag.update(now, float(fr.get("clip", 0.0)), float(fr.get("peak", 0.0)))
        if new is not None:
            self._apply_gain_idx(new)
            log.info("Auto gain: %.1f dB (clipped %.2f%%, peak %.0f%%)", self._gains_list()[new],
                     fr.get("clip", 0.0) * 100, fr.get("peak", 0.0) * 100)

    def _at_gain_floor(self):
        if self._autogain:
            return self._autogain.clipping_at_floor
        return self.gain_slider.value() == 0

    def _lower_gain(self):
        """Hint-bar fix for overload (Auto off): about 10 dB less."""
        gains = self._gains_list()
        if self._autogain:
            return
        cur = gains[min(self.gain_slider.value(), len(gains) - 1)]
        idx = max([k for k in range(len(gains)) if gains[k] <= cur - 10] or [0])
        self.gain_slider.setValue(idx)              # -> _gain_changed
        self._ovl_t = -1e9                       # give the new gain a chance before warning again
        self.statusBar().showMessage(f"RF gain lowered to {gains[idx]:.1f} dB", 5000)

    def _vol_changed(self, v):
        self.engine.audio.volume = (v / 100.0) ** 2 * 1.5
        if hasattr(self, "hint_bar"):
            self._update_hint()

    def _sq_changed(self, v):
        self.av.squelch = int(v)
        self.engine.set_vfo_audio(self.av.id, squelch=float(v))
        self.sq_lbl.setText("Off" if v == 0 else f"{v} dB")

    def _db_changed(self, *_):
        lo, hi = self.db_min.value(), self.db_max.value()
        if hi - lo < 10:
            hi = lo + 10
        self.view.set_db_range(lo, hi)
        self._sync_level_bar()

    # ---------------------------------------------------------------- level bar (A2)
    def _build_level_bar(self):
        """Four slim sliders beside the spectrum, like SDR#'s zoom bar:
        Zoom (span), Range (dB from top to bottom), Offset (top of the scale), Contrast (waterfall)."""
        from PyQt6.QtWidgets import QFrame
        bar = QFrame()
        bar.setObjectName("levelbar")
        g = QGridLayout(bar)
        g.setContentsMargins(2, 4, 2, 4)
        g.setHorizontalSpacing(0)
        g.setVerticalSpacing(2)
        defs = [("zoom_sl", "Z", 0, 100, "Zoom: drag up to zoom in around the tuned frequency"),
                ("range_sl", "R", 20, 160, "Range: how many dB the spectrum shows, top to bottom"),
                ("offset_sl", "O", -100, 20, "Offset: the level at the top of the spectrum (dBFS)"),
                ("contrast_sl", "C", 0, 100, "Contrast: up = only stronger signals stand out on the waterfall")]
        for col, (attr, letter, lo, hi, tip) in enumerate(defs):
            sl = QSlider(Qt.Orientation.Vertical, minimum=lo, maximum=hi)
            sl.setToolTip(tip)
            sl.setFixedWidth(18)
            lb = QLabel(letter)
            lb.setToolTip(tip)
            lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lb.setObjectName("dim")
            g.addWidget(sl, 0, col, Qt.AlignmentFlag.AlignHCenter)
            g.addWidget(lb, 1, col)
            setattr(self, attr, sl)
        self.zoom_sl.valueChanged.connect(self._zoom_slider)
        self.range_sl.valueChanged.connect(self._range_offset_slider)
        self.offset_sl.valueChanged.connect(self._range_offset_slider)
        self.contrast_sl.valueChanged.connect(self.view.set_wf_contrast)
        self.contrast_sl.setValue(50)
        return bar

    def _zoom_slider(self, v):
        full = self.view.full_span()
        if not full or getattr(self, "_lb_sync", False):
            return
        span = full * (10e3 / full) ** (v / 100.0)
        self.view.zoom_to(span, self.vfo)

    def _range_offset_slider(self, *_):
        if getattr(self, "_lb_sync", False):
            return
        top, rng = self.offset_sl.value(), self.range_sl.value()
        self._lb_sync = True
        self.db_max.setValue(top)
        self.db_min.setValue(max(-160, top - rng))
        self._lb_sync = False
        self._db_changed()

    def _sync_level_bar(self):
        if not hasattr(self, "range_sl") or getattr(self, "_lb_sync", False):
            return
        self._lb_sync = True
        hi, lo = self.db_max.value(), self.db_min.value()
        self.offset_sl.setValue(hi)
        self.range_sl.setValue(max(20, hi - lo))
        full, span = self.view.full_span(), self.view.view_span()
        if full and span > 0:
            import math
            v = 100 * math.log(max(span, 10e3) / full) / math.log(10e3 / full) if full > 10e3 else 0
            self.zoom_sl.setValue(int(round(min(max(v, 0), 100))))
        self._lb_sync = False

    def _source_fields(self, t):
        vis = {
            "RTL-SDR (USB)": (True, False, False, False),
            "rtl_tcp (network)": (False, True, True, False),
            "IQ file": (False, False, False, True),
            "Simulator": (False, False, False, False),
        }.get(t, (False,) * 4)
        for w, on in zip(self._src_rows, vis):
            w.setEnabled(on)
        self._update_rate_hint()

    def _bias_clicked(self, on):
        if on and QMessageBox.warning(
                self, "Turn on the bias tee?",
                "The bias tee sends <b>4.5 V</b> up the antenna cable to power an LNA or active antenna.<br><br>"
                "Only turn it on if one is connected. With an ordinary antenna it does nothing useful, and "
                "an antenna or adapter that is a DC short (for example some loop or folded-dipole designs) "
                "could overload the dongle's bias-tee circuit.<br><br>"
                "Dongles without a bias tee (such as the Nooelec NESDR Mini) simply ignore this setting.",
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Ok:
            self.bias_cb.setChecked(False)
            return
        if self.engine.running and self.engine.source is not None:
            self.engine.source.set_bias_tee(on)
        self.statusBar().showMessage("Bias tee ON — antenna power supplied" if on else "Bias tee off", 4000)

    def _update_rate_hint(self):
        if not hasattr(self, "rate_hint"):
            return
        fs = self.rate_combo.currentData() or 0
        net = self.src_combo.currentText().startswith("rtl_tcp")
        if net and fs > 1_200_000:
            self.rate_hint.setText(f"⚠ Over a network {fs/1e6:.3g} Msps needs about {fs*16/1e6:.0f} Mbit/s non-stop. "
                                   "On Wi-Fi choose 1.024 Msps (about 16 Mbit/s) for smooth audio.")
            self.rate_hint.show()
        else:
            self.rate_hint.hide()

    # ================================================================ tuning
    def tune(self, f, from_scanner=False):
        f = float(max(MIN_FREQ, min(f, 1_766e6)))
        if not from_scanner and self.scanner.active:
            self._scan_toggle(False)
        self.vfo = f
        if self.auto_mode.isChecked() and not from_scanner:
            b = band_at(f)
            if b is not None and b is not self._band:
                self.bw[b.mode] = b.bw
                self.step[b.mode] = int(b.step)
                self.set_mode(b.mode)
            self._band = b
        self.engine.tune(f)
        self._update_tuning_ui()

    # ---------------------------------------------------------------- zoom
    def _build_zoom_bar(self):
        """Zoom (and Band) controls in the right-hand corner of the Spectrum / APRS Map tab row,
        where they never cover the spectrum, the station name or the song title."""
        from PyQt6.QtWidgets import QFrame
        bar = QFrame()
        bar.setObjectName("zoombar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(4, 2, 4, 2)
        h.setSpacing(3)
        zout = QPushButton("−")
        zout.setToolTip("Zoom out (Ctrl+−, or Ctrl+mouse wheel over the spectrum)")
        zout.clicked.connect(lambda: self._zoom_step(2.0))
        self.zoom_combo = QComboBox()
        self.zoom_combo.setToolTip("How much spectrum to show, centred on the VFO (Ctrl+0 = Full). "
                                   "200 kHz shows the whole FRS/GMRS 462 MHz group.")
        for label, span in (("Full", 0), ("1 MHz", 1e6), ("500 kHz", 500e3), ("200 kHz", 200e3),
                            ("100 kHz", 100e3), ("50 kHz", 50e3)):
            self.zoom_combo.addItem(label, span)
        self.zoom_combo.activated.connect(lambda i: self._zoom_preset(self.zoom_combo.itemData(i)))
        zin = QPushButton("+")
        zin.setToolTip("Zoom in on the VFO (Ctrl+=)")
        zin.clicked.connect(lambda: self._zoom_step(0.5))
        for b in (zout, zin):
            b.setFixedSize(24, 22)
        lab = QLabel("Zoom")
        lab.setObjectName("dim")
        blab = QLabel("Band")
        blab.setObjectName("dim")
        self.band_combo = QComboBox()
        self.band_combo.setToolTip("Jump to a band. Each band remembers the frequency, mode, bandwidth\n"
                                   "and step you last used there.\n"
                                   "HF bands (below 24 MHz) need a dongle with direct sampling, such as the\n"
                                   "RTL-SDR Blog V3, and an HF antenna (long wire).")
        self.band_combo.addItem("—", None)
        hf_done = False
        for b in BAND_SELECT:
            if not hf_done and b[0] not in HF_BAND_NAMES:
                self.band_combo.insertSeparator(self.band_combo.count())
                hf_done = True
            self.band_combo.addItem(b[0] + (" (HF)" if b[0] in HF_BAND_NAMES else ""), b[0])
        self.band_combo.activated.connect(lambda i: self.select_band(self.band_combo.itemData(i)))
        for x in (blab, self.band_combo):
            h.addWidget(x)
        h.addSpacing(12)
        for x in (lab, zout, self.zoom_combo, zin):
            h.addWidget(x)
        self.zoom_bar = bar
        self.main_tabs.setCornerWidget(bar, Qt.Corner.TopRightCorner)
        # only meaningful on the Spectrum page
        self.main_tabs.currentChanged.connect(lambda i: bar.setVisible(i == 0))

    def _zoom_preset(self, span):
        if not span:
            self.view.reset_zoom()
        else:
            self.view.zoom_to(span, self.vfo)
        self.s["zoom_span"] = float(span or 0)
        self._sync_zoom_combo()

    def _zoom_step(self, factor):
        full = self.view.full_span()
        span = self.view.view_span() * factor
        if full and span >= full * 0.98:
            return self._zoom_preset(0)
        self.view.zoom_to(span, self.vfo)
        self.s["zoom_span"] = float(self.view.view_span())
        self._sync_zoom_combo()

    def _zoom_changed(self):
        """Ctrl+wheel or a drag changed the zoom: show it in the box and remember it."""
        if self.view.center is None:
            return
        full, span = self.view.full_span(), self.view.view_span()
        if self._zoom_restored and full:
            self.s["zoom_span"] = 0.0 if span >= full * 0.98 else float(span)
        self._sync_zoom_combo()
        self._sync_level_bar()

    def _sync_zoom_combo(self):
        full, span = self.view.full_span(), self.view.view_span()
        if not full:
            return
        idx = 0 if span >= full * 0.98 else next(
            (i for i in range(1, self.zoom_combo.count()) if abs(self.zoom_combo.itemData(i) - span) < span * 0.05), -1)
        self.zoom_combo.blockSignals(True)
        if idx < 0:
            if self.zoom_combo.itemText(self.zoom_combo.count() - 1).startswith("Custom"):
                self.zoom_combo.removeItem(self.zoom_combo.count() - 1)
            self.zoom_combo.addItem(f"Custom ({span/1e3:.0f} kHz)", span)
            idx = self.zoom_combo.count() - 1
        self.zoom_combo.setCurrentIndex(idx)
        self.zoom_combo.blockSignals(False)

    def _snap(self, f):
        st = self.step[self.mode]
        return round(f / st) * st if st >= 1000 else f

    FINE_STEP = {"WFM": 1000, "NFM": 100, "AM": 100, "USB": 10, "LSB": 10, "CW": 10}

    def _knob_channel(self, clicks):
        st = self.step[self.mode]
        base = self._snap(self.vfo) if st >= 1000 else self.vfo
        # first click from an off-grid frequency lands on the nearest channel in that direction
        if base != self.vfo and (base - self.vfo) * clicks > 0:
            clicks -= 1 if clicks > 0 else -1
        self.tune(base + clicks * st)

    def _knob_fine(self, clicks):
        self.tune(self.vfo + clicks * self.FINE_STEP.get(self.mode, 100))

    def _update_knob_captions(self):
        if hasattr(self, "knob_ch"):
            self.knob_ch.set_caption(step_label(self.step[self.mode]))
            self.knob_fine.set_caption(step_label(self.FINE_STEP.get(self.mode, 100)))

    def _wheel_tune(self, d, mods):
        mult = 10 if mods & int(Qt.KeyboardModifier.ShiftModifier.value) else 1
        st = self.step[self.mode]
        self.tune(self._snap(self.vfo) + d * st * mult)

    def _goto(self):
        try:
            f = parse_freq(self.goto.text())
        except ValueError as e:
            self.statusBar().showMessage(str(e), 4000)
            return
        self.goto.clear()
        self.tune(f)

    def set_mode(self, m, user=False):
        self.mode = m
        self._apply_demod()
        self._update_tuning_ui()

    def _apply_demod(self):
        self.engine.set_demod(mode=self.mode, bw=self.bw[self.mode])
        lo, hi = MODE_DEFAULTS[self.mode]["limits"]
        self.bw_spin.blockSignals(True)
        self.bw_spin.setRange(lo / 1e3, hi / 1e3)
        self.bw_spin.setValue(self.bw[self.mode] / 1e3)
        self.bw_spin.blockSignals(False)
        i = self.step_combo.findData(self.step[self.mode])
        if i < 0:
            self.step_combo.addItem(step_label(self.step[self.mode]), self.step[self.mode])
            i = self.step_combo.count() - 1
        self.step_combo.blockSignals(True)
        self.step_combo.setCurrentIndex(i)
        self._update_knob_captions()
        self.step_combo.blockSignals(False)

    # ---------------------------------------------------------------- band selector
    def select_band(self, name):
        """Go to a band: last frequency/mode/bandwidth/step used there, or its defaults."""
        b = next((x for x in BAND_SELECT if x[0] == name), None)
        if b is None:
            return
        _, lo, hi, f0, mode, bw, step = b
        mem = self.s.get("band_memory", {}).get(name) or {}
        f = float(mem.get("freq", f0))
        if not lo <= f <= hi:
            f = f0
        mode = mem.get("mode", mode)
        if mode not in MODE_DEFAULTS:
            mode = b[4]
        self.tune(f)
        self.bw[mode] = float(mem.get("bw", bw))
        self.step[mode] = int(mem.get("step", step))
        self.set_mode(mode)
        self.statusBar().showMessage(
            f"{name}: {f/1e6:.4f} MHz {mode}" + ("  — HF needs a direct-sampling dongle (e.g. RTL-SDR Blog V3) "
                                                 "and an HF antenna" if hi <= HF_LIMIT else ""), 5000)

    def _track_band(self):
        """Remember where you are in the current band, and show that band in the selector."""
        if not hasattr(self, "band_combo"):
            return
        b = select_band_at(self.vfo)
        if b is not None:
            self.s.setdefault("band_memory", {})[b[0]] = dict(
                freq=self.vfo, mode=self.mode, bw=self.bw[self.mode], step=int(self.step[self.mode]))
        i = self.band_combo.findData(b[0]) if b else 0
        if i != self.band_combo.currentIndex():
            self.band_combo.blockSignals(True)
            self.band_combo.setCurrentIndex(max(i, 0))
            self.band_combo.blockSignals(False)

    def _bw_changed(self, v):
        self.bw[self.mode] = v * 1e3
        self.engine.set_demod(bw=v * 1e3)
        self._update_tuning_ui()

    def _step_changed(self):
        self.step[self.mode] = int(self.step_combo.currentData())
        self._update_knob_captions()
        self._track_band()

    def _update_tuning_ui(self):
        self.freq_disp.setValue(self.vfo)
        self.view.keep_visible(self.vfo)
        self._track_band()
        for b in self.mode_group.buttons():
            b.setChecked(b.text() == self.mode)
        self.view.set_vfos([dict(id=vu.id, freq=vu.freq, mode=vu.mode, bw=vu.bw[vu.mode],
                                 name=vu.name if len(self.vfo_list) > 1 else "", color=vu.color,
                                 active=vu is self.av) for vu in self.vfo_list.values()])
        self.rig.freq, self.rig.mode, self.rig.bw = self.vfo, self.mode, self.bw[self.mode]
        if hasattr(self, "vfo_table"):
            self._update_vfo_rows()
        self._update_fav_button()

    def _jump_bookmark(self, d):
        bms = sorted(self.bookmarks, key=lambda b: b.freq)
        if not bms:
            return
        if d > 0:
            nxt = next((b for b in bms if b.freq > self.vfo + 1), bms[0])
        else:
            nxt = next((b for b in reversed(bms) if b.freq < self.vfo - 1), bms[-1])
        self.tune_bookmark(nxt)

    def tune_bookmark(self, b):
        self.bw[b.mode] = b.bw
        self.mode = b.mode
        self._band = band_at(b.freq)
        self._apply_demod()
        self.tune(b.freq)
        if getattr(b, "squelch", None) is not None:
            self.sq_slider.setValue(int(b.squelch))
        if getattr(b, "tone", None) is not None:
            i = self.tone_combo.findData(b.tone) if b.tone else 0
            self.tone_combo.setCurrentIndex(max(i, 0))
        self.statusBar().showMessage(f"{b.name} — {fmt_freq(b.freq)} {b.mode}", 4000)

    def _spectrum_menu(self, f, gpos):
        m = QMenu(self)
        m.addAction(f"Tune to {f/1e6:.4f} MHz", lambda: self.tune(self._snap(f)))
        m.addAction("Bookmark this frequency…", lambda: self.bookmark_current(self._snap(f)))
        m.addAction("Add a VFO here", lambda: self.add_vfo(self._snap(f)))
        if len(self.vfo_list) > 1:
            m.addAction(f"Remove {self.av.name}", self.remove_active_vfo)
        m.addAction("Centre the display here", lambda: self.engine.set_center(f))
        m.addSeparator()
        m.addAction("Reset zoom", self.view.reset_zoom)
        m.exec(gpos)

    # ================================================================ frames
    def _frame_in(self, fr):
        # the scanner sees every frame, even when the display drops some to keep up, so a short
        # dwell on a busy or slow PC still gets enough looks at each window
        self.scanner.on_frame(fr)
        now = time.monotonic()
        if fr.get("overload"):
            clip = float(fr.get("clip", 0.0))
            self._ovl_clip = clip if now - self._ovl_t > 3.0 else 0.8 * self._ovl_clip + 0.2 * clip
            self._ovl_t = now
            if not self._ovl_active:
                self._ovl_active = True
                log.warning("overload: %.2f%% of samples clipped at %s, centre %.4f MHz",
                            clip * 100, self.gain_lbl.text(), fr.get("center", 0) / 1e6)
        elif self._ovl_active and now - self._ovl_t > 3.0:
            self._ovl_active = False
            log.info("overload cleared (%s)", self.gain_lbl.text())
        self._auto_gain_step(fr, now)
        if self._pending_frame is not None:
            self.frames_dropped = getattr(self, "frames_dropped", 0) + 1
        self._pending_frame = fr
        if not self._frame_timer.isActive():
            self._frame_timer.start()

    def _draw_pending_frame(self):
        fr, self._pending_frame = self._pending_frame, None
        if fr is not None:
            self._on_frame(fr)

    def _on_frame(self, fr):
        self.view.update_frame(fr)
        if not self._zoom_restored and self.view.center is not None:
            self._zoom_restored = True            # bring back the zoom from last time
            if self.s.get("zoom_span"):
                self.view.zoom_to(float(self.s["zoom_span"]), self.vfo)
            self._sync_zoom_combo()
        if not self.scanner.active and abs(fr["vfo"] - self.vfo) > 1 and self.engine.source is not None \
                and not self.engine.source.tunable:
            self.vfo = fr["vfo"]
            self._update_tuning_ui()
        self.meter.set(fr["level"], fr["snr"], self.sq_slider.value(), fr["vfo"])
        if self.show_audio.isChecked():
            self.audio_view.update_frame(fr.get("afft"), fr.get("tapfft"), fr["mode"], fr["bw"])
        self.history.add(time.time(), fr["vfo"], fr["level"], fr["snr"])
        tone = fr.get("ctcss")
        self.ctcss_lbl.setText(f"CTCSS {tone:.1f} Hz" if tone else ("no tone" if fr["mode"] == "NFM" else ""))
        self.led_sq.set(fr["sq_open"] and (self.sq_slider.value() > 0 or fr["snr"] > 6))
        self.led_st.set(fr["stereo"])
        rds = fr.get("rds")
        self.led_rds.set(bool(rds and rds.get("synced")))
        self.view.set_rds(rds)
        rec = fr["rec_audio"] is not None or fr["rec_iq"] is not None
        self.led_rec.set(rec)
        # SCAN light: steady while scanning, blinking while paused
        self.led_scan.set(self.scanner.active and (not self.scanner.paused or int(time.monotonic() * 2) % 2 == 0))
        if rec:
            parts = []
            if fr["rec_audio"] is not None:
                parts.append(f"audio {fr['rec_audio']:.0f}s")
            if fr["rec_iq"] is not None:
                part = fr.get("rec_iq_part", 1)
                parts.append(f"IQ {fr['rec_iq']:.0f}s · {fr.get('rec_iq_mb', 0):.0f} MB"
                             + (f" · file {part}" if part > 1 else ""))
            self.rec_info.setText("Recording: " + ", ".join(parts))
        if self.scanner.hit and self.hit_table.rowCount():
            h = self.scanner.hit
            self.hit_table.item(0, 4).setText(f"{h.peak_snr:.0f} dB")
            self.hit_table.item(0, 5).setText(f"{h.duration:.0f}s")
        now = time.monotonic()
        if now - self._last_frame_t > 0.5:
            self._last_frame_t = now
            self._update_hint(fr)
            inb = {v["id"]: v["inband"] for v in fr.get("vfos", [])}
            if inb != getattr(self, "_inband", None):
                self._inband = inb
                self._update_vfo_rows()
            src = self.engine.source
            self.stat_lbl.setText(
                f"{src.name if src else ''} · {fr['fs']/1e6:.3f} Msps · centre {fr['center']/1e6:.4f} MHz · "
                f"DSP {fr['load']*100:.0f}% · audio buffer {fr['latency']:.0f} ms"
                + (f" · {fr['src_status']}" if fr.get("src_status") else "")
                + (f" · dropped {fr['dropped']}" if fr["dropped"] else "")
                + (f" · ⚠ OVERLOAD {fr.get('clip', 0) * 100:.1f}%" if fr.get("overload") else "")
                + ("" if self.engine.audio.available else " · ⚠ no audio output (Radio tab)"))

    # ================================================================ bookmarks
    def _refresh_bookmarks(self):
        flt = self.bm_filter.text().lower().strip() if hasattr(self, "bm_filter") else ""
        self.bm_tree.clear()
        groups = {}
        for b in sorted(self.bookmarks, key=store.bookmark_sort_key):
            if flt and flt not in b.name.lower() and flt not in b.group.lower() and flt not in f"{b.freq/1e6:.4f}":
                continue
            if getattr(self, "bm_fav_only", None) is not None and self.bm_fav_only.isChecked() \
                    and b.group != self.FAV_GROUP:
                continue
            g = groups.get(b.group)
            if g is None:
                g = QTreeWidgetItem([b.group])
                g.setFirstColumnSpanned(False)
                f = g.font(0)
                f.setBold(True)
                g.setFont(0, f)
                self.bm_tree.addTopLevelItem(g)
                groups[b.group] = g
            it = QTreeWidgetItem([b.name, f"{b.freq/1e6:.4f}", b.mode, f"{b.bw/1e3:g}k"])
            it.setData(0, Qt.ItemDataRole.UserRole, b)
            if b.notes:
                it.setToolTip(0, b.notes)
            g.addChild(it)
        self.bm_tree.expandAll()
        for i in range(1, 4):
            self.bm_tree.resizeColumnToContents(i)
        if hasattr(self, "scan_groups"):
            checked = {self.scan_groups.item(i).text() for i in range(self.scan_groups.count())
                       if self.scan_groups.item(i).checkState() == Qt.CheckState.Checked}
            self.scan_groups.clear()
            for gname in sorted({b.group for b in self.bookmarks}):
                it = QListWidgetItem(gname)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked if gname in checked else Qt.CheckState.Unchecked)
                self.scan_groups.addItem(it)
        self.view.set_bookmarks(self.bookmarks)

    def _selected_bm(self):
        it = self.bm_tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def _bm_activate(self, it, col):
        b = it.data(0, Qt.ItemDataRole.UserRole)
        if b:
            self.tune_bookmark(b)

    def _bm_menu(self, pos):
        b = self._selected_bm()
        if not b:
            return
        m = QMenu(self)
        m.addAction("Tune", lambda: self.tune_bookmark(b))
        m.addAction("Edit…", self._bm_edit)
        m.addAction("Delete", self._bm_delete)
        m.exec(self.bm_tree.viewport().mapToGlobal(pos))

    def bookmark_current(self, f=None):
        f = self.vfo if f is None or f is False else f
        b = band_at(f)
        bm = store.Bookmark(f"{f/1e6:.4f} MHz", f, self.mode, self.bw[self.mode], b.name if b else "General",
                            squelch=self.av.squelch, tone=self.av.tone or 0.0)
        dlg = BookmarkDialog(self, bm, [x.group for x in self.bookmarks])
        if dlg.exec():
            try:
                self.bookmarks.append(dlg.result_bookmark())
            except ValueError as e:
                QMessageBox.warning(self, "Bookmark", str(e))
                return
            self._refresh_bookmarks()
            store.save_bookmarks(self.bookmarks)

    def _bm_edit(self):
        b = self._selected_bm()
        if not b:
            return
        dlg = BookmarkDialog(self, b, [x.group for x in self.bookmarks])
        if dlg.exec():
            try:
                nb = dlg.result_bookmark()
            except ValueError as e:
                QMessageBox.warning(self, "Bookmark", str(e))
                return
            self.bookmarks[self.bookmarks.index(b)] = nb
            self._refresh_bookmarks()
            store.save_bookmarks(self.bookmarks)

    def _bm_delete(self):
        b = self._selected_bm()
        if b and QMessageBox.question(self, "Delete bookmark", f"Delete '{b.name}'?") == QMessageBox.StandardButton.Yes:
            self.bookmarks.remove(b)
            self._refresh_bookmarks()
            store.save_bookmarks(self.bookmarks)

    def _bm_import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import bookmarks", "",
            "All supported (*.json *.csv *.xml);;SDR# frequencies.xml (*.xml);;"
            "Gqrx bookmarks.csv (*.csv);;SDR++ frequency_manager_config.json (*.json);;Skywave JSON (*.json)")
        if not path:
            return
        try:
            new = import_any(path, parse_freq)
        except Exception as e:
            QMessageBox.warning(self, "Import failed", str(e))
            return
        self.bookmarks.extend(new)
        self._refresh_bookmarks()
        store.save_bookmarks(self.bookmarks)
        self.statusBar().showMessage(f"Imported {len(new)} bookmarks from {os.path.basename(path)}", 5000)

    def _bm_export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export bookmarks", "skywave_bookmarks.json", "JSON (*.json)")
        if path:
            store.save_bookmarks(self.bookmarks, path)

    # ================================================================ scanner
    def _scan_preset(self, i):
        p = self.scan_preset.itemData(i)
        if not p:
            return
        _, a, b, st, mode, bw = p
        self.scan_start.setValue(a / 1e6)
        self.scan_stop.setValue(b / 1e6)
        self.scan_step.setValue(st / 1e3)
        self.scan_mode.setCurrentText(mode)
        self.scan_bw.setValue(bw / 1e3)
        self.scan_range_rb.setChecked(True)
        if self.scanner.active:
            # switch straight to the new range: no need to Stop first
            self._scan_toggle(False)
            self._scan_toggle(True)
        else:
            # go there now, so you can listen before you start scanning
            self.tune(a)
            self.bw[mode] = bw
            self.step[mode] = int(st)
            self.set_mode(mode)

    def _scan_channels(self):
        if self.scan_range_rb.isChecked():
            a, b = sorted((self.scan_start.value() * 1e6, self.scan_stop.value() * 1e6))
            chans = Scanner.range_channels(a, b, self.scan_step.value() * 1e3, self.scan_mode.currentText(),
                                           self.scan_bw.value() * 1e3)
            for c in chans:
                c.label = self._label_for(c.freq)
            return chans
        groups = {self.scan_groups.item(i).text() for i in range(self.scan_groups.count())
                  if self.scan_groups.item(i).checkState() == Qt.CheckState.Checked}
        return [Channel(b.freq, b.mode, b.bw, b.name) for b in self.bookmarks if b.group in groups]

    def _label_for(self, f):
        near = [b for b in self.bookmarks if abs(b.freq - f) < 3e3]
        if near:
            return near[0].name
        b = band_at(f)
        return b.name if b else ""

    def _scan_toggle(self, on=None):
        if on is None:
            on = not self.scanner.active
        if not on:
            if self.scanner.active:
                self.scanner.stop()
            self._update_scan_btn()
            return
        if not self.engine.running:
            self.start_radio()
            if not self.engine.running:
                self.scan_btn.setChecked(False)
                return
        if self.engine.source and self.engine.source is not None \
                and not self.engine.source.tunable:
            live = getattr(self, "_live_source", None) or "RTL-SDR (USB)"
            r = QMessageBox.question(
                self, "Scanner",
                "Skywave is playing back an IQ recording. A recording can't be retuned, so it can't be "
                f"scanned.\n\nSwitch back to the radio ({live}) and start scanning?")
            self.scan_btn.setChecked(False)
            if r == QMessageBox.StandardButton.Yes:
                self.back_to_radio()
                if self.engine.running and self.engine.source is not None and self.engine.source.tunable:
                    self._scan_toggle(True)
            return
        chans = self._scan_channels()
        if not chans:
            QMessageBox.information(self, "Scanner", "Nothing to scan — pick a range or tick some bookmark groups.")
            self.scan_btn.setChecked(False)
            return
        if len(chans) > 20000:
            QMessageBox.information(self, "Scanner", "That's over 20,000 channels — use a bigger step.")
            self.scan_btn.setChecked(False)
            return
        self.scanner.threshold = self.scan_thr.value()
        self.scanner.passband_ratio = self.scan_ratio.value() / 100
        self.scanner.dwell = self.scan_dwell.value() / 1000
        self.scanner.hang = self.scan_hang.value()
        if self.scan_tune_step.isChecked() and self.scan_range_rb.isChecked():
            m = self.scan_mode.currentText()
            self.step[m] = int(round(self.scan_step.value() * 1e3))
        self.scanner.start(chans, self.engine.fs)
        self._update_scan_btn()

    def _scan_button(self):
        """F5 / Scan button: start → pause → resume → pause …  (Stop or Shift+F5 ends the scan)."""
        if not self.scanner.active:
            self._scan_toggle(True)
        else:
            self.scanner.toggle_hold()
            self._update_scan_btn()

    def _scan_skip(self):
        if self.scanner.active:
            self.scanner.skip()
            self._update_scan_btn()

    def _update_scan_btn(self):
        active, paused = self.scanner.active, self.scanner.paused
        self.scan_btn.setChecked(active)
        self.scan_btn.setText("▶ Resume  (F5)" if paused else "⏸ Pause  (F5)" if active else "▶ Scan  (F5)")
        self.scan_stop_btn.setEnabled(active)

    def _scan_tune(self, f, mode, bw, center):
        self.vfo = f
        self.mode = mode
        self.bw[mode] = bw
        self._apply_demod()
        self.engine.tune(f, center=center)
        self._update_tuning_ui()

    def _hit_start(self, h):
        self.hits.insert(0, h)
        self.hit_table.insertRow(0)
        vals = [time.strftime("%H:%M:%S", time.localtime(h.start)), f"{h.freq/1e6:.4f}", h.label, h.mode,
                f"{h.peak_snr:.0f} dB", "0s"]
        for c, v in enumerate(vals):
            self.hit_table.setItem(0, c, QTableWidgetItem(v))
        if self.hit_table.rowCount() > 2000:
            self.hit_table.removeRow(self.hit_table.rowCount() - 1)
        if self.scan_autorec.isChecked() and not self._manual_rec:
            os.makedirs(self.rec_dir.text(), exist_ok=True)
            h.recording = audio_filename(self.rec_dir.text(), h.freq, h.mode, tag="SCAN")
            self.engine.start_audio_rec(h.recording)

    def _hit_end(self, h):
        try:
            row = self.hits.index(h)
            self.hit_table.item(row, 5).setText(f"{h.duration:.0f}s")
            self.hit_table.item(row, 4).setText(f"{h.peak_snr:.0f} dB")
        except (ValueError, AttributeError):
            pass
        if h.recording and not self._manual_rec:
            self.engine.stop_audio_rec(self.recFinished.emit)
        try:
            os.makedirs(store.HOME, exist_ok=True)
            new = not os.path.exists(ACTIVITY_LOG)
            with open(ACTIVITY_LOG, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["start", "freq_mhz", "label", "mode", "peak_snr_db", "duration_s", "recording"])
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(h.start)), f"{h.freq/1e6:.5f}",
                            h.label, h.mode, f"{h.peak_snr:.1f}", f"{h.duration:.1f}", h.recording or ""])
        except OSError:
            pass

    def _hit_activate(self, row, col):
        h = self.hits[row]
        self._scan_toggle(False)
        self.mode = h.mode
        self._apply_demod()
        self.tune(h.freq)

    def _lockout(self):
        f = self.scanner.lockout_current()
        self._update_scan_btn()                 # locking out also resumes a paused scan
        if f:
            self.unlock_btn.setText(f"Clear lockouts ({len(self.scanner.lockouts)})")
            self.statusBar().showMessage(f"Locked out {f/1e6:.4f} MHz", 3000)

    def _clear_lockouts(self):
        self.scanner.lockouts.clear()
        self.unlock_btn.setText("Clear lockouts")

    def _export_hits(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export activity", "skywave_activity.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["start", "freq_mhz", "label", "mode", "peak_snr_db", "duration_s", "recording"])
            for h in reversed(self.hits):
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(h.start)), f"{h.freq/1e6:.5f}",
                            h.label, h.mode, f"{h.peak_snr:.1f}", f"{h.duration:.1f}", h.recording or ""])

    # ================================================================ per-VFO DSP
    def _vfo_dsp(self, **kw):
        if getattr(self, "_syncing", False):
            return
        vu = self.av
        if "agc" in kw:
            vu.agc = kw["agc"]
            self.engine.set_rx_opts(vu.id, agc=vu.agc)
        if "nr" in kw:
            vu.nr = kw["nr"]
            self.engine.set_rx_opts(vu.id, nr=vu.nr)
        if "anf" in kw:
            vu.anf = kw["anf"]
            self.engine.set_rx_opts(vu.id, anf=vu.anf)
        if "tone" in kw:
            vu.tone = kw["tone"]
            self.engine.set_rx_opts(vu.id, tone_sql=vu.tone)
        if "decoder" in kw:
            vu.decoder = kw["decoder"]
            self.engine.set_decoder(vu.id, vu.decoder)
            if vu.decoder != "None" and self.mode != "NFM":
                # every decoder works on FM audio: switch so it isn't silently idle
                self.set_mode("NFM", user=True)
                self.statusBar().showMessage(f"{vu.decoder.split(' (')[0]} decoder: switched to NFM", 6000)
            self._update_hint()

    def _apply_vfo_dsp(self, vu):
        self.engine.set_rx_opts(vu.id, agc=vu.agc, nr=vu.nr, anf=vu.anf, tone_sql=vu.tone)
        self.engine.set_decoder(vu.id, vu.decoder)

    def _sync_dsp_controls(self):
        vu = self.av
        self._syncing = True
        try:
            self.agc_combo.setCurrentText(vu.agc)
            self.nr_combo.setCurrentText(vu.nr)
            self.anf_cb.setChecked(vu.anf)
            i = self.tone_combo.findData(vu.tone) if vu.tone else 0
            self.tone_combo.setCurrentIndex(max(i, 0))
            self.dec_combo.setCurrentText(vu.decoder)
        finally:
            self._syncing = False

    # ================================================================ decoders
    def _on_packet(self, vid, pkt):
        if pkt.get("type") == "same":
            return self._on_same(vid, pkt)
        if pkt.get("type") == "dstar":
            return self._on_dstar(vid, pkt)
        self.packets.insert(0, pkt)
        t = self.pkt_table
        t.insertRow(0)
        vals = [time.strftime("%H:%M:%S", time.localtime(pkt["time"])), pkt["src"],
                pkt["dest"] + "".join("," + p for p in pkt["path"]), pkt.get("type", ""),
                "" if pkt.get("lat") is None else f"{pkt['lat']:.4f}",
                "" if pkt.get("lon") is None else f"{pkt['lon']:.4f}", pkt.get("comment") or pkt["info"]]
        for c, val in enumerate(vals):
            it = QTableWidgetItem(val)
            it.setToolTip(pkt["tnc2"])
            t.setItem(0, c, it)
        self._mark_mine(t, 0, pkt["src"])
        if t.rowCount() > 5000:
            t.removeRow(t.rowCount() - 1)
            self.packets.pop()
        self.pkt_count.setText(f"{len(self.packets)} packets")
        vu = self.vfo_list.get(vid)
        self.aprs.update(pkt)
        if not self._map_soon.isActive():
            self._map_soon.start()
        desc = pkt.get("symbol_name") or pkt.get("type", "")
        if pkt.get("lat") is not None:
            desc += f" at {pkt['lat']:.4f}, {pkt['lon']:.4f}"
        desc += (" — " + pkt["comment"][:50]) if pkt.get("comment") else ""
        via = "D-PRS" if pkt.get("via") == "D-PRS" else "APRS"
        self.statusBar().showMessage(f"{via} {pkt.get('name') or pkt['src']}: {desc}" + (f"  ({vu.name})" if vu else ""), 5000)
        try:
            log_path = os.path.join(store.HOME, "packets.log")
            if os.path.exists(log_path) and os.path.getsize(log_path) > 5_000_000:
                os.replace(log_path, log_path + ".1")   # keep one old 5 MB file
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + pkt["tnc2"] + "\n")
        except OSError:
            pass

    def _pkt_show_on_map(self, row, col):
        p = self.packets[row]
        if not self.show_station(p.get("name") or p["src"]):
            self.statusBar().showMessage(f"{p['src']} hasn't sent a position yet", 4000)

    def _export_packets(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export packets", "skywave_packets.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["time", "freq_mhz", "from", "to", "path", "type", "lat", "lon", "info"])
            for p in reversed(self.packets):
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p["time"])), f"{p.get('freq', 0)/1e6:.4f}",
                            p["src"], p["dest"], ",".join(p["path"]), p.get("type", ""), p.get("lat") or "",
                            p.get("lon") or "", p["info"]])

    # ================================================================ panels / meter
    def _bottom_panels(self, *_):
        a, h = self.show_audio.isChecked(), self.show_hist.isChecked()
        self.audio_view.setVisible(a)
        self.history.setVisible(h)
        self.bottom.setVisible(a or h)

    def _history_log(self, on):
        if on:
            path, _ = QFileDialog.getSaveFileName(self, "Log signal history to", os.path.join(
                self.rec_dir.text(), f"signal_history_{time.strftime('%Y%m%d_%H%M%S')}.csv"), "CSV (*.csv)")
            if not path:
                self.history.log_btn.setChecked(False)
                return
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            self.history.start_log(path)
            self.statusBar().showMessage(f"Logging signal history to {path}", 5000)
        else:
            self.history.stop_log()

    def _history_export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export signal history", "signal_history.csv", "CSV (*.csv)")
        if path:
            self.history.export(path)

    def _calibrate_meter(self):
        from PyQt6.QtWidgets import QInputDialog
        cur = self.meter.level
        val, ok = QInputDialog.getDouble(
            self, "Calibrate S-meter",
            f"The tuned signal currently reads {cur:.1f} dBFS.\n"
            "Enter its true level in dBm (e.g. from a signal generator).\n"
            "Use manual RF gain for best accuracy; the calibration then follows gain changes.",
            self.meter.dbm(), -160, 20, 1)
        if ok:
            self.meter.cal_k = val - cur + self.meter.rf_gain
            self.meter_mode.setCurrentIndex(1)

    def _bug_report(self):
        from .bugreport import BugReportDialog
        BugReportDialog(self).exec()

    def _tick_clock(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.utc_lbl.setText(now.strftime("%H:%M:%S UTC"))
        self.utc_lbl.setToolTip(now.strftime("%a %d %b %Y (UTC)") + "\nLocal: "
                                + now.astimezone().strftime("%a %d %b %H:%M:%S %Z"))

    def _about(self):
        QMessageBox.about(self, "About Skywave SDR",
                          f"<b>Skywave SDR {__version__}</b><br>RTL-SDR receiver for Windows and Linux.<br><br>"
                          f"Settings &amp; logs: {store.HOME}<br>Python {sys.version.split()[0]}")

    # ================================================================ streaming / time-shift
    def _fill_audio_devices(self, keep=None):
        self.audio_dev.blockSignals(True)
        self.audio_dev.clear()
        self.audio_dev.addItem("System default", None)
        for label, idx in list_output_devices():
            self.audio_dev.addItem(label, label)
        if keep:
            i = self.audio_dev.findData(keep)
            self.audio_dev.setCurrentIndex(i if i >= 0 else 0)
        self.audio_dev.blockSignals(False)

    def _device_index(self, label):
        for lbl, idx in list_output_devices():
            if lbl == label:
                return idx
        return None

    def _audio_dev_changed(self, *_):
        label = self.audio_dev.currentData()
        ok = self.engine.audio.open(self._device_index(label) if label else None)
        self._audio_tick()
        if not ok:
            self.statusBar().showMessage("Couldn't open that audio device — see Radio tab", 6000)

    def _audio_refresh(self):
        label = self.audio_dev.currentData()
        self._fill_audio_devices(keep=label)
        self._audio_dev_changed()

    def _audio_tick(self):
        a = self.engine.audio
        a.check()
        self.audio_status.setText(a.status_text())

    def _udp_toggle(self, on):
        if on:
            self.engine.set_udp(self.udp_host.text().strip() or "127.0.0.1", self.udp_port.value(),
                                self.udp_stereo.isChecked())
            self.udp_btn.setText(f"Streaming to {self.udp_host.text()}:{self.udp_port.value()}")
        else:
            self.engine.set_udp(None)
            self.udp_btn.setText("Start streaming")

    def save_timeshift(self, seconds):
        ts = self.engine.timeshift
        if ts.seconds <= 0 or ts.filled == 0:
            self.statusBar().showMessage("Time-shift buffer is empty (or turned off in the Record tab)", 4000)
            return
        os.makedirs(self.rec_dir.text(), exist_ok=True)
        path = audio_filename(self.rec_dir.text(), self.vfo, self.mode, tag="REPLAY")
        res = self.engine.save_timeshift(path, seconds)
        self._add_recording(res)
        self.statusBar().showMessage(f"Saved last {res[1]:.0f} s → {os.path.basename(path)}", 5000)

    # ================================================================ scheduler
    def _sched_refresh(self):
        t = self.sched_table
        now = dt.datetime.now()
        t.setRowCount(len(self.schedule))
        nxt = []
        for r, e in enumerate(self.schedule):
            n = e.next_run(now)
            if n:
                nxt.append((n, e))
            vals = [e.name + ("" if e.enabled else " (off)"), n.strftime("%a %m-%d %H:%M") if n else "—",
                    f"{e.minutes:g}", f"{e.freq/1e6:.4f}", e.repeat]
            for c, val in enumerate(vals):
                t.setItem(r, c, QTableWidgetItem(val))
        if self._sched_run:
            e, end = self._sched_run
            self.sched_status.setText(f"● Recording “{e.name}” until {end:%H:%M:%S}")
        elif nxt:
            n, e = min(nxt, key=lambda x: x[0])
            self.sched_status.setText(f"Next: “{e.name}” {n:%a %H:%M} on {e.freq/1e6:.4f} MHz. "
                                      "Leave Skywave running (and the PC awake).")
        else:
            self.sched_status.setText("No scheduled recordings")

    def _sched_add(self):
        start = (dt.datetime.now() + dt.timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
        e = ScheduleEntry(f"{self.vfo/1e6:.4f} MHz", start, 15, self.vfo, self.mode, self.bw[self.mode])
        dlg = ScheduleDialog(self, e)
        if dlg.exec():
            try:
                self.schedule.append(dlg.entry())
            except ValueError as ex:
                QMessageBox.warning(self, "Scheduler", str(ex))
            self._sched_refresh()

    def _sched_edit(self):
        r = self.sched_table.currentRow()
        if r < 0:
            return
        dlg = ScheduleDialog(self, self.schedule[r])
        if dlg.exec():
            try:
                ne = dlg.entry()
            except ValueError as ex:
                QMessageBox.warning(self, "Scheduler", str(ex))
                return
            ne.last_run = self.schedule[r].last_run
            self.schedule[r] = ne
            self._sched_refresh()

    def _sched_delete(self):
        r = self.sched_table.currentRow()
        if r >= 0:
            del self.schedule[r]
            self._sched_refresh()

    def _sched_tick(self):
        now = dt.datetime.now()
        if self._sched_run:
            e, end = self._sched_run
            if now >= end:
                log.info("schedule: finished %s", e.name)
                if e.audio:
                    self.rec_audio_btn.setChecked(False)
                    self._rec_audio(False)
                if e.iq:
                    self.rec_iq_btn.setChecked(False)
                    self._rec_iq(False)
                self._sched_run = None
                self._sched_refresh()
            return
        for e in self.schedule:
            if e.due(now):
                occ = e.occurrence(now)
                e.last_run = occ.strftime("%Y-%m-%d %H:%M")
                log.info("schedule: starting %s", e.name)
                if not self.engine.running:
                    self.start_radio()
                    if not self.engine.running:
                        log.error("schedule: radio would not start")
                        return
                if self.scanner.active:
                    self._scan_toggle(False)
                self.tune_bookmark(store.Bookmark(e.name, e.freq, e.mode, e.bw))
                if e.audio and not self.rec_audio_btn.isChecked():
                    self.rec_audio_btn.setChecked(True)
                    self._rec_audio(True)
                if e.iq and not self.rec_iq_btn.isChecked():
                    self.rec_iq_btn.setChecked(True)
                    self._rec_iq(True)
                self._sched_run = (e, occ + dt.timedelta(minutes=e.minutes))
                self._sched_refresh()
                store.save_settings(self._collect_settings())
                break
        if now.second == 0:
            self._sched_refresh()

    # ================================================================ recording
    def _choose_rec_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Recordings folder", self.rec_dir.text())
        if d:
            self.rec_dir.setText(d)

    def _rec_audio(self, on):
        if on:
            if not self.engine.running:
                self.rec_audio_btn.setChecked(False)
                return
            os.makedirs(self.rec_dir.text(), exist_ok=True)
            self._manual_rec = True
            self.engine.start_audio_rec(audio_filename(self.rec_dir.text(), self.vfo, self.mode))
        else:
            self._manual_rec = False
            self.engine.stop_audio_rec(self.recFinished.emit)
            self.rec_info.setText("")

    def _rec_iq(self, on):
        if on:
            if not self.engine.running:
                self.rec_iq_btn.setChecked(False)
                return
            os.makedirs(self.rec_dir.text(), exist_ok=True)
            self.engine.start_iq_rec(iq_filename(self.rec_dir.text(), self.engine.center, self.engine.fs),
                                     bits=self.iq_bits.currentData())
        else:
            self.engine.stop_iq_rec(self.recFinished.emit)
            self.rec_info.setText("")

    def _add_recording(self, res):
        path, secs = res
        it = QListWidgetItem(f"{os.path.basename(path)}  ({secs:.0f}s)")
        it.setData(Qt.ItemDataRole.UserRole, path)
        self.rec_list.insertItem(0, it)

    # ---------------------------------------------------------------- playback
    def _play_clicked(self):
        it = self.rec_list.currentItem()
        self._play_recording(it.data(Qt.ItemDataRole.UserRole) if it else None)

    def _play_recording(self, path=None):
        """Audio recordings play through the speakers; IQ recordings become the radio's source."""
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Play a recording", self.rec_dir.text(), "WAV (*.wav)")
            if not path:
                return
        if not os.path.exists(path):
            QMessageBox.warning(self, "Play", f"File not found:\n{path}")
            return
        name = os.path.basename(path)
        if is_audio_recording(path):
            return self._play_audio(path)
        info = wav_info(path)
        if info is None:
            QMessageBox.warning(self, "Play", "That file can't be read as a WAV recording.")
            return
        fs, ch = info
        if ch != 2:
            return self._play_audio(path)
        if fs <= 48_000 and not name.upper().startswith("IQ_"):
            box = QMessageBox(self)
            box.setWindowTitle("Play")
            box.setText(f"“{name}” is a 2-channel file at only {fs:,} samples per second.\n\n"
                        "That's usually an audio (sound) recording. Some sound-card radios do save IQ at "
                        "this rate, though.")
            snd = box.addButton("Play as sound", QMessageBox.ButtonRole.AcceptRole)
            iqb = box.addButton("Tune it as IQ", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is snd:
                return self._play_audio(path)
            if box.clickedButton() is not iqb:
                return
        self._play_iq(path)

    def _play_audio(self, path):
        if not hasattr(self, "player"):
            self.player = WavPlayer()
            self._play_timer = QTimer(self, interval=250, timeout=self._play_tick)
        if not self.player.play(path, self.engine.audio.device):
            r = QMessageBox.question(self, "Play",
                                     f"Skywave couldn't play it ({self.player.error}).\n\n"
                                     "Open it in your media player instead?")
            if r == QMessageBox.StandardButton.Yes:
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            return
        self.play_stop_btn.setEnabled(True)
        self._play_timer.start()
        self._play_tick()

    def _play_tick(self):
        p = self.player
        if not p.playing:
            self._stop_playback()
            return
        fmt = lambda t: f"{int(t // 60)}:{int(t % 60):02d}"
        self.play_info.setText(f"▶ {os.path.basename(p.path)}   {fmt(p.position)} / {fmt(p.duration)}")

    def _stop_playback(self):
        if hasattr(self, "player"):
            self.player.stop()
            self._play_timer.stop()
        self.play_info.setText("")
        self.play_stop_btn.setEnabled(False)

    def _play_iq(self, path):
        self.iq_path.setText(path)
        self.src_combo.setCurrentText("IQ file")
        self.restart_radio()
        if self.engine.running:
            self.statusBar().showMessage("Playing an IQ recording — tune around inside it. "
                                         "“Back to radio” returns to your dongle.", 8000)
        self._update_hint()

    def _play_selected_iq(self):        # kept for older scripts/tests
        it = self.rec_list.currentItem()
        self._play_recording(it.data(Qt.ItemDataRole.UserRole) if it else None)

    def back_to_radio(self):
        """Leave IQ-file playback and start the live source again."""
        live = getattr(self, "_live_source", None) or "RTL-SDR (USB)"
        if live == "IQ file":
            live = "RTL-SDR (USB)"
        self.src_combo.setCurrentText(live)
        self.restart_radio()
        self._update_hint()

    def _choose_iq(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open IQ recording", self.rec_dir.text(), "WAV (*.wav)")
        if path:
            self.iq_path.setText(path)


class ScheduleDialog(QDialog):
    def __init__(self, parent, e: ScheduleEntry):
        super().__init__(parent)
        self.setWindowTitle("Scheduled recording")
        f = QFormLayout(self)
        from PyQt6.QtWidgets import QDateTimeEdit
        from PyQt6.QtCore import QDateTime
        self.name = QLineEdit(e.name)
        self.start = QDateTimeEdit(QDateTime.fromString(e.start, "yyyy-MM-dd HH:mm"))
        self.start.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.start.setCalendarPopup(True)
        self.minutes = QDoubleSpinBox(decimals=1, minimum=0.5, maximum=24 * 60, suffix=" min", value=e.minutes)
        self.freq = QLineEdit(f"{e.freq/1e6:.6f}")
        self.mode = QComboBox()
        self.mode.addItems(MODES)
        self.mode.setCurrentText(e.mode)
        self.bw = QDoubleSpinBox(decimals=2, minimum=0.1, maximum=250, suffix=" kHz", value=e.bw / 1e3)
        self.audio = QCheckBox("Record audio")
        self.audio.setChecked(e.audio)
        self.iq = QCheckBox("Record raw IQ")
        self.iq.setChecked(e.iq)
        self.repeat = QComboBox()
        self.repeat.addItems(REPEATS)
        self.repeat.setCurrentText(e.repeat)
        self.enabled = QCheckBox("Enabled")
        self.enabled.setChecked(e.enabled)
        for lbl, w in (("Name", self.name), ("Start", self.start), ("Duration", self.minutes),
                       ("Frequency (MHz)", self.freq), ("Mode", self.mode), ("Bandwidth", self.bw),
                       ("Repeat", self.repeat)):
            f.addRow(lbl, w)
        f.addRow(self.audio)
        f.addRow(self.iq)
        f.addRow(self.enabled)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def entry(self):
        return ScheduleEntry(self.name.text().strip() or "Recording", self.start.dateTime().toString("yyyy-MM-dd HH:mm"),
                             self.minutes.value(), parse_freq(self.freq.text()), self.mode.currentText(),
                             self.bw.value() * 1e3, self.audio.isChecked(), self.iq.isChecked(),
                             self.repeat.currentText(), self.enabled.isChecked())


STYLE = """
QWidget { background: #0f151b; color: #d5e1ea; font-size: 10pt; }
QLabel#dim { color: #7f93a3; }
QLabel#utc { color: #9fd3ff; font-family: monospace; padding: 0 6px; }
QGroupBox { border: 1px solid #22303c; border-radius: 6px; margin-top: 10px; padding-top: 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; color: #8fb3c9; }
QPushButton { background: #18222b; border: 1px solid #2a3a46; border-radius: 5px; padding: 5px 9px; }
QPushButton:hover { border-color: #3f5a6c; }
QPushButton:checked { background: #1d4a3a; border-color: #2f8f6a; color: #eafff5; }
QPushButton#mode { padding: 5px 1px; }
QFrame#zoombar { background: transparent; border: none; }
QFrame#levelbar { background: #0b1015; border: 1px solid #1c2730; border-radius: 4px; }
QFrame#hintbar { background: #11425e; border: 1px solid #3b9bd1; border-radius: 4px; }
QFrame#hintbar[warn="true"] { background: #5a3a08; border-color: #e0a030; }
QFrame#hintbar QLabel { color: #ffffff; font-weight: bold; background: transparent; }
QPushButton#mute:checked { background: #7a1010; border-color: #ff5a5a; color: #ffffff; font-weight: bold; }
QFrame#alertbanner { background: #7a1010; border: 1px solid #ff5a5a; border-radius: 4px; }
QFrame#alertbanner[test="true"] { background: #11425e; border-color: #3b9bd1; }
QFrame#alertbanner QLabel { color: #ffffff; font-weight: bold; }
QFrame#zoombar QPushButton { padding: 0px; font-weight: bold; }
QPushButton#fav { font-size: 15pt; padding: 0px; color: #8aa2b4; }
QPushButton#fav:checked { color: #ffcc33; background: #2a2a12; border-color: #8a7a22; }
QPushButton#mode:checked { background: #11425e; border-color: #3b9bd1; }
QPushButton#rec:checked { background: #5a1c1c; border-color: #d04545; }
QPushButton#power { font-weight: bold; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background: #0b1015; border: 1px solid #2a3a46;
    border-radius: 4px; padding: 3px 6px; selection-background-color: #2b5d7a; min-height: 20px; }
QSpinBox, QDoubleSpinBox { padding-right: 22px; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right;
    width: 18px; border-left: 1px solid #2a3a46; border-top-right-radius: 4px; background: #141d24; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
    width: 18px; border-left: 1px solid #2a3a46; border-bottom-right-radius: 4px; background: #141d24; }
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background: #1d2a34; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(@RES@/arrow-up.png); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(@RES@/arrow-down.png); width: 10px; height: 10px; }
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled { image: url(@RES@/arrow-up-disabled.png); }
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled { image: url(@RES@/arrow-down-disabled.png); }
QComboBox::drop-down { width: 20px; border-left: 1px solid #2a3a46; }
QComboBox::down-arrow { image: url(@RES@/arrow-down.png); width: 10px; height: 10px; }
QTreeWidget, QTableWidget, QListWidget { background: #0b1015; border: 1px solid #22303c;
    alternate-background-color: #10181f; gridline-color: #1b252e; }
QHeaderView::section { background: #141d24; color: #8fb3c9; border: none; padding: 4px; }
QTabWidget::pane { border: 1px solid #22303c; border-radius: 4px; }
QTabBar::tab { background: #141d24; padding: 6px 9px; border-top-left-radius: 5px; border-top-right-radius: 5px; }
QTabBar::tab:selected { background: #1d2a34; color: #ffffff; }
QSlider::groove:horizontal { height: 4px; background: #22303c; border-radius: 2px; }
QSlider::handle:horizontal { background: #5cb8e6; width: 12px; margin: -5px 0; border-radius: 6px; }
QStatusBar { color: #7f93a3; }
QCheckBox::indicator, QRadioButton::indicator { width: 13px; height: 13px; border: 1px solid #4a6273;
    background: #0b1015; }
QCheckBox::indicator { border-radius: 3px; }
QRadioButton::indicator { border-radius: 7px; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked { background: #3b9bd1; border-color: #6cc0ee; }
QScrollBar:vertical, QScrollBar:horizontal { background: #0b1015; width: 10px; height: 10px; }
QScrollBar::handle { background: #2a3a46; border-radius: 4px; min-height: 20px; min-width: 20px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QSplitter::handle { background: #141d24; }
QMenu { background: #141d24; border: 1px solid #2a3a46; }
QMenu::item:selected { background: #22445a; }
"""


def style():
    return STYLE.replace("@RES@", RESOURCES.replace("\\", "/"))


def check_driver():
    """`skywave --check-driver`: report which RTL-SDR driver library loads. Exit 0 = usable."""
    try:
        import ctypes
        import rtlsdr
        lib = rtlsdr.librtlsdr                  # pyrtlsdr exposes the loaded CDLL here
        if not isinstance(lib, ctypes.CDLL):
            lib = lib.librtlsdr
        ok = hasattr(lib, "rtlsdr_set_dithering")
        n = lib.rtlsdr_get_device_count()
        print(f"RTL-SDR driver: {lib._name}")
        print(f"rtlsdr_set_dithering: {'present' if ok else 'MISSING (Start will fail)'}")
        print(f"dongles found: {n}")
        return 0 if ok else 1
    except Exception as e:
        print(f"RTL-SDR driver could not be loaded: {e}")
        return 1


def main():
    if "--check-driver" in sys.argv:
        sys.exit(check_driver())
    logsetup.setup()
    from .realtime import tune_process
    tune_process()                      # Windows: no power throttling, precise timers
    app = QApplication(sys.argv)
    app.setApplicationName("Skywave SDR")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("io.github.immortalvenm.skywave")   # matches the Linux .desktop file
    app.setWindowIcon(QIcon(os.path.join(RESOURCES, "skywave.png")))
    app.setStyle("Fusion")
    app.setStyleSheet(style())
    if "--selftest" in sys.argv:
        sys.exit(_selftest(app))
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


def _selftest(app):
    """Headless smoke test used by CI and installers: run the simulator for a few seconds and
    check that frames, audio DSP, RDS and the APRS decoder all work. Exit code 0 = pass."""
    w = MainWindow()
    w.no_save = True  # never overwrite the user's settings from a self-test
    res = {"frames": 0}
    w.engine.frame.connect(lambda fr: res.__setitem__("frames", res["frames"] + 1))
    w.src_combo.setCurrentText("Simulator")
    w.tune(99.1e6)
    w.restart_radio()

    def step2():
        res["rds"] = (w.view.rds_text.toPlainText() or "").split("\n")[0]
        w.tune(144.39e6)
        w.dec_combo.setCurrentText("APRS / AX.25 (1200 baud)")

    def finish():
        res["packets"] = len(w.packets)
        res["map_stations"] = len(w.map.stations)
        from .realtime import STATUS
        res["priority"] = STATUS["priority"]
        ok = (res["frames"] > 50 and "SKYWAVE" in res.get("rds", "") and res["packets"] >= 1
              and res["map_stations"] >= 1 and (sys.platform != "win32" or STATUS["priority"] is True))
        print(f"SELFTEST {'PASS' if ok else 'FAIL'}: {res}", flush=True)
        w.close()
        app.exit(0 if ok else 1)

    QTimer.singleShot(5000, step2)
    QTimer.singleShot(14000, finish)
    return app.exec()


if __name__ == "__main__":
    main()
