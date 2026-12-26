# ADR-0009: Stage 5 Speaker Identification & Confirmation (`comixlab.ai.identify-speakers`)

- **Status:** Accepted
- **Date:** 2026-12-26

## Context

PRD requirement `UN4` calls for speaker separation and mapping to named characters with user confirmation (`waiting_for_user` -> `POST /v1/jobs/{id}/confirm-speakers`) in R1-Alpha. Running a heavy neural audio diarization model (such as PyAnnote with PyTorch) on the `$0` dev CPU worker (`caj-comixlab-worker-ai-dev`, 2 vCPU, 4 GiB RAM) would violate the zero-bloat container and cold-start budgets for R1-Alpha.

Per the confirmed owner decision (2026-12-26), manual speaker labels are accepted for R1-Alpha as long as the diarization boundary stays strictly hexagonal (`SpeakerDiarizationPort`) so real audio-embedding diarization slots in cleanly for R1-Beta, and competing lightweight strategies follow our **Strategy Pattern + Eval-Then-Prune** policy.

## Decision

1. **Hexagonal Port (`SpeakerDiarizationPort`):** Defined in `packages/core/ports.py` with immutable domain records (`SpeakerTurn`, `SpeakerCluster`, `SpeakerDiarizationResult`, `ConfirmedCharacter`, `SpeakerMapping`, `SpeakerDocument`) in `packages/core/domain/speakers.py` (re-exported from `packages.core.domain`).
2. **Strategy Pattern (`packages/adapters/speaker_diarization/`):**
   - `pause_heuristic` (`PauseTurnDiarizer`, default): zero-ML heuristic grouping transcript segments into speaker clusters using configurable pause gaps (`COMIXLAB_DIARIZER_PAUSE_THRESHOLD_MS=1200`) combined with Stage 4 shot-boundary changes, picking a representative preview frame (`sample_frame_id`) per cluster, and extracting suggested names from `Project.character_notes` (including Devanagari/Unicode names).
   - `single_speaker` (`SingleSpeakerDiarizer`): deterministic single-speaker baseline with zero false splits for solo vlogs/narrators.
   - `stub` (`StubSpeakerDiarizer`): deterministic test stub.
   - Configured via `COMIXLAB_DIARIZER_BACKEND=pause_heuristic|single_speaker|stub`. Both strategies require zero extra dependencies and run in milliseconds on CPU.
   - **Prune trigger:** After R1-Alpha multi-speaker user feedback / R1-Beta audio diarizer evaluation (e.g. Sherpa-ONNX / WeSpeaker), prune the losing R1-Alpha heuristic in a follow-up PR (tracked in `docs/STATUS.md`).
3. **Artifact & Lifecycle (`waiting_for_user`):**
   - Stage 4 (`ANALYZE`) enqueues Stage 5 (`IDENTIFY_SPEAKERS`) with `transcript_key` and `analysis_key`.
   - Stage 5 persists `speakers.v1.json` (`packages/schemas/speakers.v1.json`) to `cxl-story-documents-<env>` under an immutable per-attempt key `<ws>/<project>/speakers/<job>/speakers.<12hex>.v1.json` (concurrent deliveries never overwrite each other; the job row's `output_key` points at the winner) with `status="awaiting_confirmation"` and transitions both the stage run and job to `JobState.WAITING_FOR_USER`.
   - `GET /v1/jobs/{job_id}/speakers` exposes detected speaker clusters, sample quotes, timestamps, and preview frame IDs.
   - `POST /v1/jobs/{job_id}/confirm-speakers` validates character IDs and speaker-to-character mappings, requires every detected speaker to have an explicit mapping (`character_id: null` skips; a video with zero speakers confirms with an empty body), writes `status="confirmed"` to a new immutable key `speakers.confirmed.<12hex>.v1.json`, claims the transition atomically under a row lock (single winner; losers get 409 and leave an orphan object for a later lifecycle rule), and advances the job (`SUCCEEDED` until Stage 6 `comixlab.ai.build-story` lands, then `RUNNING` + enqueue `BUILD_STORY`).

## Consequences

- Zero new dependencies or image size increase in `apps/worker/Dockerfile.ai` or `apps/api/Dockerfile`.
- `caj-comixlab-worker-ai-dev` needs `"comixlab-ai-identify-speakers"` added to its KEDA queue list and `caj-comixlab-worker-media-dev` already holds `Storage Queue Data Message Sender` on `stcxlqueuesdev`.
- R1-Beta neural audio diarization plugs into `SpeakerDiarizationPort.diarize(..., audio_path=...)` without changing core domain models, stage orchestration, or API contracts.
