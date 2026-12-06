import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: bar
    objectName: "assCommandBar"
    required property var controller
    required property var state
    property var activeFocusRestoreTarget: null
    property bool open: false

    property real _animOpacity: 0
    property real _animOffsetY: 10
    property real _animScale: 0.96

    opacity: Theme.motionEnabled ? _animOpacity : (open ? 1.0 : 0.0)
    scale: Theme.motionEnabled ? _animScale : 1.0
    transform: Translate { y: Theme.motionEnabled ? bar._animOffsetY : 0 }
    visible: open || (Theme.motionEnabled && _animOpacity > 0.01)
    enabled: open
    z: 920

    onOpenChanged: {
        if (!Theme.motionEnabled) {
            enterAnim.stop(); exitAnim.stop()
            _animOpacity = open ? 1.0 : 0.0
            _animOffsetY = 0
            _animScale = 1.0
        } else if (open) {
            exitAnim.stop()
            enterAnim.restart()
        } else {
            enterAnim.stop()
            exitAnim.restart()
        }
    }
    ParallelAnimation {
        id: enterAnim
        NumberAnimation { target: bar; property: "_animOpacity"; from: 0.0; to: 1.0; duration: 140; easing.type: Easing.OutCubic }
        NumberAnimation { target: bar; property: "_animOffsetY"; from: 12; to: 0; duration: 215; easing.type: Easing.OutBack; easing.overshoot: 1.15 }
        NumberAnimation { target: bar; property: "_animScale"; from: 0.96; to: 1.0; duration: 215; easing.type: Easing.OutBack; easing.overshoot: 1.1 }
    }
    ParallelAnimation {
        id: exitAnim
        NumberAnimation { target: bar; property: "_animOpacity"; to: 0.0; duration: 110; easing.type: Easing.OutCubic }
        NumberAnimation { target: bar; property: "_animOffsetY"; to: 8; duration: 110; easing.type: Easing.OutCubic }
        NumberAnimation { target: bar; property: "_animScale"; to: 0.97; duration: 110; easing.type: Easing.OutCubic }
    }
    width: Math.min(720, Math.max(360, parent ? parent.width - 48 : 680))
    implicitHeight: innerCol.implicitHeight + 20
    height: implicitHeight
    radius: 12
    color: "#FCFAFF"
    border.width: 1.5
    border.color: "#BFA9E6"

    function openBar() {
        open = true
        cmdInput.forceActiveFocus()
        cmdInput.selectAll()
    }
    function closeBar() {
        open = false
        if (activeFocusRestoreTarget && typeof activeFocusRestoreTarget.forceActiveFocus === "function")
            activeFocusRestoreTarget.forceActiveFocus()
    }
    function toggleBar() {
        if (open) closeBar()
        else openBar()
    }
    function submitCommand() {
        var txt = cmdInput.text.trim()
        if (!txt) return
        if (controller && controller.command("ass.command", {text: txt})) {
            cmdInput.text = ""
            closeBar()
        }
    }

    readonly property string scopePreview: {
        var raw = cmdInput.text.trim()
        var total = Number((state || {}).rowCount || 0)
        var multi = ((state || {}).multiSelectedIds || []).length
        var cur = ((state || {}).selection || {}).current || ({})
        if (!raw) {
            if (multi > 1) return "默认作用于当前多选的 " + multi + " 句 · 回车执行 / Esc 关闭"
            if (cur.number) return "默认作用于第 " + cur.number + " 句（也可用 all / 1-10 前缀批量指定）· 回车执行"
            return "支持作用域前缀：all / 1-10 / 句号 · 回车执行 / Esc 关闭"
        }
        if (/^(?:all|\*)\s+/i.test(raw)) return "将批量作用于全部 " + total + " 句 · 回车执行（可一步撤销）"
        if (/^(\d+)\s*(?:-|to|\.\.)\s*(\d+)\s+/i.test(raw)) return "将批量作用于指定序号区间 · 回车执行（可一步撤销）"
        if (/^\d+\s+/.test(raw)) return "将作用于指定单句 · 回车执行（可一步撤销）"
        if (/^pos\s+(top|bottom)$/i.test(raw)) return "将调整全局字幕基准位置 · 回车执行（可一步撤销）"
        return (multi > 1 ? "将作用于当前多选 " + multi + " 句" : "将作用于当前选中句") + " · 回车执行（可一步撤销）"
    }

    ColumnLayout {
        id: innerCol
        anchors.fill: parent
        anchors.margins: 10
        spacing: 7

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Rectangle {
                radius: 5; color: "#EFE6FD"; border.color: "#D9C7F7"
                implicitWidth: badgeLbl.implicitWidth + 12; implicitHeight: 20
                Label { id: badgeLbl; anchors.centerIn: parent; text: ">_ ASS 命令行"; color: "#5E3B9E"; font.pixelSize: 11; font.weight: Font.DemiBold }
            }
            Label {
                Layout.fillWidth: true; elide: Text.ElideRight
                text: bar.scopePreview; color: Theme.label; font.pixelSize: 11
            }
            ActionButton { text: "执行"; primary: true; compact: true; focusPolicy: Qt.NoFocus; enabled: cmdInput.text.trim().length > 0; onClicked: bar.submitCommand() }
            ActionButton { text: "关闭"; compact: true; focusPolicy: Qt.NoFocus; onClicked: bar.closeBar() }
        }

        TextField {
            id: cmdInput
            objectName: "assCommandInput"
            Layout.fillWidth: true
            implicitHeight: 34
            font.family: "Consolas"; font.pixelSize: 13
            color: Theme.ink
            placeholderText: "例如：{\\fad(200,200)} · 1-10 {\\blur2} · all {\\an8} · layer 2 · size 64 · pos top · clear"
            placeholderTextColor: Theme.faint
            selectByMouse: true
            background: Rectangle {
                radius: 8; color: "#FFFFFF"
                border.width: cmdInput.activeFocus ? 1.5 : 1
                border.color: cmdInput.activeFocus ? Theme.lilac : Theme.line
            }
            Keys.onReturnPressed: bar.submitCommand()
            Keys.onEnterPressed: bar.submitCommand()
            Keys.onEscapePressed: bar.closeBar()
        }

        Flow {
            Layout.fillWidth: true
            spacing: 5
            Repeater {
                model: [
                    {label: "{\\fad(200,200)}", cmd: "{\\fad(200,200)}"},
                    {label: "+{\\blur2}", cmd: "+{\\blur2}"},
                    {label: "1-5 {\\frz8}", cmd: "1-5 {\\frz8}"},
                    {label: "all {\\fad(150,150)}", cmd: "all {\\fad(150,150)}"},
                    {label: "layer 2", cmd: "layer 2"},
                    {label: "pos top", cmd: "pos top"},
                    {label: "clear", cmd: "clear"}
                ]
                ActionButton {
                    required property var modelData
                    text: modelData.label
                    compact: true
                    quiet: true
                    focusPolicy: Qt.NoFocus
                    onClicked: {
                        cmdInput.text = modelData.cmd
                        cmdInput.forceActiveFocus()
                        cmdInput.cursorPosition = cmdInput.text.length
                    }
                }
            }
        }
    }
}
