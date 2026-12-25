"""Regenerate tests/fixtures/smoke_en.mp4 from a locally recorded speech file.

The fixture is self-generated (macOS `say -o speech.aiff "Hello, this is a short test of the
ComixLab transcription pipeline."`) over a flat colour, so no third-party rights apply.
Usage: uv run --with av --with numpy python scripts/make_smoke_clip.py  (expects speech.aiff).
"""

import av
import numpy as np

out = av.open("smoke_en.mp4", "w")
v = out.add_stream("libx264", rate=30)
v.width, v.height, v.pix_fmt = 640, 360, "yuv420p"
a = out.add_stream("aac", rate=44100)
a.layout = "mono"
inp = av.open("speech.aiff")
res = av.AudioResampler(format="fltp", layout="mono", rate=44100)
dur = 0.0
for fr in inp.decode(inp.streams.audio[0]):
    for r in res.resample(fr):
        for p in a.encode(r):
            out.mux(p)
        dur += r.samples / 44100
for p in a.encode(None):
    out.mux(p)
for i in range(int(dur * 30) + 15):
    img = np.full((360, 640, 3), (170, 85, 34), dtype=np.uint8)
    f = av.VideoFrame.from_ndarray(img, format="rgb24")
    f.pts = i
    for p in v.encode(f):
        out.mux(p)
for p in v.encode(None):
    out.mux(p)
out.close()
print(f"wrote smoke_en.mp4 ({dur:.1f}s speech)")
