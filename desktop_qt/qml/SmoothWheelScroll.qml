import QtQuick
import QtQuick.Controls

// High-refresh VSync-smoothed mouse-wheel & touchpad scroller.
// Replaces Qt Quick Flickable's stock wheel deceleration, which resets velocity
// on Windows 11 high-resolution smooth wheels (±15 delta ticks) and drops momentum.
Item {
    id: root
    property var flickable: null
    property var scrollBar: null
    property bool keepScrollBarVisible: true
    property real baseStepPx: 112
    property real smoothingRate: 22.0
    property real targetY: 0
    property real _lastWheelMs: 0
    property int _lastDir: 0
    property real _boost: 1.0

    visible: false
    width: 0
    height: 0

    function minContentY() {
        return root.flickable ? Number(root.flickable.originY || 0) : 0
    }

    function maxContentY() {
        if (!root.flickable) return 0
        var origin = Number(root.flickable.originY || 0)
        var span = Math.max(0, Number(root.flickable.contentHeight || 0) - Number(root.flickable.height || 0))
        return origin + span
    }

    function clampY(y) {
        return Math.max(minContentY(), Math.min(maxContentY(), y))
    }

    function syncScrollBarPolicy() {
        if (!root.scrollBar || !root.keepScrollBarVisible || !root.flickable) return
        var canScroll = maxContentY() > minContentY() + 0.5
        root.scrollBar.policy = canScroll ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
    }

    function scrollToY(destY) {
        if (!root.flickable) return
        syncScrollBarPolicy()
        root.targetY = clampY(destY)
        if (root.scrollBar) root.scrollBar.active = true
        if (Theme.motionEnabled === false) {
            anim.running = false
            root.flickable.contentY = root.targetY
        } else {
            anim.running = true
        }
    }

    onFlickableChanged: {
        if (root.flickable) {
            wheelHandler.parent = root.flickable
            if (!anim.running) {
                root.targetY = clampY(Number(root.flickable.contentY || 0))
            }
            syncScrollBarPolicy()
        } else {
            wheelHandler.parent = root
        }
    }

    onScrollBarChanged: syncScrollBarPolicy()
    Component.onCompleted: Qt.callLater(syncScrollBarPolicy)

    Connections {
        target: root.scrollBar || null
        ignoreUnknownSignals: true
        function onPressedChanged() {
            if (root.scrollBar && root.scrollBar.pressed && root.flickable) {
                anim.running = false
                root.targetY = Number(root.flickable.contentY || 0)
            }
        }
    }

    Connections {
        target: root.flickable || null
        ignoreUnknownSignals: true
        function onContentYChanged() {
            if (root.scrollBar && root.scrollBar.pressed && root.flickable) {
                anim.running = false
                root.targetY = Number(root.flickable.contentY || 0)
            }
        }
        function onContentHeightChanged() {
            if (root.flickable && !anim.running) {
                root.targetY = clampY(Number(root.flickable.contentY || 0))
            } else if (root.flickable) {
                root.targetY = clampY(root.targetY)
            }
            root.syncScrollBarPolicy()
        }
        function onHeightChanged() {
            if (root.flickable && !anim.running) {
                root.targetY = clampY(Number(root.flickable.contentY || 0))
            } else if (root.flickable) {
                root.targetY = clampY(root.targetY)
            }
            root.syncScrollBarPolicy()
        }
    }

    WheelHandler {
        id: wheelHandler
        target: null
        enabled: !!root.flickable && root.flickable.visible && maxContentY() > minContentY() + 0.5
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        acceptedModifiers: Qt.NoModifier
        onWheel: event => {
            if (!root.flickable) return
            var curY = Number(root.flickable.contentY || 0)
            if (!anim.running) {
                root.targetY = clampY(curY)
            }

            // Touchpad / precision trackpad gesture with native pixelDelta: track 1:1
            var isTouchpadPhase = event.phase === Qt.ScrollBegin
                || event.phase === Qt.ScrollUpdate
                || event.phase === Qt.ScrollMomentum
            if (event.pixelDelta && event.pixelDelta.y !== 0 && isTouchpadPhase) {
                anim.running = false
                root.targetY = clampY(curY - Number(event.pixelDelta.y))
                root.flickable.contentY = root.targetY
                event.accepted = true
                return
            }

            // Mouse wheel (supports both standard ±120 clicks and Win11 high-res ±15 ticks)
            var angleY = event.angleDelta ? Number(event.angleDelta.y || 0) : 0
            var pixelY = event.pixelDelta ? Number(event.pixelDelta.y || 0) : 0
            if (angleY === 0 && pixelY === 0) return

            var dir = angleY !== 0 ? (angleY > 0 ? -1 : 1) : (pixelY > 0 ? -1 : 1)
            var nowMs = Date.now()
            if (dir === root._lastDir && (nowMs - root._lastWheelMs) < 55) {
                root._boost = Math.min(1.85, root._boost + 0.14)
            } else {
                root._boost = 1.0
            }
            root._lastDir = dir
            root._lastWheelMs = nowMs

            var dy = angleY !== 0
                ? -(angleY / 120.0) * root.baseStepPx * root._boost
                : -pixelY

            root.syncScrollBarPolicy()
            if (root.scrollBar) root.scrollBar.active = true
            root.targetY = clampY(root.targetY + dy)
            if (Theme.motionEnabled === false) {
                anim.running = false
                root.flickable.contentY = root.targetY
            } else {
                anim.running = true
            }
            event.accepted = true
        }
    }

    FrameAnimation {
        id: anim
        running: false
        onTriggered: {
            if (!root.flickable) {
                running = false
                return
            }
            if (root.scrollBar) root.scrollBar.active = true
            var dt = Math.min(0.05, Math.max(0.004, frameTime > 0 ? frameTime : 0.016))
            var cur = Number(root.flickable.contentY || 0)
            var dest = root.clampY(root.targetY)
            root.targetY = dest
            var diff = dest - cur
            if (Math.abs(diff) < 0.5) {
                root.flickable.contentY = dest
                running = false
            } else {
                root.flickable.contentY = cur + diff * (1.0 - Math.exp(-dt * root.smoothingRate))
            }
        }
    }
}
