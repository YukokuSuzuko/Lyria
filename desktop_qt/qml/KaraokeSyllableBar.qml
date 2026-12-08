import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: bar
    objectName: "karaokeSyllableBar"
    required property var controller
    required property var state
    required property var currentCue
    property var media: ({})
    property bool editable: true
    property bool inlineCompact: false

    readonly property string namePrefix: inlineCompact ? "inline_" : ""
    readonly property var units: currentCue.karaokeUnits || []
    readonly property var appSettings: state.settings || ({})
    readonly property string exportMode: appSettings.karaokeExportMode || "off"
    readonly property string karaokeTag: appSettings.karaokeTag || "kf"
    readonly property bool perMora: !!appSettings.karaokePerMora
    readonly property bool rowLocked: !!currentCue.locked
    readonly property bool canMutate: editable && !rowLocked
    readonly property real cueStart: units.length ? Number(units[0].start || 0) : Number(currentCue.startSeconds || 0)
    readonly property real cueEnd: units.length ? Number(units[units.length - 1].end || 0) : Number(currentCue.endSeconds || 0)
    readonly property real cueSpan: Math.max(0.05, cueEnd - cueStart)
    readonly property real playPos: Number((media || {}).positionSeconds || 0)
    readonly property int nextTapIndex: (state.karaokeTapIndex !== undefined && state.karaokeTapIndex !== null) ? Number(state.karaokeTapIndex) : -1

    property string widthMode: "proportional" // "proportional" | "uniform"
    property int editingUnitIndex: -1
    property bool _rubyCancelled: false
    property string draggingBoundaryInfo: ""
    property int contextUnitIndex: -1
    property var contextSplitChoices: []

    onCurrentCueChanged: {
        _rubyCancelled = true
        editingUnitIndex = -1
    }

    function cmd(name, payload) { return controller ? controller.command(name, payload || {}) : false }
    function hasUnits() { return units && units.length > 0 }

    function beginEditUnit(idx) {
        if (!canMutate || idx < 0 || idx >= units.length) return
        if ((units[idx] || {}).kind === "rest") return
        _rubyCancelled = false
        editingUnitIndex = idx
        Qt.callLater(function() {
            var item = unitRepeater.itemAt(idx)
            if (!item) return
            if (item.x < trackFlick.contentX) {
                trackFlick.contentX = Math.max(0, item.x - 16)
            } else if (item.x + item.width > trackFlick.contentX + trackFlick.width) {
                trackFlick.contentX = Math.max(0, Math.min(trackFlick.contentWidth - trackFlick.width, item.x + item.width - trackFlick.width + 16))
            }
            if (item.focusRubyInput) item.focusRubyInput()
        })
    }

    function stepEditUnit(fromIdx, delta) {
        if (!units || !units.length) return
        var idx = fromIdx + delta
        while (idx >= 0 && idx < units.length) {
            if ((units[idx] || {}).kind !== "rest") {
                var targetIdx = idx
                Qt.callLater(function() { bar.beginEditUnit(targetIdx) })
                return
            }
            idx += delta
        }
    }

    function openUnitContextMenu(idx, unitData) {
        if (!canMutate || idx < 0) return
        contextUnitIndex = idx
        var rawText = String((unitData || {}).text || "")
        if (controller && typeof controller.graphemeSplitOffsets === "function" && (unitData || {}).kind !== "rest") {
            contextSplitChoices = controller.graphemeSplitOffsets(rawText) || []
        } else {
            contextSplitChoices = []
        }
        barUnitMenu.popup()
    }

    radius: inlineCompact ? 7 : 9
    color: "#FAF8FD"
    border.color: "#E4DAF4"
    border.width: 1
    implicitHeight: inlineCompact ? Math.max(96, barCol.implicitHeight + 10) : Math.max(158, barCol.implicitHeight + 16)

    ColumnLayout {
        id: barCol
        anchors.fill: parent
        anchors.margins: bar.inlineCompact ? 5 : 8
        spacing: bar.inlineCompact ? 4 : 6

        // Top Control Strip
        Flow {
            Layout.fillWidth: true
            spacing: bar.inlineCompact ? 4 : 5

            ActionButton {
                objectName: bar.namePrefix + "karaokeGenerateCueBtn"
                text: bar.hasUnits() ? (bar.inlineCompact ? "重切本句" : "重生成本句音节") : (bar.inlineCompact ? "切分本句字拍" : "一键生成本句卡拉OK")
                compact: true; primary: !bar.hasUnits(); emphasized: bar.hasUnits()
                implicitHeight: bar.inlineCompact ? 22 : 27
                focusPolicy: Qt.NoFocus
                enabled: bar.canMutate
                onClicked: {
                    if (!(bar.currentCue && bar.currentCue.cueId)) {
                        if (!bar.cmd("ass.createSampleCue", {})) return
                    }
                    bar.cmd("karaoke.generate", {scope: "selected", force: true})
                }
            }
            ActionButton {
                objectName: bar.namePrefix + "karaokeGenerateAllBtn"
                text: "补全未生成句"
                compact: true; implicitHeight: bar.inlineCompact ? 22 : 27; focusPolicy: Qt.NoFocus
                tip: "仅为空白未生成句按分词均分生成初稿，严格保留所有已有逐字轴与人工精修边界"
                enabled: bar.editable && (bar.state.rowCount || 0) > 0
                onClicked: bar.cmd("karaoke.generate", {scope: "all", preserveMeasured: true})
            }
            ActionButton {
                objectName: bar.namePrefix + "karaokeTapBtn"
                visible: bar.hasUnits() && bar.units.length >= 2
                text: "敲拍 (B)" + (bar.nextTapIndex >= 0 ? (" #" + (bar.nextTapIndex + 1)) : "")
                compact: true; emphasized: true; implicitHeight: bar.inlineCompact ? 22 : 27; focusPolicy: Qt.NoFocus
                enabled: bar.canMutate
                tip: "将高亮的下一个字间分界定格在当前播放位置，并顺延后续未敲音节（快捷键 B）"
                onClicked: bar.cmd("karaoke.tapNextBoundary", {cueId: bar.currentCue.cueId})
            }
            ActionButton {
                objectName: bar.namePrefix + "karaokeResetTapBtn"
                visible: bar.hasUnits() && bar.units.length >= 2 && bar.nextTapIndex > 0
                text: "重置拍点"
                compact: true; quiet: true; implicitHeight: bar.inlineCompact ? 22 : 27; focusPolicy: Qt.NoFocus
                enabled: bar.canMutate
                tip: "将 B 键顺序敲拍游标重置回本句第 1 个字界"
                onClicked: bar.cmd("karaoke.resetTapCursor", {cueId: bar.currentCue.cueId, index: 0})
            }
            ActionButton {
                objectName: bar.namePrefix + "karaokeClearCueBtn"
                visible: !bar.inlineCompact || bar.hasUnits()
                text: "清空"
                compact: true; quiet: true; implicitHeight: bar.inlineCompact ? 22 : 27; focusPolicy: Qt.NoFocus
                enabled: bar.canMutate && bar.hasUnits()
                onClicked: bar.cmd("karaoke.clear", {scope: "selected"})
            }

            Md3SegmentedPill {
                id: karaokeWidthModePill
                objectName: bar.namePrefix + "karaokeWidthModePill"
                compact: true
                visible: bar.hasUnits()
                currentId: bar.widthMode
                model: [
                    {id: "proportional", label: "时间比例", tip: "按真实音节时长比例展示并拖动微调字界"},
                    {id: "uniform", label: "等宽录入", tip: "所有音节等宽展开，方便点击窄音节与连续 Tab 录入注音"}
                ]
                onSelected: id => { bar.widthMode = id }
            }

            Rectangle { visible: !bar.inlineCompact; width: 1; height: 20; color: Theme.line }

            Repeater {
                model: bar.inlineCompact ? [] : [
                    {id: "off", label: "关闭"},
                    {id: "inline_kf", label: "单行 \\kf"},
                    {id: "furigana_dual", label: "双层假名注音"},
                    {id: "aegisub_templater", label: "Aegisub 模板"}
                ]
                ActionButton {
                    required property var modelData
                    objectName: "karaokeModeBtn_" + modelData.id
                    text: modelData.label
                    compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                    emphasized: bar.exportMode === modelData.id
                    quiet: bar.exportMode !== modelData.id
                    onClicked: bar.cmd("karaoke.setExportMode", {mode: modelData.id})
                }
            }

            Rectangle { visible: !bar.inlineCompact; width: 1; height: 20; color: Theme.line }

            Repeater {
                model: bar.inlineCompact ? [] : [
                    {id: "kf", label: "\\kf 扫字"},
                    {id: "k", label: "\\k 硬切"},
                    {id: "ko", label: "\\ko 描边"}
                ]
                ActionButton {
                    required property var modelData
                    objectName: "karaokeTagBtn_" + modelData.id
                    text: modelData.label
                    compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                    enabled: bar.editable
                    emphasized: bar.karaokeTag === modelData.id
                    quiet: bar.karaokeTag !== modelData.id
                    onClicked: bar.cmd("karaoke.setExportMode", bar.exportMode === "off" ? {mode: "inline_kf", tag: modelData.id} : {tag: modelData.id})
                }
            }
        }

        // Timeline Ribbon + Draggable Syllable Boundaries
        Rectangle {
            id: ribbonFrame
            Layout.fillWidth: true
            Layout.preferredHeight: bar.inlineCompact ? 62 : 84
            radius: 7
            color: "#F3EFFB"
            border.color: "#DFD5F2"
            clip: true

            Label {
                anchors.centerIn: parent
                visible: !bar.hasUnits()
                textFormat: Text.PlainText
                font.pixelSize: bar.inlineCompact ? 11 : 12
                color: Theme.muted
                text: bar.currentCue.cueId
                    ? (bar.rowLocked ? "当前句已锁定：请先解锁后再生成或微调逐字音节" : "当前句尚未生成逐字音节：点击左上角按钮即可按分词与读音切分")
                    : "请先选择一条已打轴的字幕句"
            }

            Flickable {
                id: trackFlick
                anchors.fill: parent
                anchors.margins: bar.inlineCompact ? 3 : 4
                visible: bar.hasUnits()
                contentWidth: Math.max(width, unitTrack.implicitWidth)
                contentHeight: height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AsNeeded }

                Item {
                    id: unitTrack
                    height: trackFlick.height
                    readonly property real uniformCellWidth: Math.max(bar.inlineCompact ? 62 : 72, trackFlick.width / Math.max(1, bar.units.length))
                    width: bar.widthMode === "uniform"
                        ? Math.max(trackFlick.width, bar.units.length * uniformCellWidth)
                        : Math.max(trackFlick.width, bar.units.length * (bar.inlineCompact ? 50 : 64))
                    implicitWidth: width

                    function xForTime(t) {
                        var norm = (Number(t) - bar.cueStart) / bar.cueSpan
                        return Math.max(0, Math.min(width, norm * width))
                    }

                    function cellX(idx, uStart) {
                        if (bar.widthMode === "uniform") return idx * uniformCellWidth
                        return xForTime(uStart)
                    }

                    function cellW(idx, uStart, uEnd) {
                        if (bar.widthMode === "uniform") return Math.max(24, uniformCellWidth - 2)
                        return Math.max(14, xForTime(uEnd) - xForTime(uStart) - 1)
                    }

                    // Active sweep line when playback is inside current cue (proportional mode)
                    Rectangle {
                        id: sweepMarker
                        z: 20
                        visible: bar.widthMode === "proportional" && bar.hasUnits() && bar.playPos >= bar.cueStart && bar.playPos <= bar.cueEnd
                        x: unitTrack.xForTime(bar.playPos) - 1
                        y: 0; width: 2; height: parent.height
                        color: "#7B4DD1"
                    }

                    Repeater {
                        id: unitRepeater
                        model: bar.units
                        delegate: Rectangle {
                            id: cell
                            required property var modelData
                            required property int index
                            objectName: bar.namePrefix + "karaokeUnit_" + index
                            readonly property real uStart: Number(modelData.start || 0)
                            readonly property real uEnd: Number(modelData.end || 0)
                            readonly property bool isRest: modelData.kind === "rest"
                            readonly property bool isSung: bar.playPos >= uStart && bar.playPos <= uEnd
                            readonly property real fillRatio: bar.playPos <= uStart ? 0 : (bar.playPos >= uEnd ? 1 : (bar.playPos - uStart) / Math.max(0.01, uEnd - uStart))

                            function focusRubyInput() {
                                rubyEditor.text = cell.modelData.ruby || ""
                                rubyEditor.forceActiveFocus()
                                rubyEditor.selectAll()
                            }

                            function commitRubyIfChanged() {
                                if (bar._rubyCancelled) return
                                var nextVal = rubyEditor.text.trim()
                                var prevVal = String(cell.modelData.ruby || "")
                                if (nextVal !== prevVal) {
                                    bar.cmd("karaoke.updateRuby", {
                                        cueId: bar.currentCue.cueId,
                                        unitIndex: cell.index,
                                        ruby: nextVal
                                    })
                                }
                            }

                            x: unitTrack.cellX(index, uStart)
                            y: 2
                            width: unitTrack.cellW(index, uStart, uEnd)
                            height: unitTrack.height - 4
                            radius: 5
                            color: isRest ? "#ECE6F6" : (isSung ? "#EAE0FB" : "#FFFFFF")
                            border.width: isSung ? 1.5 : 1
                            border.color: isSung ? Theme.lilac : "#DBD1EE"
                            clip: true

                            Rectangle {
                                visible: !cell.isRest && cell.fillRatio > 0
                                anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom
                                width: parent.width * cell.fillRatio
                                color: "#288562C5"
                            }

                            MouseArea {
                                anchors.fill: parent
                                acceptedButtons: Qt.RightButton
                                enabled: bar.canMutate
                                onClicked: bar.openUnitContextMenu(cell.index, cell.modelData)
                            }

                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: bar.inlineCompact ? 2 : 3
                                spacing: bar.inlineCompact ? 0 : 1

                                // Top Ruby row (clickable for inline edit, Tab/Shift+Tab jump, blur auto-save, Esc cancel)
                                Item {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: bar.inlineCompact ? 16 : 20
                                    visible: !cell.isRest
                                    Label {
                                        anchors.fill: parent
                                        visible: bar.editingUnitIndex !== cell.index
                                        text: cell.modelData.ruby || (cell.modelData.text ? "＋读音" : "")
                                        textFormat: Text.PlainText
                                        font.pixelSize: bar.inlineCompact ? 9 : 10
                                        color: cell.modelData.ruby ? Theme.lilacDark : Theme.muted
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                        MouseArea {
                                            anchors.fill: parent
                                            enabled: bar.canMutate
                                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: mouse => {
                                                if (mouse.button === Qt.RightButton) {
                                                    bar.openUnitContextMenu(cell.index, cell.modelData)
                                                } else {
                                                    bar.beginEditUnit(cell.index)
                                                }
                                            }
                                        }
                                    }
                                    LilacTextField {
                                        id: rubyEditor
                                        objectName: bar.namePrefix + "karaokeRubyEditor_" + cell.index
                                        anchors.fill: parent
                                        visible: bar.editingUnitIndex === cell.index
                                        font.pixelSize: bar.inlineCompact ? 9 : 10
                                        horizontalAlignment: Text.AlignHCenter
                                        padding: 1
                                        Keys.onEscapePressed: event => {
                                            bar._rubyCancelled = true
                                            bar.editingUnitIndex = -1
                                            event.accepted = true
                                        }
                                        Keys.onTabPressed: event => {
                                            cell.commitRubyIfChanged()
                                            bar._rubyCancelled = true
                                            bar.editingUnitIndex = -1
                                            bar.stepEditUnit(cell.index, 1)
                                            event.accepted = true
                                        }
                                        Keys.onBacktabPressed: event => {
                                            cell.commitRubyIfChanged()
                                            bar._rubyCancelled = true
                                            bar.editingUnitIndex = -1
                                            bar.stepEditUnit(cell.index, -1)
                                            event.accepted = true
                                        }
                                        onAccepted: {
                                            cell.commitRubyIfChanged()
                                            bar._rubyCancelled = true
                                            bar.editingUnitIndex = -1
                                        }
                                        onActiveFocusChanged: {
                                            if (!activeFocus && bar.editingUnitIndex === cell.index) {
                                                cell.commitRubyIfChanged()
                                                bar.editingUnitIndex = -1
                                            }
                                        }
                                    }
                                }

                                Label {
                                    Layout.fillWidth: true; Layout.fillHeight: true
                                    text: cell.isRest ? "休止" : (cell.modelData.text || "")
                                    textFormat: Text.PlainText
                                    font.pixelSize: cell.isRest ? 10 : (bar.inlineCompact ? 12 : 13)
                                    font.weight: cell.isRest ? Font.Normal : Font.DemiBold
                                    color: cell.isRest ? Theme.muted : Theme.ink
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    elide: Text.ElideRight
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: Math.round((cell.uEnd - cell.uStart) * 1000) + "ms"
                                    textFormat: Text.PlainText
                                    font.pixelSize: bar.inlineCompact ? 8 : 9; font.features: ({"tnum": 1})
                                    color: Theme.muted
                                    horizontalAlignment: Text.AlignHCenter
                                }
                            }
                        }
                    }

                    // Draggable interior boundaries between units + nextTapIndex highlight indicator
                    Repeater {
                        model: Math.max(0, bar.units.length - 1)
                        delegate: Rectangle {
                            id: handle
                            required property int index
                            objectName: bar.namePrefix + "karaokeBoundary_" + index
                            readonly property int boundaryIdx: index
                            readonly property bool isNextTap: index === bar.nextTapIndex
                            readonly property real boundTime: Number((bar.units[index] || {}).end || 0)
                            readonly property real rawMinBound: Number((bar.units[index] || {}).start || 0) + 0.03
                            readonly property real rawMaxBound: Number((bar.units[index + 1] || {}).end || bar.cueEnd) - 0.03
                            readonly property real minBound: rawMinBound <= rawMaxBound ? rawMinBound : boundTime
                            readonly property real maxBound: rawMinBound <= rawMaxBound ? rawMaxBound : boundTime
                            property bool dragging: false
                            property real previewX: unitTrack.xForTime(boundTime)
                            readonly property real displayX: bar.widthMode === "uniform"
                                ? ((index + 1) * unitTrack.uniformCellWidth - 1)
                                : (dragging ? previewX : unitTrack.xForTime(boundTime))

                            x: displayX - 3
                            y: 0; width: 6; height: unitTrack.height
                            z: isNextTap ? 19 : 15
                            color: dragging ? "#408562C5" : (isNextTap ? "#2E7B4DD1" : (boundMouse.containsMouse ? "#258562C5" : "transparent"))
                            Rectangle {
                                anchors.horizontalCenter: parent.horizontalCenter
                                y: 2; width: handle.isNextTap ? 2.5 : 2; height: parent.height - 4; radius: 1
                                color: handle.dragging || boundMouse.containsMouse ? Theme.lilac : (handle.isNextTap ? "#7B4DD1" : "#C5B4E8")
                            }
                            Rectangle {
                                objectName: "karaokeTapCursorDot_" + handle.index
                                visible: handle.isNextTap
                                anchors.horizontalCenter: parent.horizontalCenter
                                y: 1; width: 7; height: 7; radius: 3.5
                                color: "#7B4DD1"
                                border.width: 1.5; border.color: "#FFFFFF"
                            }
                            MouseArea {
                                id: boundMouse
                                anchors.fill: parent
                                anchors.margins: -3
                                hoverEnabled: true
                                preventStealing: true
                                enabled: bar.canMutate && bar.widthMode === "proportional"
                                cursorShape: bar.widthMode === "proportional" ? Qt.SplitHCursor : Qt.PointingHandCursor
                                property real startTime: 0
                                function timeFromTrackX(tx) {
                                    var norm = Math.max(0, Math.min(1, tx / Math.max(1, unitTrack.width)))
                                    var t = bar.cueStart + norm * bar.cueSpan
                                    return Math.max(handle.minBound, Math.min(handle.maxBound, t))
                                }
                                onPressed: mouse => {
                                    handle.dragging = true
                                    startTime = handle.boundTime
                                    handle.previewX = unitTrack.xForTime(startTime)
                                    bar.draggingBoundaryInfo = "分界 #" + (handle.index + 1) + "  " + startTime.toFixed(3) + "s"
                                }
                                onPositionChanged: mouse => {
                                    if (!pressed) return
                                    var pt = mapToItem(unitTrack, mouse.x, mouse.y)
                                    var t = timeFromTrackX(pt.x)
                                    handle.previewX = unitTrack.xForTime(t)
                                    bar.draggingBoundaryInfo = "分界 #" + (handle.index + 1) + "  " + t.toFixed(3) + "s"
                                }
                                onReleased: mouse => {
                                    if (!handle.dragging) return
                                    var pt = mapToItem(unitTrack, mouse.x, mouse.y)
                                    var t = timeFromTrackX(pt.x)
                                    handle.dragging = false
                                    bar.draggingBoundaryInfo = ""
                                    bar.cmd("karaoke.moveBoundary", {
                                        cueId: bar.currentCue.cueId,
                                        boundaryIndex: handle.index,
                                        timeSeconds: Number(t.toFixed(3))
                                    })
                                }
                                onCanceled: {
                                    handle.dragging = false
                                    bar.draggingBoundaryInfo = ""
                                }
                            }
                        }
                    }
                }
            }
        }

        // Bottom info line (hidden in inlineCompact mode unless dragging)
        RowLayout {
            visible: !bar.inlineCompact || bar.draggingBoundaryInfo.length > 0
            Layout.fillWidth: true
            Label {
                textFormat: Text.PlainText
                font.pixelSize: 10; color: Theme.muted
                Layout.fillWidth: true; elide: Text.ElideRight
                text: bar.draggingBoundaryInfo
                    ? ("拖动微调: " + bar.draggingBoundaryInfo)
                    : ("提示：点击注音可输入假名/拼音/罗马音（Tab 跳下一字 · 失焦自动保存 · Esc 取消）；右键音节可任意切分或合并")
            }
            Label {
                textFormat: Text.PlainText
                font.pixelSize: 10; color: Theme.lilacDark
                text: bar.hasUnits() ? ("共 " + bar.units.length + " 音节") : ""
            }
        }
    }

    Menu {
        id: barUnitMenu
        objectName: "karaokeBarUnitMenu"
        MenuItem {
            text: "编辑此音节注音（Tab 连续录入）"
            enabled: bar.contextUnitIndex >= 0 && ((bar.units[bar.contextUnitIndex] || {}).kind !== "rest")
            onTriggered: bar.beginEditUnit(bar.contextUnitIndex)
        }
        MenuItem {
            text: "将 B 键敲拍起点设在此音节后"
            enabled: bar.contextUnitIndex >= 0 && bar.contextUnitIndex < bar.units.length - 1
            onTriggered: bar.cmd("karaoke.resetTapCursor", {cueId: bar.currentCue.cueId, index: bar.contextUnitIndex})
        }
        MenuSeparator { visible: bar.contextSplitChoices.length > 0 }
        Instantiator {
            model: bar.contextSplitChoices
            delegate: MenuItem {
                required property var modelData
                text: "拆分为：" + modelData.label
                onTriggered: bar.cmd("karaoke.splitUnit", {
                    cueId: bar.currentCue.cueId,
                    unitIndex: bar.contextUnitIndex,
                    textOffset: modelData.offset
                })
            }
            onObjectAdded: (index, object) => barUnitMenu.insertItem(index + 3, object)
            onObjectRemoved: (index, object) => barUnitMenu.removeItem(object)
        }
        MenuSeparator { }
        MenuItem {
            text: "与右侧相邻音节合并"
            enabled: bar.contextUnitIndex >= 0 && bar.contextUnitIndex + 1 < bar.units.length
            onTriggered: bar.cmd("karaoke.mergeUnits", {cueId: bar.currentCue.cueId, unitIndex: bar.contextUnitIndex})
        }
    }
}
