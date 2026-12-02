# Lyria 0.6.4 Windows x64 media runtime

The portable ZIP, Setup and universal update share the manifest listed in `package-identities.json` and `update-identities.json`. The Lyria application image and Qt/QML UI are those of 0.6.4. The project source is based on public commit `f5add411da84ba6425cd8976bd181026f81caa22`. The frozen executable retains its original bytes. The source drops a machine-specific FFmpeg fallback and the real-FFmpeg test fixture calls the same resolver as the application.

| Consumer | Shipped runtime | Origin |
| --- | --- | --- |
| Qt Multimedia | PySide6 6.8.3 FFmpeg plugin and five FFmpeg 7.1.5 libraries | The Qt revision in `../media-security/` records the official donor wheel, ABI and source identities. |
| PyAV media preview | PyAV 16.0.1 binding and FFmpeg 8.1.2 | The original 48 CPython extension modules use the official `av` 18.0.0 wheel's 25 DLLs. `prepare_pyav.py` validates every redirected import and its exports. |
| OpenCV / RapidOCR | OpenCV 5.0.0.93 core image processing | The Windows FFmpeg video-capture plugin is excluded from both PyInstaller specifications. OCR uses image operations. |
| External FFmpeg exporter | MSYS2 UCRT64 FFmpeg 9.0.2-4 | The executable and its 115 accompanying DLLs come from 89 separately identified official packages. See `runtime-lock.json` and `msys-source-lock.json`. |

The PyAV donor adds decoders and encoders and retains the baseline's decodable codec IDs. Its low-level Speex encoder and several alternative decoder implementation names differ from the earlier wheel. Lyria's preview and H.264/HEVC export workflows use the packaged paths described above. The standalone CLI has its own encoder, protocol and filter inventory.

## Rebuild the distribution

Use Windows x64, CPython 3.14.8 with its bundled ZIP writer, .NET Framework 4.x x64 C# compiler and the exact input hashes recorded in the locks. Set `PYTHONPATH` or install `pefile` for the PyAV preparation script. Directory arguments below refer to caller-selected locations. All output directories must be newly chosen.

1. Recreate or obtain the preceding Qt-only portable and Setup identified by SHA-256 in `runtime-lock.json`. The scripts in `../media-security/` describe the base revision and its Setup and AutoFind sources.
2. Run `python prepare_pyav.py --help` and supply the original PyAV 16.0.1 Windows CPython 3.12 wheel, the donor wheel specified in the lock, and a new overlay directory.
3. Run `python prepare_cli.py --cache cache --fetch --output cli` to verify the official package bytes and extract exactly the locked PE files. Omitting `--fetch` uses a prepopulated cache.
4. Run `python build_packages.py --base-portable qt-portable.zip --base-setup qt-setup.exe --pyav-overlay overlay --cli-runtime cli --output products`. The writer verifies its inputs, reconstructs the full file manifest and checks the two output hashes.
5. Run `python build_update.py --products products --base-033 v033.exe --base-034 v034.exe --base-061 v061.exe --public-034 public-v034.exe --output updates`. The three historical manifests and public 0.3.4 identity are pinned in the preceding release lock. The writer builds the original C# AutoFind sources against the new target and verifies the resulting executable.
6. Run `python fetch_sources.py --output upstream` to collect and verify the pinned PyAV and MSYS2 upstream source inputs. The option `--include-build-environment` adds the source packages recorded for the FFmpeg UCRT64 build environment.

Qt Multimedia and PyAV keep separate DLL search paths. The external CLI resolves its shipped dependencies alongside its executable. The local updater accepts exact source and target manifests. The public 0.3.4 distribution follows the full-Setup fallback. An installation already reporting 0.6.4 requires a separate portable copy or manual deployment.

## Source provenance

The PyAV donor names FFmpeg 8.1.2-1. Its official successful build used recipe commit `a71bf9279f7a4659154b68ba6783e89be460bcd5`. The source lock includes the build recipe and all 20 upstream identities it declares. The source materials index describes the filtered upstream trees. The five MINGW64 runtime libraries match four historical packages. Run `python check_pyav_toolchain.py --donor wheel.whl --package-cache mingw64-cache` to verify the wheel's preserved content digests. Their source inputs are listed in `pyav-mingw-source-lock.json`. The core FFmpeg package records 145 UCRT64 build-environment packages corresponding to 135 original source packages. Separate header and static-library inputs of individual component builds are listed in `component-build-inputs.json`. MSYS2 source package hashes, detached signatures and PKGBUILD digests are recorded independently from the extracted binary hashes. The stage archives include the notices from their installed packages and upstream source releases.

- Qt advisory: https://www.qt.io/blog/security-advisory-cve-2026-8461
- FFmpeg security releases: https://ffmpeg.org/security.html
- PyAV donor build: https://github.com/PyAV-Org/pyav-ffmpeg/actions/runs/28393781929
- MSYS2 FFmpeg: https://packages.msys2.org/package/mingw-w64-ucrt-x86_64-ffmpeg
