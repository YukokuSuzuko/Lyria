import QtQuick
import QtQuick.Controls

TextField {
    id: control
    implicitHeight: 26
    leftPadding: 9
    rightPadding: 9
    topPadding: 3
    bottomPadding: 3
    font.family: Theme.fontFamily
    font.pixelSize: 11
    color: Theme.ink
    placeholderTextColor: Theme.faint
    selectByMouse: true
    hoverEnabled: true

    background: Rectangle {
        radius: 7
        color: control.enabled ? Theme.paper : Theme.slab
        border.width: control.activeFocus ? 1.5 : 1
        border.color: control.activeFocus ? Theme.lilac : (control.hovered ? "#C4B5E4" : "#DDD3EE")
    }
}
