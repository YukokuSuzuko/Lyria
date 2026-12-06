import QtQuick
import QtQuick.Window
import QtQuick.Controls

Rectangle {
    id: pill
    property var model: [] // Array of { id, label, tip? }
    property string currentId: ""
    property bool compact: false
    property bool enabled: true
    property bool motion: Theme.motionEnabled
    property string tone: "surface" // "surface" | "lilac"
    property int currentIndex: {
        var list = model || []
        for (var i = 0; i < list.length; ++i) {
            if (String(list[i].id) === String(currentId)) return i
        }
        return list.length > 0 ? 0 : -1
    }
    signal selected(string id)

    readonly property bool animEnabled: motion && (Theme.motionEnabled !== false)
    readonly property int pad: 2
    readonly property int outerRadius: compact ? 7 : 8
    readonly property int innerRadius: outerRadius - pad
    readonly property Item activeSegment: (currentIndex >= 0 && currentIndex < segRepeater.count) ? segRepeater.itemAt(currentIndex) : null
    readonly property real targetSliderX: activeSegment ? (segRow.x + activeSegment.x) : pad
    readonly property real targetSliderWidth: activeSegment ? activeSegment.width : 0
    property bool pressedInside: false
    property bool sliderReady: false

    implicitWidth: Math.max(40, segRow.implicitWidth + pad * 2)
    implicitHeight: compact ? 24 : 30
    radius: outerRadius
    color: tone === "lilac" ? "#ECE4F8" : "#EFEAF7"
    border.width: 1
    border.color: tone === "lilac" ? "#DACCF2" : "#E1D7F1"
    opacity: enabled ? 1.0 : 0.48

    // Shared sliding indicator with desktop concentric rounded corners and smooth spring physics
    Rectangle {
        id: slider
        objectName: (pill.objectName ? pill.objectName + "_slider" : "md3PillSlider")
        visible: pill.activeSegment !== null && pill.targetSliderWidth > 0
        y: pill.pad
        height: Math.max(4, pill.height - pill.pad * 2)
        radius: pill.innerRadius
        color: "#FFFFFF"
        border.width: 1
        border.color: pill.tone === "lilac" ? "#CBB7EE" : "#D6C8F0"
        x: pill.targetSliderX
        width: pill.targetSliderWidth

        Behavior on x {
            enabled: pill.animEnabled && pill.sliderReady
            SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
        }
        Behavior on width {
            enabled: pill.animEnabled && pill.sliderReady
            SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
        }
    }

    Row {
        id: segRow
        x: pill.pad
        y: pill.pad
        height: Math.max(4, pill.height - pill.pad * 2)
        spacing: 2

        Repeater {
            id: segRepeater
            model: pill.model || []
            delegate: Item {
                id: seg
                required property var modelData
                required property int index
                readonly property string itemId: String(modelData.id || "")
                readonly property bool active: String(pill.currentId) === itemId || (pill.currentIndex === index)
                objectName: (pill.objectName ? pill.objectName + "_" + itemId : "md3PillItem_" + itemId)

                height: segRow.height
                implicitWidth: Math.ceil(segLabel.implicitWidth) + (pill.compact ? 10 : 18)
                width: implicitWidth

                // Fixed-color rounded hover hint; pressing lets the slider handle active highlight smoothly
                Rectangle {
                    anchors.fill: parent
                    radius: pill.innerRadius
                    color: "#8562C5"
                    opacity: (segMouse.containsMouse && !seg.active && !segMouse.pressed) ? 0.07 : 0.0
                    Behavior on opacity {
                        enabled: pill.animEnabled
                        NumberAnimation { duration: 110; easing.type: Easing.OutCubic }
                    }
                }

                Text {
                    id: segLabel
                    anchors.centerIn: parent
                    text: String(seg.modelData.label || "")
                    textFormat: Text.PlainText
                    font.family: Theme.fontFamily
                    font.pixelSize: pill.compact ? 11 : 12
                    font.weight: Font.Medium
                    color: seg.active ? "#53348D" : (segMouse.containsMouse ? "#453762" : "#6D6282")
                    Behavior on color {
                        enabled: pill.animEnabled
                        ColorAnimation { duration: 150; easing.type: Easing.OutCubic }
                    }
                }

                MouseArea {
                    id: segMouse
                    anchors.fill: parent
                    enabled: pill.enabled
                    hoverEnabled: true
                    cursorShape: pill.enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onPressed: { pill.pressedInside = true; pill.sliderReady = true }
                    onReleased: pill.pressedInside = false
                    onCanceled: pill.pressedInside = false
                    onClicked: {
                        pill.sliderReady = true
                        if (String(pill.currentId) !== seg.itemId) {
                            pill.selected(seg.itemId)
                        }
                    }
                    ToolTip.visible: containsMouse && !pressed && String(seg.modelData.tip || "").length > 0 && !!pill.Window.window && pill.Window.window.active
                    ToolTip.text: String(seg.modelData.tip || "")
                    ToolTip.delay: 600
                }
            }
        }
    }

    Component.onCompleted: Qt.callLater(function() { sliderReady = true })
}
