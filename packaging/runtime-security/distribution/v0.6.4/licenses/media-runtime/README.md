# Windows media libraries for Lyria 0.6.4

* Qt Multimedia and PySide6 6.8.3 load the Qt-vendor FFmpeg 7.1.5 libraries from PySide6. Their original Qt configuration, licenses and file identities are under licenses/media-security.
* Video preview and OCR frame decoding use the PyAV 16.0.1 bindings. The extension import names refer to the FFmpeg 8.1.2 libraries from the official av 18.0.0 x64 wheel. The import changes and the vendor source recipe are specified in packaging/runtime-security. The donor DLLs retain their official bytes.
* OpenCV 5.0.0.93 supplies image operations for OCR, matching and transformations. The external OpenCV FFmpeg n7.1 video-capture plugin is excluded from this build.
* Export uses the MSYS2 UCRT64 FFmpeg 9.0.2-4 executable and its packaged shared libraries. See licenses/media-runtime/MSYS2 for the package license declarations and supplied notices.

The public source package documents the upstream FFmpeg fixes, release inputs and build steps. The application version remains 0.6.4. Use a fresh portable directory for a same-version replacement.
