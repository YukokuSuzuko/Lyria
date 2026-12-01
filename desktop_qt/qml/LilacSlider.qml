import QtQuick
import QtQuick.Controls

Item {
    id: root
    property real from: 0
    property real to: 100
    property real value: 0
    property real stepSize: 1
    property string unitSuffix: ""
    property bool showValue: false
    signal moved()

    implicitWidth: showValue ? 136 : 96
    implicitHeight: 24

    readonly property real span: Math.max(0.0001, to - from)
    readonly property real ratio: Math.max(0, Math.min(1, (value - from) / span))
    readonly property real trackWidth: Math.max(12, width - (showValue ? valueBox.width + 6 : 0))

    function formatDisplayNumber(v) {
        return Math.abs(v - Math.round(v)) < 0.05 ? String(Math.round(v)) : Number(v).toFixed(1)
    }

    function applyNumericValue(rawVal) {
        if (isNaN(rawVal) || !isFinite(rawVal)) return false
        var v = rawVal
        if (stepSize > 0) {
            v = from + Math.round((v - from) / stepSize) * stepSize
        }
        var clamped = Math.max(from, Math.min(to, v))
        var dec = Math.round(clamped * 1000) / 1000
        var changed = Math.abs(dec - value) > 1e-6
        value = dec
        if (changed) moved()
        return true
    }

    function updateFromX(mx) {
        var norm = Math.max(0, Math.min(1, (mx - 7) / Math.max(1, trackWidth - 14)))
        var raw = from + norm * (to - from)
        applyNumericValue(raw)
    }

    Item {
        id: trackHost
        x: 0
        width: root.trackWidth
        height: root.height

        Rectangle {
            id: groove
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: 6
            anchors.rightMargin: 6
            anchors.verticalCenter: parent.verticalCenter
            height: 4
            radius: 2
            color: "#E8E0F4"

            Rectangle {
                width: Math.max(4, parent.width * root.ratio)
                height: parent.height
                radius: 2
                color: sliderMouse.pressed ? Theme.lilacDark : Theme.lilac
            }
        }

        Rectangle {
            id: halo
            width: 22; height: 22; radius: 11
            anchors.centerIn: handle
            color: "#228562C5"
            visible: root.enabled && (sliderMouse.containsMouse || sliderMouse.pressed)
        }

        Rectangle {
            id: handle
            x: 6 + (groove.width - width) * root.ratio
            anchors.verticalCenter: parent.verticalCenter
            width: 14; height: 14; radius: 7
            color: "#FFFFFF"
            border.width: sliderMouse.pressed || sliderMouse.containsMouse ? 2.5 : 2
            border.color: sliderMouse.pressed ? Theme.lilacDark : Theme.lilac
        }

        MouseArea {
            id: sliderMouse
            anchors.fill: parent
            hoverEnabled: true
            enabled: root.enabled
            cursorShape: Qt.PointingHandCursor
            preventStealing: true
            onPressed: mouse => {
                if (valInput.activeFocus) valInput.focus = false
                root.updateFromX(mouse.x)
            }
            onPositionChanged: mouse => { if (pressed) root.updateFromX(mouse.x) }
        }
    }

    Rectangle {
        id: valueBox
        visible: root.showValue
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: visible ? (root.unitSuffix.length > 0 ? 54 : 48) : 0
        height: 22
        radius: 5
        color: valInput.activeFocus ? "#FFFFFF" : "#F7F4FC"
        border.width: 1
        border.color: valInput.activeFocus ? Theme.lilac : "#DFD7EE"

        TextField {
            id: valInput
            objectName: (root.objectName || "lilacSlider") + "_input"
            anchors.fill: parent
            anchors.rightMargin: root.unitSuffix.length > 0 && !activeFocus ? unitLbl.implicitWidth + 3 : 2
            anchors.leftMargin: 2
            padding: 0
            leftPadding: 0
            rightPadding: 0
            topPadding: 0
            bottomPadding: 0
            verticalAlignment: TextInput.AlignVCenter
            horizontalAlignment: TextInput.AlignHCenter
            renderType: Text.NativeRendering
            font.family: Theme.fontFamily
            font.pixelSize: 11
            color: Theme.ink
            selectByMouse: true
            enabled: root.enabled
            text: root.formatDisplayNumber(root.value)
            background: Item {}
            onActiveFocusChanged: {
                if (activeFocus) {
                    text = root.formatDisplayNumber(root.value)
                    selectAll()
                } else {
                    commitText()
                }
            }
            onAccepted: {
                commitText()
                focus = false
            }
            function commitText() {
                var parsed = parseFloat(String(text || "").replace(/[^0-9.\-+]/g, ""))
                if (root.applyNumericValue(parsed)) {
                    text = root.formatDisplayNumber(root.value)
                } else {
                    text = root.formatDisplayNumber(root.value)
                }
            }
            Connections {
                target: root
                function onValueChanged() {
                    if (!valInput.activeFocus) {
                        valInput.text = root.formatDisplayNumber(root.value)
                    }
                }
            }
        }

        Text {
            id: unitLbl
            visible: root.unitSuffix.length > 0 && !valInput.activeFocus
            anchors.right: parent.right
            anchors.rightMargin: 4
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            text: root.unitSuffix
            font.family: Theme.fontFamily
            font.pixelSize: 9
            color: Theme.muted
        }
    }
}
