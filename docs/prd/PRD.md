# ComixLab — Product Requirements Document (PRD)

**Version:** 2.0 · Baseline · 24 December 2026

## 1. Overview

ComixLab turns a video into an editable, publication-quality comic. The same format-neutral **Story Document** will later power magazines and illustrated books without rebuilding the core understanding pipeline.

This PRD defines what ComixLab must do and how success is judged. System architecture is covered in `TECHNICAL_DESIGN.md`; deployment, environments, and cost are covered in `INFRASTRUCTURE.md`.

## 2. Problem and Opportunity

Turning a video into a comic manually requires frame selection, transcript cleanup, dialogue condensation, lettering, and page layout. It takes significant time and design skill that most video creators lack.

Existing products (such as LlamaGen's video-to-comic tools) address parts of this workflow. ComixLab aims to differentiate on five axes: fidelity to real footage, granular editing control, high transcript accuracy, Indian language support (English, Hindi, Hinglish), and privacy by default. **These remain hypotheses until validated by user interviews and competitor testing in Phases 1–2.**

## 3. Goals and Success Metrics

- **Goals:** Deliver a reliable video-to-comic workflow, establish a reusable format-neutral foundation for future formats, and maintain commercial-grade engineering standards from day one.
- **Non-goals (R1):** Feature-length films, AI-redrawn art, native mobile apps, a public marketplace, and training foundation models.
- **Long-term goal:** Own specialized, licensable video-to-comic models trained strictly on consented, licensed datasets. R1 collects structured feedback and quality baselines; it does not train models.

| Metric | Definition | Release Target |
| --- | --- | --- |
| Panel keep rate | Auto-picked frames kept (not replaced or deleted) before first export | At least 70% |
| Text accuracy | Bubbles needing a text correction (clear audio, per language) | Under 10% |
| Draft time | Upload complete to editable draft (10-min clip, excluding queue and user input) | Under 15 minutes (provisional on CPU; GPU if missed) |
| Job success rate | Valid uploads that produce an editable draft | At least 98% |
| Task completion | Test users who export a comic without assistance | At least 8 of 10 |
| Cost visibility | Jobs with per-stage compute and API cost recorded | 100% |

## 4. Users and Primary Journey

| User | Use Case | Primary Need |
| --- | --- | --- |
| Vlogger / YouTuber (Primary) | Turn episodes or shorts into fan comics | Fast, editable draft |
| Individual | Keepsake of a trip or event | Simple, guided flow |
| Educator | Visual handout from a lesson | Accurate text and labels |
| Small studio (R2) | Promotional or tie-in comics | Team review, brand kit, script input |
| Large studio (R3) | Licensed adaptation at scale | Isolation, SSO, audit, contractual rights |
| Administrator | Operations and trust/safety | Job, abuse, and cost visibility |

**Primary journey:** Sign in -> Create project -> Upload video & confirm rights -> Add optional context -> Generate -> Confirm speakers -> Edit -> Export.

*(Note: Studio-scale contractual rights workflows are out of scope for R1 and will be designed separately for R3 rather than extending the individual uploader checkbox.)*

## 5. Functional Requirements and Release Phasing

- **R1-Alpha:** Core end-to-end vertical slice (Upload -> Pipeline -> Story Document -> Basic Editor -> PDF/PNG/ZIP Export).
- **R1-Beta:** Full R1 release (AI prompt editing, private share links, quotas, admin console, accessibility and i18n polish).
- **R2:** Team workspaces, brand kits, YouTube retention import, magazine composer, payments, public API.
- **R3:** Enterprise SSO, real-time co-editing, illustrated book composer, studio licensing.

### Accounts and Workspaces

| ID | Requirement | Release |
| --- | --- | --- |
| AC1 | Email and Google sign-in, password reset, session management | R1-Alpha |
| AC2 | Personal workspace owning projects, assets, and usage | R1-Alpha |
| AC3 | Invite members with owner, editor, and viewer roles | R2 |
| AC4 | Enterprise SSO and audit export | R3 |
| AC5 | Full account and data deletion with audit record | R1-Beta |
| AC6 | Export/download a copy of own projects and data | R1-Beta |
| AC7 | Accept versioned Terms and Privacy Notice with a stored record | R1-Beta |

### Input and Ingestion

| ID | Requirement | Release |
| --- | --- | --- |
| IN1 | Resumable multipart direct-to-storage upload (MP4, MOV, WebM, MKV) | R1-Alpha |
| IN2 | Up to 30 minutes and 2 GB (configurable per plan/environment) | R1-Alpha |
| IN3 | Deep media inspection (real MIME type, duration, codecs, audio streams) | R1-Alpha |
| IN4 | Normalize VFR/rotated video and audio to a standard working copy | R1-Alpha |
| IN5 | Optional transcript (SRT, VTT, TXT) or script (TXT, PDF, DOCX) | R1-Beta |
| IN6 | Character names, style notes, and instructions | R1-Alpha |
| IN7 | Select a start/end time range of the video | R1-Beta |
| IN8 | Combine multiple videos into one comic | R2 |
| IN9 | Import creator analytics metadata (titles, retention, engagement); never imports video itself | R3 |

### Context and Highlight Signals

| ID | Requirement | Release |
| --- | --- | --- |
| HI1 | Character profiles (names, aliases, relationships, backstory, catchphrases, reference photos) | R1-Beta |
| HI2 | Must-include and must-exclude timestamp markers | R1-Beta |
| HI3 | Upload timestamped highlights or engagement data as CSV/list | R1-Beta |
| HI4 | Video title, description, chapters, name spellings, tone, and audience | R1-Alpha |
| HI5 | Explain why each moment was chosen and which important ones were skipped | R1-Beta |
| HI6 | Connect creator's own YouTube channel for audience retention (with consent) | R2 |
| HI7 | Timestamped comments or live chat as a signal | R3 |

**Signal precedence:** User must-include/exclude -> User highlights -> Engagement data -> AI judgment. Backstory informs tone and writing but never invents events absent from the video.

**Visuals in R1:** Real video frames with OpenCV comic filters, smart crop, background simplification, tone, and action effects. AI-redrawn art is excluded.

### Understanding and Composition

| ID | Requirement | Release |
| --- | --- | --- |
| UN1 | Word-timestamped transcription (English, Hindi in Devanagari or Roman, Hinglish) | R1-Alpha |
| UN2 | Force-align a supplied transcript or script to audio | R1-Beta |
| UN3 | Scene, shot, face, and sharp-frame detection | R1-Alpha |
| UN4 | Speaker separation and mapping to named characters with user confirmation | R1-Alpha |
| UN5 | Scene summaries, key beats, emotion, and importance scores | R1-Alpha |
| UN6 | Non-speech SFX detection (laughter, crash) for comic lettering | R2 |
| CO1 | Select panels to fit a target page count | R1-Alpha |
| CO2 | Condense dialogue for bubbles while preserving original transcript | R1-Alpha |
| CO3 | Printable pages and vertical scroll from one Story Document (text edits sync) | R1-Alpha |
| CO4 | Smart crop and face-avoiding bubble placement | R1-Alpha |
| CO5 | Speech, thought, shout, whisper, and caption bubbles plus SFX lettering | R1-Alpha |
| CO6 | 3 comic filter styles applied per comic or panel | R1-Alpha (2) / R1-Beta (3rd) |
| CO7 | Brand kit (fonts, colors, logo, watermark) | R2 |
| CO8 | Right-to-left (manga) reading order | R2 |

### Editor and Prompt-Based Editing

| ID | Requirement | Release |
| --- | --- | --- |
| ED1 | Swap frame from nearby candidates or video timeline | R1-Alpha |
| ED2 | Edit, add, move, resize, and restyle bubbles | R1-Alpha |
| ED3 | Resize, reorder, add, and delete panels and pages | R1-Alpha |
| ED4 | Undo/redo, autosave, and revision history | R1-Alpha |
| ED5 | Regenerate a single panel or page without losing manual edits | R1-Beta |
| ED6 | Warnings for text overflow, covered faces, and low print resolution | R1-Beta |
| ED7 | Comments and approval states | R2 |
| ED8 | Real-time co-editing | R3 |
| PE1–PE7 | Scoped natural-language edit proposals (bubble/panel/page/comic), preview + accept/reject, optimistic locking, undoable, optional attachments, clear refusal on unsupported asks, AI usage quota display | R1-Beta |
| PE8 | Voice instructions | R2 |

### Output and Platform

| ID | Requirement | Release |
| --- | --- | --- |
| EX1 | PDF, PNG, and ZIP export (screen and print resolution) matching editor preview | R1-Alpha |
| EX2 | CBZ and EPUB export | R2 |
| EX3 | Private share link with expiry and revoke | R1-Beta |
| EX4 | Magazine composer on the same Story Document | R2 |
| EX5 | Illustrated book composer | R3 |
| PL1 | Stage-by-stage job progress, cancel, and retry | R1-Alpha |
| PL2 | In-app and email notification when a job finishes | R1-Beta |
| PL3 | Per-user quotas and usage dashboard | R1-Beta |
| PL4 | Admin console (jobs, users, abuse reports, per-job cost) | R1-Beta |
| PL5 | Public API and webhooks | R2 |
| PL6 | Payments, plans, and invoices (Razorpay, Stripe) | R2 |
| PL7 | i18n-ready UI and WCAG 2.2 AA keyboard accessibility | R1-Beta |
| PL8 | Privacy-respecting product analytics for success metrics | R1-Beta |

## 6. Edge Cases and Failure Handling

Default rule for any unlisted failure: fail safely, preserve the user's work, explain what happened clearly, offer a next step, and log a structured error.

- **Uploads:** Resume interrupted multipart uploads; reject spoofed/corrupt files after inspection; deduplicate identical file hashes within the same workspace; auto-abort abandoned multipart uploads after 24 hours.
- **Media:** Normalize VFR and rotated mobile footage; use vertical-friendly layouts for vertical videos; handle silent/no-speech clips visually; flag noisy speech; warn on blurry/low-DPI print quality; offer optional crop for burned-in subtitles (never remove watermarks).
- **Language & Layout:** Preserve Hinglish script selection; fall back to covered fonts for missing Devanagari/Unicode glyphs; split long lines across bubbles; produce fewer pages if content is sparse.
- **AI & Reliability:** Treat all video, transcript, and script content strictly as untrusted data (prompt-injection defense); validate all LLM JSON against strict schemas; back off or fall back on provider limits; checkpoint every stage so crashed workers resume cleanly.
- **Editing:** Enforce optimistic locking (`base_revision_id`) to prevent multi-tab or stale AI-proposal overwrites; store manual edits as a separate overlay layer; keep local draft buffer when offline.
- **Trust & Limits:** Run content moderation checks from Phase 1; pause new jobs on quota/budget exhaustion while keeping existing projects readable; hide and audit copyright takedowns.

## 7. Non-Functional Requirements

- **Performance:** API p95 under 500 ms for non-job requests; editor interactions under 100 ms.
- **Scale (Prod target, not Dev):** 5,000 registered users, 200 concurrent active, 100 queued jobs (verified with k6 before prod launch). Dev runs 0–1 replicas and is not sized for this load.
- **Availability & Recovery (Prod):** 99% monthly beta SLA; daily DB backups tested monthly; RTO up to 4 hours, RPO up to 24 hours.
- **Security:** Least privilege, TLS in transit, encryption at rest, short-lived signed URLs, strict multi-tenant workspace isolation.
- **Browsers & Accessibility:** Modern Chrome, Edge, Firefox, Safari (desktop editor, mobile viewing); WCAG 2.2 AA on core flows.

## 8. Privacy, Security, Rights, and Licensing (PR1–PR12)

- **PR1–PR3:** Upload-only with explicit rights attestation; private and encrypted by default; source videos auto-deleted after 30 days (or earlier on request).
- **PR4 / PR10–PR11:** User data is never sent to external services that train on it, and trains ComixLab models only with explicit, revocable opt-in. Track provenance, license, and consent per item. Respect all third-party provider terms (including Gemini API non-compete training restrictions).
- **PR5–PR7:** Published content policy, moderation active from the first real generation runs, takedown audit log, and age/consent policy controls (attestation + reporting + manual review) before external users join.
- **PR8:** Comply with India's DPDP Act and applicable data protection laws (including cross-border storage review prior to public launch).
- **PR9 / PR12:** Every model, font, and binary is verified and logged in `docs/LICENSES.md`. Enforce age limits per provider terms (18+ where required).

## 9. Constraints and Launch Gate

- **Azure for Students:** Strictly for education, non-commercial R&D, and demonstrations—never commercial production.
- **Gemini Free Tier:** Strictly for rights-cleared test clips during development—never real external user data.
- **Launch Gate (Before External Users):** Paid hosting and AI tiers, permanent owned domain (replacing `dpdns.org`), published Terms/Privacy/Content Policy, legal review, tested backups, and zero open security, data-loss, or deletion defects.
