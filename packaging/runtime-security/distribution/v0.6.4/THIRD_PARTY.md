# Third-party notices

Lyria uses PySide6 and Qt 6.8.3. Qt Multimedia loads the FFmpeg 7.1.5 shared libraries. PyAV uses its separate FFmpeg 8.1.2 shared libraries. The command-line exporter uses MSYS2 UCRT64 FFmpeg 9.0.2-4. OpenCV supplies image processing for OCR. The applicable licenses and copyrights accompany these components under `licenses/`. Package identities, recipes and official source locations are in the project's `packaging/runtime-security/` directory.

The application requests Microsoft YaHei UI for its Windows interface and Microsoft YaHei as a subtitle default. The font families are supplied by the operating system. ASS subtitle files refer to the selected family by name.

Tesseract's PDF glyphless font is copyright 2020 Google Inc., authored by Zdenko Podobny and covered by Apache-2.0. The Tesseract source includes the font in `pdf_ttf.h`. Pillow's default Aileron subset is based on Sora Sagano's Aileron, distributed under No Rights Reserved. The bundled Pillow license is MIT-CMU. Pillow's courB08 bitmap fallback derives from Adobe Courier Bold, copyright 1984 and 1987 Adobe Systems, Inc., with portions copyright 1988 Digital Equipment Corporation. Its copyright and permission notice is included in `licenses/media-runtime/upstream-notices/Pillow-courB08/NOTICE.txt`.

The Qt, Python, RapidOCR, Tesseract, ONNX Runtime, FlatBuffers, OpenCC and other dependency notices accompany the distribution. Optional external alignment and voice-separation model packages have separate terms. NextFire's Japanese karaoke model is CC-BY-NC-SA-4.0. Optional pykakasi is GPL-3.0-or-later. Model and font authors retain their respective rights.

- Qt licensing: https://doc.qt.io/qt-6/licensing.html
- Tesseract font source: https://github.com/tesseract-ocr/tesseract/blob/5.5.3/src/api/pdf_ttf.h
- Pillow license: https://github.com/python-pillow/Pillow/blob/13.0.0/LICENSE
- Aileron: https://dotcolon.net/font/aileron/
- FFmpeg: https://ffmpeg.org/legal.html
- PyAV: https://github.com/PyAV-Org/PyAV
- OpenCV: https://github.com/opencv/opencv
