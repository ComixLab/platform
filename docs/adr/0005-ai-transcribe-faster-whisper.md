# ADR-0005: AI Worker Stage 3 (Transcription with faster-whisper)

- **Status:** Accepted
- **Date:** 2026-12-25
- **Context:** R1-Alpha Stage 3 AI Worker (`comixlab.ai.transcribe`)

## Context

R1-Alpha Stage 3 (`comixlab.ai.transcribe`) requires word-level timestamped automatic speech recognition (ASR) on canonical 16 kHz mono WAV audio produced by Stage 2 (`NORMALIZE`). At the same time, the development stack must keep idle cost at $0 and keep heavy ML dependencies out of `apps/api` and the media worker (`worker-media`) container images.

## Decision

We implement Stage 3 (`comixlab.ai.transcribe`) using the following architectural choices:

1. **Hexagonal Port Extension (`TranscriptionPort`):**
   - Introduce `TranscriptionPort` in `packages/core/ports.py` so domain stage orchestration remains decoupled from any specific ASR engine or hosted speech API.

2. **`FasterWhisperAdapter` and `StubTranscriptionAdapter`:**
   - Implement `FasterWhisperAdapter` in `packages/adapters/faster_whisper/` defaulting to the `small` model on `int8` CPU with `vad_filter=True` and `word_timestamps=True`.
   - Provide `StubTranscriptionAdapter` for deterministic offline unit and integration tests without downloading model weights or invoking inference.

3. **Dedicated AI Worker Container (`apps/worker/Dockerfile.ai`):**
   - Build a separate worker image from `apps/worker/Dockerfile.ai` setting `COMIXLAB_WORKER_POOL=ai` and `HF_HOME=/tmp/huggingface`.
   - Pin `faster-whisper==1.1.1` in the `ai` dependency group (`pyproject.toml`, locked in `uv.lock`) and install it only via `uv sync --group ai` in `Dockerfile.ai`, so `apps/api` and `worker-media` images stay free of ML dependencies.
   - Bake the pinned model revision (`Systran/faster-whisper-small`) into the image and run with `HF_HUB_OFFLINE=1`; cold starts never contact HuggingFace.
   - Bound ASR time with `COMIXLAB_ASR_TIMEOUT_S` (checked per decoded segment); it must stay below the queue visibility timeout.

4. **Durable `TranscriptDocument` v1.0 Artifact:**
   - Persist validated `TranscriptDocument` v1.0 artifacts conforming to `packages/schemas/transcript_document.v1.json` in `cxl-story-documents-<env>`.
   - Key the artifact by `job_id` (idempotent re-runs overwrite the same key) and record a SHA-256 `cache_key` (audio bytes + model + language) in the stage run for future cross-job deduplication (not yet used to skip work); enforce `is_tenant_working_key` storage key validation, and emit metadata-only structured logs (no transcript text or user content in logs).

## Consequences

- **Positive:**
  - $0 idle scale-to-0 execution on Azure Container Apps Jobs.
  - `apps/api` and `worker-media` images stay slim and free of ML dependencies; `uv.lock` remains lean.
  - Trivial upgrade path to GPU / `large-v3` or a hosted ASR provider via a `TranscriptionPort` adapter swap without changing core orchestration.
  - Offline test suites run reliably using `StubTranscriptionAdapter`.
- **Trade-offs / Risks:**
  - CPU `int8` inference with `small` is slower than GPU-accelerated models, and `small` is weak for Hindi/Hinglish (PRD UN1); an ASR eval on English, Hindi and Hinglish clips must pick the production checkpoint.
  - The baked model adds about 460 MB to the AI image; updating the model means bumping `ASR_MODEL_REVISION` in `Dockerfile.ai`.
