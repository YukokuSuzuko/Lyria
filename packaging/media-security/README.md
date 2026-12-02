# Media security rebuild for Windows x64

This directory builds the Lyria 0.6.4 media revision from the public application source at commit f5add411da84ba6425cd8976bd181026f81caa22. The application and its QML are the existing 0.6.4 release. The portable archive replaces five Qt-side FFmpeg DLLs and adds their notices. The Setup embeds the updated archive. AutoFind verifies the complete target and offers the full Setup if a baseline or output check fails.

## Release inputs

Use the versions and SHA-256 values in release-lock.json. Supply the original 0.6.4 portable and Setup to the package writer. The accepted build uses the five members of the official PySide6-Addons 6.11.2 Windows x64 wheel under PySide6. Qt Multimedia, the media plugin, PySide6 and shiboken6 stay at 6.8.3. The wheel is a build input and should not be installed into the editor environment.

The lock also identifies the signed FFmpeg 7.1.5 source, zlib 1.3.1, Qt/PySide sources, the PyAV 16.0.1 Windows wheel and its FFmpeg 8.0-2 recipe, the OpenCV 5.0.0.93 wheel and its vendor FFmpeg branch, and the standalone Gyan 9.0.2 full build. Relative DLL member names in the lock describe separate loaders. The absolute prefixes in the verbatim vendor configuration notices are upstream toolchain prefixes.

## Rebuild the original packages

Use Windows x64, CPython 3.14.8 with its bundled zlib-ng, and the .NET Framework 4.x 64-bit C# compiler. Run these commands from this directory with paths to your verified inputs. Choose a new output directory. The writers compare the finished archives and executables with the release hashes.

~~~~powershell
python build_portable.py --base-portable old/portable.zip --base-setup old/setup.exe --qt-wheel inputs/pyside6_addons-6.11.2-cp310-abi3-win_amd64.whl --output rebuilt
python managed_image.py --output rebuilt/stub
python build_autofind.py --target-portable rebuilt/Lyria-v0.6.4-Portable-Windows-x64.zip --target-setup rebuilt/Lyria-v0.6.4-Beta-Setup-x64.exe --base-033 old/0.33/setup.exe --base-034 old/0.3.4/setup.exe --base-061 old/0.6.1/setup.exe --public-034 public/0.3.4/setup.exe --output rebuilt
~~~~

The portable writer checks the original manifest, application and wheel. It reuses the exact original Setup stub. The separate stub build compiles setup/SetupStub.cs with the public application icon and verifies the resulting stub hash. The AutoFind build reconstructs its index from the three pinned historical baselines, includes the extra public 0.3.4 license files in its matching rules, and verifies its embedded data before compiling the Windows entry point. Each executable is checked again after restoring the original compiler-generated module identity and timestamp. These public build identifiers are recorded in the lock. No signing key is involved.

For a fresh source build of the editor, use the public LyriaQt.spec, its hooks and tools/portable_runtime_manifest.json with Windows x64 Python 3.12 and the pinned editor dependencies. The full public Git tree contains the original test suite. The source snapshot carries the project inputs relevant to the media rebuild. The public project snapshot removes one development-machine fallback from lyricsync/hardsub_burn.py. The accepted frozen program still contains the original public-base module. Its normal export path resolves the bundled FFmpeg first. The caller-supplied path, environment override, bundled and project-relative candidates, and PATH search remain available in the cleaned source. The original application module can be identified at the pinned Git commit. The original frozen editor also used external fonts, tools, dictionaries and native libraries. The media revision reused that frozen application; obtaining those external inputs is required for a separate full freeze.

## Rebuild the Qt-side FFmpeg libraries

For a source rebuild, run build_qt_ffmpeg.sh with the two pinned release tarballs and a new build directory from MSYS2 Bash in an x64 Visual Studio Native Tools environment. The script needs MSVC, Ninja, CMake, GNU make, NASM and pkg-config. See the vendor configuration in notices/Qt-FFmpeg.json and the Qt build documentation. The accepted packages use the official wheel DLLs. A toolchain rebuild may generate different DLL identities. The package writer accepts the official wheel hashes.

[Qt security advisory](https://www.qt.io/blog/security-advisory-cve-2026-8461) · [Qt Windows FFmpeg build instructions](https://doc.qt.io/qt-6/qtmultimedia-building-ffmpeg-windows.html)

## Binary distribution status

The Qt backend uses FFmpeg 7.1.5. The other two in-process FFmpeg builds require independent action before a formal binary release. The OpenCV Windows plugin matches its vendor artifact byte for byte. Its bundled MagicYUV decoder source matches upstream n7.1. The product's normal preview directly decodes video with PyAV 16.0.1. Its FFmpeg 8.0 library registers MagicYUV and its recipe leaves that decoder unchanged. FFmpeg lists the corresponding 8.0 branch fixes in 8.0.3. OpenCV's decoder presence is established, while use of its video-capture backend by the production editor has not been established.

[FFmpeg security releases](https://ffmpeg.org/security.html) · [OpenCV Windows plugin sources](https://github.com/opencv/opencv_3rdparty/tree/664c0098dcb47b361f20c1d6a518653c23f5f2b5) · [PyAV FFmpeg recipe](https://github.com/PyAV-Org/pyav-ffmpeg/tree/8.0-2)

The Gyan executable matches 9.0.2 full_build. The FFmpeg core revision, license and configure flags are identified. Exact revisions, downstream patches and build scripts for all statically linked third-party components have not been established. The configuration enables libraries including GnuTLS, libass, libjxl, x264, x265, libplacebo and libvmaf. The media source materials cover only the identified inputs. The historic notice inside the original package refers to materials assembled for that build. This project snapshot and the media materials do not certify complete corresponding source for the full distribution.

[Gyan 9.0.2 release](https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2) · [Maintainer's instructions on corresponding-source requests](https://github.com/GyanD/codexffmpeg/issues/260)
