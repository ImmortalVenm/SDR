import sys, numpy as np; sys.path.insert(0, '.')
from skywave.packet import AfskDecoder, ax25_frame, frame_bits, afsk_tones, parse_ax25, crc_x25
fs = 48000; rng = np.random.default_rng(3)
assert crc_x25(b"123456789") == 0x906E   # CRC-16/X.25 check value
fr = ax25_frame("KJ6ABC-9", "APRS", ["WIDE1-1", "WIDE2-1"], "!3400.00N/11800.00W>Skywave test 73")
print(parse_ax25(fr[:-2])["tnc2"])
def audio(bits, gap=0.3, drift=1.0):
    f = afsk_tones(np.repeat(bits, 40))
    ph = 2 * np.pi * np.cumsum(f * drift) / fs
    a = 0.5 * np.sin(ph)
    z = np.zeros(int(gap * fs))
    return np.concatenate((z, a, z)).astype(np.float32)
results = []
for snr_noise, drift in ((0.0, 1.0), (0.2, 1.0), (0.35, 1.0005), (0.5, 1.0)):
    x = np.concatenate([audio(frame_bits(fr)) for _ in range(5)])
    x = x + snr_noise * rng.standard_normal(len(x)).astype(np.float32)
    dec = AfskDecoder(); got = []
    for i in range(0, len(x), 1600):
        got += dec.process(x[i:i + 1600])
    results.append(len(got))
    print(f"noise {snr_noise} drift {drift}: decoded {len(got)}/5, crc errors {dec.crc_errors}",
          (got[0]["src"], got[0]["lat"], got[0]["lon"], got[0]["comment"]) if got else "")

assert results[0] == 5 and results[1] >= 4, results
