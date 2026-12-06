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

    readonly property var units: currentCue.karaokeUnits || []
    readonly property var appSettings: state.settings || ({})
    readonly property string exportMode: appSettings.karaokeExportMode || "off"
    readonly property string karaokeTag: appSettings.karaokeTag || "kf"
    readonly property bool perMora: !!appSettings.karaokePerMora
    readonly property real cueStart: units.length ? Number(units[0].start || 0) : Number(currentCue.startSeconds || 0)
    readonly property real cueEnd: units.length ? Number(units[units.length - 1].end || 0) : Number(currentCue.endSeconds || 0)
    readonly property real cueSpan: Math.max(0.05, cueEnd - cueStart)
    readonly property real playPos: Number((media || {}).positionSeconds || 0)

    property int editingUnitIndex: -1
    property string draggingBoundaryInfo: ""

    function cmd(name, payload) { return controller ? controller.command(name, payload || {}) : false }
    function hasUnits() { return units && units.length > 0 }

    radius: 9
    color: "#FAF8FD"
    border.color: "#E4DAF4"
    border.width: 1
    implicitHeight: Math.max(158, barCol.implicitHeight + 16)

    ColumnLayout {
        id: barCol
        anchors.fill: parent
        anchors.margins: 8
        spacing: 6

        // Top Control Strip
        Flow {
            Layout.fillWidth: true
            spacing: 5

            ActionButton {
                objectName: "karaokeGenerateCueBtn"
                text: bar.hasUnits() ? "重生成本句音节" : "一键生成本句卡拉OK"
                compact: true; primary: !bar.hasUnits(); emphasized: bar.hasUnits()
                focusPolicy: Qt.NoFocus
                enabled: bar.editable && !bar.currentCue.locked
                onClicked: {
                    if (!(bar.currentCue && bar.currentCue.cueId)) {
                        if (!bar.cmd("ass.createSampleCue", {})) return
                    }
                    bar.cmd("karaoke.generate", {scope: "selected"})
                }
            }
            ActionButton {
                objectName: "karaokeGenerateAllBtn"
                text: "补全未生成句"
                compact: true; focusPolicy: Qt.NoFocus
                tip: "仅为空白句按分词均分生成初稿，自动保留已有声学与人工精修音节"
                enabled: bar.editable && (bar.state.rowCount || 0) > 0
                onClicked: bar.cmd("karaoke.generate", {scope: "all", preserveMeasured: true})
            }
            ActionButton {
                objectName: "karaokeClearCueBtn"
                text: "清空"
                compact: true; quiet: true; focusPolicy: Qt.NoFocus
                enabled: bar.editable && bar.hasUnits()
                onClicked: bar.cmd("karaoke.clear", {scope: "selected"})
            }

            Rectangle { width: 1; height: 20; color: Theme.line }

            Repeater {
                model: [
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

            Rectangle { width: 1; height: 20; color: Theme.line }

            Repeater {
                model: [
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
            Layout.preferredHeight: 84
            radius: 7
            color: "#F3EFFB"
            border.color: "#DFD5F2"
            clip: true

            Label {
                anchors.centerIn: parent
                visible: !bar.hasUnits()
                textFormat: Text.PlainText
                font.pixelSize: 12
                color: Theme.muted
                text: bar.currentCue.cueId
                    ? "当前句尚未生成逐字音节：点击上方「一键生成本句卡拉OK」按分词与假名注音切分"
                    : "请先选择一条已打轴的字幕句"
            }

            Flickable {
                id: trackFlick
                anchors.fill: parent
                anchors.margins: 4
                visible: bar.hasUnits()
                contentWidth: Math.max(width, unitTrack.implicitWidth)
                contentHeight: height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AsNeeded }

                Item {
                    id: unitTrack
                    height: trackFlick.height
                    width: Math.max(trackFlick.width, bar.units.length * 64)
                    implicitWidth: width

                    function xForTime(t) {
                        var norm = (Number(t) - bar.cueStart) / bar.cueSpan
                        return Math.max(0, Math.min(width, norm * width))
                    }

                    // Active sweep line when playback is inside current cue
                    Rectangle {
                        id: sweepMarker
                        z: 20
                        visible: bar.hasUnits() && bar.playPos >= bar.cueStart && bar.playPos <= bar.cueEnd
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
                            objectName: "karaokeUnit_" + index
                            readonly property real uStart: Number(modelData.start || 0)
                            readonly property real uEnd: Number(modelData.end || 0)
                            readonly property bool isRest: modelData.kind === "rest"
                            readonly property bool isSung: bar.playPos >= uStart && bar.playPos <= uEnd
                            readonly property real fillRatio: bar.playPos <= uStart ? 0 : (bar.playPos >= uEnd ? 1 : (bar.playPos - uStart) / Math.max(0.01, uEnd - uStart))

                            x: unitTrack.xForTime(uStart)
                            y: 2
                            width: Math.max(12, unitTrack.xForTime(uEnd) - x - 1)
                            height: unitTrack.height - 4
                            radius: 5
                            color: isRest ? "#ECE6F6" : (isSung ? "#EAE0FB" : "#FFFFFF")
                            border.width: isSung ? 1.5 : 1
                            border.color: isSung ? Theme.lilac : "#DBD1EE"
                            clip: true

                            // Live fill sweep inside cell
                            Rectangle {
                                visible: !cell.isRest && cell.fillRatio > 0
                                anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom
                                width: parent.width * cell.fillRatio
                                color: "#288562C5"
                            }

                            ColumnLayout {
                                anchors.fill: parent; anchors.margins: 3; spacing: 1

                                // Top Ruby row (clickable for inline edit)
                                Item {
                                    Layout.fillWidth: true; Layout.preferredHeight: 20
                                    visible: !cell.isRest
                                    Label {
                                        anchors.fill: parent
                                        visible: bar.editingUnitIndex !== cell.index
                                        text: cell.modelData.ruby || (cell.modelData.text ? "＋读音" : "")
                                        textFormat: Text.PlainText
                                        font.pixelSize: 10
                                        color: cell.modelData.ruby ? Theme.lilacDark : Theme.muted
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        elide: Text.ElideRight
                                        MouseArea {
                                            anchors.fill: parent
                                            enabled: bar.editable
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: {
                                                bar.editingUnitIndex = cell.index
                                                rubyEditor.text = cell.modelData.ruby || ""
                                                Qt.callLater(function() {
                                                    rubyEditor.forceActiveFocus()
                                                    rubyEditor.selectAll()
                                                })
                                            }
                                        }
                                    }
                                    LilacTextField {
                                        id: rubyEditor
                                        objectName: "karaokeRubyEditor_" + cell.index
                                        anchors.fill: parent
                                        visible: bar.editingUnitIndex === cell.index
                                        font.pixelSize: 10
                                        horizontalAlignment: Text.AlignHCenter
                                        padding: 1
                                        onAccepted: {
                                            bar.editingUnitIndex = -1
                                            bar.cmd("karaoke.updateRuby", {
                                                cueId: bar.currentCue.cueId,
                                                unitIndex: cell.index,
                                                ruby: text.trim()
                                            })
                                        }
                                        onActiveFocusChanged: if (!activeFocus && bar.editingUnitIndex === cell.index) bar.editingUnitIndex = -1
                                    }
                                }

                                Label {
                                    Layout.fillWidth: true; Layout.fillHeight: true
                                    text: cell.isRest ? "休止" : (cell.modelData.text || "")
                                    textFormat: Text.PlainText
                                    font.pixelSize: cell.isRest ? 10 : 13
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
                                    font.pixelSize: 9; font.features: ({"tnum": 1})
                                    color: Theme.muted
                                    horizontalAlignment: Text.AlignHCenter
                                }
                            }
                        }
                    }

                    // Draggable interior boundaries between units
                    Repeater {
                        model: Math.max(0, bar.units.length - 1)
                        delegate: Rectangle {
                            id: handle
                            required property int index
                            objectName: "karaokeBoundary_" + index
                            readonly property int boundaryIdx: index
                            readonly property real boundTime: Number((bar.units[index] || {}).end || 0)
                            readonly property real rawMinBound: Number((bar.units[index] || {}).start || 0) + 0.03
                            readonly property real rawMaxBound: Number((bar.units[index + 1] || {}).end || bar.cueEnd) - 0.03
                            readonly property real minBound: rawMinBound <= rawMaxBound ? rawMinBound : boundTime
                            readonly property real maxBound: rawMinBound <= rawMaxBound ? rawMaxBound : boundTime
                            property bool dragging: false
                            property real previewX: unitTrack.xForTime(boundTime)

                            x: (dragging ? previewX : unitTrack.xForTime(boundTime)) - 3
                            y: 0; width: 6; height: unitTrack.height
                            z: 15
                            color: dragging ? "#408562C5" : (boundMouse.containsMouse ? "#258562C5" : "transparent")
                            Rectangle {
                                anchors.horizontalCenter: parent.horizontalCenter
                                y: 2; width: 2; height: parent.height - 4; radius: 1
                                color: handle.dragging || boundMouse.containsMouse ? Theme.lilac : "#C5B4E8"
                            }
                            MouseArea {
                                id: boundMouse
                                anchors.fill: parent
                                anchors.margins: -3
                                hoverEnabled: true
                                preventStealing: true
                                enabled: bar.editable
                                cursorShape: Qt.SplitHCursor
                                property real pressX: 0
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

        // Bottom info line
        RowLayout {
            Layout.fillWidth: true
            Label {
                textFormat: Text.PlainText
                font.pixelSize: 10; color: Theme.muted
                Layout.fillWidth: true; elide: Text.ElideRight
                text: bar.draggingBoundaryInfo
                    ? ("拖动微调: " + bar.draggingBoundaryInfo)
                    : ("提示：点击音节上方假名可直接修改注音；左右拖动紫色边界线微调逐字时长（全程接入撤销栈）")
            }
            Label {
                textFormat: Text.PlainText
                font.pixelSize: 10; color: Theme.lilacDark
                text: bar.hasUnits() ? ("共 " + bar.units.length + " 音节") : ""
            }
        }
    }
}
