import QtQuick
import QtQuick.Window
import QtQuick.Controls

Button {
    id: control
    property string glyph: ""
    property real glyphSize: 15
    property bool primary: false
    property bool emphasized: false
    property bool quiet: false
    property bool destructive: false
    property bool compact: false
    property bool hostedInSegment: false
    property bool transportMode: false
    property bool underlineStyle: false
    property bool accentText: false
    // Toggle activation is independent from focus. Keyboard focus remains visible
    // as a separate inset dotted cue, never as the activated outer outline.
    readonly property bool stateOutline: checkable && checked && !underlineStyle
    readonly property bool activeToggle: !underlineStyle && !hostedInSegment && !primary && !destructive && (checked || emphasized)
    property string tip: text
    property bool rollTextOnChange: false
    property bool motion: Theme.motionEnabled
    readonly property bool animEnabled: motion && (Theme.motionEnabled !== false)
    readonly property real baseRadius: hostedInSegment ? 5 : (primary ? 9 : 7)

    property bool _toggleReady: false
    property string _prevText: ""
    property string _prevGlyph: ""
    property int _rollDir: -1
    property real _rollOffsetY: 0
    property real _rollOpacity: 1
    property real _ghostOffsetY: 0
    property real _ghostOpacity: 0
    property real _contentPopScale: 1
    property real _iconMorphScale: 1

    Component.onCompleted: {
        _prevText = control.text
        _prevGlyph = control.glyph
        Qt.callLater(function() { _toggleReady = true })
    }
    onAnimEnabledChanged: if (!animEnabled) {
        textRollAnim.stop()
        togglePopAnim.stop()
        iconSwapAnim.stop()
        _rollOffsetY = 0
        _rollOpacity = 1
        _ghostOpacity = 0
        _contentPopScale = 1
        _iconMorphScale = 1
    }
    onTextChanged: {
        if (rollTextOnChange && _toggleReady && animEnabled && visible && _prevText.length > 0 && text.length > 0 && _prevText !== text) {
            ghostOutLabel.text = _prevText
            _rollDir = (emphasized || checked) ? -1 : 1
            textRollAnim.restart()
        }
        _prevText = text
    }
    onGlyphChanged: {
        if (_toggleReady && animEnabled && visible && _prevGlyph.length > 0 && glyph.length > 0 && _prevGlyph !== glyph) {
            iconSwapAnim.restart()
        }
        _prevGlyph = glyph
    }
    onCheckedChanged: {
        if (_toggleReady && animEnabled && visible && !textRollAnim.running) {
            togglePopAnim.restart()
        }
    }

    ParallelAnimation {
        id: textRollAnim
        NumberAnimation { target: control; property: "_ghostOffsetY"; from: 0; to: control._rollDir * 7; duration: 140; easing.type: Easing.OutCubic }
        NumberAnimation { target: control; property: "_ghostOpacity"; from: 0.82; to: 0.0; duration: 125; easing.type: Easing.OutCubic }
        NumberAnimation { target: control; property: "_rollOffsetY"; from: -control._rollDir * 7; to: 0; duration: 215; easing.type: Easing.OutBack; easing.overshoot: 1.2 }
        NumberAnimation { target: control; property: "_rollOpacity"; from: 0.15; to: 1.0; duration: 150; easing.type: Easing.OutCubic }
    }
    SequentialAnimation {
        id: togglePopAnim
        NumberAnimation { target: control; property: "_contentPopScale"; to: control.checked ? 1.07 : 0.94; duration: 75; easing.type: Easing.OutCubic }
        NumberAnimation { target: control; property: "_contentPopScale"; to: 1.0; duration: 155; easing.type: Easing.OutBack }
    }
    NumberAnimation {
        id: iconSwapAnim
        target: control; property: "_iconMorphScale"
        from: 0.78; to: 1.0; duration: 185; easing.type: Easing.OutBack
    }

    implicitHeight: compact ? 27 : 34
    implicitWidth: Math.ceil(Math.max(glyph && !text ? implicitHeight : 0, implicitContentWidth + leftPadding + rightPadding))
    padding: compact ? 6 : 10
    horizontalPadding: glyph && !text ? 3 : padding + 2
    spacing: 5
    opacity: enabled ? 1 : 0.42

    // Crisp tactile press/release without square clip artifacts
    scale: pressMotion.value
    MotionNumber {
        id: pressMotion
        targetValue: control.down ? 0.97 : 1.0
        motion: control.animEnabled
        duration: control.down ? 95 : 220
        easingType: control.down ? Easing.OutCubic : Easing.OutBack
    }

    hoverEnabled: true
    Accessible.name: text || tip
    readonly property bool toolTipVisible: helpTip.visible
    ToolTip {
        id: helpTip
        objectName: control.objectName + "Tooltip"
        visible: control.hovered && control.visible && control.enabled && !control.down && !!control.Window.window && control.Window.window.active && control.tip.length > 0
        text: control.tip
        delay: control.underlineStyle ? 900 : 650
        timeout: 6000
        enter: Transition { }
        exit: Transition { }
    }
    background: Rectangle {
        // Subtle vertical micro-depress with matching rounded state overlay (no square clipping)
        transform: Translate {
            y: control.animEnabled && control.down ? 0.5 : 0
            Behavior on y {
                enabled: control.animEnabled
                NumberAnimation { duration: control.down ? 85 : 210; easing.type: control.down ? Easing.OutCubic : Easing.OutBack }
            }
        }
        radius: control.baseRadius
        color: fillMotion.value
        MotionColor {
            id: fillMotion; motion: control.animEnabled
            targetValue: (control.underlineStyle || control.hostedInSegment) ? "transparent" :
               control.transportMode ? (control.down ? "#E4DAF7" : control.hovered ? "#EDE7F8" : "transparent") :
               control.primary ? (control.down ? Theme.lilacDark : control.hovered ? "#734DB3" : "#63419C") :
               control.destructive ? (control.down ? "#F2DBE0" : control.hovered ? "#FAEBEF" : "#FCF5F7") :
               control.quiet ? "transparent" :
               control.down ? "#EFE9FB" : control.hovered ? "#F7F4FD" : Theme.paper
        }
        border.width: control.underlineStyle ? (control.visualFocus ? 1 : 0) :
                      control.hostedInSegment ? ((!control.checkable && control.visualFocus) ? 2 : 0) :
                      control.transportMode ? (control.visualFocus || control.checked ? 1 : 0) :
                      (control.stateOutline || (!control.checkable && control.visualFocus) ? 2 : (control.quiet && !control.hovered && !control.checked ? 0 : 1))
        border.color: borderMotion.value
        MotionColor {
            id: borderMotion; motion: control.animEnabled
            targetValue: control.transportMode ? (control.visualFocus ? Theme.lilac : "#B9A3E3") :
                         control.stateOutline ? Theme.lilac :
                         (!control.checkable && control.visualFocus) ? (control.destructive ? "#D9758A" : Theme.lilac) :
                         control.primary ? "transparent" :
                         control.destructive ? "#E6C2CD" :
                         control.emphasized ? "#CBB6EB" :
                         control.hovered ? "#C4B5E4" : "#DFD8EC"
        }

        // Option 3: Center-blooming rounded active inner capsule for toggle / emphasized states
        Rectangle {
            id: activeBloomPill
            objectName: control.objectName ? control.objectName + "_bloomPill" : ""
            anchors.centerIn: parent
            width: parent.width
            height: parent.height
            radius: parent.radius
            color: control.transportMode ? "#DDD0F8" : (control.down ? "#CFBDF3" : control.hovered ? "#D6C6F6" : "#DDD0F8")
            border.width: control.transportMode ? 1 : (control.stateOutline ? 1.5 : 1)
            border.color: control.transportMode ? "#A88CE0" : (control.stateOutline ? "#7C56C9" : "#9D7FD9")
            opacity: control.activeToggle ? 1.0 : 0.0
            scale: control.activeToggle ? 1.0 : 0.76
            visible: opacity > 0.005
            Behavior on opacity {
                enabled: control.animEnabled && control._toggleReady
                NumberAnimation { duration: control.activeToggle ? 135 : 150; easing.type: Easing.OutCubic }
            }
            Behavior on scale {
                enabled: control.animEnabled && control._toggleReady
                NumberAnimation {
                    duration: control.activeToggle ? 230 : 150
                    easing.type: control.activeToggle ? Easing.OutBack : Easing.OutCubic
                    easing.overshoot: 1.15
                }
            }
        }

        // Matched rounded state overlay (strictly follows rounded corners)
        Rectangle {
            anchors.fill: parent
            radius: parent.radius
            color: control.primary ? "#FFFFFF" : Theme.lilac
            opacity: !control.animEnabled ? 0 : control.underlineStyle ? 0 : control.hostedInSegment ? ((control.hovered && !control.emphasized && !control.checked && !control.down) ? 0.06 : 0) : (control.down ? (control.primary ? 0.14 : 0.10) : (control.hovered && control.quiet && !control.checked ? 0.06 : 0))
            Behavior on opacity {
                enabled: control.animEnabled
                NumberAnimation { duration: 120; easing.type: Easing.OutCubic }
            }
        }
    }
    Rectangle {
        objectName: control.objectName + "KeyboardFocus"
        anchors.fill: parent; anchors.margins: 4; radius: 4
        color: "transparent"; border.color: Theme.label; opacity: 0.55
        visible: control.checkable && control.visualFocus
    }
    contentItem: Item {
        implicitWidth: contents.naturalWidth
        implicitHeight: contents.implicitHeight
        Row {
            id: contents
            objectName: control.objectName + "Content"
            spacing: control.spacing
            scale: control._contentPopScale
            readonly property real iconSpace: control.glyph.length ? control.glyphSize + (control.text.length ? spacing : 0) : 0
            readonly property real naturalWidth: buttonLabel.implicitWidth + iconSpace
            width: Math.min(parent.width, naturalWidth)
            x: (parent.width - width) / 2
            y: (parent.height - height) / 2 + (control.animEnabled && control.down ? 0.5 : 0)
            Image {
                visible: control.glyph.length > 0
                width: visible ? control.glyphSize : 0; height: control.glyphSize
                y: (parent.height - height) / 2
                scale: (control.animEnabled && control.hovered && !control.down ? 1.06 : 1.0) * control._iconMorphScale
                Behavior on scale {
                    enabled: control.animEnabled
                    NumberAnimation { duration: 150; easing.type: Easing.OutCubic }
                }
                source: control.glyph ? "../assets/icons/" + control.glyph + (control.primary ? "-white" : "") + ".svg" : ""
                sourceSize.width: 24; sourceSize.height: 24
                opacity: 1.0
            }
            Item {
                id: labelSlot
                width: Math.max(0, contents.width - contents.iconSpace)
                height: buttonLabel.implicitHeight
                visible: control.text.length > 0 || control._ghostOpacity > 0.01
                y: (parent.height - height) / 2
                Text {
                    id: ghostOutLabel
                    textFormat: Text.PlainText
                    width: parent.width
                    elide: Text.ElideRight
                    visible: control._ghostOpacity > 0.01
                    y: control._ghostOffsetY
                    opacity: control._ghostOpacity
                    renderType: Text.QtRendering
                    font.family: Theme.fontFamily
                    font.pixelSize: control.compact ? 11 : 12
                    font.weight: control.primary || control.emphasized ? Font.DemiBold : Font.Medium
                    color: control.primary ? "white" : control.destructive ? "#A55C70" : "#5E3B9E"
                }
                Text {
                    id: buttonLabel
                    textFormat: Text.PlainText
                    text: control.text
                    width: parent.width
                    elide: Text.ElideRight
                    visible: text.length > 0
                    y: control._rollOffsetY
                    opacity: control._rollOpacity
                    renderType: Text.QtRendering
                    font.family: Theme.fontFamily
                    font.pixelSize: control.compact ? 11 : 12
                    font.weight: control.primary || control.emphasized || (control.underlineStyle && (control.hovered || control.checked || control.down || control.accentText)) ? Font.DemiBold : Font.Medium
                    color: control.primary ? "white" : control.destructive ? "#A55C70" : control.underlineStyle ? ((control.hovered || control.checked || control.down || control.accentText) ? "#53348D" : "#433A57") : (control.checked || control.emphasized ? "#4B2A8A" : "#433A57")
                    Behavior on color {
                        enabled: control.animEnabled
                        ColorAnimation { duration: 150; easing.type: Easing.OutCubic }
                    }
                }
            }
        }
    }
}
