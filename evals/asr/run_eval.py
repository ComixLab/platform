# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "faster-whisper==1.1.1",
#   "av==14.2.0",
#   "jiwer>=3.0",
#   "pyarrow>=15",
#   "requests>=2.31",
# ]
# ///
"""ASR-only eval: WER/CER of a faster-whisper checkpoint on open FLEURS clips (CC-BY-4.0).

Usage:
    uv run evals/asr/run_eval.py --model small --lang en_us --n 10
    uv run evals/asr/run_eval.py --model <hf-repo-or-path> --lang hi_in --n 10

Audio is downloaded to a temp dir and never committed (see evals/README.md for licenses).
Hinglish (code-switched) is not covered here yet: CS-FLEURS needs its own loader.
"""

from __future__ import annotations

import argparse
import io
import re
import tempfile
import time
import unicodedata
from pathlib import Path

import jiwer
import pyarrow.parquet as pq
import requests
from faster_whisper import WhisperModel

PARQUET = "https://huggingface.co/api/datasets/google/fleurs/parquet/{lang}/test/0.parquet"
WHISPER_LANG = {"en_us": "en", "hi_in": "hi"}


def normalize(text: str) -> str:
    """Lowercase and strip punctuation/symbols so WER measures words, not formatting.

    Only Unicode categories P* and S* are removed: combining marks (e.g. Devanagari vowel
    signs and virama) must survive or Hindi words get split into fragments.
    """
    kept = (
        " " if unicodedata.category(ch)[0] in "PS" else ch
        for ch in unicodedata.normalize("NFC", text.lower())
    )
    return re.sub(r"\s+", " ", "".join(kept)).strip()


def load_clips(lang: str, n: int, workdir: Path) -> list[tuple[Path, str]]:
    """Download the FLEURS test parquet and write the first n clips as audio files."""
    response = requests.get(PARQUET.format(lang=lang), timeout=120)
    response.raise_for_status()
    table = pq.read_table(io.BytesIO(response.content)).slice(0, n).to_pylist()
    clips = []
    for index, row in enumerate(table):
        path = workdir / f"{lang}_{index}.wav"
        path.write_bytes(row["audio"]["bytes"])
        clips.append((path, row["transcription"]))
    return clips


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="small")
    parser.add_argument("--lang", choices=sorted(WHISPER_LANG), required=True)
    parser.add_argument("--n", type=int, default=10)
    args = parser.parse_args()

    model = WhisperModel(args.model, device="cpu", compute_type="int8")
    with tempfile.TemporaryDirectory(prefix="cxl_asr_eval_") as tmp:
        clips = load_clips(args.lang, args.n, Path(tmp))
        refs, hyps, audio_s, started = [], [], 0.0, time.monotonic()
        for path, reference in clips:
            segments, info = model.transcribe(
                str(path), language=WHISPER_LANG[args.lang], beam_size=5, vad_filter=True
            )
            hyps.append(normalize(" ".join(s.text for s in segments)))
            refs.append(normalize(reference))
            audio_s += info.duration
    elapsed = time.monotonic() - started
    print(f"model={args.model} lang={args.lang} clips={len(clips)}")
    print(f"WER={jiwer.wer(refs, hyps):.3f} CER={jiwer.cer(refs, hyps):.3f}")
    print(f"audio={audio_s:.0f}s decode={elapsed:.0f}s realtime_factor={audio_s / elapsed:.1f}x")


if __name__ == "__main__":
    main()
