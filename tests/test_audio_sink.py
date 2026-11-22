"""Audio sink logic without a sound card: resampling, test tone, underrun cushion."""
import sys, threading, numpy as np; sys.path.insert(0, '.')
from skywave.audio import AudioSink
def bare():
    a = AudioSink.__new__(AudioSink)
    a.rate = 48000; a.volume = 1; a.muted = False; a.base_target = a.target = 7200; a.max = 38400
    a.buf = np.zeros((96000, 2), np.float32); a.r = a.w = a.fill = 0; a.lock = threading.Lock(); a.underruns = 0
    a._primed = False; a._rs_pos = 0.0; a._rs_last = np.zeros(2, np.float32); a._tone = None; a._callbacks = 0
    a.dev_rate = 48000; a.radio_running = False
    return a
a = bare(); a.dev_rate = 44100
t = np.arange(96000) / 48000; x = np.sin(2 * np.pi * 1000 * t).astype(np.float32); st = np.column_stack((x, x))
out = np.concatenate([a._resample(st[i:i + 1600]) for i in range(0, len(st), 1600)])
F = np.abs(np.fft.rfft(out[:, 0] * np.hanning(len(out)))); fr = np.fft.rfftfreq(len(out), 1 / 44100)
assert abs(len(out) - 88200) < 3 and abs(fr[np.argmax(F)] - 1000) < 2
a = bare(); a.test_tone(0.5); o = np.zeros((1024, 2), np.float32); a._cb(o, 1024, None, None)
assert np.abs(o).max() > 0.1, "test tone should play with the radio stopped"
a = bare(); a.write(np.zeros((8000, 2), np.float32))
for _ in range(10):
    a._cb(o, 1024, None, None)
assert a.underruns >= 1 and a.target > a.base_target
a = bare(); a.radio_running = True; a.test_tone(0.2); radio = np.zeros((4800, 2), np.float32)
a.write(radio); o2 = np.zeros((4800, 2), np.float32); a._primed = True; a._cb(o2, 4800, None, None)
assert np.abs(o2).max() > 0.1, "tone should be mixed into radio audio"
print("audio sink OK")
