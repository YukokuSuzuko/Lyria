import QtQuick
import QtQuick.Controls

CheckBox {
    id: control
    property bool motion: Theme.motionEnabled
    readonly property bool animEnabled: motion && (Theme.motionEnabled !== false)
    property bool _ready: false

    Component.onCompleted: Qt.callLater(function() { _ready = true })

    hoverEnabled: true
    padding: 0
    spacing: text.length > 0 ? 8 : 0
    implicitWidth: indicator.implicitWidth + (text.length > 0 ? contentItem.implicitWidth + spacing : 0)
    implicitHeight: Math.max(24, text.length > 0 ? contentItem.implicitHeight : 24)
    opacity: enabled ? 1.0 : 0.45

    indicator: Rectangle {
        id: track
        implicitWidth: 42
        implicitHeight: 22
        x: 0
        y: (control.height - height) / 2
        radius: 11
        color: control.checked
            ? (control.down ? "#5C38A0" : (control.hovered ? "#7B54C4" : "#6D46B5"))
            : (control.down ? "#CFC5E3" : (control.hovered ? "#D4CBE7" : "#DFD8EC"))
        border.width: control.visualFocus ? 2 : 1
        border.color: control.visualFocus ? Theme.lilac : (control.checked ? "#5E3B9E" : "#CBBFDE")

        Behavior on color {
            enabled: control.animEnabled && control._ready
            ColorAnimation { duration: 150; easing.type: Easing.OutCubic }
        }
        Behavior on border.color {
            enabled: control.animEnabled && control._ready
            ColorAnimation { duration: 150; easing.type: Easing.OutCubic }
        }

        Rectangle {
            id: thumb
            y: 2
            height: 18
            width: (control.down && control.animEnabled) ? 21 : 18
            radius: 9
            color: "#FFFFFF"
            border.width: control.checked ? 0 : 1
            border.color: "#D3CAE4"
            x: control.checked ? (track.width - width - 2) : 2

            Behavior on x {
                enabled: control.animEnabled && control._ready
                SpringAnimation { spring: 5.2; damping: 0.58; epsilon: 0.2 }
            }
            Behavior on width {
                enabled: control.animEnabled && control._ready
                NumberAnimation { duration: 110; easing.type: Easing.OutCubic }
            }
        }
    }

    contentItem: Text {
        visible: control.text.length > 0
        text: control.text
        textFormat: Text.PlainText
        leftPadding: control.text.length > 0 ? control.indicator.width + control.spacing : 0
        verticalAlignment: Text.AlignVCenter
        font.family: Theme.fontFamily
        font.pixelSize: 12
        color: Theme.ink
        elide: Text.ElideRight
    }

    background: Item { }
}
