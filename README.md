# Lyria STUDIO

面向 Windows 的本地歌词打轴、硬字幕 OCR 提取与双语字幕校对工具，基于 Qt Quick 与 Python 构建。

软件围绕视频画面、音轨波形/频谱与双语文本组织工作区，提供从自动生成时间轴初稿、原译文配对、ASS 特效排版预览到字幕导出与硬字幕压制的完整本地工作流。

## 下载与安装

最新测试版 **v0.6.4（Windows 10 / 11 x64）** 已在 [GitHub Releases](https://github.com/YukokuSuzuko/Lyria/releases/tag/v0.6.4) 发布，提供三种下载方式：

- **完整安装包（Setup）**：[`Lyria-v0.6.4-Beta-Setup-x64.exe`](https://github.com/YukokuSuzuko/Lyria/releases/download/v0.6.4/Lyria-v0.6.4-Beta-Setup-x64.exe)（约 611 MB）  
  首次安装，或增量更新器无法识别现有安装时，请直接下载此版本安装。
- **便携版（Portable）**：[`Lyria-v0.6.4-Portable-Windows-x64.zip`](https://github.com/YukokuSuzuko/Lyria/releases/download/v0.6.4/Lyria-v0.6.4-Portable-Windows-x64.zip)（约 611 MB）  
  绿色免安装压缩包，解压后直接运行。
- **增量更新工具（Delta AutoFind）**：[`Lyria-v0.6.4-Universal-Delta-AutoFind-Windows-x64.exe`](https://github.com/YukokuSuzuko/Lyria/releases/download/v0.6.4/Lyria-v0.6.4-Universal-Delta-AutoFind-Windows-x64.exe)（约 111 MB）  
  面向已有兼容旧版用户的增量升级工具（**不是完整安装包**）。启动后会自动核对旧版安装文件，能否增量升级以识别结果为准；升级后将生成独立的 `v0.6.4` 目录，不会覆盖旧安装。

<details>
<summary>查看 v0.6.4 发布文件 SHA-256 校验值</summary>

| 文件名 | 大小（字节） | SHA-256 |
| :--- | ---: | :--- |
| `Lyria-v0.6.4-Beta-Setup-x64.exe` | `641,047,153` | `a9a0989fb13ee12b6cc8bb073cb70913e0b5ce2a888eb8ffa926eb08e20021b5` |
| `Lyria-v0.6.4-Portable-Windows-x64.zip` | `640,981,553` | `7ec41e39dc314a1978241ee5a548a08ad604e0a52d6d4d60ec2cf980880ad64b` |
| `Lyria-v0.6.4-Universal-Delta-AutoFind-Windows-x64.exe` | `116,510,256` | `6f89fd5fb92a124fe4be28f8e99466a7693310857289a6298f1a80688fcc2d2c` |

</details>

OCR 组件（PP-OCRv4 / PP-OCRv6 / Tesseract）及人声分离、歌词对齐、语音听写等可选模型可在软件的「模型下载与加速」窗口按需下载或从本地导入。本源码仓库不包含模型权重、Windows 安装包或增量更新器。

## v0.6.4 变更与近期演进

- **v0.6.4 核心修正与发布**：
  - 音频自动打轴模式下，只导入音视频时留在导入阶段，可继续导入演唱原词。
  - 正常有效的自动打轴结果可直接编辑和导出，无需逐句手动确认；既有人工编辑和冲突保护继续生效。
  - 日语读音的批量确认按钮按当前可操作的条目正确计数。
  - 可在软件中检查官方 Release；下载由用户确认，不会自动安装。
  - 正式发布 Windows x64 完整安装包、便携版及通用增量更新工具（AutoFind）。
- **相较早期公开版（v0.3.4）的主要升级**：
  - **全宽 ASS 特效工作台与原生 `libass` 预览**：支持「四窗打轴 / 全宽特效」双模式切换，内置双层发光、多款渐变染色、淡入淡出、位移 / 3D 透视、裁剪遮罩、行内 SVG 矢量图形、可视化色盘与画面独立拖拽定位。
  - **一键硬字幕视频压制**：基于内置 FFmpeg + `libass` 直接压制 H.264 / HEVC 的 MP4 / MKV 硬字幕成片，支持硬件编码器自动检测与软件编码回退。
  - **完整双语工作流与纯音频可视化**：支持确认式双语配对、时间轴与核对列表双语同屏对照、原词内联编辑，以及 ASS / SRT / LRC / 硬字幕全格式双语导出；纯音频歌曲打轴模式提供声波可视化舞台与字幕预览。
  - **按需组件下载与安装包瘦身**：OCR 模型与 Tesseract 均支持从模型中心按需下载与校验，显著缩减基础安装包体积；新增可选本地 MCP 协议服务接口。

## 工作流程

启动页与工作区左上角模式菜单提供三种制作入口，可根据手头素材切换：

1. **AI 自动对轴**：输入音视频与演唱原词，调用本地对齐模型生成句级时间轴（日语歌曲默认使用 `NextFire`，亦可选 `Qwen3`），支持先行分离伴奏以降低乐器干扰。
2. **画面字幕 OCR**：在视频预览中框选最多四个硬字幕区域，按设定采样率识别文字出现与消失的帧边界；识别结果可进入「OCR / 译文 / 原文」三栏配对台完成原译文对应。
3. **手动模式**：直接导入现有字幕、纯文本歌词或新建空白工程，对照视频画面、80% 默认增益频谱与音频波形手动打轴、切分、合并并调整样式。

![启动页](docs/images/startup-page.png)

## 主要功能

- **音画与频谱联动**：支持真实视频帧步进、音频波形与频谱视图切换（可切换查看原声或分离后人声），核对栏支持「帧数 / 分秒」显示并与时间轴刻度同步；纯音频打轴模式支持动态声波舞台与字幕叠加预览。
- **时间轴与多选编辑**：支持片段拖拽、入出点吸附、剃刀切分（`C`）、参考标记点（`M`）、`Ctrl / Shift` 多选合并及批量指定说话人或样式，编辑操作均接入撤销/重做栈。
- **原译文分离与双语配对**：演唱原文与中文译文独立存储，避免对齐模型误将译文当作演唱内容；配对工作台支持按行预配、手动拖拽拆合、错位微调及整步撤销，并支持在时间轴与核对列表双语同屏对照。
- **ASS 特效工作台与样式管理**：提供全宽 ASS 特效工作台（双层发光、渐变染色、淡入淡出、位移透视、裁剪遮罩、SVG 矢量与 `libass` 实时预览）以及左右双栏「字幕样式管理器」（本地样式库与工程互传、ASS 样式导入导出、缺字检测字体预览）。
- **字幕导出与硬字幕压制**：支持导出 UTF-8（含 BOM）单语或双语 `.ass`、`.srt` 与 `.lrc` 文件，或一键压制带完整 ASS 特效的 MP4 / MKV 硬字幕视频，保留原始工程与导入素材不被覆盖。
- **本地 MCP 接口与更新检查**：支持按需开启本地 MCP 服务供外部工具协助读取与校对工程；内置官方 Release 检查（仅在用户确认后下载，不自动静默安装）。

| 校对主工作区（声波舞台与双语预览） | 全宽 ASS 特效工作台与 libass 预览 |
| :---: | :---: |
| ![校对主工作区](docs/images/review-workspace.png) | ![全宽 ASS 特效工作台](docs/images/fx-studio.png) |

| OCR 与译文配对台 | 双语导出与硬字幕视频压制 |
| :---: | :---: |
| ![OCR 与译文配对台](docs/images/ocr-pairing.png) | ![双语导出与硬字幕视频压制](docs/images/export-hardsub.png) |

| 双栏字幕样式管理器 | 字体与样式实时预览 |
| :---: | :---: |
| ![字幕样式管理器](docs/images/style-manager.png) | ![字体与样式实时预览](docs/images/style-preview.png) |

## 适用边界与注意事项

- **识别与对齐局限**：自动对轴在单人清晰演唱段落表现较好，多人合唱、厚重和声或词句交叠处容易产生漂移；画面 OCR 仅针对整句直切、无动态特效的硬字幕设计，渐入渐出、逐字浮现或复杂花字容易漏识或产生边界偏差。自动化结果仅作初稿辅助，成片导出前需人工复核。
- **按需下载模型的独立许可**：软件本体不包含外部大模型权重。在模型中心按需下载的 `NextFire/mms-300m-ForcedAligner-karaoke-ja-Latn` 模型权重遵循 **CC-BY-NC-SA-4.0（仅限非商业用途）**，不受本仓库软件源码 GPL-3.0 协议覆盖，使用前请留意模型页面所示许可条款。
- **测试版说明**：项目当前处于测试阶段，工程格式与部分内部接口仍可能随后续版本演进调整，重要字幕工程建议定期备份。

## 从源码运行

开发环境需准备 Windows 10 / 11（x64）与 Python 3.12：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.qt.txt -r requirements.qt.tests.txt

# 启动桌面端界面
python app_qt.py

# 运行无界面回归测试
$env:QT_QPA_PLATFORM = "offscreen"
python -m pytest
```

完整 Windows 打包需预先准备不随 Git 仓库提供的本地运行时（包括 FFmpeg、libass、Noto CJK 字体等）。精确输入见 [运行时清单](tools/portable_runtime_manifest.json) 与 [构建说明](docs/DEVELOPMENT.md)。界面截图基于 v0.6.4 测试版演示工程实机截取。

## 目录结构

- `app_qt.py`：Qt Quick 桌面端主程序入口
- `desktop_qt/`：Qt / QML 界面组件、控制器 `Bridge`、对话框、样式管理、特效工作台与字体预览
- `lyricsync/`：字幕数据模型、工程读写、导出与硬字幕压制器、画面 OCR、音频对齐及 MCP 服务逻辑
- `design/`：应用图标与界面 SVG 图标资源
- `examples/`：合成演示字幕与工程样例
- `tests/`：后端与桌面界面自动化测试
- `packaging/`：Windows 打包脚本、Spec 配置与细分依赖锁定清单
- `tools/`：构建检查、隔离测试桌面与环境辅助脚本
- `docs/`：架构与第三方二进制对照说明文档
- `licenses/`、[第三方依赖说明](docs/THIRD_PARTY.md)：第三方依赖归属与许可证存档

## 许可证与第三方声明

- 本仓库自有源代码基于 [GNU General Public License v3.0 (GPL-3.0)](LICENSE) 发布，并附有针对系统及硬件加速运行库的 [GPL-3.0 第 7 条附加许可声明](licenses/ADDITIONAL_PERMISSION_RUNTIME.txt)。
- 源码依赖、字体使用边界与外部模型归属说明见 [THIRD_PARTY.md](docs/THIRD_PARTY.md) 及 [`licenses/`](licenses/) 目录。
- 较早公开安装包的组件及对应源码见 [历史二进制组件清单](docs/THIRD_PARTY_BINARIES.md)，该清单不是 v0.6.4 的再分发核验记录。
