import QtQuick
import QtQuick.Controls

ComboBox {
    id: control
    implicitHeight: 34
    hoverEnabled: true
    font.family: Theme.fontFamily
    font.pixelSize: 11
    leftPadding: 8; rightPadding: 24

    indicator: Image {
        source: "../assets/icons/chev-down.svg"
        x: control.width - width - 6
        y: (control.height - height) / 2
        width: 14; height: 14
        rotation: control.popup.visible ? 180 : 0
        Behavior on rotation {
            enabled: Theme.motionEnabled
            NumberAnimation { duration: 170; easing.type: Easing.OutCubic }
        }
    }

    contentItem: Text {
        textFormat: Text.PlainText
        text: control.displayText
        font: control.font
        color: Theme.ink
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    background: Rectangle {
        color: control.down ? "#EFE9FB" : (control.hovered || control.popup.visible ? "#F9F6FE" : Theme.paper)
        radius: 7
        border.width: control.activeFocus ? 2 : 1
        border.color: control.activeFocus || control.popup.visible ? Theme.lilac : (control.hovered ? "#C4B5E4" : Theme.line)
        Behavior on color {
            enabled: Theme.motionEnabled
            ColorAnimation { duration: 120; easing.type: Easing.OutCubic }
        }
        Behavior on border.color {
            enabled: Theme.motionEnabled
            ColorAnimation { duration: 120; easing.type: Easing.OutCubic }
        }
    }

    delegate: ItemDelegate {
        id: optDelegate
        required property var model
        required property int index
        width: control.popup.availableWidth
        implicitHeight: 30
        hoverEnabled: true
        highlighted: control.highlightedIndex === index
        readonly property bool isCurrent: control.currentIndex === index
        text: control.textRole
            ? (Array.isArray(control.model) ? control.model[index][control.textRole] : (model[control.textRole] !== undefined ? model[control.textRole] : model.modelData))
            : model.modelData
        contentItem: Text {
            text: optDelegate.text
            textFormat: Text.PlainText
            font.family: Theme.fontFamily
            font.pixelSize: 12
            font.weight: optDelegate.isCurrent ? Font.DemiBold : Font.Normal
            color: optDelegate.isCurrent ? "#4B2A8A" : Theme.ink
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
            leftPadding: 6; rightPadding: 6
        }
        background: Rectangle {
            radius: 6
            color: optDelegate.isCurrent
                ? (optDelegate.hovered || optDelegate.highlighted ? "#E3D6FA" : "#EDE4FC")
                : (optDelegate.hovered || optDelegate.highlighted ? "#F5F1FC" : "transparent")
        }
    }

    popup: Popup {
        y: control.height + 4
        width: Math.max(control.width, 132)
        implicitHeight: Math.min(280, contentItem.implicitHeight + topPadding + bottomPadding)
        padding: 5
        transformOrigin: Popup.Top
        enter: Transition {
            NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: Theme.motionEnabled ? 135 : 0; easing.type: Easing.OutCubic }
            NumberAnimation { property: "scale"; from: Theme.motionEnabled ? 0.95 : 1.0; to: 1.0; duration: Theme.motionEnabled ? 185 : 0; easing.type: Easing.OutBack; easing.overshoot: 1.1 }
        }
        exit: Transition { }
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
            spacing: 2
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        }
        background: Rectangle {
            radius: 10
            color: Theme.paper
            border.width: 1
            border.color: "#D8CEEB"
        }
    }
}
