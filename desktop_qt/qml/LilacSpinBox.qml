import QtQuick
import QtQuick.Controls

Rectangle {
    id: root
    property int from: 0
    property int to: 999
    property int value: 0
    property int stepSize: 1
    signal valueModified()

    implicitWidth: 84
    implicitHeight: 26
    radius: 7
    color: Theme.paper
    border.width: valueInput.activeFocus ? 1.5 : 1
    border.color: valueInput.activeFocus ? Theme.lilac : (spinHover.hovered ? "#C4B5E4" : "#DDD3EE")
    opacity: enabled ? 1 : 0.45

    HoverHandler { id: spinHover }

    function applyValue(nextVal, emitModified) {
        var clamped = Math.max(from, Math.min(to, Math.round(nextVal)))
        if (clamped !== value) {
            value = clamped
            if (emitModified) valueModified()
        }
        valueInput.text = String(value)
    }

    onValueChanged: {
        if (!valueInput.activeFocus) valueInput.text = String(value)
    }

    Row {
        anchors.fill: parent
        anchors.margins: 2
        spacing: 2

        Rectangle {
            id: decBtn
            width: 22; height: parent.height; radius: 5
            color: decMouse.pressed ? Theme.emphasisPressed : (decMouse.containsMouse ? "#EFE8FA" : "transparent")
            Text {
                anchors.centerIn: parent
                text: "−"
                textFormat: Text.PlainText
                font.family: Theme.fontFamily
                font.pixelSize: 13
                font.weight: Font.Medium
                color: root.value > root.from ? Theme.lilacDark : Theme.faint
            }
            MouseArea {
                id: decMouse
                anchors.fill: parent
                hoverEnabled: true
                enabled: root.enabled && root.value > root.from
                cursorShape: Qt.PointingHandCursor
                onClicked: root.applyValue(root.value - root.stepSize, true)
                onPressAndHold: repeatDec.start()
                onReleased: repeatDec.stop()
                onCanceled: repeatDec.stop()
            }
            Timer { id: repeatDec; interval: 85; repeat: true; onTriggered: root.applyValue(root.value - root.stepSize, true) }
        }

        TextInput {
            id: valueInput
            width: Math.max(24, parent.width - 48)
            height: parent.height
            text: String(root.value)
            horizontalAlignment: TextInput.AlignHCenter
            verticalAlignment: TextInput.AlignVCenter
            font.family: "Consolas"
            font.pixelSize: 11
            color: Theme.ink
            selectByMouse: true
            validator: IntValidator { bottom: root.from; top: root.to }
            onEditingFinished: {
                var parsed = parseInt(text, 10)
                if (!isNaN(parsed)) root.applyValue(parsed, true)
                else text = String(root.value)
            }
            Keys.onUpPressed: root.applyValue(root.value + root.stepSize, true)
            Keys.onDownPressed: root.applyValue(root.value - root.stepSize, true)
        }

        Rectangle {
            id: incBtn
            width: 22; height: parent.height; radius: 5
            color: incMouse.pressed ? Theme.emphasisPressed : (incMouse.containsMouse ? "#EFE8FA" : "transparent")
            Text {
                anchors.centerIn: parent
                text: "+"
                textFormat: Text.PlainText
                font.family: Theme.fontFamily
                font.pixelSize: 13
                font.weight: Font.Medium
                color: root.value < root.to ? Theme.lilacDark : Theme.faint
            }
            MouseArea {
                id: incMouse
                anchors.fill: parent
                hoverEnabled: true
                enabled: root.enabled && root.value < root.to
                cursorShape: Qt.PointingHandCursor
                onClicked: root.applyValue(root.value + root.stepSize, true)
                onPressAndHold: repeatInc.start()
                onReleased: repeatInc.stop()
                onCanceled: repeatInc.stop()
            }
            Timer { id: repeatInc; interval: 85; repeat: true; onTriggered: root.applyValue(root.value + root.stepSize, true) }
        }
    }
}
