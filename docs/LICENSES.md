# Approved Third-Party Models, Fonts, and System Binaries

Every AI model, font, or system binary used in ComixLab MUST be verified for commercial compatibility and logged here before merging (see `AGENTS.md` §3 and `PRD.md` PR9/PR12).

| Asset | Category | License | Commercial Use | Verification Status | Notes |
| --- | --- | --- | --- | --- | --- |
| FFmpeg (Debian Bookworm `ffmpeg=7:5.1.*`) | System Binary | GPLv2+ / LGPLv2.1+ (`--enable-gpl` via `libx264`) | Redistributed for R1-Alpha (source via Debian `deb-src` / `snapshot.debian.org`) | Launch Gate: LGPL-only migration tracked | Invoked solely via `subprocess.run(..., shell=False)` in `packages/adapters/media/ffmpeg.py`. Redistributed in `ghcr.io/comixlab/worker` for R1-Alpha with corresponding source provided via Debian Bookworm `deb-src` / `snapshot.debian.org`. Migration to a self-built LGPL-only (`--disable-gpl --disable-nonfree`) FFmpeg is tracked as a commercial Launch Gate item. |
| faster-whisper | Speech Model | MIT | Allowed | Approved | Verify model weights license per checkpoint |
| Comic Neue | Font | SIL OFL 1.1 | Allowed | Pending spike | Verify embedding in Playwright PDF export |
| Baloo 2 | Font | SIL OFL 1.1 | Allowed | Pending spike | Verify Devanagari conjunct rendering in Playwright PDF export |
| CTranslate2 | Inference Engine | MIT | Allowed | Approved | Transitive dependency of `faster-whisper==1.1.1` in `apps/worker/Dockerfile.ai` |
| Whisper | Speech Model Weights | MIT | Allowed | Approved | OpenAI Whisper model weights (default `small`) converted for CTranslate2 |
| Silero VAD | Voice Activity Detection Model | MIT | Allowed | Approved | Used by `faster-whisper` when `vad_filter=True` |
