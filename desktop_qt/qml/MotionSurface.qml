import QtQuick

// Keep layout geometry fixed: only the scene node moves during page entry.
// The old page loses visibility and input ownership immediately, never after a fade.
Item {
    id: surface
    property bool active: false
    property string pageKey: ""
    property int slideDirection: 0 // -1: backward (from left), 0: neutral up, 1: forward (from right)
    property bool motion: Theme.motionEnabled
    property bool initialized: false
    readonly property bool animating: entrance.running
    readonly property real entryOffset: offset.y
    readonly property real entryOffsetX: offset.x
    visible: active
    enabled: active
    transform: Translate { id: offset; x: 0; y: 0 }

    property real _enterFromOpacity: 0.80
    property real _enterFromY: 6

    function settle() {
        entrance.stop()
        opacity = 1
        offset.x = 0
        offset.y = 0
    }
    function enterPage(inPlaceStage) {
        settle()
        if (active && motion) {
            _enterFromOpacity = inPlaceStage ? 1.0 : 0.80
            _enterFromY = inPlaceStage ? 4 : (surface.slideDirection === 0 ? 6 : 2)
            entrance.start()
        }
    }
    onActiveChanged: if (initialized) enterPage(false)
    onPageKeyChanged: if (initialized && active) enterPage(true)
    onMotionChanged: if (!motion) settle()
    Component.onCompleted: { initialized = true; enterPage(false) }
    ParallelAnimation {
        id: entrance
        NumberAnimation { target: surface; property: "opacity"; from: surface._enterFromOpacity; to: 1; duration: 165; easing.type: Easing.OutCubic }
        NumberAnimation { target: offset; property: "x"; from: surface.slideDirection * 8; to: 0; duration: 210; easing.type: Easing.OutCubic }
        NumberAnimation { target: offset; property: "y"; from: surface._enterFromY; to: 0; duration: 200; easing.type: Easing.OutCubic }
    }
}
