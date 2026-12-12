import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Panel {
    id: panel
    objectName: "importRecognitionPanel"
    required property var controller
    required property var state
    required property var media
    property bool ocrMode: false // Older hosts can still select this merged page.
    readonly property var task: state.task || ({})
    readonly property var candidateTask: state.candidateTask || ({})
    readonly property var capabilities: state.capabilities || ({})
    signal reviewRequested()
    signal roiSetupRequested()
    signal roiManualRequested()
    signal modelCenterRequested()
    property bool regionsVisible: false
    signal visibilityRequested(bool value)
    signal showRegions()
    readonly property var modeNames: ({ocr:"画面字幕 OCR",audio:"AI 自动对轴",edit:"手动模式",separate:"单独分离人声"})
    function cmd(name, payload) { return controller.command(name, payload || {}) }
    readonly property bool hasOcrRegion: state.ocrMultiRegion
        ? (state.regionCards || []).some(r => r.enabled) : !!state.roi
    property bool showScanCounts: false
    onCandidateTaskChanged: if (candidateTask.running) showScanCounts = false
    function startOcr() { if (hasOcrRegion) cmd("ocr.start", {autoAi:false}) }
    ScrollView {
        id: importScroll
        anchors.fill: parent; anchors.margins: 14
        clip: true; contentWidth: availableWidth
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        Component.onCompleted: { if (contentItem) contentItem.interactive = false }
        SmoothWheelScroll { flickable: importScroll.contentItem; scrollBar: importScroll.ScrollBar.vertical }
        ColumnLayout {
            width: importScroll.availableWidth; spacing: 10
            RowLayout {
                Layout.fillWidth: true
                Label { text: "导入 / 识别"; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }
                Badge { objectName: "currentEntryMode"; text: panel.modeNames[panel.state.entryMode || "ocr"] }
                Item { Layout.fillWidth: true }
            ActionButton {
                objectName: "changeEntryModeButton"; text: "更换当前工程方式"; compact: true
                enabled: !panel.task.running && !panel.candidateTask.running
                onClicked: entryModeMenu.showMenu()
                MotionMenu {
                    id: entryModeMenu
                    ownerActive: panel.visible
                    MenuItem { objectName: "ocrEntryButton"; text: panel.modeNames.ocr; checkable: true; checked: (panel.state.entryMode || "ocr") === "ocr"; onTriggered: panel.cmd("editor.start", {mode: "ocr"}) }
                    MenuItem { objectName: "audioAutoTimingEntry"; text: panel.modeNames.audio; checkable: true; checked: (panel.state.entryMode || "ocr") === "audio"; onTriggered: panel.cmd("editor.start", {mode: "audio"}) }
                    MenuItem { objectName: "separationEntryButton"; text: panel.modeNames.separate; checkable: true; checked: (panel.state.entryMode || "ocr") === "separate"; onTriggered: panel.cmd("editor.start", {mode: "separate"}) }
                    MenuItem { objectName: "pureEditingButton"; text: panel.modeNames.edit; checkable: true; checked: (panel.state.entryMode || "ocr") === "edit"; onTriggered: panel.cmd("editor.start", {mode: "edit"}) }
                }
            }
            }
            Label { text: panel.state.entryMode === "separate" ? "选择音视频与 HQ3/HQ1，仅分离人声供试听，不生成歌词时间轴。" : "导入音视频与歌词素材，选择工作方式即可开始打轴或核对。已有时间轴不会被识别结果自动覆盖。"; Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 12; color: Theme.label }
            Repeater {
                model: {
                    const mode = panel.state.entryMode || "ocr"
                    const media = {title:mode === "ocr" ? "字幕视频" : mode === "edit" ? "音视频素材（可选）" : "音视频素材", detail:"支持常见视频和音频格式", button:mode === "ocr" ? "选择视频" : "选择音视频", action:"media.open", role:""}
                    const original = {title:mode === "audio" ? "演唱原文" : "参考原文（可选）", detail:mode === "audio" ? "可导入演唱原词，也可在「开始自动打轴」中生成听写初稿。" : "支持 TXT、SRT、LRC、ASS 和 SSA。", button:mode === "audio" ? "导入演唱原文" : "导入参考原文", action:"input.import", role:"source"}
                    const translated = {title:mode === "edit" ? "歌词 / 已有字幕（可选）" : "中文字幕 / 译文（可选）", detail:mode === "audio" ? "用于打轴后的对照和配对。" : "支持带时间的字幕或纯文本译文。", button:"导入字幕 / 译文", action:"input.import", role:"translation"}
                    return mode === "separate" ? [media] : mode === "audio" ? [media, original, translated] : [media, translated, original]
                }
                Rectangle {
                    id: importCard
                    required property var modelData
                    readonly property string loadedPath: modelData.action === "media.open"
                        ? ((panel.state.inputs || {}).videoPath || (panel.state.inputs || {}).audio || "")
                        : ((panel.state.inputs || {})[modelData.role === "translation" ? "translationPath" : "sourcePath"] || "")
                    objectName: "importCard_" + (modelData.role || "media")
                    Layout.fillWidth: true; implicitHeight: visible ? cardContents.implicitHeight + 18 : 0
                    radius: 8; color: Theme.slab; border.color: Theme.lineSoft
                    ColumnLayout {
                        id: cardContents
                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 9; spacing: 4
                        RowLayout {
                            Layout.fillWidth: true
                            Label { text: modelData.title; Layout.fillWidth: true; color: Theme.ink; font.pixelSize: 12; font.weight: Font.Medium }
                            ActionButton { objectName: "chooseMaterial_" + (modelData.role || "media"); text: modelData.action === "media.open" && panel.media.ready ? "重新选择" : modelData.button; compact: true; focusPolicy: Qt.NoFocus; onClicked: panel.cmd(modelData.action, modelData.role ? {role:modelData.role,poolOnly:panel.state.entryMode === "audio" && modelData.role === "translation"} : {}) }
                            ActionButton { objectName: "clearImportMaterialButton"; visible: !!importCard.loadedPath; text: "移除"; compact: true; enabled: !panel.task.running && !panel.candidateTask.running; onClicked: panel.cmd("input.clear", {role: modelData.action === "media.open" ? "media" : modelData.role}); tip: "只移除此项素材。已有编辑会受保护；不会删除磁盘文件。" }
                        }
                        Label { text: modelData.detail; color: Theme.muted; font.pixelSize: 10; Layout.fillWidth: true; wrapMode: Text.Wrap }
                        Label { visible: !!importCard.loadedPath; text: importCard.loadedPath; color: Theme.label; font.pixelSize: 10; Layout.fillWidth: true; elide: Text.ElideMiddle; ToolTip.visible: pathHover.hovered; ToolTip.text: text; HoverHandler { id: pathHover } }
                    }
                }
            }
            OcrRegionCards { Layout.fillWidth: true; visible: panel.media.mediaKind === "video" && !!panel.media.ready && (panel.state.entryMode || "ocr") === "ocr"; enabled: !panel.task.running && !panel.candidateTask.running; controller: panel.controller; state: panel.state; regionsVisible: panel.regionsVisible; onVisibilityRequested: value => panel.visibilityRequested(value); onShowRegions: panel.showRegions(); onDrawRequested: panel.roiManualRequested() }
            Label { objectName: "missingRegionHint"; visible: (panel.state.entryMode || "ocr") === "ocr" && !panel.hasOcrRegion; text: "先自动检测或手动框选歌词区域。"; color: Theme.label; font.pixelSize: 11 }
            Flow {
                Layout.fillWidth: true; spacing: 6
                ActionButton { objectName: "startOcrButton"; visible: (panel.state.entryMode || "ocr") === "ocr"; text: "开始 OCR 识别"; primary: true; compact: true; enabled: panel.hasOcrRegion && panel.media.mediaKind === "video" && !!panel.media.ready && !panel.candidateTask.running && !panel.task.running && panel.capabilities["ocr.start"] === true; onClicked: panel.startOcr() }
                ActionButton { objectName: "startLocalVocalAlignment"; visible: panel.state.entryMode === "audio"; text: "开始自动打轴"; primary: true; compact: true; enabled: panel.capabilities["vocal.start"] === true; onClicked: panel.cmd("vocal.start"); tip: "配置本地模型与歌词范围后开始自动打轴" }
                ActionButton { objectName: "startSeparationOnly"; visible: panel.state.entryMode === "separate"; text: "仅人声分离"; primary: true; compact: true; enabled: !panel.task.running && !panel.candidateTask.running; onClicked: panel.cmd("separation.open"); tip: "仅运行所选人声分离模型，不需要歌词，不启动自动打轴。" }
            }
            Rectangle {
                id: autoTimingStyleCard
                objectName: "autoTimingStyleCard"
                visible: panel.state.entryMode === "audio"
                Layout.fillWidth: true
                implicitHeight: visible ? styleCardCol.implicitHeight + 18 : 0
                radius: 8; color: Theme.slab; border.color: Theme.lineSoft
                readonly property var appSettings: panel.state.settings || ({})
                readonly property string kMode: appSettings.karaokeExportMode || "off"
                readonly property string kTag: appSettings.karaokeTag || "kf"
                readonly property bool karaokeOn: kMode !== "off"
                readonly property int simLines: Number(appSettings.simultaneousLines || 1)
                readonly property real leadInSec: Number(appSettings.karaokeLeadInSeconds !== undefined ? appSettings.karaokeLeadInSeconds : 1.5)
                ColumnLayout {
                    id: styleCardCol
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 9; spacing: 7
                    Label { text: "字幕呈现与卡拉 OK 设置"; font.pixelSize: 12; font.weight: Font.DemiBold; color: Theme.ink }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Label { text: "打轴产出"; font.pixelSize: 11; color: Theme.label; Layout.preferredWidth: 58 }
                        Md3SegmentedPill {
                            id: autoTimingKaraokePill
                            objectName: "autoTimingKaraokePill"
                            compact: true
                            enabled: !panel.task.running && !panel.candidateTask.running
                            currentId: autoTimingStyleCard.karaokeOn ? "karaoke" : "line"
                            model: [
                                {id: "line", label: "普通整句", tip: "生成常规整句时间轴"},
                                {id: "karaoke", label: "卡拉 OK 逐字", tip: "保留模型声学逐字时间并启用实时扫字效果"}
                            ]
                            onSelected: id => {
                                if (id === "line") panel.cmd("karaoke.setExportMode", {mode: "off"})
                                else panel.cmd("karaoke.setExportMode", {mode: autoTimingStyleCard.kMode === "off" ? "inline_kf" : autoTimingStyleCard.kMode})
                            }
                        }
                    }
                    Flow {
                        visible: autoTimingStyleCard.karaokeOn
                        Layout.fillWidth: true; spacing: 5
                        Label { text: "扫字样式"; font.pixelSize: 11; color: Theme.label; height: 24; verticalAlignment: Text.AlignVCenter; rightPadding: 6 }
                        Repeater {
                            model: [
                                {id: "inline_kf", label: "单行 \\kf"},
                                {id: "furigana_dual", label: "双层假名注音"},
                                {id: "aegisub_templater", label: "Aegisub 模板"}
                            ]
                            ActionButton {
                                required property var modelData
                                objectName: "importKaraokeMode_" + modelData.id
                                text: modelData.label; compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                                emphasized: autoTimingStyleCard.kMode === modelData.id
                                quiet: autoTimingStyleCard.kMode !== modelData.id
                                onClicked: panel.cmd("karaoke.setExportMode", {mode: modelData.id})
                            }
                        }
                        Repeater {
                            model: [
                                {id: "kf", label: "\\kf 扫字"},
                                {id: "k", label: "\\k 硬切"},
                                {id: "ko", label: "\\ko 描边"}
                            ]
                            ActionButton {
                                required property var modelData
                                objectName: "importKaraokeTag_" + modelData.id
                                text: modelData.label; compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                                emphasized: autoTimingStyleCard.kTag === modelData.id
                                quiet: autoTimingStyleCard.kTag !== modelData.id
                                onClicked: panel.cmd("karaoke.setExportMode", {tag: modelData.id})
                            }
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Label { text: "同屏歌词"; font.pixelSize: 11; color: Theme.label; Layout.preferredWidth: 58 }
                        Md3SegmentedPill {
                            id: autoTimingSimultaneousPill
                            objectName: "autoTimingSimultaneousPill"
                            compact: true
                            enabled: !panel.task.running && !panel.candidateTask.running
                            currentId: String(Math.max(1, Math.min(3, autoTimingStyleCard.simLines)))
                            model: [
                                {id: "1", label: "1 句", tip: "标准单行显示"},
                                {id: "2", label: "2 句 KTV", tip: "经典 KTV 上下双行交替预显"},
                                {id: "3", label: "3 句滚动", tip: "同屏维持三行滚动上下文"}
                            ]
                            onSelected: id => panel.cmd("settings.set", {key: "simultaneousLines", value: parseInt(id, 10)})
                        }
                    }
                    Flow {
                        visible: autoTimingStyleCard.simLines >= 2
                        Layout.fillWidth: true; spacing: 5
                        Label { text: "提前预显"; font.pixelSize: 11; color: Theme.label; height: 24; verticalAlignment: Text.AlignVCenter; rightPadding: 6 }
                        Repeater {
                            model: [0.5, 1.0, 1.5, 2.5]
                            ActionButton {
                                required property real modelData
                                objectName: "importLeadInBtn_" + String(modelData).replace(".", "_")
                                text: modelData.toFixed(1) + "s"; compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                                emphasized: Math.abs(autoTimingStyleCard.leadInSec - modelData) < 0.05
                                quiet: Math.abs(autoTimingStyleCard.leadInSec - modelData) >= 0.05
                                onClicked: panel.cmd("settings.set", {key: "karaokeLeadInSeconds", value: modelData})
                            }
                        }
                    }
                    Label {
                        text: "不会改动原始唱词时间：所有渲染与同屏切换均可在打轴后随时无损调整。"
                        font.pixelSize: 10; color: Theme.muted; Layout.fillWidth: true; wrapMode: Text.Wrap
                    }
                }
            }
            ActionButton { objectName: "enterLyricEditor"; text: "进入歌词编辑"; visible: panel.state.entryMode === "edit"; primary: true; enabled: !panel.task.running; onClicked: panel.cmd("editor.continue") }
            CheckBox {
                id: ocrAutoAi; objectName: "ocrAutoAiCheckBox"
                visible: false
                text: "识别完成后自动进行 AI 配对"
                checked: false; enabled: !panel.task.running && !panel.candidateTask.running
            }
            Label { objectName: "separationScopeNotice"; visible: panel.state.entryMode === "separate"; text: "不需要歌词；默认处理整首音频，程序自动分段并合并，不需要手动切片。"; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.label; font.pixelSize: 11 }
            Label { objectName: "ocrManualAiNotice"; visible: (panel.state.entryMode || "ocr") === "ocr"; text: "仅运行本地 OCR，不自动发送 AI 请求。识别完成后可从字幕菜单重新打开本轮结果。"; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.label; font.pixelSize: 11 }
            Rectangle {
                objectName: "missingOcrEngine"
                visible: (panel.state.entryMode || "ocr") === "ocr" && panel.capabilities["ocr.start"] === false
                Layout.fillWidth: true; implicitHeight: missingOcrCol.implicitHeight + 16
                radius: 8; color: "#FAF6FE"; border.color: "#DCCCF3"
                ColumnLayout {
                    id: missingOcrCol
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8; spacing: 6
                    Label { textFormat: Text.PlainText; text: "首次使用「画面字幕 OCR」需先下载或导入轻量 OCR 组件（AI 自动对轴、手动打轴与特效压制可免下载直接使用）。"; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.ink; font.pixelSize: 11 }
                    ActionButton {
                        objectName: "gotoModelCenterForOcrBtn"
                        text: "前往模型中心下载 / 导入 OCR 组件"
                        compact: true; emphasized: true; focusPolicy: Qt.NoFocus
                        onClicked: panel.modelCenterRequested()
                    }
                }
            }
            ColumnLayout {
                objectName: "ocrCompletion"
                visible: (panel.state.entryMode || "ocr") === "ocr" && panel.candidateTask.source === "ocr"
                         && !panel.candidateTask.running && !!panel.candidateTask.resultStatus
                Layout.fillWidth: true
                Label { text: panel.candidateTask.label || ""; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.ink; textFormat: Text.PlainText }
                Flow {
                    Layout.fillWidth: true; spacing: 5
                    ActionButton { objectName: "reopenCurrentOcr"; visible: !!panel.candidateTask.resultId; text: "核对本轮结果"; compact: true; onClicked: panel.controller.reopenOcrResult() }
                    ActionButton { objectName: "ocrLayerDetails"; visible: !!panel.candidateTask.scanCounts; text: "识别详情"; compact: true; onClicked: panel.showScanCounts = !panel.showScanCounts }
                    ActionButton { visible: !panel.candidateTask.resultId; text: "调整选区"; compact: true; enabled: panel.media.mediaKind === "video" && panel.media.ready; onClicked: panel.roiManualRequested() }
                }
                Label {
                    objectName: "ocrLayerCounts"; visible: panel.showScanCounts; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.label; font.pixelSize: 11
                    readonly property var counts: panel.candidateTask.scanCounts || ({})
                    text: qsTr("选区 %1 个（框外未扫描）").arg(counts.regions || 0)
                          + (counts.boxes !== undefined ? qsTr(" · %1 个采样帧内识别到 %2 个文字框").arg(counts.samples).arg(counts.boxes) : " · 本轮未记录逐帧框数")
                          + qsTr("\n画面记录 %1 条，可参与对时 %2 条；同行残片 %3 条，短低置信 %4 条").arg(counts.tracks || 0).arg(counts.eligible || 0).arg(counts.fragments || 0).arg(counts.short_uncertain || 0)
                          + qsTr("\n有时间的候选 %1 句，本轮写入主轴 %2 句").arg(counts.timed || 0).arg(counts.applied || 0)
                }
            }
            ColumnLayout {
                visible: !!panel.candidateTask.running; Layout.fillWidth: true
                ShimmerText { text: panel.candidateTask.label || "OCR 识别中…"; running: !!panel.candidateTask.running; Layout.fillWidth: true; fontPixelSize: 11 }
                ThemeProgressBar { Layout.fillWidth: true; value: panel.candidateTask.progress || 0; indeterminate: panel.candidateTask.progress === undefined }
                ActionButton { objectName: "importCancelCandidateTaskButton"; text: (panel.candidateTask.cancelling ? "正在取消" : "取消") + (panel.candidateTask.source === "vocal" ? "打轴" : " OCR") + (panel.candidateTask.cancelling ? "…" : ""); compact: true; enabled: !panel.candidateTask.cancelling; onClicked: panel.controller.cancelCandidateJob() }
            }
            ColumnLayout {
                visible: !!panel.task.running; Layout.fillWidth: true
                ShimmerText { text: panel.task.label || "正在处理…"; running: !!panel.task.running; Layout.fillWidth: true; fontPixelSize: 11 }
                ThemeProgressBar { Layout.fillWidth: true; value: panel.task.progress || 0; indeterminate: !panel.task.progress }
                ActionButton { text: panel.task.api ? "停止后续请求" : "取消任务"; enabled: !panel.task.cancelling; compact: true; onClicked: panel.cmd("task.cancel") }
            }
        }
    }
}
