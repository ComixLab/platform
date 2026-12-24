# Approved Third-Party Models, Fonts, and System Binaries

Every AI model, font, or system binary used in ComixLab MUST be verified for commercial compatibility and logged here before merging (see `AGENTS.md` §3 and `PRD.md` PR9/PR12).

| Asset | Category | License | Commercial Use | Verification Status | Notes |
| --- | --- | --- | --- | --- | --- |
| FFmpeg (LGPL build) | Binary | LGPL v2.1+ | Allowed (no GPL/nonfree flags) | Pending build check | Must verify `--disable-gpl --disable-nonfree` in worker Dockerfile |
| faster-whisper | Speech Model | MIT | Allowed | Approved | Verify model weights license per checkpoint |
| Comic Neue | Font | SIL OFL 1.1 | Allowed | Pending spike | Verify embedding in Playwright PDF export |
| Baloo 2 | Font | SIL OFL 1.1 | Allowed | Pending spike | Verify Devanagari conjunct rendering in Playwright PDF export |
