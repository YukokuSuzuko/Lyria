# Lyria v0.6.4 Windows x64 · 媒体安全修订 2026-12-02

Qt Multimedia 继续使用 Qt / PySide6 6.8.3 的媒体插件。其动态加载的 FFmpeg 从 7.1 更新到 7.1.5，对应 CVE-2026-8461。五个动态库来自 Qt Project 官方 PySide6-Addons 6.11.2 Windows x64 wheel。兼容的动态库可以在程序关闭时替换。精确文件名、ABI、构建参数、许可和 SHA-256 见同目录 Qt-FFmpeg.json。应用版本仍为 0.6.4。

* Qt/PySide6/shiboken6 源码与重链接材料见 https://download.qt.io/archive/qt/6.8/6.8.3/ 和 https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.8.3 。Qt 框架与 Python 绑定保留既有许可。FFmpeg 7.1.5 的五个独立 DLL 均报告 LGPL 2.1 或以后版本。zlib 1.3.1 采用 zlib 许可证。
* PyAV 16.0.1 的 FFmpeg 8.0 位于 _internal/av.libs，有带散列后缀的 DLL。构建配置、编解码器许可及构建脚本见 PyAV-16.0.1-and-av.libs。OpenCV 5.0.0.93 使用 _internal/cv2/opencv_videoio_ffmpeg500_64.dll，官方 Windows 插件来源为 opencv_3rdparty 的 ffmpeg/5.x_20260602，FFmpeg 源基线为 n7.1。OpenCV 的原始声明位于 _internal/cv2/LICENSE*.txt。独立命令行工具 _internal/resources/ffmpeg.exe 为 Gyan 9.0.2-full_build，构建配置见 FFmpeg-CLI-9.0.2。三条独立链路保留原有二进制。本次安全修订验证范围是 Qt 插件加载的五个 DLL。
* 随本地交付提供 Lyria-v0.6.4-Media-Security-Corresponding-Sources.zip。原始源码、签名和上游构建资料随组件分别归档。Qt 官方公告 https://www.qt.io/blog/security-advisory-cve-2026-8461 。FFmpeg 发行源代码 https://ffmpeg.org/releases/ffmpeg-7.1.5.tar.xz 。Qt 官方 Windows 构建说明 https://doc.qt.io/qt-6/qtmultimedia-building-ffmpeg-windows.html 。

同版本旧副本应另行解压至空目录，启动新目录里的 v0.6.4/Lyria.exe。内置版本检查将两个版本都识别为 0.6.4。AutoFind 按旧文件清单及散列匹配；拒绝不匹配来源时，可将完整 Setup 安装到新的空目录。
