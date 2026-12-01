# Windows Qt portable runtime audit

This is a build candidate workflow, not a Windows release or a license-compliance
certificate. It has been tested with synthetic file structures on Linux. No
Windows build, native Windows program execution, GPU/audio/DPI acceptance, or
redistribution approval has occurred in this checkpoint.

## Contract and commands

`tools/portable_runtime_manifest.json` is the versioned machine-readable input and
artifact contract. `tools/audit_portable_runtime.py` uses that same contract in all
three phases. Every report records the contract SHA-256, per-component errors,
file sizes/hashes, warnings, and unresolved release gates. A failed audit returns
exit code 1. A source-only report cannot satisfy the postbuild evidence gate.

Source inspection is portable and does not execute any binary or model:

```bash
python tools/audit_portable_runtime.py source --root . --report ../validation/source-inputs.json
python -m unittest discover -s tests -p test_packaging_resources.py -v
```

On an authorized Windows x64/Python 3.12 build machine, use the supported wrapper:

```powershell
.\build_windows_qt.ps1 -PythonExe python
```

The wrapper creates a fresh evidence directory, performs source preflight, installs
pinned dependencies only into its isolated build environment, runs dependency and
runtime preflight, tests, PyInstaller, actual artifact audit, and the existing
packaged Qt/decoded-frame startup smoke. Each external command is checked. Startup
screenshots/reports from a previous run cannot stand in for new results. Running
the spec directly still checks inputs/platform/dependency versions, but bypasses
the wrapper's runtime/postbuild/smoke stages and is not a qualified candidate.

The standalone phase commands used by the wrapper are:

```powershell
python tools\audit_portable_runtime.py prebuild --root . --report ..\validation\prebuild.json
python tools\audit_portable_runtime.py postbuild --root ..\dist\Lyria_0.12.0.dev0_Qt\Lyria --prebuild-report ..\validation\prebuild.json --report ..\dist\Lyria_0.12.0.dev0_Qt\Lyria\portable-audit.json --run-binaries
```

A postbuild audit without `--run-binaries` is explicitly a static check. The switch
is rejected outside Windows; it does not create a cross-compilation claim.

## Actual resources and routing

- FFmpeg CLI: `_internal/resources/ffmpeg.exe`, used for local ASS rendering and
  retained audio extraction. Pre/postbuild use the exact binary with a restricted
  PATH, require a working subtitles/libass filter, and compare the version to the
  restored build's FFmpeg README. That version comparison is not a legal verdict.
- ffprobe: not required by current production call sites. Metadata/PTS decoding
  uses PyAV. The contract records the reason; no unrelated executable is demanded.
- PyAV: `_internal/av/` extensions and `_internal/av.libs/` FFmpeg DLLs are separate
  from ffmpeg.exe. The spec explicitly preserves the av.libs layout. Prebuild
  captures these actual wheel files and postbuild compares their bytes, not just
  the presence of a directory. Linked library versions are recorded in preflight.
- OCR: all four named ONNX files under `_internal/resources/models/` are mandatory.
  Preflight loads each local model with ONNX Runtime CPU and checks embedded
  recognition dictionaries. This does not establish OCR accuracy. RapidOCR config
  and dictionary data remain bundled; only duplicate package ONNX files are excluded.
- Tesseract: `_internal/resources/tesseract/tesseract.exe`, all restored dependency
  files, and `tessdata/{eng,jpn,jpn_vert,chi_sim}.traineddata`. Pre/postbuild initialize each
  language on a local blank image with the explicit bundled model directory.
  The project defaults to Tesseract, and Chinese QC defaults to chi_sim even for
  a Japanese source; the original three-language handoff is insufficient. A
  filename-only language listing is not enough, and no developer PATH installation
  is used to satisfy the check.
- Qt/PySide: native bindings/libraries, Windows platform plugin, SVG image plugin,
  a multimedia backend, and the QML modules imported by the app. A QML module's
  actual qmldir plugin declaration must resolve to a bundled DLL. PyInstaller's Qt
  hooks collect more modules than this minimum; the report inventories every
  collected qmldir for review rather than asserting they are all needed/licensable.
- ONNX/DirectML, regex, NumPy, OpenCV and Pillow: required native components are
  explicitly checked. Every packaged DLL/PYD/EXE receives a PE x86_64 header sanity
  check. This is not equivalent to loading every extension in the frozen app.
