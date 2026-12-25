# Evals

Offline benchmarks that gate prompt/model changes (PRD §6, TECHNICAL_DESIGN §8). Eval audio and video are **never committed**; scripts download open data to a temp directory.

## ASR (`evals/asr/run_eval.py`)

Measures WER/CER and CPU speed of a faster-whisper checkpoint. Run with `uv run evals/asr/run_eval.py --model small --lang en_us --n 10` (languages: `en_us`, `hi_in`).

| Dataset | Languages | License | Use |
| --- | --- | --- | --- |
| [FLEURS](https://huggingface.co/datasets/google/fleurs) | English, Hindi | CC-BY-4.0 | Used by the script (test split, read speech) |
| [CS-FLEURS](https://huggingface.co/datasets/byan/cs-fleurs) | Hindi-English code-switched | CC-BY-4.0, **non-commercial** | Planned for Hinglish; internal eval only, never for training or shipping |
| Common Voice Hindi | Hindi | CC0 | Candidate for more natural Hindi |

Caveats: these are read-speech clips. A good score shows the pipeline and model work; it does not predict the PRD target (<10% of bubbles needing correction) on noisy real vlogs. The PRD's 30-clip rights-cleared **video** set (English, Hindi, Hinglish, vertical, noisy, silent) is still required before Launch and must record each clip's license and source URL.
