# ADR-0008: Stage 4 Visual Analysis (`comixlab.media.analyze`) with OpenCV + Strategy Pattern

- **Status:** Accepted
- **Date:** 2026-12-26

## Context

Stage 4 (`comixlab.media.analyze`) extracts shot boundaries, candidate keyframes, sharpness scores, and face bounding boxes from the normalized working copy (`video_normalized.mp4`) produced in Stage 2. It must run on the `$0` dev `worker-media` Azure Container Apps Job (1 vCPU, 2 GiB RAM, scale-to-0) without bloating `apps/api` or `worker-ai` images, without runtime model downloads, and without exceeding the queue visibility timeout on 30-minute clips.

When comparing candidate ML/CV models (such as YuNet vs. Haar cascades for face detection, or future ASR/diarization checkpoints), we want to benchmark options side-by-side on the same eval clips before committing to one permanently.

## Decision

1. **Hexagonal Port (`MediaAnalysisPort`):** Defined in `packages/core/ports.py` with immutable domain records (`FaceBox`, `ShotBoundary`, `ExtractedFrame`, `CandidateFrame`, `MediaAnalysisResult`, `MediaAnalysisDocument`) in `packages/core/domain/analysis.py` (re-exported from `packages.core.domain`).
2. **Strategy Pattern + Eval-Then-Prune Policy:**
   - Candidate models that share the same lightweight runtime dependency are implemented as swappable strategies behind a typed `Protocol` (here `FaceDetectorStrategy` in `packages/adapters/opencv_analysis/detectors.py`), selected by environment config (`COMIXLAB_FACE_DETECTOR=yunet|haar|none`, default `yunet`).
   - **Guardrail:** Never bundle multiple heavy ML frameworks into the same production Docker image; keep candidate strategies zero-extra-dependency (or in dedicated eval extras), record each candidate's sunset trigger in `docs/STATUS.md`, and remove losing strategies in a follow-up PR once eval benchmarks pick a winner.
3. **OpenCV + Pinned YuNet / Haar Adapter (`packages/adapters/opencv_analysis/`):**
   - `opencv-python-headless==4.11.0.86` (Apache-2.0) is locked in a dedicated PEP 735 `media` dependency group in `pyproject.toml` / `uv.lock` and installed only in `apps/worker/Dockerfile` (`uv sync --frozen --no-dev --group media --no-install-project`).
   - Samples frames at ~2 fps, detects shot boundaries via normalized grayscale histogram deltas, ranks candidate frames per shot by Laplacian variance sharpness (capped at `media_analyze_max_frames = 120`), and runs the configured `FaceDetectorStrategy`:
     - `yunet` (default): OpenCV `cv2.FaceDetectorYN` with MIT-licensed `face_detection_yunet_2023mar.onnx` (228 KB) baked into `/opt/models/yunet.onnx` at pinned OpenCV Zoo commit `f12e12798e8314f7c074a6656816c048dcc95b7a` with build-time SHA-256 verification.
     - `haar`: OpenCV's built-in `haarcascade_frontalface_default.xml` (zero extra weight file; kept for side-by-side eval comparison, to be pruned once YuNet vs. Haar eval completes).
     - `none`: `NoOpFaceDetector` for speed ablations.
   - Enforces a monotonic-clock deadline (`media_analyze_timeout_s = 600`) inside the video decode and frame-export loops, raising `MediaAnalysisError` when exceeded.
   - `StubMediaAnalyzer` provides a deterministic offline implementation for unit and vertical-slice tests.
   - OCR (`has_text_overlay`) is left `null` in R1-Alpha to avoid heavy PaddleOCR CPU overhead; the field is reserved in `media_analysis.v1.json` so R1-Beta OCR is non-breaking.
4. **Storage & Chaining:**
   - Candidate JPEGs are stored in `cxl-working-media-<env>` under `<ws>/<project>/working/<job>/frames/frame_NNNN.jpg` (7-day TTL).
   - Durable `analysis.v1.json` (`packages/schemas/media_analysis.v1.json`) is stored in `cxl-story-documents-<env>` under `<ws>/<project>/analysis/<job>/analysis.v1.json`, recording a chunked SHA-256 `cache_key` for observability and future deduplication (not yet an active cache-hit skip).
   - Stage 3 (`TRANSCRIBE`) enqueues Stage 4 (`ANALYZE`) before checkpointing `TRANSCRIBE` and leaves `job.state = RUNNING`; Stage 4 (`TERMINAL_STAGE`) transitions the job to `SUCCEEDED` until Stage 5 lands.

## Consequences

- `worker-media` stays `$0` idle on Azure Container Apps Jobs, fully offline at runtime, and under 2 GiB RAM.
- Side-by-side benchmarking (`COMIXLAB_FACE_DETECTOR=yunet` vs `haar` vs `none`) requires zero code edits, and the losing strategy can be deleted cleanly once eval results confirm the winner.
- Requires `caj-comixlab-worker-ai-dev` to hold `Storage Queue Data Message Sender` on `stcxlqueuesdev` and `caj-comixlab-worker-media-dev` to scale on `comixlab-media-analyze` (tracked in `ComixLab/infrastructure` PR #31).
