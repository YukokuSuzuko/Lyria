# v0.22 distribution scope

This is a test candidate, not a fully accepted Windows release. Spectrum signal/render regression:68 tests passed in the recorded development run. New short windows, dark-background transfer, bounded display EQ, true max-pyramid caching and active-frame separated-source calibration are implemented. Actual human blind timing accuracy and a matched Aegisub GUI comparison remain unverified. Separate layout/alignment results must be checked against the final release report.

Historical screenshots, user advice originals, media-derived audio/spectrograms, project inventories and experiment receipts are not runtime dependencies and are deliberately not distributed. Their absence must not fail source/prebuild audit. Original local evidence is retained; this packaging policy does not delete it or replace its detailed trace.

## Rebuilding
Source-only backup is not a complete offline binary build kit. Supply an authorized, separately retained resources bundle with the matching FFmpeg/Tesseract/OCR models and required notices, and the pinned Windows Python3.12 x64 build dependencies. The manifest remains fail-closed for those actual runtime resources. Never substitute user media, personal projects, credentials, model caches or a full development virtual environment into source control. Use the bundled synthetic examples for smoke testing. Windows foreground interaction/audio/OCR/GPU/DPI acceptance remains separate.
