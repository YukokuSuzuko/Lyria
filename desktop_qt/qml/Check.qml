import QtQuick
import QtQuick.Controls

CheckBox {
    id: control
    property bool motion: Theme.motionEnabled
    readonly property bool animEnabled: motion && (Theme.motionEnabled !== false)
    property bool _ready: false
    property real checkProgress: checked ? 1.0 : 0.0
    property real pulseScale: 1.0
    property real pulseOpacity: 0.0

    implicitHeight: 28
    spacing: 6
    leftPadding: indicator.width + spacing
    rightPadding: 2
    topPadding: 0
    bottomPadding: 0
    font.family: Theme.fontFamily
    font.pixelSize: 11
    opacity: enabled ? 1 : 0.45
    hoverEnabled: true

    Component.onCompleted: {
        checkProgress = checked ? 1.0 : 0.0
        pulseOpacity = 0.0
        _ready = true
    }

    onCheckedChanged: {
        if (!_ready || !animEnabled) {
            checkProgress = checked ? 1.0 : 0.0
            pulseOpacity = 0.0
            return
        }
        strokeAnim.stop()
        strokeAnim.from = checkProgress
        strokeAnim.to = checked ? 1.0 : 0.0
        strokeAnim.duration = checked ? 210 : 120
        strokeAnim.start()
        if (checked) {
            checkPulseAnim.restart()
        }
    }
    onAnimEnabledChanged: {
        if (!animEnabled) {
            strokeAnim.stop()
            checkPulseAnim.stop()
            checkProgress = checked ? 1.0 : 0.0
            pulseOpacity = 0.0
        }
    }

    NumberAnimation {
        id: strokeAnim
        target: control; property: "checkProgress"
        easing.type: Easing.OutCubic
    }
    ParallelAnimation {
        id: checkPulseAnim
        NumberAnimation { target: control; property: "pulseScale"; from: 0.95; to: 1.68; duration: 240; easing.type: Easing.OutCubic }
        NumberAnimation { target: control; property: "pulseOpacity"; from: 0.34; to: 0.0; duration: 240; easing.type: Easing.OutCubic }
    }

    indicator: Item {
        x: 0; y: (control.height - height) / 2
        width: 16; height: 16

        // Hover halo
        Rectangle {
            anchors.centerIn: parent
            width: 24; height: 24; radius: 12
            color: "#1C8562C5"
            opacity: control.hovered && !control.down ? 1.0 : 0.0
            Behavior on opacity {
                enabled: control.animEnabled
                NumberAnimation { duration: 150; easing.type: Easing.OutCubic }
            }
        }

        // Expanding ripple pulse when checked
        Rectangle {
            objectName: "checkBoxPulseRing"
            anchors.centerIn: parent
            width: parent.width; height: parent.height; radius: width / 2
            color: "transparent"; border.width: 1.5; border.color: Theme.lilac
            scale: control.pulseScale
            opacity: control.animEnabled ? control.pulseOpacity : 0.0
            visible: opacity > 0.01
        }

        // Tactile square box: compress on press, OutBack pop on release
        Rectangle {
            id: boxRect
            anchors.fill: parent
            radius: 4
            color: control.checked ? Theme.lilac : (control.hovered ? "#FBF9FF" : Theme.paper)
            Behavior on color {
                enabled: control.animEnabled
                ColorAnimation { duration: 150; easing.type: Easing.OutCubic }
            }
            border.width: control.activeFocus ? 2 : 1
            border.color: control.activeFocus ? Theme.lilacDark : control.checked ? Theme.lilac : (control.hovered ? "#9E84D4" : "#CFC4DE")
            Behavior on border.color {
                enabled: control.animEnabled
                ColorAnimation { duration: 150; easing.type: Easing.OutCubic }
            }
            scale: boxScaleMotion.value
            MotionNumber {
                id: boxScaleMotion
                targetValue: control.down ? 0.88 : 1.0
                motion: control.animEnabled
                duration: control.down ? 85 : 220
                easingType: control.down ? Easing.OutCubic : Easing.OutBack
            }

            // Two-stroke pen-drawn checkmark driven cleanly by Rectangle strokes (zero software Canvas stalls)
            Item {
                id: checkStrokeBox
                objectName: "checkStrokeCanvas"
                anchors.fill: parent
                readonly property real seg1: Math.max(0, Math.min(1, control.checkProgress / 0.42))
                readonly property real seg2: Math.max(0, Math.min(1, (control.checkProgress - 0.42) / 0.58))

                Rectangle {
                    x: 3.6
                    y: 8.2 - height / 2
                    width: 4.6 * checkStrokeBox.seg1
                    height: 1.9
                    radius: height / 2
                    color: "#FFFFFF"
                    antialiasing: true
                    transformOrigin: Item.Left
                    rotation: 44
                    visible: checkStrokeBox.seg1 > 0.01
                }
                Rectangle {
                    x: 6.2
                    y: 11.1 - height / 2
                    width: 8.8 * checkStrokeBox.seg2
                    height: 1.9
                    radius: height / 2
                    color: "#FFFFFF"
                    antialiasing: true
                    transformOrigin: Item.Left
                    rotation: -46
                    visible: checkStrokeBox.seg2 > 0.01
                }
            }
        }
    }

    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.hovered ? Theme.ink : Theme.label
        leftPadding: 0
        verticalAlignment: Text.AlignVCenter
        Behavior on color {
            enabled: control.animEnabled
            ColorAnimation { duration: 150; easing.type: Easing.OutCubic }
        }
    }
}
