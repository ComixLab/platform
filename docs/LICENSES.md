# Approved Third-Party Models, Fonts, and System Binaries

Every AI model, font, or system binary used in ComixLab MUST be verified for commercial compatibility and logged here before merging (see `AGENTS.md` §3 and `PRD.md` PR9/PR12).

| Asset | Category | License | Commercial Use | Verification Status | Notes |
| --- | --- | --- | --- | --- | --- |
| FFmpeg (Debian Bookworm `ffmpeg=7:5.1.*`) | System Binary | GPLv2+ / LGPLv2.1+ (`--enable-gpl` via `libx264`) | Redistributed for R1-Alpha (source via Debian `deb-src` / `snapshot.debian.org`) | Launch Gate: LGPL-only migration tracked | Invoked solely via `subprocess.run(..., shell=False)` in `packages/adapters/media/ffmpeg.py`. Redistributed in `ghcr.io/comixlab/worker` for R1-Alpha with corresponding source provided via Debian Bookworm `deb-src` / `snapshot.debian.org`. Migration to a self-built LGPL-only (`--disable-gpl --disable-nonfree`) FFmpeg is tracked as a commercial Launch Gate item. |
| faster-whisper | Speech Model | MIT | Allowed | Approved | Verify model weights license per checkpoint |
| Comic Neue | Font | SIL OFL 1.1 | Allowed | Pending spike | Verify embedding in Playwright PDF export |
| Baloo 2 | Font | SIL OFL 1.1 | Allowed | Pending spike | Verify Devanagari conjunct rendering in Playwright PDF export |
| Inter | Font | SIL OFL 1.1 | Allowed | Pending spike | Named in the Stage 10 font stack; must be embedded (base64 `@font-face`) before the `playwright` exporter is enabled |
| Noto Sans Devanagari | Font | SIL OFL 1.1 | Allowed | Pending spike | Hindi fallback in the Stage 10 font stack; must be embedded before the `playwright` exporter is enabled |
| Playwright (Python) | Python Library | Apache-2.0 | Allowed | Not shipped | Lazy import in `packages/adapters/publication_exporter/adapter.py`; not in `pyproject.toml` or any image yet (ADR-0017) |
| Chromium (via Playwright) | System Binary | BSD-3-Clause + bundled third-party notices | Allowed | Not shipped | Required by the `playwright` exporter backend; ships only in a dedicated render image once published. Review bundled notices at that point |
| CTranslate2 | Inference Engine | MIT | Allowed | Approved | Transitive dependency of `faster-whisper==1.1.1` in `apps/worker/Dockerfile.ai` |
| PyAV (`av`) | Python Library + bundled FFmpeg | LGPL-2.1+ wrapper; wheels bundle FFmpeg built with `libx264`/`libx265` (GPL) | Redistributed in `ghcr.io/comixlab/comixlab-worker-ai` for R1-Alpha | Launch Gate: GPL/LGPL review | Hard dependency of `faster-whisper`; only decodes audio. Pinned to `av==14.2.0` (`ai` dependency group). Presence of `libx264`/`libx265` confirmed on the macOS wheel; the linux manylinux wheel is assumed to match and must be confirmed in the built image before launch. Same posture as Debian ffmpeg above |
| onnxruntime | Inference Engine | MIT | Allowed | Approved | Runs Silero VAD inside `faster-whisper` |
| tokenizers | Library | Apache-2.0 | Allowed | Approved | Transitive dependency of `faster-whisper` |
| huggingface-hub | Library | Apache-2.0 | Allowed | Approved | Used at image build time only (`HF_HUB_OFFLINE=1` at runtime) |
| Systran/faster-whisper-small | Speech Model Weights (CT2) | MIT | Allowed | Approved | Pinned revision `536b0662742c02347bc0e980a01041f333bce120`, baked into the AI image |
| Whisper | Speech Model Weights | MIT | Allowed | Approved | OpenAI Whisper model weights (default `small`) converted for CTranslate2 |
| Silero VAD | Voice Activity Detection Model | MIT | Allowed | Approved | Used by `faster-whisper` when `vad_filter=True` |
| OpenCV (`opencv-python-headless==4.11.0.86`) | Computer Vision Library | Apache-2.0 | Allowed | Approved | Locked in `media` dependency group (`apps/worker/Dockerfile`) for Stage 4 shot detection, sharpness, and YuNet inference |
| NumPy | Numerical Library | BSD-3-Clause | Allowed | Approved | Transitive dependency of `opencv-python-headless` |
| OpenCV Zoo YuNet (`face_detection_yunet_2023mar.onnx`) | Face Detection Model Weights | MIT | Allowed | Approved | Pinned commit `f12e12798e8314f7c074a6656816c048dcc95b7a`, SHA-256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`, baked into `apps/worker/Dockerfile` |
