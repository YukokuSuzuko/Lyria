import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Panel {
    id: panel
    objectName: "fullWidthReview"
    required property var controller
    required property var state
    required property var media
    signal closeRequested()
    onVisibleChanged: {
        if (visible) Qt.callLater(function() { rows.positionViewAtIndex(Math.max(0, state.selectedVisibleIndex || 0), ListView.Contain) })
        else if (editingCueId) stopInlineEdit(editingCueId, editingCol)
    }
    property bool timecodes: false
    property bool dockOpen: true
    property bool showAssCode: false
    signal timeFormatRequested()
    readonly property var columns: ["句号/层","确认","入点","出点","时长/秒","字/秒","说话人","样式"]
    function columnWidth(i) { return (width < 1060 ? [72,32,56,56,44,40,62,68] : [88,34,74,74,58,50,88,92])[i] }
    readonly property bool editable: !state.candidateReadOnly && !(state.alignmentPreview || {}).active
    readonly property var current: (state.selection || {}).current || ({})
    readonly property string selectedCueId: current.cueId || ""
    readonly property var fullState: state.fullReview || ({})
    readonly property string sortMode: fullState.sortMode || "time"
    readonly property bool hasSourceColumn: fullState.hasSourceColumn !== false
    readonly property bool videoDetached: !!((state.view || {}).videoDetached)
    readonly property bool karaokeActive: dockOpen && fxStudio.activeCategory === "karaoke"
    readonly property var multiIds: state.multiSelectedIds || []
    property string multiSig: ""
    property var multiMap: ({})
    property string editingCueId: ""
    property string editingCol: ""
    property string menuCueId: ""
    readonly property bool allSelected: (state.visibleCount || 0) > 0 && multiIds.length >= (state.visibleCount || 0)

    function cleanDisplay(raw) {
        var s = String(raw || "")
        // Strip \p1..\p0 vector drawing payloads while keeping inline marker if surrounding text exists
        var noDraw = s.replace(/\{[^{}\r\n]*?\\p[1-9](?![0-9])[^{}\r\n]*\}.*?(?:\{[^{}\r\n]*?\\p0(?![0-9])[^{}\r\n]*\}|$)/g, "")
        var strippedCheck = noDraw.replace(/\{\\[^}\r\n]*\}/g, "").replace(/\\[Nnh]/g, " ").trim()
        var out = strippedCheck.length > 0
            ? s.replace(/\{[^{}\r\n]*?\\p[1-9](?![0-9])[^{}\r\n]*\}.*?(?:\{[^{}\r\n]*?\\p0(?![0-9])[^{}\r\n]*\}|$)/g, "[图形]")
            : ""
        if (!out && s.indexOf("\\p") >= 0) return "[独立矢量图形]"
        return out.replace(/\{\\[^}\r\n]*\}/g, "").trim() || s
    }

    function syncMultiMap() {
        var ids = multiIds || []
        var sig = ids.join("\x1f")
        if (sig === multiSig) return
        multiSig = sig
        var map = {}
        for (var i = 0; i < ids.length; ++i) map[ids[i]] = true
        multiMap = map
    }
    onMultiIdsChanged: syncMultiMap()
    Component.onCompleted: syncMultiMap()
    function openRowMenu(cueId) {
        menuCueId = cueId || ""
        sharedRowMenu.speakersModel = panel.state.reviewSpeakers || []
        sharedRowMenu.stylesModel = (panel.state.reviewStyles || {}).items || []
        sharedRowMenu.popup()
    }
    function startInlineEdit(cueId, colName) {
        if (!editable) return
        editingCueId = cueId || ""
        editingCol = colName || ""
    }
    function stopInlineEdit(cueId, colName) {
        if (editingCueId === cueId && editingCol === colName) {
            editingCueId = ""
            editingCol = ""
            if (cueId) panel.cmd("editor.activity", {id: cueId, active: false, composing: false})
        }
    }

    function cmd(name, data) { if (name === "review.select") panel.forceActiveFocus(); return controller.command(name, data || {}) }
    function editSelectedRow() {
        if (!editable || current.locked) return
        var index = state.selectedVisibleIndex
        if (index < 0) return
        rows.positionViewAtIndex(index, ListView.Contain)
        Qt.callLater(function() { var item = rows.itemAtIndex(index); if (item) item.editText() })
    }
    function timestamp(seconds) { if (seconds < 0) return "—"; return Math.floor(seconds / 60) + ":" + (seconds % 60).toFixed(1).padStart(4, "0") }

    component LilacSelectBox: Rectangle {
        id: box
        property bool checked: false
        property bool boxEnabled: true
        signal clicked()
        width: 16; height: 16; radius: 4
        opacity: boxEnabled ? 1 : 0.42
        color: checked ? Theme.lilac : (boxMouse.containsMouse ? "#F3EEFA" : "#FAF8FD")
        border.width: 1.5
        border.color: checked ? Theme.lilac : (boxMouse.containsMouse ? "#9F84D6" : "#CFC4E3")
        Text {
            anchors.centerIn: parent
            text: "✓"
            textFormat: Text.PlainText
            font.pixelSize: 11; font.weight: Font.Bold
            color: "#FFFFFF"
            visible: box.checked
        }
        MouseArea {
            id: boxMouse
            anchors.fill: parent; anchors.margins: -5
            hoverEnabled: true; enabled: box.boxEnabled
            cursorShape: Qt.PointingHandCursor
            onClicked: box.clicked()
        }
    }

    ColumnLayout {
        anchors.fill: parent; anchors.margins: 8; spacing: 6

        // Top Toolbar (grouped clearly with crisp 1px dividers, no redundant emojis / glyphs)
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Label { text: "全宽特效工作台"; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink; renderType: Text.NativeRendering }

            ActionButton { objectName: "fullAddRowBtn"; text: "新增"; compact: true; focusPolicy: Qt.NoFocus; enabled: panel.editable; onClicked: panel.cmd("row.add", panel.current.cueId ? {after: panel.current.cueId} : {}) }
            ActionButton {
                objectName: "fullDuplicateRowBtn"; text: "复制层"; compact: true; focusPolicy: Qt.NoFocus
                enabled: panel.editable && !!panel.current.cueId && !panel.current.locked
                tip: "同轴复制所选句为 L0 特效层并自动选中"
                onClicked: panel.cmd("ass.duplicateLayer", {targetLayer: 0, topLayer: 1, selectNew: true})
            }
            ActionButton {
                id: fullLayerToolsBtn
                objectName: "fullLayerToolsBtn"
                text: "图层 / 工具 ▾"; compact: true; quiet: true; focusPolicy: Qt.NoFocus
                onClicked: fullLayerToolsMenu.showMenu()
                MotionMenu {
                    id: fullLayerToolsMenu
                    objectName: "fullLayerToolsMenu"
                    y: fullLayerToolsBtn.height + 3
                    ownerActive: panel.visible && fullLayerToolsBtn.visible
                    MenuItem {
                        objectName: "fullSelectL0Btn"
                        text: "全选 L0 底层"
                        enabled: (panel.state.visibleCount || 0) > 0
                        onTriggered: panel.cmd("review.selectByLayer", {layer: 0})
                    }
                    MenuItem {
                        objectName: "fullSelectL1Btn"
                        text: "全选 L1 顶层"
                        enabled: (panel.state.visibleCount || 0) > 0
                        onTriggered: panel.cmd("review.selectByLayer", {layer: 1})
                    }
                    MenuSeparator { }
                    MenuItem {
                        text: "填充前后时间空档"
                        enabled: panel.editable && !!panel.current.cueId && !panel.current.locked
                        onTriggered: panel.cmd("row.fillGap", {id: panel.current.cueId})
                    }
                    MenuItem {
                        text: "恢复 OCR 原时间"
                        enabled: panel.editable && !!panel.current.cueId && !panel.current.locked
                        onTriggered: panel.cmd("row.restoreDetected", {id: panel.current.cueId})
                    }
                }
            }
            ActionButton {
                objectName: "fullDeleteBtn"
                text: panel.multiIds.length > 1 ? ("删除所选 (" + panel.multiIds.length + ")") : "删除"
                compact: true; destructive: true; focusPolicy: Qt.NoFocus
                enabled: panel.editable && ((panel.multiIds.length > 0) || (!!panel.current.cueId && !panel.current.locked))
                onClicked: {
                    if (panel.multiIds.length > 1) {
                        panel.cmd("row.deleteSelected", {ids: panel.multiIds})
                    } else if (panel.multiIds.length === 1) {
                        panel.cmd("row.delete", {id: panel.multiIds[0]})
                    } else if (panel.current.cueId) {
                        panel.cmd("row.delete", {id: panel.current.cueId})
                    }
                }
            }

            Rectangle { width: 1; height: 14; color: Theme.line }

            // Sort mode switcher: Time vs Layer grouping
            Rectangle {
                id: sortSegmentBox
                radius: 7; color: "#EFEAF7"; border.color: "#E1D7F1"
                implicitHeight: 26; implicitWidth: sortRow.implicitWidth + 4
                property bool sliderReady: false
                Component.onCompleted: Qt.callLater(function() { sliderReady = true })
                readonly property Item activeSortBtn: panel.sortMode === "layer" ? sortLayerBtn : sortTimeBtn
                Rectangle {
                    y: 2; height: parent.height - 4; radius: 5
                    color: "#FFFFFF"; border.width: 1; border.color: "#D6C8F0"
                    x: sortRow.x + sortSegmentBox.activeSortBtn.x
                    width: sortSegmentBox.activeSortBtn.width
                    Behavior on x {
                        enabled: Theme.motionEnabled && sortSegmentBox.sliderReady
                        SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
                    }
                    Behavior on width {
                        enabled: Theme.motionEnabled && sortSegmentBox.sliderReady
                        SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
                    }
                }
                Row {
                    id: sortRow; x: 2; y: 2; spacing: 2
                    ActionButton {
                        id: sortTimeBtn
                        objectName: "fullSortTimeBtn"; text: "按时间"; compact: true; implicitHeight: 22; focusPolicy: Qt.NoFocus
                        emphasized: panel.sortMode === "time"; quiet: true; hostedInSegment: true
                        onClicked: panel.cmd("fullReview.setSort", {mode: "time"})
                    }
                    ActionButton {
                        id: sortLayerBtn
                        objectName: "fullSortLayerBtn"; text: "按图层"; compact: true; implicitHeight: 22; focusPolicy: Qt.NoFocus
                        emphasized: panel.sortMode === "layer"; quiet: true; hostedInSegment: true
                        onClicked: panel.cmd("fullReview.setSort", {mode: "layer"})
                    }
                }
            }

            Rectangle { width: 1; height: 14; color: Theme.line }

            Check { objectName: "fullPendingOnly"; text: "待确认"; checked: !!(panel.state.view || {}).unconfirmedOnly; onToggled: panel.cmd("view.filter", {unconfirmedOnly: checked}) }
            Check {
                objectName: "fullCollapseFxCheck"
                text: "隐藏特效层"
                checked: !!(panel.state.view || {}).collapseFxFullWidth
                onToggled: panel.cmd("view.collapseFxLayers", {collapsed: checked, scope: "fullWidth"})
            }
            Check {
                objectName: "fullShowAssCodeCheck"
                text: "显示代码"
                checked: panel.showAssCode
                onToggled: panel.showAssCode = checked
            }

            Item { Layout.fillWidth: true }
            ReviewTaskStatus { controller: panel.controller; state: panel.state; Layout.fillWidth: true; Layout.minimumWidth: 100; Layout.preferredWidth: 150; Layout.preferredHeight: 27 }
            Label { textFormat: Text.PlainText; renderType: Text.NativeRendering; text: "说话人"; font.pixelSize: 11; color: Theme.label }
            SpeakerField {
                id: fullSpeaker; inputName: "fullSpeakerInput"; menuName: "fullSpeakerMenu"
                Layout.preferredWidth: panel.width < 1100 ? 110 : 134; Layout.minimumWidth: 84
                enabled: panel.editable && !!panel.current.cueId && !panel.current.locked
                property var selected: panel.state.speakerSelection || ({})
                scopeKey: JSON.stringify([(panel.state.project || {}).id, panel.current.cueId, panel.state.multiSelectedIds])
                nameValue: selected.name || ""; nameColor: selected.color || ""; mixedCount: selected.mixed ? selected.count : 0
                choices: panel.state.reviewSpeakers || []
                onSubmitted: value => panel.cmd("review.assignSpeaker", {name: value})
            }
            Label { textFormat: Text.PlainText; renderType: Text.NativeRendering; text: "样式"; font.pixelSize: 11; color: Theme.label }
            ChoiceBox {
                id: fullStyle; objectName: "fullStylePicker"; implicitHeight: 28; Layout.preferredWidth: 104
                enabled: panel.editable && !!panel.current.cueId && !panel.current.locked
                property var styles: (panel.state.reviewStyles || {}).items || []
                model: styles.concat([{name: "编辑当前样式…", id: "@editCurrent"}, {name: "管理样式…", id: "@manage"}]); textRole: "name"
                displayText: panel.current.styleName || "默认样式"; currentIndex: styles.findIndex(item => item.id === panel.current.styleId)
                onActivated: index => {
                    if (index === styles.length) panel.cmd("style.editCurrent")
                    else if (index === styles.length + 1) panel.cmd("style.manager", {batch: true})
                    else panel.cmd("review.assignStyle", {id: styles[index].id})
                }
            }
            Rectangle { width: 1; height: 14; color: Theme.line }
            ActionButton {
                objectName: "fullDockVideoBackBtn"
                visible: panel.videoDetached
                text: "归位视频窗"
                compact: true; emphasized: true; focusPolicy: Qt.NoFocus
                tip: "关闭独立悬浮视频窗并将画面嵌回全宽工作台左侧（Ctrl+Shift+W）"
                onClicked: panel.cmd("view.setVideoDetached", {detached: false})
            }
            ActionButton { objectName: "fullReviewTimeFormat"; text: panel.timecodes ? "分秒" : "帧数"; compact: true; focusPolicy: Qt.NoFocus; onClicked: panel.timeFormatRequested() }
            ActionButton { objectName: "fullToggleDockBtn"; text: panel.dockOpen ? "收起工作台" : "展开工作台"; compact: true; quiet: true; focusPolicy: Qt.NoFocus; onClicked: panel.dockOpen = !panel.dockOpen }
        }

        // Bidirectional SplitView: Vertical (Top Workbench <-> Bottom Subtitle Table)
        SplitView {
            id: fullVerticalSplit
            objectName: "fullVerticalSplit"
            Layout.fillWidth: true
            Layout.fillHeight: true
            orientation: Qt.Vertical

            handle: Rectangle {
                implicitHeight: 7
                color: Theme.canvas
                Rectangle {
                    anchors.centerIn: parent
                    width: 48; height: 3; radius: 1.5
                    color: Theme.lilac
                    opacity: parent.SplitHandle.pressed || vHandleHover.hovered ? 1 : 0.65
                }
                HoverHandler { id: vHandleHover; cursorShape: Qt.SplitVCursor }
            }

            // Top Dock: Horizontal SplitView (Resizable Preview Stage <-> Resizable FX Studio)
            SplitView {
                id: workbenchDock
                objectName: "fullWorkbenchDock"
                visible: panel.dockOpen
                orientation: Qt.Horizontal
                SplitView.fillWidth: true
                SplitView.minimumHeight: 276
                SplitView.preferredHeight: Math.max(286, Math.min(430, Math.round(panel.height * 0.41)))
                SplitView.maximumHeight: Math.max(380, Math.round(panel.height * 0.68))

                handle: Rectangle {
                    implicitWidth: 7
                    color: Theme.canvas
                    Rectangle {
                        anchors.centerIn: parent
                        width: 3; height: 42; radius: 1.5
                        color: Theme.lilac
                        opacity: parent.SplitHandle.pressed || hHandleHover.hovered ? 1 : 0.65
                    }
                    HoverHandler { id: hHandleHover; cursorShape: Qt.SplitHCursor }
                }

                AssPreviewStage {
                    id: previewStage
                    visible: !panel.videoDetached
                    SplitView.minimumWidth: 320
                    SplitView.preferredWidth: Math.max(360, Math.round(panel.width * 0.44))
                    SplitView.maximumWidth: Math.max(520, Math.round(panel.width * 0.72))
                    controller: panel.controller
                    state: panel.state
                    media: panel.media
                    currentCue: panel.current
                    editable: panel.editable
                }

                AssFxStudio {
                    id: fxStudio
                    objectName: "assFxStudio"
                    SplitView.fillWidth: true
                    SplitView.minimumWidth: 440
                    controller: panel.controller
                    state: panel.state
                    currentCue: panel.current
                    previewStage: previewStage
                    media: panel.media
                    editable: panel.editable
                    multiCount: panel.multiIds.length
                }
            }

            // Bottom area: Header + Table ListView
            ColumnLayout {
                SplitView.fillWidth: true
                SplitView.fillHeight: true
                SplitView.minimumHeight: 160
                spacing: 4

                RowLayout {
                    Layout.fillWidth: true; Layout.leftMargin: 6; Layout.rightMargin: 6; spacing: 4
                    Item {
                        Layout.preferredWidth: 22; Layout.preferredHeight: 20
                        LilacSelectBox {
                            objectName: "fullHeaderSelectAll"
                            anchors.centerIn: parent
                            checked: panel.allSelected
                            onClicked: panel.cmd(panel.allSelected ? "review.clearSelection" : "review.selectAll", {})
                        }
                    }
                    Repeater {
                        model: panel.columns
                        Label {
                            required property int index; required property string modelData
                            text: modelData
                            Layout.preferredWidth: panel.columnWidth(index); Layout.minimumWidth: Layout.preferredWidth; Layout.maximumWidth: Layout.preferredWidth
                            font.pixelSize: 11; color: Theme.label
                        }
                    }
                    Label {
                        objectName: "fullHeaderSourceCol"
                        visible: panel.hasSourceColumn
                        text: "原文 / OCR"; Layout.fillWidth: panel.hasSourceColumn; Layout.preferredWidth: panel.hasSourceColumn ? 100 : 0; color: Theme.label; font.pixelSize: 11
                    }
                    Label { text: panel.hasSourceColumn ? "译文 / ASS 特效" : "字幕 / ASS 特效"; Layout.fillWidth: true; Layout.preferredWidth: 150; color: Theme.label; font.pixelSize: 11 }
                }

                ListView {
                    id: rows; objectName: "fullReviewList"; Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 2
                    cacheBuffer: 360
                    model: panel.controller ? panel.controller.rows : null
                    ScrollBar.vertical: ScrollBar { }
                    Column {
                        objectName: "fullEmptyPrompt"
                        anchors.centerIn: parent
                        spacing: 8
                        visible: (panel.state.visibleCount || 0) === 0
                        z: 2
                        Label {
                            anchors.horizontalCenter: parent.horizontalCenter
                            textFormat: Text.PlainText
                            font.pixelSize: 12; color: Theme.muted
                            text: "当前还没有歌词句 · 可直接点击上方任意特效预设体验效果，或新建字幕句"
                        }
                        ActionButton {
                            objectName: "fullEmptyCreateSampleBtn"
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: "＋ 新建示例字幕句"
                            primary: true; compact: true; focusPolicy: Qt.NoFocus
                            enabled: panel.editable
                            onClicked: panel.cmd("ass.createSampleCue", {})
                        }
                    }
                    delegate: Rectangle {
                        id: row
                        required property int index
                        required property string cueId
                        required property int number
                        required property int firstFrame
                        required property int lastFrame
                        required property real startSeconds
                        required property real endSeconds
                        required property real durationSeconds
                        required property real cps
                        required property bool cpsWarning
                        required property string speakerName
                        required property string speakerColor
                        required property string styleName
                        required property string source
                        required property string ocr
                        required property string chinese
                        required property string translationText
                        required property string textRole
                        required property bool confirmed
                        required property bool locked
                        required property bool hasAssFx
                        required property int assLayer
                        required property string assPrefixTags
                        required property real assOffsetX
                        required property real assOffsetY
                        required property bool isGlowLayer
                        required property int groupLayerCount
                        required property string groupBadge

                        readonly property bool multiChecked: panel.multiMap[cueId] === true
                        readonly property bool isCurrentRow: panel.selectedCueId === cueId
                        readonly property bool selected: isCurrentRow || multiChecked
                        readonly property bool editingSource: panel.editingCueId === cueId && panel.editingCol === "source"
                        readonly property bool editingMain: panel.editingCueId === cueId && panel.editingCol === "main"
                        readonly property string sourceOrOcrText: row.textRole !== "translation" ? (panel.showAssCode ? row.chinese : panel.cleanDisplay(row.chinese)) : (row.source || row.ocr || "")
                        readonly property string rawMainText: panel.hasSourceColumn ? (row.textRole === "translation" ? row.chinese : row.translationText) : row.chinese
                        readonly property string mainSubtitleText: panel.showAssCode ? rawMainText : panel.cleanDisplay(rawMainText)
                        function editText() {
                            if (!panel.editable || row.locked) return
                            var targetCol = (row.textRole === "translation" || !panel.hasSourceColumn) ? "main" : "source"
                            panel.startInlineEdit(row.cueId, targetCol)
                        }
                        width: rows.width
                        height: Math.max(40, (panel.hasSourceColumn ? sourceDisplay.implicitHeight + 12 : 0), translationDisplay.implicitHeight + 12)
                        color: isCurrentRow ? Theme.lilacSoft : (multiChecked ? "#F4EEFC" : (row.isGlowLayer ? "#FBF9FE" : (index % 2 ? Theme.slab : Theme.paper)))
                        border.width: isCurrentRow ? 1 : 0
                        border.color: isCurrentRow ? "#D6C5F0" : "transparent"
                        radius: 4

                        Rectangle { width: 3; height: parent.height; color: row.isGlowLayer ? "#C7A8FF" : (row.speakerColor || "transparent") }
                        MouseArea {
                            anchors.fill: parent; acceptedButtons: Qt.LeftButton | Qt.RightButton
                            onClicked: mouse => {
                                if (mouse.button === Qt.RightButton) {
                                    if (!row.selected) panel.cmd("review.select", {id: row.cueId})
                                    panel.openRowMenu(row.cueId)
                                } else {
                                    panel.cmd("review.select", {id: row.cueId, ctrl: !!(mouse.modifiers & Qt.ControlModifier), shift: !!(mouse.modifiers & Qt.ShiftModifier)})
                                }
                            }
                        }
                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 6; anchors.rightMargin: 6; spacing: 4
                            Item {
                                Layout.preferredWidth: 22; Layout.fillHeight: true
                                LilacSelectBox {
                                    objectName: "fullCheck_" + row.cueId
                                    anchors.centerIn: parent
                                    checked: row.multiChecked
                                    onClicked: panel.cmd("row.multiToggle", {id: row.cueId, selected: !row.multiChecked})
                                }
                            }

                            // Col 0: #Number + L0/L1 pill
                            RowLayout {
                                Layout.preferredWidth: panel.columnWidth(0); Layout.minimumWidth: Layout.preferredWidth; Layout.maximumWidth: Layout.preferredWidth
                                Layout.fillHeight: true; spacing: 5
                                Label {
                                    textFormat: Text.PlainText
                                    text: row.number
                                    Layout.preferredWidth: 28; Layout.minimumWidth: 28; Layout.maximumWidth: 28
                                    horizontalAlignment: Text.AlignRight
                                    verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: 11
                                    font.features: ({ "tnum": 1 })
                                    color: row.isGlowLayer ? "#7A58BF" : Theme.label
                                }
                                Rectangle {
                                    objectName: "fullLayerPill_" + row.cueId
                                    radius: 4; implicitHeight: 16; implicitWidth: Math.max(26, lyrLbl.implicitWidth + 8)
                                    color: row.groupLayerCount > 1 && !!(panel.state.view || {}).collapseFxFullWidth
                                           ? "#EDE4FC"
                                           : (row.isGlowLayer ? "#EFE5FF" : (row.assLayer > 0 ? "#E6F4EF" : "#F3EFFA"))
                                    border.color: row.groupLayerCount > 1 && !!(panel.state.view || {}).collapseFxFullWidth
                                                  ? "#C8B1F2"
                                                  : (row.isGlowLayer ? "#C8B1F2" : (row.assLayer > 0 ? "#BEE2D3" : "#E1D9EE"))
                                    Label {
                                        id: lyrLbl; anchors.centerIn: parent; textFormat: Text.PlainText; font.pixelSize: 9
                                        text: row.groupLayerCount > 1 && !!(panel.state.view || {}).collapseFxFullWidth ? (row.groupBadge || (row.groupLayerCount + "层")) : ("L" + row.assLayer)
                                        color: row.isGlowLayer || (row.groupLayerCount > 1 && !!(panel.state.view || {}).collapseFxFullWidth) ? "#5E3B9E" : (row.assLayer > 0 ? "#247259" : "#776D8A")
                                    }
                                }
                                Item { Layout.fillWidth: true }
                            }

                            // Col 1: Clean frameless confirm pill
                            Item {
                                Layout.preferredWidth: panel.columnWidth(1); Layout.minimumWidth: Layout.preferredWidth; Layout.maximumWidth: Layout.preferredWidth
                                Layout.fillHeight: true
                                Rectangle {
                                    id: confirmPill
                                    objectName: "fullConfirm_" + row.cueId
                                    anchors.centerIn: parent
                                    width: 22; height: 22; radius: 11
                                    opacity: (panel.editable && !row.locked) ? 1 : 0.42
                                    color: row.confirmed
                                           ? (confirmMouse.containsMouse ? "#DFF2E9" : "#EEF8F3")
                                           : (confirmMouse.containsMouse ? "#F3EEFA" : "transparent")
                                    border.width: row.confirmed || confirmMouse.containsMouse ? 1 : 0
                                    border.color: row.confirmed ? "#BDE0CF" : "#DCD2EC"
                                    Text {
                                        anchors.centerIn: parent
                                        text: row.confirmed ? "✓" : "○"
                                        textFormat: Text.PlainText
                                        font.pixelSize: 12
                                        font.weight: row.confirmed ? Font.Bold : Font.Normal
                                        color: row.confirmed ? Theme.green : Theme.muted
                                    }
                                    MouseArea {
                                        id: confirmMouse
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        enabled: panel.editable && !row.locked
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: panel.cmd("row.confirm", {id: row.cueId, value: !row.confirmed})
                                    }
                                }
                            }

                            Label { text: panel.timecodes ? panel.timestamp(row.startSeconds) : (row.firstFrame || "—"); Layout.preferredWidth: panel.columnWidth(2); Layout.minimumWidth: Layout.preferredWidth; Layout.maximumWidth: Layout.preferredWidth; color: Theme.label; verticalAlignment: Text.AlignVCenter; Layout.fillHeight: true }
                            Label { text: panel.timecodes ? panel.timestamp(row.endSeconds) : (row.lastFrame || "—"); Layout.preferredWidth: panel.columnWidth(3); Layout.minimumWidth: Layout.preferredWidth; Layout.maximumWidth: Layout.preferredWidth; color: Theme.label; verticalAlignment: Text.AlignVCenter; Layout.fillHeight: true }
                            Label { text: row.durationSeconds ? row.durationSeconds.toFixed(2) : "—"; Layout.preferredWidth: panel.columnWidth(4); Layout.minimumWidth: Layout.preferredWidth; Layout.maximumWidth: Layout.preferredWidth; color: Theme.label; verticalAlignment: Text.AlignVCenter; Layout.fillHeight: true }
                            Label { text: row.durationSeconds ? row.cps : "—"; Layout.preferredWidth: panel.columnWidth(5); Layout.minimumWidth: Layout.preferredWidth; Layout.maximumWidth: Layout.preferredWidth; color: row.cpsWarning ? Theme.amber : Theme.label; verticalAlignment: Text.AlignVCenter; Layout.fillHeight: true }
                            Label {
                                objectName: "fullSpeaker_" + row.cueId; text: row.speakerName
                                Layout.preferredWidth: panel.columnWidth(6); Layout.minimumWidth: Layout.preferredWidth; Layout.maximumWidth: Layout.preferredWidth; Layout.fillHeight: true
                                elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter; color: row.speakerColor || Theme.label
                                MouseArea { anchors.fill: parent; enabled: panel.editable; onClicked: mouse => { if (mouse.modifiers & (Qt.ControlModifier | Qt.ShiftModifier)) panel.cmd("review.select", {id: row.cueId, ctrl: !!(mouse.modifiers & Qt.ControlModifier), shift: !!(mouse.modifiers & Qt.ShiftModifier)}); else { if (!row.selected) panel.cmd("review.select", {id: row.cueId}); fullSpeaker.openNames() } } }
                            }
                            Label {
                                objectName: "fullStyle_" + row.cueId; text: row.styleName
                                Layout.preferredWidth: panel.columnWidth(7); Layout.minimumWidth: Layout.preferredWidth; Layout.maximumWidth: Layout.preferredWidth; Layout.fillHeight: true
                                elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter; color: Theme.label
                                MouseArea { anchors.fill: parent; enabled: panel.editable; onClicked: mouse => { if (mouse.modifiers & (Qt.ControlModifier | Qt.ShiftModifier)) panel.cmd("review.select", {id: row.cueId, ctrl: !!(mouse.modifiers & Qt.ControlModifier), shift: !!(mouse.modifiers & Qt.ShiftModifier)}); else { if (!row.selected) panel.cmd("review.select", {id: row.cueId}); fullStyle.popup.open() } } }
                            }

                            FocusScope {
                                id: sourceCell
                                objectName: "fullSource_" + row.cueId
                                readonly property bool readOnly: !panel.editable || row.locked
                                visible: panel.hasSourceColumn
                                Layout.fillWidth: panel.hasSourceColumn; Layout.preferredWidth: panel.hasSourceColumn ? 100 : 0; Layout.fillHeight: true
                                Text {
                                    id: sourceDisplay
                                    anchors.fill: parent
                                    visible: !row.editingSource
                                    padding: 6; wrapMode: Text.Wrap; verticalAlignment: Text.AlignVCenter; textFormat: Text.PlainText
                                    color: sourceCell.readOnly ? Theme.muted : (row.textRole === "translation" ? "#726481" : Theme.text)
                                    text: row.sourceOrOcrText
                                }
                                Loader {
                                    anchors.fill: parent
                                    active: row.editingSource
                                    sourceComponent: Component {
                                        TextArea {
                                            id: activeSourceEdit
                                            objectName: "fullSourceEditor_" + row.cueId
                                            readOnly: sourceCell.readOnly
                                            focus: true
                                            property bool initialized: false
                                            property string original: ""
                                            Component.onCompleted: {
                                                original = row.sourceOrOcrText; text = original
                                                forceActiveFocus(); selectAll(); initialized = true
                                            }
                                            wrapMode: TextEdit.Wrap; padding: 6; verticalAlignment: TextEdit.AlignVCenter
                                            color: Theme.text; textFormat: TextEdit.PlainText
                                            background: Rectangle { color: "#FFFFFF"; radius: 4; border.color: Theme.lilac; border.width: 1 }
                                            function finish(accept) {
                                                if (!initialized) return
                                                initialized = false
                                                if (accept && !readOnly && !inputMethodComposing && text !== original)
                                                    panel.cmd("row.editSource", {id: row.cueId, text: text})
                                                panel.stopInlineEdit(row.cueId, "source")
                                            }
                                            onActiveFocusChanged: {
                                                panel.cmd("editor.activity", {id: row.cueId, active: activeFocus, composing: inputMethodComposing})
                                                if (!activeFocus) finish(true)
                                            }
                                            onInputMethodComposingChanged: panel.cmd("editor.activity", {id: row.cueId, active: activeFocus, composing: inputMethodComposing})
                                            Keys.onPressed: event => {
                                                if (inputMethodComposing) return
                                                if (event.key === Qt.Key_Escape) {
                                                    event.accepted = true; finish(false); panel.forceActiveFocus()
                                                } else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) {
                                                    event.accepted = true; finish(true); panel.forceActiveFocus()
                                                }
                                            }
                                        }
                                    }
                                }
                                MouseArea {
                                    anchors.fill: parent; visible: !row.editingSource
                                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                                    onClicked: mouse => {
                                        if (mouse.button === Qt.RightButton) {
                                            if (!row.selected) panel.cmd("review.select", {id: row.cueId})
                                            panel.openRowMenu(row.cueId)
                                        } else {
                                            panel.cmd("review.select", {id: row.cueId, ctrl: !!(mouse.modifiers & Qt.ControlModifier), shift: !!(mouse.modifiers & Qt.ShiftModifier)})
                                        }
                                    }
                                    onDoubleClicked: if (!sourceCell.readOnly) panel.startInlineEdit(row.cueId, "source")
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true; Layout.preferredWidth: 150; Layout.fillHeight: true; spacing: 6
                                FocusScope {
                                    id: translationCell
                                    objectName: "fullTranslation_" + row.cueId
                                    readonly property bool readOnly: !panel.editable || row.locked
                                    Layout.fillWidth: true; Layout.fillHeight: true
                                    Text {
                                        id: translationDisplay
                                        anchors.fill: parent
                                        visible: !row.editingMain
                                        padding: 6; wrapMode: Text.Wrap; verticalAlignment: Text.AlignVCenter; textFormat: Text.PlainText
                                        color: row.isGlowLayer ? "#6B568E" : Theme.text
                                        text: row.mainSubtitleText
                                    }
                                    Loader {
                                        anchors.fill: parent
                                        active: row.editingMain
                                        sourceComponent: Component {
                                            TextArea {
                                                id: activeMainEdit
                                                focus: true
                                                Component.onCompleted: { text = row.mainSubtitleText; forceActiveFocus(); selectAll() }
                                                wrapMode: TextEdit.Wrap; padding: 6; verticalAlignment: TextEdit.AlignVCenter
                                                color: row.isGlowLayer ? "#6B568E" : Theme.text; textFormat: TextEdit.PlainText
                                                background: Rectangle { color: "#FFFFFF"; radius: 4; border.color: Theme.lilac; border.width: 1 }
                                                function commit() { if (activeFocus && !readOnly && !inputMethodComposing && text !== row.mainSubtitleText) panel.cmd("row.edit", {id: row.cueId, text: text}) }
                                                onActiveFocusChanged: { panel.cmd("editor.activity", {id: row.cueId, active: activeFocus, composing: inputMethodComposing}); if (!activeFocus) panel.stopInlineEdit(row.cueId, "main") }
                                                onInputMethodComposingChanged: { panel.cmd("editor.activity", {id: row.cueId, active: activeFocus, composing: inputMethodComposing}); if (!inputMethodComposing) commit() }
                                                onTextChanged: commit()
                                                Keys.onEscapePressed: { panel.stopInlineEdit(row.cueId, "main"); panel.forceActiveFocus() }
                                            }
                                        }
                                    }
                                    MouseArea {
                                        anchors.fill: parent; visible: !row.editingMain
                                        acceptedButtons: Qt.LeftButton | Qt.RightButton
                                        onClicked: mouse => {
                                            if (mouse.button === Qt.RightButton) {
                                                if (!row.selected) panel.cmd("review.select", {id: row.cueId})
                                                panel.openRowMenu(row.cueId)
                                            } else {
                                                panel.cmd("review.select", {id: row.cueId, ctrl: !!(mouse.modifiers & Qt.ControlModifier), shift: !!(mouse.modifiers & Qt.ShiftModifier)})
                                            }
                                        }
                                        onDoubleClicked: if (panel.editable && !row.locked && (row.textRole === "translation" || !panel.hasSourceColumn)) panel.startInlineEdit(row.cueId, "main")
                                    }
                                }

                                Row {
                                    visible: row.hasAssFx || Math.abs(row.assOffsetX) > 0.01 || Math.abs(row.assOffsetY) > 0.01
                                    spacing: 4; Layout.alignment: Qt.AlignVCenter
                                    Rectangle {
                                        visible: Math.abs(row.assOffsetX) > 0.01 || Math.abs(row.assOffsetY) > 0.01
                                        radius: 4; color: "#E9F5FD"; border.color: "#B9DDF5"
                                        height: 18; width: offsetBadgeLbl.implicitWidth + 10
                                        Label {
                                            id: offsetBadgeLbl; anchors.centerIn: parent; font.pixelSize: 9; color: "#28658F"
                                            text: "Δ(" + Math.round(row.assOffsetX) + "," + Math.round(row.assOffsetY) + ")"
                                        }
                                    }
                                    Rectangle {
                                        visible: !!row.assPrefixTags
                                        radius: 4; color: "#F1EAFC"; border.color: "#DCCDF4"
                                        height: 18; width: Math.min(180, fxTagLbl.implicitWidth + 10)
                                        Label {
                                            id: fxTagLbl; anchors.centerIn: parent; width: parent.width - 8
                                            font.family: "Consolas"; font.pixelSize: 9; color: Theme.lilacDark; elide: Text.ElideRight
                                            text: row.assPrefixTags
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Menu {
        id: sharedRowMenu
        objectName: "fullSharedRowMenu"
        property var speakersModel: []
        property var stylesModel: []
        MenuItem { text: "同轴复制为 L0 发光/特效层"; enabled: panel.editable && !!panel.menuCueId; onTriggered: panel.cmd("ass.duplicateLayer", {ids: [panel.menuCueId], targetLayer: 0, topLayer: 1, selectNew: true}) }
        MenuItem { text: "一键应用双层发光到本句"; enabled: panel.editable && !!panel.menuCueId; onTriggered: panel.cmd("ass.applyGlow", {ids: [panel.menuCueId], scope: "selected"}) }
        MenuItem { text: "清除本句 ASS 特效"; enabled: panel.editable && !!panel.menuCueId; onTriggered: panel.cmd("ass.setCueFx", {ids: [panel.menuCueId], clear: true}) }
        MenuSeparator { }
        MenuItem { text: "选中全部同说话人句子"; enabled: panel.editable && !!panel.menuCueId; onTriggered: panel.cmd("review.selectSameSpeaker", {id: panel.menuCueId}) }
        MenuItem { text: "合并选中"; enabled: panel.editable && !!panel.menuCueId && panel.multiIds.length >= 2; onTriggered: panel.cmd("row.merge", {id: panel.menuCueId, ids: panel.multiIds}) }
        Menu {
            title: "指定说话人"; enabled: panel.editable
            MenuItem { text: "清除说话人"; onTriggered: panel.cmd("review.assignSpeaker", {}) }
            Repeater { model: sharedRowMenu.speakersModel; MenuItem { required property var modelData; text: modelData.name; onTriggered: panel.cmd("review.assignSpeaker", {id: modelData.id}) } }
        }
        Menu {
            title: "指定样式"; enabled: panel.editable
            Repeater { model: sharedRowMenu.stylesModel; MenuItem { required property var modelData; text: modelData.name; onTriggered: panel.cmd("review.assignStyle", {id: modelData.id}) } }
        }
    }
}