- Every source resource, QML asset, example, historical notice, copied installed
  metadata file and collected upstream notice is compared by SHA-256. Empty wheel
  REQUESTED marker files are valid and still hashed; empty required models/native
  components are not. Escaping paths cannot satisfy the checks.

The preflight verifies all exact requirements pins and the installed runtime
Requires-Dist closure. CPU and DirectML wheels must not coexist. The wrapper
uninstalls both before reinstalling the Windows pins, because uninstalling just
one overlapping wheel can remove files still recorded by the other.

## Notices and provenance

Historical `licenses/` and THIRD_PARTY descriptions are retained, not relabeled as
new evidence. The spec now copies actual installed runtime distribution metadata
and license/notice files from wheel records. The audit reports each package's
version, declared license text and copied notice hashes; a missing notice is an
explicit unresolved warning. Some Qt/RapidOCR wheels declare a license without
including a license file. That is not resolved by copying a different package's
notice, inventing terms, or marking the release compliant.

`distribution_license_review_complete` and `windows_acceptance_complete` remain
false even after all technical checks pass. Review of Python/PyInstaller bootloader
notices, actual Qt optional modules and third-party dependencies, FFmpeg/PyAV build
configuration/source availability, Tesseract/traineddata and ONNX model provenance,
and applicable redistribution obligations is a separate human release gate.
No external binaries, models, fonts or legal texts were downloaded in this change.

## Earlier Linux-input evidence and current separate preparation

The earlier audit of the active Linux regression tree on 2026-11-04 correctly reported these six intentionally absent Windows inputs:

1. resources/ffmpeg.exe
2. resources/tesseract/tesseract.exe
3. resources/tesseract/tessdata/eng.traineddata
4. resources/tesseract/tessdata/jpn.traineddata
5. resources/tesseract/tessdata/jpn_vert.traineddata
6. resources/tesseract/tessdata/chi_sim.traineddata

The four existing ONNX resources and the source UI/example/notice inputs are
present. The report is `../validation/portable-source-audit-qc-language-20261104.json` in the
cloud worktree, not a portable link or evidence that the missing Windows runtime
can be reconstructed from this source archive.

The regression suite uses real temporary directory trees and command-line report
checks, tiny synthetic PE headers, and isolated fake distribution metadata. Fake
Windows files are never executed. It covers each mandatory resource/native family,
wrong architecture, missing QML plugins/dictionaries/metadata, changed source and
native DLL hashes, stale or failed prebuild evidence, dependency conflicts/missing
notices, exact executable/model paths, and preservation of the release boundaries.
Runtime subprocess behavior is tested with an injected runner; real Windows loader
and OCR execution remain unrun. A complete frozen OCR workflow, actual video/audio,
IME/DPI/GPU interaction and the README acceptance list still require Windows.

Implementation references used for the layout (not legal conclusions):
- [PyInstaller 6.16 Qt hook layout](https://github.com/pyinstaller/pyinstaller/blob/v6.16.0/PyInstaller/utils/hooks/qt/__init__.py)
- [PyInstaller 6.16 QML hook](https://github.com/pyinstaller/pyinstaller/blob/v6.16.0/PyInstaller/hooks/hook-PySide6.QtQml.py)
- [Official PyAV hook source](https://github.com/pyinstaller/pyinstaller-hooks-contrib/blob/master/_pyinstaller_hooks_contrib/stdhooks/hook-av.py)

## Source identification (not restored inputs)

Version-matched primary download references and remaining static-extraction work are recorded in [Windows runtime sourcing](WINDOWS_RUNTIME_SOURCING_20261104.md). No binary retrieval, payload inspection, Windows execution, or license-compliance approval is implied by those references.

## Later runtime preparation

The original Windows resource archive was recovered and independently verified;
separate Windows input trees now pass source-only technical checks. A later
liblzma5.8.4 candidate changes exactly one of124 runtime inputs and preserves the
old files/rollback. The active Linux tree and source ZIP still do not include the
Windows resource set. Fixed Windows wheels have also been statically inspected,
revealing Qt over-collection and PyAV codec-license/source review gates. See
[runtime remediation](RUNTIME_REMEDIATION_20261104.md) and
[Qt collection scope](QT_PACKAGING_SCOPE_20261104.md). Neither a source-audit pass
nor those static findings is Windows execution or redistribution clearance.
