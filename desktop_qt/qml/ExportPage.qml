import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Panel {
    id: page
    required property var controller
    required property var state
    readonly property var project: state.project || ({})
    readonly property int count: state.exportRowCount || 0
    readonly property int readyCount: state.exportReadyCount || 0
    readonly property var omissions: (state.export || {}).omissions || []
    readonly property string omissionSignature: JSON.stringify(omissions)
    readonly property var warnings: (state.export || {}).warnings || []
    readonly property var compatibilityWarnings: (state.export || {}).compatibilityWarnings || []
    readonly property string contentMode: (state.view || {}).subtitleContentMode || "main"
    property bool srtBom: true
    property string hardsubContainer: "mp4"
    property string hardsubCodec: "h264"
    property string hardsubEncoder: "auto"
    property string hardsubQuality: "balanced"
    readonly property var hardsubState: (state.export || {}).hardsub || ({})
    readonly property bool hasVideoInput: !!((state.inputs || {}).videoPath)
    readonly property var taskState: state.task || ({})
    onOmissionSignatureChanged: if (omissionAcknowledged) omissionAcknowledged.checked = false
    signal returnToReview()
    function cmd(name, payload) { controller.command(name, payload || {}) }
    ScrollView {
        id: scroll
        anchors.fill: parent; anchors.margins: 26
        contentWidth: availableWidth; contentHeight: exportContent.height; clip: true
        Component.onCompleted: { if (contentItem) contentItem.interactive = false }
        SmoothWheelScroll { flickable: scroll.contentItem; scrollBar: scroll.ScrollBar.vertical }
    Item {
        id: exportContent
        width: scroll.availableWidth; height: Math.max(page.height - 52, exportCol.implicitHeight + 24)
    ColumnLayout {
        id: exportCol
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; spacing: 16
        Label { textFormat: Text.PlainText; text: "导出字幕与视频压制"; font.pixelSize: 20; font.weight: Font.DemiBold; color: Theme.ink }
        Label { textFormat: Text.PlainText; text: "支持导出 ASS / SRT / LRC 字幕，或使用内置 FFmpeg + libass 一键压制硬字幕 MP4 / MKV 成片（导出前请记得保存工程）。"; font.pixelSize: 12; color: Theme.label; Layout.fillWidth: true; wrapMode: Text.Wrap }
        Flow {
            Layout.fillWidth: true; spacing: 10
            Badge { text: page.readyCount + " / " + page.count + " 句可正式导出"; foreground: page.readyCount === page.count && page.count > 0 ? Theme.green : Theme.amber; fill: page.readyCount === page.count && page.count > 0 ? Theme.greenBg : Theme.amberBg }
            Badge { text: page.project.dirty ? "有修改未保存" : page.project.path ? "工程已保存" : "工程尚未保存"; foreground: page.project.dirty ? Theme.amber : Theme.green; fill: page.project.dirty ? Theme.amberBg : Theme.greenBg }
            Badge { text: page.count === 0 ? "暂无字幕" : page.project.unexported ? "最新修改未导出" : "已导出最新字幕" }
            ActionButton {
                objectName: "exportRevealFolderBtn"
                visible: !!((page.state.export || {}).lastExportedPath)
                text: "打开上次导出所在文件夹"
                compact: true
                emphasized: true
                onClicked: page.cmd("export.revealLast")
            }
        }
        Rectangle {
            Layout.fillWidth: true; Layout.preferredHeight: 94; radius: 10; color: Theme.slab
            Label { textFormat: Text.PlainText; anchors.fill: parent; anchors.margins: 14; text: "时间轴说明\n帧号从 1 开始，入点与出点均包含在内。导出 ASS / SRT 按视频画面时间精确转换（支持可变帧率 VFR），结束时间对齐出点帧末尾。"; color: Theme.label; font.pixelSize: 12; wrapMode: Text.Wrap; lineHeight: 1.55 }
        }
        Rectangle {
            objectName: "srtOptionsCard"
            Layout.fillWidth: true; implicitHeight: srtCol.implicitHeight + 24; radius: 10; color: Theme.paper; border.color: Theme.lineSoft
            ColumnLayout {
                id: srtCol
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12; spacing: 8
                Label { textFormat: Text.PlainText; text: "字幕内容与双语设置"; font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.ink }
                Label { textFormat: Text.PlainText; text: "同时用于字幕预览、ASS、SRT、LRC 和硬字幕视频。"; font.pixelSize: 11; color: Theme.muted; wrapMode: Text.Wrap; Layout.fillWidth: true }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Repeater {
                        model: [
                            {key: "bilingual_source_first", label: "双语（原文在上 · 译文在下）"},
                            {key: "bilingual_trans_first", label: "双语（译文在上 · 原文在下）"},
                            {key: "main", label: "仅当前主轨"},
                            {key: "source_only", label: "仅原文歌词"}
                        ]
                        ActionButton {
                            required property var modelData
                            objectName: "srtMode_" + modelData.key
                            text: modelData.label
                            compact: true
                            checked: page.contentMode === modelData.key
                            onClicked: page.cmd("view.subtitleContentMode", {mode: modelData.key})
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Label {
                        textFormat: Text.PlainText
                        text: "卡拉 OK 逐字字幕："
                        color: Theme.label
                        font.pixelSize: 12
                        height: 28
                        verticalAlignment: Text.AlignVCenter
                    }
                    Repeater {
                        model: [
                            {id: "off", label: "关闭"},
                            {id: "inline_kf", label: "单行 \\kf"},
                            {id: "furigana_dual", label: "双层假名注音"},
                            {id: "aegisub_templater", label: "Aegisub 模板"}
                        ]
                        ActionButton {
                            required property var modelData
                            objectName: "exportKaraokeMode_" + modelData.id
                            text: modelData.label
                            compact: true
                            checked: ((page.state.settings || {}).karaokeExportMode || "off") === modelData.id
                            onClicked: page.cmd("karaoke.setExportMode", {mode: modelData.id})
                        }
                    }
                }
                Flow {
                    visible: ((page.state.settings || {}).karaokeExportMode || "off") !== "off"
                    Layout.fillWidth: true; spacing: 8
                    Label {
                        textFormat: Text.PlainText
                        text: "扫字标签："
                        color: Theme.label
                        font.pixelSize: 12
                        height: 28
                        verticalAlignment: Text.AlignVCenter
                    }
                    Repeater {
                        model: [
                            {id: "kf", label: "\\kf 扫字"},
                            {id: "k", label: "\\k 硬切"},
                            {id: "ko", label: "\\ko 描边"}
                        ]
                        ActionButton {
                            required property var modelData
                            objectName: "exportKaraokeTag_" + modelData.id
                            text: modelData.label
                            compact: true
                            checked: ((page.state.settings || {}).karaokeTag || "kf") === modelData.id
                            onClicked: page.cmd("karaoke.setExportMode", {tag: modelData.id})
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Label {
                        textFormat: Text.PlainText
                        text: "同屏歌词排版："
                        color: Theme.label
                        font.pixelSize: 12
                        height: 28
                        verticalAlignment: Text.AlignVCenter
                    }
                    Repeater {
                        model: [
                            {lines: 1, label: "1 句标准单行"},
                            {lines: 2, label: "2 句 KTV 上下交替"},
                            {lines: 3, label: "3 句同屏滚动"}
                        ]
                        ActionButton {
                            required property var modelData
                            objectName: "exportSimLines_" + modelData.lines
                            text: modelData.label
                            compact: true
                            checked: Number(((page.state.settings || {}).simultaneousLines) || 1) === modelData.lines
                            onClicked: page.cmd("settings.set", {key: "simultaneousLines", value: modelData.lines})
                        }
                    }
                }
                Flow {
                    visible: Number(((page.state.settings || {}).simultaneousLines) || 1) >= 2
                    Layout.fillWidth: true; spacing: 8
                    Label {
                        textFormat: Text.PlainText
                        text: "KTV 提前预显："
                        color: Theme.label
                        font.pixelSize: 12
                        height: 28
                        verticalAlignment: Text.AlignVCenter
                    }
                    Repeater {
                        model: [0.5, 1.0, 1.5, 2.5]
                        ActionButton {
                            required property real modelData
                            objectName: "exportLeadIn_" + String(modelData).replace(".", "_")
                            text: modelData.toFixed(1) + " 秒"
                            compact: true
                            readonly property real curLead: Number(((page.state.settings || {}).karaokeLeadInSeconds !== undefined) ? page.state.settings.karaokeLeadInSeconds : 1.5)
                            checked: Math.abs(curLead - modelData) < 0.05
                            onClicked: page.cmd("settings.set", {key: "karaokeLeadInSeconds", value: modelData})
                        }
                    }
                }
                Check {
                    id: srtBomCheck
                    objectName: "srtBomCheck"
                    text: "SRT 使用带 BOM 的 UTF-8 编码（默认，优先兼容本地播放器；取消勾选用标准无 BOM UTF-8）"
                    checked: page.srtBom
                    onToggled: page.srtBom = checked
                }
            }
        }
        Label { textFormat: Text.PlainText; text: page.project.path || "尚未保存工程文件"; font.pixelSize: 11; color: Theme.muted; Layout.fillWidth: true; elide: Text.ElideMiddle }
        Flow { Layout.fillWidth: true; spacing: 8
            ActionButton { text: "保存工程"; glyph: "save"; onClicked: page.cmd("project.save") }
            ActionButton { text: "工程另存为…"; onClicked: page.cmd("project.saveAs") }
        }
        Flow { visible: page.warnings.length > 0; Layout.fillWidth: true; spacing: 8
            Badge { text: page.warnings.length + " 条导入警告" + ((page.state.export || {}).warningsAcknowledged ? " · 已查看" : " · 待查看"); foreground: Theme.amber; fill: Theme.amberBg }
            ActionButton { text: "查看导入警告…"; compact: true; onClicked: page.cmd("project.reviewWarnings"); tip: "查看导入时的格式警告，确认无误后即可导出正式字幕" }
        }
        Label { textFormat: Text.PlainText; text: page.count - page.readyCount > 0 ? "还有 " + (page.count - page.readyCount) + " 句待确认，可返回继续核对，或随时先导出草稿 ASS / 草稿 SRT。" : "当前字幕已满足确认条件。"; font.pixelSize: 12; color: page.count - page.readyCount > 0 ? Theme.amber : Theme.label; wrapMode: Text.Wrap; Layout.fillWidth: true }
        Check { id: skipMissing; objectName: "skipMissingTimes"; text: "导出草稿时跳过未打轴的句子"; onToggled: omissionAcknowledged.checked = false }
        Rectangle {
            objectName: "exportOmissions"
            visible: page.omissions.length > 0
            Layout.fillWidth: true; Layout.preferredHeight: visible ? Math.min(200, 45 + page.omissions.length * 52) : 0
            radius: 9; color: Theme.amberBg; border.color: "#EDDABF"
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 10; spacing: 6
                Label { textFormat: Text.PlainText; text: (skipMissing.checked ? "导出草稿将跳过以下 " : "以下 ") + page.omissions.length + " 句" + (skipMissing.checked ? "：" : "缺少有效时间轴，请先补全或勾选上方“跳过”"); color: Theme.amber; font.pixelSize: 11; Layout.fillWidth: true; wrapMode: Text.Wrap }
                ListView {
                    Layout.fillWidth: true; Layout.fillHeight: true; clip: true; model: page.omissions
                    ScrollBar.vertical: ScrollBar { }
                    delegate: Label {
                        required property var modelData
                        textFormat: Text.PlainText
                        width: ListView.view.width
                        text: "第 " + modelData.number + " 句 · " + (modelData.chinese || "（空白译文）") + "\n原因：" + modelData.reason
                        color: Theme.label; font.pixelSize: 11; wrapMode: Text.Wrap; padding: 5
                    }
                }
            }
        }
        Check { id: omissionAcknowledged; objectName: "omissionAcknowledged"; visible: skipMissing.checked && page.omissions.length > 0; text: "确认跳过以上句子并导出草稿" }
        Label { textFormat: Text.PlainText; text: "提示：SRT / LRC 为纯文本格式，不保存 ASS 特效样式；标准 LRC 仅记录每句入点。"; color: Theme.muted; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true }
        Label {
            id: compatibilityHint; objectName: "exportCompatibilityHint"
            textFormat: Text.PlainText; text: page.compatibilityWarnings.join("\n")
            visible: page.compatibilityWarnings.length > 0
            color: Theme.muted; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
        }
        Flow { Layout.fillWidth: true; spacing: 8
            ActionButton { text: "返回逐句核对"; glyph: "arrow-l"; onClicked: page.returnToReview() }
            ActionButton { objectName: "exportDraftButton"; text: "导出草稿 ASS"; enabled: page.count > 0 && (page.omissions.length === 0 || skipMissing.checked && omissionAcknowledged.checked); onClicked: page.cmd("export.ass", {contentMode: page.contentMode, draft: true, skipMissingTimes: skipMissing.checked}) }
            ActionButton { objectName: "exportDraftSrtButton"; text: "导出草稿 SRT"; enabled: page.count > 0 && (page.omissions.length === 0 || skipMissing.checked && omissionAcknowledged.checked); onClicked: page.cmd("export.ass", {contentMode: page.contentMode, draft: true, skipMissingTimes: skipMissing.checked, format: "srt", srtMode: page.contentMode, srtBom: page.srtBom, directSrt: true}); tip: "无需逐句点满确认，按上方选项立即导出原生 SRT 草稿" }
            ActionButton { objectName: "exportFinalButton"; text: "导出 ASS 字幕"; glyph: "export"; emphasized: true; enabled: page.count > 0 && page.readyCount === page.count && page.omissions.length === 0 && (page.warnings.length === 0 || (page.state.export || {}).warningsAcknowledged === true); onClicked: page.cmd("export.ass", {contentMode: page.contentMode, draft: false}) }
            ActionButton { objectName: "exportFinalSrtButton"; text: "导出正式 SRT"; emphasized: true; enabled: page.count > 0 && page.readyCount === page.count && page.omissions.length === 0 && (page.warnings.length === 0 || (page.state.export || {}).warningsAcknowledged === true); onClicked: page.cmd("export.ass", {contentMode: page.contentMode, draft: false, format: "srt", srtMode: page.contentMode, srtBom: page.srtBom, directSrt: true}); tip: "仅导出纯净时间轴与文字（按上方内容模式与 BOM 设置）" }
            ActionButton { text: "导出 LRC"; enabled: page.count > 0 && page.readyCount === page.count && page.omissions.length === 0 && (page.warnings.length === 0 || (page.state.export || {}).warningsAcknowledged === true); onClicked: page.cmd("export.ass", {contentMode: page.contentMode, draft: false, format: "lrc"}); tip: "标准 LRC 仅记录每句入点，不含出点与样式" }
        }
        Rectangle {
            id: hardsubCard
            objectName: "hardsubExportCard"
            Layout.fillWidth: true; implicitHeight: hardsubCol.implicitHeight + 28; radius: 12
            color: Theme.paper; border.color: "#E3DAF2"; border.width: 1
            ColumnLayout {
                id: hardsubCol
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 14; spacing: 10
                RowLayout {
                    Layout.fillWidth: true; spacing: 8
                    Label { textFormat: Text.PlainText; text: "硬字幕视频压制 (FFmpeg + libass)"; font.pixelSize: 14; font.weight: Font.DemiBold; color: Theme.ink }
                    Badge {
                        objectName: "hardsubEncoderBadge"
                        text: page.hardsubState.probing
                            ? "正在检测硬件编码器…"
                            : (page.hardsubState.error
                                ? "检测失败 · 默认 CPU 编码"
                                : ("推荐编码：" + (page.hardsubState.recommended || "auto")))
                        foreground: page.hardsubState.error ? Theme.amber : "#5E3B9E"
                        fill: page.hardsubState.error ? Theme.amberBg : "#F1EAFE"
                    }
                    Item { Layout.fillWidth: true }
                    ActionButton {
                        objectName: "hardsubProbeButton"
                        text: page.hardsubState.probing ? "检测中…" : "重新检测编码器"
                        compact: true; enabled: !page.hardsubState.probing
                        onClicked: page.cmd("export.probeEncoders", {codecFamily: page.hardsubCodec, force: true})
                    }
                }
                Label {
                    textFormat: Text.PlainText
                    text: page.hasVideoInput
                        ? "直接将当前工程全部 ASS 特效（含双层发光、渐变、位移透视与 SVG 矢量）原汁原味烧录进成品视频；硬件编码不可用时自动平滑回退 libx264。"
                        : "请先在「导入」页导入源视频，即可开启一键硬字幕成片压制。"
                    font.pixelSize: 12; color: page.hasVideoInput ? Theme.label : Theme.amber; wrapMode: Text.Wrap; Layout.fillWidth: true
                }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Label { textFormat: Text.PlainText; text: "封装与编码:"; font.pixelSize: 12; color: Theme.label; topPadding: 5 }
                    Repeater {
                        model: [
                            {container: "mp4", codec: "h264", label: "H.264 MP4"},
                            {container: "mp4", codec: "hevc", label: "HEVC MP4"},
                            {container: "mkv", codec: "h264", label: "H.264 MKV"}
                        ]
                        ActionButton {
                            required property var modelData
                            objectName: "hardsubFormat_" + modelData.container + "_" + modelData.codec
                            text: modelData.label; compact: true
                            checked: page.hardsubContainer === modelData.container && page.hardsubCodec === modelData.codec
                            onClicked: {
                                var codecChanged = page.hardsubCodec !== modelData.codec
                                page.hardsubContainer = modelData.container
                                page.hardsubCodec = modelData.codec
                                if (codecChanged) page.cmd("export.probeEncoders", {codecFamily: modelData.codec, force: false})
                            }
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Label { textFormat: Text.PlainText; text: "编码器:"; font.pixelSize: 12; color: Theme.label; topPadding: 5 }
                    Repeater {
                        model: [
                            {key: "auto", label: "自动优选 (硬件优先)"},
                            {key: "nvenc", label: "NVIDIA NVENC"},
                            {key: "amf", label: "AMD AMF"},
                            {key: "qsv", label: "Intel QSV"},
                            {key: "cpu", label: "CPU 软件编码"}
                        ]
                        ActionButton {
                            required property var modelData
                            objectName: "hardsubEncoder_" + modelData.key
                            text: modelData.label; compact: true
                            checked: page.hardsubEncoder === modelData.key
                            onClicked: page.hardsubEncoder = modelData.key
                        }
                    }
                }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Label { textFormat: Text.PlainText; text: "画质预设:"; font.pixelSize: 12; color: Theme.label; topPadding: 5 }
                    Repeater {
                        model: [
                            {key: "high", label: "高画质"},
                            {key: "balanced", label: "均衡推荐"},
                            {key: "compact", label: "小体积"}
                        ]
                        ActionButton {
                            required property var modelData
                            objectName: "hardsubQuality_" + modelData.key
                            text: modelData.label; compact: true
                            checked: page.hardsubQuality === modelData.key
                            onClicked: page.hardsubQuality = modelData.key
                        }
                    }
                }
                RowLayout {
                    visible: page.taskState.running === true
                    Layout.fillWidth: true; spacing: 10
                    ThemeProgressBar { objectName: "hardsubProgressBar"; Layout.fillWidth: true; from: 0; to: 1; value: page.taskState.progress || 0 }
                    Label { textFormat: Text.PlainText; text: page.taskState.label || "正在压制…"; font.pixelSize: 11; color: "#5E3B9E" }
                    ActionButton { objectName: "hardsubCancelBtn"; text: "取消压制"; compact: true; enabled: !page.taskState.cancelling; onClicked: page.cmd("task.cancel") }
                }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    ActionButton {
                        objectName: "exportHardsubDraftBtn"
                        text: "压制草稿硬字幕视频"
                        enabled: page.hasVideoInput && page.count > 0 && !page.taskState.running && (page.omissions.length === 0 || skipMissing.checked && omissionAcknowledged.checked)
                        onClicked: page.cmd("export.hardsub", {contentMode: page.contentMode, draft: true, skipMissingTimes: skipMissing.checked, container: page.hardsubContainer, codecFamily: page.hardsubCodec, encoder: page.hardsubEncoder, quality: page.hardsubQuality})
                    }
                    ActionButton {
                        objectName: "exportHardsubFinalBtn"
                        text: "压制正式硬字幕视频"
                        emphasized: true
                        enabled: page.hasVideoInput && page.count > 0 && !page.taskState.running && page.readyCount === page.count && page.omissions.length === 0 && (page.warnings.length === 0 || (page.state.export || {}).warningsAcknowledged === true)
                        onClicked: page.cmd("export.hardsub", {contentMode: page.contentMode, draft: false, container: page.hardsubContainer, codecFamily: page.hardsubCodec, encoder: page.hardsubEncoder, quality: page.hardsubQuality})
                    }
                }
            }
        }
    }
    }
    }
}
