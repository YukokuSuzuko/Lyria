import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import QtMultimedia
import Lyria 1.0

Window {
    id: win
    objectName: "detachedVideoWindow"
    width: 900
    height: 610
    minimumWidth: 500
    minimumHeight: 360
    color: Theme.canvas
    title: "独立画面预览 · " + (((state.project || {}).name) || "未命名工程") + " — Lyria · Moonlit Lilac"

    required property var controller
    required property var state
    required property var media
    property var chrome: typeof windowChrome !== "undefined" ? windowChrome : null
    readonly property bool integratedTitlebar: !!chrome && chrome.enabled
    property bool activeOpen: false
    property bool allowHardClose: false
    property bool recordingShortcut: false
    property bool karaokeTapReady: false
    readonly property var shortcutBindings: ((state.shortcuts || {}).bindings) || ({})
    function sc(actionId, fallbackSeq) {
        if (actionId in shortcutBindings) return String(shortcutBindings[actionId] || "")
        return String(fallbackSeq || "")
    }
    signal shortcutForwarded(string actionId)

    readonly property var appSettings: state.settings || ({})
    readonly property bool alwaysOnTop: appSettings.detachedAlwaysOnTop !== false
    flags: Qt.Window | Qt.WindowTitleHint | Qt.WindowSystemMenuHint | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint
           | (integratedTitlebar ? Qt.FramelessWindowHint : 0)

    visible: activeOpen

    readonly property var selectionState: state.selection || ({})
    readonly property var currentCue: selectionState.current || ({})
    readonly property var previousCue: selectionState.previousTimed || selectionState.previous || ({})
    readonly property var nextCue: selectionState.next || ({})
    readonly property bool ready: !!media.ready
    readonly property bool editable: !state.candidateReadOnly && !(state.alignmentPreview || {}).active
    readonly property int videoWidth: Math.max(320, Number(media.width || 1920))
    readonly property int videoHeight: Math.max(180, Number(media.height || 1080))
    readonly property int currentFrame: Number(media.displayedFrame || 0)
    readonly property int totalFrames: Number(media.totalFrames || 0)
    readonly property real playbackRate: Number(media.playbackRate || 1.0)
    readonly property bool nonVideo: media.mediaKind === "audio" || media.mediaKind === "virtual"
    readonly property bool hasVideoPicture: ready && !nonVideo && (media.width || 0) > 0 && (media.height || 0) > 0
    readonly property bool showSubtitles: appSettings.subtitlePreview !== false
    readonly property bool useLibass: appSettings.libassPreview !== false
    readonly property var fallbackStyle: appSettings.subtitleFallbackStyle || ({})
    readonly property string dragScopeMode: ((state.view || {}).dragScopeMode) || appSettings.dragScopeMode || "global"
    readonly property var interactiveBoxes: media.interactiveCueBoxes || []
    readonly property real stageDpr: Screen.devicePixelRatio || 1.0
    readonly property real playerButtonHeight: 30

    property var stableMarkers: []
    property string markersSignature: ""
    property bool checkerboardOnly: false
    property real zoomScale: 1.0
    property real panX: 0.0
    property real panY: 0.0

    // Interactive direct subtitle / SVG dragging state
    property string hoveredBoxId: ""
    property string draggingBoxId: ""
    property string draggingBoxLabel: ""
    property real dragStartMouseX: 0
    property real dragStartMouseY: 0
    property real dragBaseVideoX: 960
    property real dragBaseVideoY: 920
    property real dragDeltaCanvasX: 0
    property real dragDeltaCanvasY: 0
    property bool globalDragging: false
    property real globalDragStartMouseX: 0
    property real globalDragStartMouseY: 0
    property real globalDragDx: 0
    property real globalDragDy: 0

    component AudioWaveStage: Rectangle {
        id: wave
        required property var bridge
        required property var audioMedia
        property bool rounded: true
        readonly property real position: Number(audioMedia.positionSeconds || 0)
        readonly property bool playing: !!audioMedia.playing
        readonly property int barCount: 48
        property var amplitudes: []
        radius: rounded ? 10 : 0
        gradient: Gradient {
            GradientStop { position: 0; color: "#151122" }
            GradientStop { position: 1; color: "#1F1834" }
        }
        function refresh() {
            if (!visible || audioMedia.mediaKind !== "audio" || !audioMedia.ready) return
            amplitudes = bridge && typeof bridge.audioVisualizerBars === "function"
                       ? bridge.audioVisualizerBars(position, barCount) : []
            bars.requestPaint()
        }
        onPositionChanged: if (!playing) refresh()
        onPlayingChanged: if (!playing) refresh()
        onVisibleChanged: if (visible) Qt.callLater(refresh)
        Component.onCompleted: Qt.callLater(refresh)
        Connections {
            target: wave.bridge
            ignoreUnknownSignals: true
            function onAudioAnalysisChanged() { if (!wave.playing) wave.refresh() }
        }
        Timer {
            interval: 33; repeat: true
            running: wave.visible && wave.playing && !!wave.audioMedia.ready && wave.audioMedia.mediaKind === "audio"
            onTriggered: wave.refresh()
        }
        Canvas {
            id: bars
            anchors.fill: parent
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            onPaint: {
                var c = getContext("2d")
                c.reset()
                if (width < 3 || height < 3) return
                var n = wave.barCount, margin = width * 0.08, step = (width - 2 * margin) / n
                var cy = height * 0.5, lw = Math.max(0.6, Math.min(7, step * 0.48))
                c.lineWidth = 1; c.strokeStyle = "#5B486E"; c.globalAlpha = 0.65
                c.beginPath(); c.moveTo(margin, cy); c.lineTo(width - margin, cy); c.stroke()
                c.globalAlpha = 1; c.lineCap = "round"
                for (var i = 0; i < n; ++i) {
                    var x = margin + (i + 0.5) * step
                    var h = Math.max(0.35, Math.min(1, Math.max(0, Number(wave.amplitudes[i]) || 0)) * height * 0.28)
                    var center = Math.abs(i + 0.5 - n / 2) < 1.5
                    if (center) {
                        c.lineWidth = lw + 5; c.strokeStyle = "#B58CFF"; c.globalAlpha = 0.16
                        c.beginPath(); c.moveTo(x, cy - h); c.lineTo(x, cy + h); c.stroke()
                    }
                    c.globalAlpha = center ? 1 : 0.84; c.lineWidth = lw; c.strokeStyle = center ? "#DECFFE" : "#B58CFF"
                    c.beginPath(); c.moveTo(x, cy - h); c.lineTo(x, cy + h); c.stroke()
                }
            }
        }
        Label {
            anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 10
            visible: parent.width > 175 && parent.height > 80
            textFormat: Text.PlainText
            font.family: Theme.fontFamily
            readonly property int seconds: Math.max(0, Math.floor(wave.position))
            text: (wave.playing ? "播放中" : "音频打轴") + "  ·  " + Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0")
            color: "#D2C1E7"; font.pixelSize: 10; leftPadding: 6; rightPadding: 6; topPadding: 2; bottomPadding: 2
            background: Rectangle { radius: 4; color: "#30263F" }
        }
    }

    function cmd(name, payload) {
        return controller ? controller.command(name, payload || {}) : false
    }

    function dockBack() {
        cmd("view.setVideoDetached", {detached: false})
    }

    function syncWindowChrome() {
        if (win.visible && win.chrome && win.chrome.applyWindowCorners) {
            win.chrome.applyWindowCorners(win)
        }
        if (win.visible && win.chrome && win.chrome.setAlwaysOnTop) {
            win.chrome.setAlwaysOnTop(win, win.alwaysOnTop)
        }
    }

    function syncMarkers() {
        if (!win.visible) return
        var values = state.markers || []
        var signature = JSON.stringify(values)
        if (signature !== markersSignature) {
            markersSignature = signature
            stableMarkers = values
        }
    }

    onStateChanged: syncMarkers()
    onAlwaysOnTopChanged: if (visible) Qt.callLater(syncWindowChrome)
    onVisibilityChanged: if (visible) Qt.callLater(syncWindowChrome)

    onClosing: close => {
        if (win.allowHardClose) {
            close.accepted = true
            return
        }
        close.accepted = false
        dockBack()
    }

    onVisibleChanged: {
        if (!controller) return
        if (visible) {
            syncMarkers()
            Qt.callLater(syncWindowChrome)
            if (controller.attachVideoSink) controller.attachVideoSink(detachedVideoOut.videoSink)
            if (controller.attachFrameSurface) controller.attachFrameSurface(detachedFrameSurface)
        } else {
            if (controller.detachVideoSink) controller.detachVideoSink(detachedVideoOut.videoSink)
        }
    }

    Component.onDestruction: {
        if (controller && controller.detachVideoSink) controller.detachVideoSink(detachedVideoOut.videoSink)
    }

    function clampPan() {
        var maxX = Math.max(0, (stageBox.width * zoomScale - viewportClip.width) * 0.5 + 48)
        var maxY = Math.max(0, (stageBox.height * zoomScale - viewportClip.height) * 0.5 + 48)
        panX = Math.max(-maxX, Math.min(maxX, panX))
        panY = Math.max(-maxY, Math.min(maxY, panY))
    }

    function resetZoom() {
        zoomScale = 1.0
        panX = 0
        panY = 0
    }

    function formatTime(seconds) {
        var n = Math.max(0, Math.floor(Number(seconds || 0)))
        var h = Math.floor(n / 3600)
        var m = Math.floor(n / 60) % 60
        var s = n % 60
        function pad(v) { return (v < 10 ? "0" : "") + v }
        return (h ? pad(h) + ":" : "") + pad(m) + ":" + pad(s)
    }

    function hitCueBox(mx, my) {
        if (!editable || stageBox.width <= 1 || stageBox.height <= 1) return null
        var nx = mx / stageBox.width
        var ny = my / stageBox.height
        for (var i = interactiveBoxes.length - 1; i >= 0; --i) {
            var b = interactiveBoxes[i]
            if (nx >= b.xNormalized - 0.015 && nx <= b.xNormalized + b.widthNormalized + 0.015
                && ny >= b.yNormalized - 0.015 && ny <= b.yNormalized + b.heightNormalized + 0.015) {
                return b
            }
        }
        return null
    }

    // =========================================================================
    // Single-source-of-truth dynamic shortcuts are owned by Main.qml so both
    // windows obey identical bindings, focus guards & autoRepeat rules without
    // Qt WindowShortcut ambiguity. Detached window only adds local Esc handling.
    // =========================================================================

    Item {
        id: keyCatcher
        anchors.fill: parent
        focus: true

        Keys.onPressed: event => {
            if (event.key === Qt.Key_Escape && !event.isAutoRepeat) {
                if (win.zoomScale > 1.05) win.resetZoom()
                else win.dockBack()
                event.accepted = true
            }
        }

        ColumnLayout {
            anchors.fill: parent
            spacing: 0

            // =================================================================
            // 1. Integrated Moonlit Lilac Frameless Titlebar & Tool Strip
            // =================================================================
            Rectangle {
                id: detachedTitlebarStrip
                objectName: "detachedTitlebarStrip"
                Layout.fillWidth: true
                Layout.preferredHeight: 43
                color: Theme.paper

                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 1
                    color: Theme.line
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: win.integratedTitlebar ? 12 : 14
                    anchors.rightMargin: win.integratedTitlebar ? 6 : 14
                    spacing: 7

                    Item {
                        id: detachedTitlebarDragZone
                        objectName: "detachedTitlebarDragZone"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        DragHandler {
                            id: detachedTitlebarDragHandler
                            target: null
                            enabled: win.integratedTitlebar
                            acceptedButtons: Qt.LeftButton
                            dragThreshold: Qt.styleHints.startDragDistance
                            grabPermissions: PointerHandler.CanTakeOverFromItems | PointerHandler.CanTakeOverFromHandlersOfDifferentType
                            onActiveChanged: {
                                if (active && win.chrome) win.chrome.startMove(win)
                            }
                        }
                        RowLayout {
                            anchors.fill: parent
                            spacing: 7

                            Item {
                                Layout.alignment: Qt.AlignVCenter
                                implicitWidth: detBrandRow.implicitWidth
                                implicitHeight: detBrandRow.implicitHeight
                                Row {
                                    id: detBrandRow
                                    spacing: 6
                                    Image {
                                        width: 20; height: 20
                                        anchors.verticalCenter: parent.verticalCenter
                                        source: "../assets/app/lyria.png"
                                        sourceSize.width: 60; sourceSize.height: 60
                                    }
                                    Label {
                                        anchors.verticalCenter: parent.verticalCenter
                                        textFormat: Text.PlainText
                                        font.family: Theme.fontFamily
                                        font.pixelSize: 12
                                        font.weight: Font.Bold
                                        color: Theme.ink
                                        text: (win.nonVideo ? "播放与定位" : "画面预览")
                                              + (win.width >= 760 && win.media.subtitleTextRoleLabel ? " · " + win.media.subtitleTextRoleLabel : "")
                                    }
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    enabled: win.integratedTitlebar
                                    acceptedButtons: Qt.LeftButton
                                    onDoubleClicked: {
                                        if (win.chrome && win.chrome.toggleMaximize(win)) return
                                        if (win.visibility === Window.Maximized) win.showNormal()
                                        else win.showMaximized()
                                    }
                                }
                            }

                            Rectangle { width: 1; height: 16; color: Theme.line; visible: !win.nonVideo }

                            Md3SegmentedPill {
                                id: detachedZoomPill
                                objectName: "detachedZoomPill"
                                visible: !win.nonVideo
                                compact: true
                                currentId: win.zoomScale >= 1.8 ? "25x" : "1x"
                                model: [
                                    {id: "1x", label: "1× 全景", tip: "恢复 100% 完整画幅（Esc）"},
                                    {id: "25x", label: "2.5× 特写", tip: "放大 2.5 倍检查字幕描边与扫字细节（也支持鼠标滚轮自由缩放）"}
                                ]
                                onSelected: zId => {
                                    if (zId === "25x") {
                                        win.zoomScale = 2.5; win.panX = 0; win.panY = 0; win.clampPan()
                                    } else {
                                        win.resetZoom()
                                    }
                                }
                            }

                            TitlebarCaption {
                                id: detachedCaption
                                objectName: "detachedTitlebarCaption"
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                Layout.minimumWidth: win.integratedTitlebar ? 48 : 8
                                targetWindow: win
                                chrome: win.chrome
                                externalDragHandled: true
                            }

                            ActionButton {
                                objectName: "detachedCheckerBtn"
                                text: "棋盘底"
                                compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                                visible: win.hasVideoPicture && win.width >= 640
                                emphasized: win.checkerboardOnly
                                quiet: !win.checkerboardOnly
                                tip: "在视频实景与透明棋盘格底板之间切换，便于检查半透明字幕与矢量遮罩"
                                onClicked: win.checkerboardOnly = !win.checkerboardOnly
                            }

                            ActionButton {
                                objectName: "detachedAlwaysOnTopBtn"
                                text: win.alwaysOnTop ? "已置顶" : "置顶"
                                compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                                checkable: true; checked: win.alwaysOnTop
                                emphasized: win.alwaysOnTop
                                tip: "将独立预览窗保持在最前端，方便边看大画面边在主窗口精修打轴"
                                onClicked: win.cmd("view.setVideoDetached", {alwaysOnTop: !win.alwaysOnTop})
                            }

                            Md3SegmentedPill {
                                id: detachedScopePill
                                objectName: "detachedDragScopePill"
                                visible: win.width >= 560 && win.showSubtitles
                                compact: true
                                currentId: win.dragScopeMode === "single" ? "single" : "global"
                                model: [
                                    {id: "global", label: "全曲位置", tip: "在画面上拖动调整全曲默认字幕位置（按住 Alt 临时单句微调）"},
                                    {id: "single", label: "单句位置", tip: "在画面上拖动仅移动当前句 \\pos(x,y) 独立坐标（按住 Alt 临时移动全曲）"}
                                ]
                                onSelected: val => win.cmd("view.setDragScope", {scope: val})
                            }

                            ActionButton {
                                objectName: "detachedResetCuePosBtn"
                                visible: !!win.currentCue.hasPositionOverride && win.editable && win.width >= 680
                                text: "恢复跟随全曲"
                                compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                                tip: "清除当前句独立 \\pos 坐标，回到全曲默认位置"
                                onClicked: win.cmd("subtitle.resetCuePosition", {cueId: win.currentCue.cueId})
                            }

                            ActionButton {
                                objectName: "detachedDockBackBtn"
                                text: "归位嵌回"
                                compact: true; implicitHeight: 24; primary: true; focusPolicy: Qt.NoFocus
                                tip: "关闭独立悬浮窗并将视频画面与播放控件嵌回主窗口（Ctrl+Shift+W）"
                                onClicked: win.dockBack()
                            }
                        }
                    }

                    WindowControls {
                        id: detachedWinControls
                        objectName: "detachedWindowControls"
                        namePrefix: "detached_"
                        targetWindow: win
                        chrome: win.chrome
                        visible: win.integratedTitlebar
                    }
                }
            }

            // =================================================================
            // 2. Clean Moonlit Lilac Canvas Video Stage + Unified Player Card
            // =================================================================
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                Layout.topMargin: 8
                Layout.bottomMargin: 10
                spacing: 8

                // Borderless Theme.canvas video viewport (ZERO black pillarbox bars outside video!)
                Item {
                    id: viewportClip
                    objectName: "detachedVideoViewport"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: win.zoomScale > 1.02

                    Item {
                        id: stageBox
                        objectName: "detachedStageBox"
                        readonly property real aspect: win.nonVideo ? (16.0 / 9.0) : (win.videoWidth / Math.max(1, win.videoHeight))
                        readonly property real baseW: Math.min(viewportClip.width, viewportClip.height * aspect)
                        readonly property real baseH: baseW / Math.max(0.1, aspect)
                        width: Math.max(1, baseW)
                        height: Math.max(1, baseH)
                        x: (viewportClip.width - width) * 0.5 + win.panX
                        y: (viewportClip.height - height) * 0.5 + win.panY
                        scale: win.zoomScale
                        transformOrigin: Item.Center
                        clip: true

                        // Empty / Checkerboard backdrop (only when no video picture or checkerboard toggled)
                        Canvas {
                            id: checkerCanvas
                            anchors.fill: parent
                            visible: (!win.hasVideoPicture && !win.nonVideo) || win.checkerboardOnly
                            onWidthChanged: if (visible) requestPaint()
                            onHeightChanged: if (visible) requestPaint()
                            onVisibleChanged: if (visible) requestPaint()
                            onPaint: {
                                var ctx = getContext("2d")
                                ctx.reset()
                                ctx.fillStyle = win.checkerboardOnly ? "#1E192B" : "#EAE4F6"
                                ctx.fillRect(0, 0, width, height)
                                ctx.fillStyle = win.checkerboardOnly ? "#282138" : "#E1D9F1"
                                var cell = 16
                                for (var y = 0; y < height; y += cell) {
                                    for (var x = (Math.floor(y / cell) % 2) * cell; x < width; x += cell * 2) {
                                        ctx.fillRect(x, y, cell, cell)
                                    }
                                }
                            }
                        }

                        Label {
                            anchors.centerIn: parent
                            visible: !win.ready
                            textFormat: Text.PlainText
                            font.family: Theme.fontFamily
                            font.pixelSize: 13
                            color: Theme.label
                            text: "尚未载入视频或音频素材"
                        }

                        Rectangle {
                            visible: win.ready && win.media.mediaKind === "virtual"
                            anchors.fill: parent
                            radius: win.appSettings.playerRounded !== false ? 10 : 0
                            color: "#1B1626"
                            Label {
                                anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 10
                                font.family: Theme.fontFamily; font.pixelSize: 10
                                color: "#C3B4D4"; text: "纯时间轴"
                            }
                        }

                        AudioWaveStage {
                            anchors.fill: parent
                            bridge: win.controller
                            audioMedia: win.media
                            visible: win.ready && win.media.mediaKind === "audio"
                            rounded: win.appSettings.playerRounded !== false
                        }

                        VideoOutput {
                            id: detachedVideoOut
                            objectName: "detachedVideoOutput"
                            anchors.fill: parent
                            fillMode: VideoOutput.PreserveAspectFit
                            visible: win.visible && win.hasVideoPicture && !win.checkerboardOnly
                        }

                        FrameSurface {
                            id: detachedFrameSurface
                            objectName: "detachedFrameSurface"
                            anchors.fill: detachedVideoOut
                            visible: (win.controller ? win.controller.softwareRendering : false) && win.hasVideoPicture && !win.checkerboardOnly
                        }

                        AssSubtitleOverlay {
                            id: detachedAssOverlay
                            objectName: "detachedAssOverlay"
                            anchors.fill: parent
                            readonly property string activeScript: win.controller ? (win.controller.previewAssText || "") : (win.media.previewAssText || "")
                            readonly property string qualityTier: String((win.appSettings.previewQuality) || "auto")
                            readonly property real baseTierScale: qualityTier === "540p"
                                ? Math.min(1.0, Math.min(960.0 / win.videoWidth, 540.0 / win.videoHeight))
                                : (qualityTier === "720p"
                                    ? Math.min(1.0, Math.min(1280.0 / win.videoWidth, 720.0 / win.videoHeight))
                                    : Math.min(
                                        3840.0 / Math.max(1, win.videoWidth),
                                        Math.min(2160.0 / Math.max(1, win.videoHeight),
                                                 Math.max(1.0, (Math.max(1, stageBox.width) / Math.max(1, win.videoWidth)) * win.stageDpr * win.zoomScale))
                                    ))
                            readonly property real effectiveScale: win.zoomScale > 1.15
                                ? Math.min(3840.0 / Math.max(1, win.videoWidth), Math.max(baseTierScale, win.zoomScale))
                                : baseTierScale
                            readonly property bool scrubFast: !!win.media.scrubbing
                            readonly property real scrubScale: Math.min(1.0, Math.min(960.0 / Math.max(1, win.videoWidth), 540.0 / Math.max(1, win.videoHeight)))
                            visible: win.visible && win.ready && win.showSubtitles && win.useLibass && available && !!activeScript
                            enabled: visible
                            renderWidth: Math.max(320, Math.round(win.videoWidth * (scrubFast ? scrubScale : effectiveScale)))
                            renderHeight: Math.max(180, Math.round(win.videoHeight * (scrubFast ? scrubScale : effectiveScale)))
                            scriptText: activeScript
                            timestampMs: Math.max(0, Math.round((win.media.positionSeconds || 0) * 1000))
                        }

                        // Basic Qt subtitle fallback when libass overlay is disabled or unavailable
                        Label {
                            id: detachedSubtitleFallback
                            objectName: "detachedSubtitleFallback"
                            x: stageBox.width * (win.fallbackStyle.x ?? 0.5) - width / 2
                            y: stageBox.height * (win.fallbackStyle.y ?? 0.9) - (win.fallbackStyle.alignment === 8 ? 0 : implicitHeight)
                            width: stageBox.width * 0.87
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.Wrap
                            textFormat: Text.PlainText
                            text: win.media.subtitleText || ""
                            visible: win.visible && win.ready && win.showSubtitles && !!text && (win.media.subtitleRows || []).length === 0 && !detachedAssOverlay.visible
                            color: "white"; style: Text.Outline; styleColor: "#29213A"
                            font.family: win.fallbackStyle.font || Theme.fontFamily
                            font.pixelSize: Math.max(12, (win.fallbackStyle.size || 0.044) * stageBox.height)
                        }

                        Repeater {
                            id: detachedSubtitleRepeater
                            model: win.visible && win.ready && win.showSubtitles && !detachedAssOverlay.visible ? (win.media.subtitleRows || []) : []
                            Label {
                                required property var modelData
                                required property int index
                                objectName: "detachedSubtitleRow_" + index
                                textFormat: Text.PlainText
                                width: stageBox.width * 0.87
                                x: (modelData.xNormalized ?? 0.5) * stageBox.width - width / 2
                                y: (modelData.yNormalized ?? 0.9) * stageBox.height - (modelData.alignment === 2 ? implicitHeight : 0)
                                text: modelData.text || ""
                                horizontalAlignment: Text.AlignHCenter
                                wrapMode: Text.Wrap
                                color: modelData.color || "white"; style: Text.Outline; styleColor: "#29213A"
                                font.bold: modelData.bold === true
                                font.italic: modelData.italic === true
                                font.family: modelData.fontFamily || Theme.fontFamily
                                font.pixelSize: Math.max(12, (modelData.fontSizeNormalized || 0.044) * stageBox.height)
                            }
                        }

                        // Soft Moonlit Lilac rounded corners matching PreviewPanel.qml
                        Canvas {
                            id: detachedCornerMask
                            objectName: "detachedRoundedCorners"
                            x: -1; y: -1
                            width: Math.ceil(stageBox.width) + 2
                            height: Math.ceil(stageBox.height) + 2
                            visible: !win.nonVideo && win.appSettings.playerRounded !== false && win.zoomScale <= 1.02 && width > 24 && height > 24
                            onWidthChanged: if (visible) requestPaint()
                            onHeightChanged: if (visible) requestPaint()
                            onVisibleChanged: if (visible) requestPaint()
                            onPaint: {
                                var c = getContext("2d"); c.reset(); c.fillStyle = Theme.canvas
                                var l = 1, t = 1, rr = l + stageBox.width, b = t + stageBox.height
                                var r = Math.min(12, stageBox.width / 2, stageBox.height / 2)
                                c.beginPath(); c.moveTo(l, t + r); c.quadraticCurveTo(l, t, l + r, t); c.lineTo(l + r, 0); c.lineTo(0, 0); c.lineTo(0, t + r); c.closePath(); c.fill()
                                c.beginPath(); c.moveTo(rr - r, t); c.quadraticCurveTo(rr, t, rr, t + r); c.lineTo(width, t + r); c.lineTo(width, 0); c.lineTo(rr - r, 0); c.closePath(); c.fill()
                                c.beginPath(); c.moveTo(l, b - r); c.quadraticCurveTo(l, b, l + r, b); c.lineTo(l + r, height); c.lineTo(0, height); c.lineTo(0, b - r); c.closePath(); c.fill()
                                c.beginPath(); c.moveTo(rr - r, b); c.quadraticCurveTo(rr, b, rr, b - r); c.lineTo(width, b - r); c.lineTo(width, height); c.lineTo(rr - r, height); c.closePath(); c.fill()
                            }
                        }

                        Rectangle {
                            visible: win.globalDragging || !!win.draggingBoxId
                            x: 10; y: 10
                            height: 22; radius: 6
                            width: detachedDragBadgeText.implicitWidth + 16
                            color: "#CC241C35"
                            border.width: 1; border.color: "#88C1A7F2"
                            Label {
                                id: detachedDragBadgeText
                                anchors.centerIn: parent
                                textFormat: Text.PlainText
                                font.family: Theme.fontFamily
                                font.pixelSize: 11; color: "#F2EBFF"
                                text: win.draggingBoxId
                                    ? ("正在调整：仅当前句独立位置 \\pos("
                                        + Math.round(win.dragBaseVideoX + (win.dragDeltaCanvasX / Math.max(1, stageBox.width)) * win.videoWidth)
                                        + ", "
                                        + Math.round(win.dragBaseVideoY + (win.dragDeltaCanvasY / Math.max(1, stageBox.height)) * win.videoHeight) + ")")
                                    : "正在调整：全曲默认字幕位置（已单句定位的句子除外）"
                            }
                        }

                        MouseArea {
                            id: detachedDragArea
                            objectName: "detachedCueDragArea"
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: Qt.LeftButton | Qt.MiddleButton
                            property bool panning: false
                            property real panStartX: 0
                            property real panStartY: 0
                            property real basePanX: 0
                            property real basePanY: 0

                            cursorShape: win.draggingBoxId || win.globalDragging || panning
                                ? Qt.ClosedHandCursor
                                : (win.hoveredBoxId ? Qt.SizeAllCursor : (win.zoomScale > 1.05 ? Qt.OpenHandCursor : Qt.ArrowCursor))

                            onWheel: wheel => {
                                if (win.nonVideo) return
                                var delta = wheel.angleDelta.y > 0 ? 0.25 : -0.25
                                var next = Math.max(1.0, Math.min(4.0, win.zoomScale + delta))
                                win.zoomScale = next <= 1.04 ? 1.0 : next
                                if (win.zoomScale <= 1.04) { win.panX = 0; win.panY = 0 }
                                else win.clampPan()
                                wheel.accepted = true
                            }

                            onPressed: mouse => {
                                keyCatcher.forceActiveFocus()
                                if (mouse.button === Qt.MiddleButton && win.zoomScale > 1.02) {
                                    panning = true
                                    var ptMid = mapToItem(viewportClip, mouse.x, mouse.y)
                                    panStartX = ptMid.x; panStartY = ptMid.y
                                    basePanX = win.panX; basePanY = win.panY
                                    return
                                }
                                var hit = win.hitCueBox(mouse.x, mouse.y)
                                if (hit && mouse.button === Qt.LeftButton && win.editable) {
                                    var baseSingle = win.dragScopeMode === "single"
                                    var useSingle = (mouse.modifiers & Qt.AltModifier) ? !baseSingle : baseSingle
                                    if (!useSingle && !hit.isSvg) {
                                        win.globalDragging = true
                                        win.globalDragStartMouseX = mouse.x
                                        win.globalDragStartMouseY = mouse.y
                                        win.globalDragDx = 0
                                        win.globalDragDy = 0
                                        win.draggingBoxId = ""
                                        return
                                    }
                                    win.globalDragging = false
                                    win.draggingBoxId = String(hit.cueId || "")
                                    win.draggingBoxLabel = String(hit.label || "")
                                    win.dragStartMouseX = mouse.x
                                    win.dragStartMouseY = mouse.y
                                    win.dragBaseVideoX = (hit.anchorX !== undefined && hit.anchorX !== null && !isNaN(Number(hit.anchorX))) ? Number(hit.anchorX) : 960
                                    win.dragBaseVideoY = (hit.anchorY !== undefined && hit.anchorY !== null && !isNaN(Number(hit.anchorY))) ? Number(hit.anchorY) : 920
                                    win.dragDeltaCanvasX = 0
                                    win.dragDeltaCanvasY = 0
                                    return
                                }
                                if (win.zoomScale > 1.02) {
                                    panning = true
                                    var pt = mapToItem(viewportClip, mouse.x, mouse.y)
                                    panStartX = pt.x; panStartY = pt.y
                                    basePanX = win.panX; basePanY = win.panY
                                }
                            }

                            onPositionChanged: mouse => {
                                if (panning) {
                                    var pt = mapToItem(viewportClip, mouse.x, mouse.y)
                                    win.panX = basePanX + (pt.x - panStartX)
                                    win.panY = basePanY + (pt.y - panStartY)
                                    win.clampPan()
                                    return
                                }
                                if (pressed && win.globalDragging) {
                                    var gdx = mouse.x - win.globalDragStartMouseX
                                    var gdy = mouse.y - win.globalDragStartMouseY
                                    win.globalDragDx = gdx
                                    win.globalDragDy = gdy
                                    if (detachedAssOverlay.visible && detachedAssOverlay.setInteractiveDrag) {
                                        var fallback = appSettings.subtitleFallbackStyle || ({})
                                        var ax = (fallback.x ?? 0.5) * win.videoWidth
                                        var ay = (fallback.y ?? 0.9) * win.videoHeight
                                        detachedAssOverlay.setInteractiveDrag(
                                            ax, ay,
                                            (gdx / Math.max(1, stageBox.width)) * win.videoWidth,
                                            (gdy / Math.max(1, stageBox.height)) * win.videoHeight,
                                            true, "", ""
                                        )
                                    }
                                    return
                                }
                                if (pressed && win.draggingBoxId) {
                                    win.dragDeltaCanvasX = mouse.x - win.dragStartMouseX
                                    win.dragDeltaCanvasY = mouse.y - win.dragStartMouseY
                                    if (detachedAssOverlay.visible && detachedAssOverlay.setInteractiveDrag) {
                                        detachedAssOverlay.setInteractiveDrag(
                                            win.dragBaseVideoX, win.dragBaseVideoY,
                                            (win.dragDeltaCanvasX / Math.max(1, stageBox.width)) * win.videoWidth,
                                            (win.dragDeltaCanvasY / Math.max(1, stageBox.height)) * win.videoHeight,
                                            false, win.draggingBoxLabel, win.draggingBoxId
                                        )
                                    }
                                    return
                                }
                                var h = win.hitCueBox(mouse.x, mouse.y)
                                win.hoveredBoxId = h ? String(h.cueId || "") : ""
                            }

                            onReleased: {
                                panning = false
                                if (win.globalDragging) {
                                    var dxNorm = win.globalDragDx / Math.max(1, stageBox.width)
                                    var dyNorm = win.globalDragDy / Math.max(1, stageBox.height)
                                    win.globalDragging = false
                                    win.globalDragDx = 0; win.globalDragDy = 0
                                    if (detachedAssOverlay.clearInteractiveDrag) detachedAssOverlay.clearInteractiveDrag()
                                    if (Math.abs(dxNorm) > 0.001 || Math.abs(dyNorm) > 0.001) {
                                        win.cmd("subtitle.move", {dx: dxNorm, dy: dyNorm})
                                    }
                                    return
                                }
                                if (win.draggingBoxId) {
                                    var cid = win.draggingBoxId
                                    var nx = Math.round((win.dragBaseVideoX + (win.dragDeltaCanvasX / Math.max(1, stageBox.width)) * win.videoWidth) * 10) / 10
                                    var ny = Math.round((win.dragBaseVideoY + (win.dragDeltaCanvasY / Math.max(1, stageBox.height)) * win.videoHeight) * 10) / 10
                                    var moved = Math.abs(win.dragDeltaCanvasX) > 1.0 || Math.abs(win.dragDeltaCanvasY) > 1.0
                                    win.draggingBoxId = ""
                                    win.dragDeltaCanvasX = 0; win.dragDeltaCanvasY = 0
                                    if (detachedAssOverlay.clearInteractiveDrag) detachedAssOverlay.clearInteractiveDrag()
                                    if (moved) {
                                        win.cmd("subtitle.moveCue", {cueId: cid, x: nx, y: ny})
                                    }
                                }
                            }
                        }
                    }
                }

                // =============================================================
                // 3. Full Unified Frosted-Glass Player Controls Card
                //    (1:1 consistent with PreviewPanel.qml playerControls)
                // =============================================================
                Rectangle {
                    id: detachedPlayerControls
                    objectName: "detachedPlayerControls"
                    Layout.fillWidth: true
                    implicitHeight: detachedControlContent.implicitHeight + 12
                    Layout.minimumHeight: implicitHeight
                    Layout.maximumHeight: implicitHeight
                    radius: 12
                    color: "#F8F6FC"
                    gradient: win.appSettings.playerGlass !== false ? detachedGlassTint : null
                    Gradient {
                        id: detachedGlassTint
                        GradientStop { position: 0; color: "#F5F2FF" }
                        GradientStop { position: 0.46; color: "#DDE4E0F5" }
                        GradientStop { position: 1; color: "#F7EEF7" }
                    }
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: 2
                        radius: 10
                        color: "transparent"
                        border.color: "#A8FFFFFF"
                        visible: win.appSettings.playerGlass !== false
                    }
                    border.width: win.appSettings.playerGlass !== false ? 1 : 0
                    border.color: "#80FFFFFF"

                    ColumnLayout {
                        id: detachedControlContent
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        anchors.margins: 6
                        height: implicitHeight
                        spacing: 2

                        Item {
                            id: detachedTransportSummary
                            objectName: "detachedTransportSummary"
                            Layout.fillWidth: true
                            Layout.preferredHeight: (detachedFrameSummary.height + 2) + detachedTransportButtons.implicitHeight + (stacked ? Math.max(detachedLeftTools.implicitHeight, detachedRightTools.implicitHeight) + 3 : 0)
                            readonly property bool stacked: width < detachedTransportButtons.width + detachedLeftTools.width + detachedRightTools.width + 12
                            readonly property real sideWidth: Math.max(0, width / 2 - 16)

                            // Top-left Frame Summary: F 171 / 3,341
                            Item {
                                id: detachedFrameSummary
                                anchors.left: parent.left
                                anchors.leftMargin: 10
                                y: 0
                                width: detachedTransportSummary.sideWidth
                                height: Math.max(18, detachedCurrentFrameLabel.implicitHeight)
                                clip: true
                                Row {
                                    anchors.left: parent.left
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: 3
                                    Label {
                                        id: detachedFramePrefix
                                        textFormat: Text.PlainText
                                        font.family: Theme.fontFamily
                                        text: "F"
                                        color: Theme.label
                                        font.pixelSize: 11
                                        anchors.baseline: detachedCurrentFrameLabel.baseline
                                    }
                                    Label {
                                        id: detachedCurrentFrameLabel
                                        textFormat: Text.PlainText
                                        font.family: Theme.fontFamily
                                        text: win.currentFrame.toLocaleString(Qt.locale(), "f", 0)
                                        color: Theme.label
                                        font.pixelSize: 14
                                    }
                                    Label {
                                        textFormat: Text.PlainText
                                        font.family: Theme.fontFamily
                                        text: "/ " + win.totalFrames.toLocaleString(Qt.locale(), "f", 0)
                                             + (win.currentCue.number ? ("   #" + win.currentCue.number) : "")
                                        color: Theme.label
                                        font.pixelSize: 11
                                        anchors.baseline: detachedCurrentFrameLabel.baseline
                                    }
                                }
                            }

                            // Top-right Time Summary: 00:05 / 01:52
                            Label {
                                id: detachedStatusLabel
                                objectName: "detachedStatusLabel"
                                anchors.right: parent.right
                                anchors.rightMargin: 10
                                y: 0
                                width: detachedTransportSummary.sideWidth
                                textFormat: Text.PlainText
                                font.family: Theme.fontFamily
                                text: win.formatTime(win.media.positionSeconds || 0) + " / " + win.formatTime(win.media.durationSeconds || 0)
                                color: Theme.label
                                font.pixelSize: 11
                                horizontalAlignment: Text.AlignRight
                                elide: Text.ElideLeft
                            }

                            // Center 9 Transport Buttons (1:1 unified with PreviewPanel.qml)
                            Row {
                                id: detachedTransportButtons
                                objectName: "detachedTransportButtons"
                                readonly property real buttonWidth: Math.min(32, Math.max(24, (parent.width - 8 * spacing) / 9))
                                x: detachedTransportSummary.stacked
                                    ? (parent.width - width) / 2
                                    : Math.max(detachedLeftTools.width + 4, Math.min((parent.width - width) / 2, parent.width - detachedRightTools.width - width - 4))
                                y: detachedFrameSummary.height + 2
                                spacing: 4

                                TransportButton {
                                    objectName: "detachedTransportPreviousCue"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: detachedTransportButtons.buttonWidth
                                    glyph: "previous-cue"; tip: "上一句句首"
                                    enabled: win.ready && !!win.previousCue.cueId && (win.previousCue.firstFrame || 0) > 0
                                    windowActive: win.visible
                                    onClicked: win.cmd("row.select", {id: win.previousCue.cueId})
                                }
                                TransportButton {
                                    objectName: "detachedTransportCueFirst"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: detachedTransportButtons.buttonWidth
                                    glyph: "prev"; tip: "跳到本句入点" + ((win.currentCue.firstFrame || 0) > 0 ? "（F" + win.currentCue.firstFrame + "）" : "")
                                    enabled: win.ready && (win.currentCue.firstFrame || 0) > 0
                                    windowActive: win.visible
                                    onClicked: win.cmd("media.cueFirst")
                                }
                                TransportButton {
                                    objectName: "detachedTransportBackFive"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: detachedTransportButtons.buttonWidth
                                    glyph: "back-five"; tip: "后退 5 帧（长按连续）"; delta: -5
                                    enabled: win.ready; windowActive: win.visible
                                    onStep: delta => win.cmd("media.step", {delta: delta})
                                }
                                TransportButton {
                                    objectName: "detachedTransportBackOne"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: detachedTransportButtons.buttonWidth
                                    glyph: "step-back"; tip: "后退 1 帧（长按连续）"; delta: -1
                                    enabled: win.ready; windowActive: win.visible
                                    onStep: delta => win.cmd("media.step", {delta: delta})
                                }
                                TransportButton {
                                    id: detachedPlayPauseBtn
                                    objectName: "detachedPlayPauseBtn"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: detachedTransportButtons.buttonWidth
                                    glyph: (win.media.playing || win.media.playPending) ? "pause" : "play"
                                    tip: win.media.playPending ? "正在定位帧，再次点击取消播放" : "播放 / 暂停（Space）"
                                    enabled: win.ready; windowActive: win.visible
                                    onClicked: win.cmd("media.play")
                                }
                                TransportButton {
                                    objectName: "detachedTransportForwardOne"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: detachedTransportButtons.buttonWidth
                                    glyph: "step-forward"; tip: "前进 1 帧（长按连续）"; delta: 1
                                    enabled: win.ready; windowActive: win.visible
                                    onStep: delta => win.cmd("media.step", {delta: delta})
                                }
                                TransportButton {
                                    objectName: "detachedTransportForwardFive"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: detachedTransportButtons.buttonWidth
                                    glyph: "forward-five"; tip: "前进 5 帧（长按连续）"; delta: 5
                                    enabled: win.ready; windowActive: win.visible
                                    onStep: delta => win.cmd("media.step", {delta: delta})
                                }
                                TransportButton {
                                    objectName: "detachedTransportCueLast"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: detachedTransportButtons.buttonWidth
                                    glyph: "next"; tip: "跳到本句出点" + ((win.currentCue.lastFrame || 0) > 0 ? "（F" + win.currentCue.lastFrame + "）" : "")
                                    enabled: win.ready && (win.currentCue.lastFrame || 0) > 0
                                    windowActive: win.visible
                                    onClicked: win.cmd("media.cueLast")
                                }
                                TransportButton {
                                    objectName: "detachedTransportNextCue"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: detachedTransportButtons.buttonWidth
                                    glyph: "next-cue"; tip: "下一句句首"
                                    enabled: win.ready && !!win.nextCue.cueId && (win.nextCue.firstFrame || 0) > 0
                                    windowActive: win.visible
                                    onClicked: win.cmd("row.select", {id: win.nextCue.cueId})
                                }
                            }

                            // Left Auxiliary Tools: Play Cue + Mute + Bookmark + Speed
                            Row {
                                id: detachedLeftTools
                                objectName: "detachedLeftPlayerTools"
                                anchors.left: parent.left
                                y: detachedTransportSummary.stacked ? detachedTransportButtons.y + detachedTransportButtons.height + 3 : detachedTransportButtons.y
                                spacing: 2

                                TransportButton {
                                    objectName: "detachedPlayCueBtn"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: 32
                                    glyph: "play-cue"
                                    tip: "播放本句（前后各 5 帧）" + ((win.state.shortcuts || {}).auditionHint || "")
                                    enabled: win.ready && !!win.currentCue.cueId
                                    windowActive: win.visible
                                    onClicked: win.cmd("media.playCue")
                                }
                                TransportButton {
                                    objectName: "detachedMuteBtn"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: 32
                                    glyph: win.media.muted ? "volume-muted" : "volume"
                                    tip: win.media.audioStatus === "无音轨" ? "无音轨" : (win.media.muted ? "取消静音" : "静音")
                                    checkable: true; checked: win.media.muted === true
                                    enabled: win.ready && win.media.audioStatus !== "无音轨"
                                    windowActive: win.visible
                                    onClicked: win.cmd("media.mute", {value: checked})
                                }
                                TransportButton {
                                    objectName: "detachedAddMarkerBtn"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: 32
                                    glyph: "bookmark"
                                    enabled: win.ready
                                    windowActive: win.visible
                                    tip: "在当前帧添加标记点（M）· 拖至歌词字间可切分句子"
                                    onClicked: win.cmd("marker.add", {frame: win.currentFrame})
                                }
                                ActionButton {
                                    id: detachedSpeedBtn
                                    objectName: "detachedSpeedBtn"
                                    implicitHeight: win.playerButtonHeight
                                    compact: true
                                    padding: 4
                                    horizontalPadding: 6
                                    focusPolicy: Qt.NoFocus
                                    enabled: win.ready
                                    text: Number(win.playbackRate).toFixed(2).replace(/\.00$/, ".0").replace(/(\.\d)0$/, "$1") + "x"
                                    emphasized: Math.abs(win.playbackRate - 1.0) > 0.01
                                    quiet: Math.abs(win.playbackRate - 1.0) <= 0.01
                                    tip: "播放倍速（慢速精修打轴 · 右键一键恢复 1.0x 原速）"
                                    onClicked: detachedSpeedMenu.showMenu()
                                    MouseArea {
                                        anchors.fill: parent
                                        acceptedButtons: Qt.RightButton
                                        onClicked: win.cmd("media.resetRate", {})
                                    }
                                    MotionMenu {
                                        id: detachedSpeedMenu
                                        y: -implicitHeight - 4
                                        ownerActive: win.visible
                                        Repeater {
                                            model: [
                                                {rate: 0.25, label: "0.25x 逐音慢镜"},
                                                {rate: 0.5, label: "0.5x  卡拉OK精修"},
                                                {rate: 0.75, label: "0.75x 听音校对"},
                                                {rate: 1.0, label: "1.0x  正常原速"},
                                                {rate: 1.25, label: "1.25x 轻快浏览"},
                                                {rate: 1.5, label: "1.5x  快速审片"},
                                                {rate: 2.0, label: "2.0x  二倍速巡检"}
                                            ]
                                            MenuItem {
                                                required property var modelData
                                                text: modelData.label
                                                checkable: true
                                                checked: Math.abs(win.playbackRate - modelData.rate) < 0.01
                                                onTriggered: win.cmd("media.setRate", {rate: modelData.rate})
                                            }
                                        }
                                    }
                                }

                                ThemeDialog {
                                    id: detachedClearMarkersDialog
                                    parent: keyCatcher
                                    anchors.centerIn: parent
                                    modal: true
                                    title: "清空全部标记点？"
                                    standardButtons: Dialog.Yes | Dialog.No
                                    Label {
                                        font.family: Theme.fontFamily
                                        text: "将清空所有时间轴标记点，不影响歌词内容（可撤销）。"
                                        color: Theme.label
                                    }
                                    onAccepted: win.cmd("marker.clear")
                                }
                            }

                            // Right Auxiliary Tools: More Menu + Subtitle Preview Toggle + Layout Gear
                            Row {
                                id: detachedRightTools
                                objectName: "detachedRightPlayerTools"
                                anchors.right: parent.right
                                y: detachedLeftTools.y
                                spacing: 2

                                TransportButton {
                                    objectName: "detachedMoreToolsBtn"
                                    implicitWidth: 26; implicitHeight: win.playerButtonHeight
                                    glyph: "more"
                                    tip: "更多播放与画面工具"
                                    windowActive: win.visible
                                    onClicked: detachedMoreMenu.showMenu()
                                    MotionMenu {
                                        id: detachedMoreMenu
                                        y: -implicitHeight - 4
                                        ownerActive: win.visible
                                        MenuItem {
                                            text: "清空标记点…"
                                            enabled: (win.state.markers || []).length > 0
                                            onTriggered: detachedClearMarkersDialog.open()
                                        }
                                        MenuItem {
                                            text: "字幕预览"
                                            checkable: true
                                            checked: win.showSubtitles
                                            onTriggered: win.cmd("settings.set", {key: "subtitlePreview", value: checked})
                                        }
                                        MenuItem {
                                            text: "libass 特效实时渲染"
                                            checkable: true
                                            checked: win.useLibass
                                            onTriggered: win.cmd("settings.set", {key: "libassPreview", value: checked})
                                        }
                                        MenuItem {
                                            text: "透明棋盘格底板"
                                            visible: win.hasVideoPicture
                                            checkable: true
                                            checked: win.checkerboardOnly
                                            onTriggered: win.checkerboardOnly = checked
                                        }
                                        MenuItem {
                                            text: win.dragScopeMode === "single" ? "拖拽位置：当前仅单句（切换为全曲）" : "拖拽位置：当前全曲统一（切换为单句）"
                                            onTriggered: win.cmd("view.setDragScope", {scope: win.dragScopeMode === "single" ? "global" : "single"})
                                        }
                                        MenuItem {
                                            text: "字幕位置与排版…"
                                            enabled: !(win.state.alignmentPreview || {}).active
                                            onTriggered: win.cmd("settings.subtitleStyle")
                                        }
                                        MenuSeparator { }
                                        MenuItem {
                                            text: "归位嵌回主窗口（Ctrl+Shift+W）"
                                            onTriggered: win.dockBack()
                                        }
                                    }
                                }

                                Check {
                                    objectName: "detachedSubtitlePreviewToggle"
                                    visible: win.width >= 560
                                    text: "字幕预览"
                                    height: win.playerButtonHeight
                                    checked: win.showSubtitles
                                    font.family: Theme.fontFamily
                                    font.pixelSize: 10
                                    ToolTip.visible: hovered
                                    ToolTip.text: win.useLibass ? "字幕实时预览（当前由 libass 渲染 ASS 特效）" : "字幕基础预览"
                                    onToggled: win.cmd("settings.set", {key: "subtitlePreview", value: checked})
                                }

                                TransportButton {
                                    objectName: "detachedSubtitleStyleBtn"
                                    implicitHeight: win.playerButtonHeight; implicitWidth: 32
                                    glyph: "gear"
                                    compact: true
                                    tip: "字幕位置与排版"
                                    enabled: !(win.state.alignmentPreview || {}).active
                                    windowActive: win.visible
                                    onClicked: win.cmd("settings.subtitleStyle")
                                }
                            }
                        }

                        // Seek Rail with Selected Cue Range & Bookmark Markers
                        Item {
                            id: detachedSeekRail
                            objectName: "detachedSeekRail"
                            Layout.fillWidth: true
                            Layout.preferredHeight: win.stableMarkers.length ? 40 : 18
                            property real shownFrame: detachedSeekMouse.dragging
                                ? detachedSeekMouse.dragFrame
                                : (win.media.playing && win.controller && win.controller.playbackCursor !== undefined
                                    ? win.controller.playbackCursor
                                    : (win.media.playheadFrame !== undefined
                                        ? win.media.playheadFrame
                                        : (win.media.scrubbing ? win.media.requestedFrame : win.currentFrame)))
                            property real ratio: win.totalFrames > 1 ? Math.max(0, Math.min(1, (shownFrame - 1) / (win.totalFrames - 1))) : 0
                            readonly property real axisLeft: 5
                            readonly property real axisWidth: Math.max(1, width - 10)

                            Rectangle {
                                x: detachedSeekRail.axisLeft
                                anchors.bottom: parent.bottom; anchors.bottomMargin: 6.5
                                width: detachedSeekRail.axisWidth; height: 5; radius: 2.5
                                color: "#DFD7EE"
                            }
                            Rectangle {
                                x: detachedSeekRail.axisLeft
                                anchors.bottom: parent.bottom; anchors.bottomMargin: 6.5
                                width: detachedSeekRail.axisWidth * detachedSeekRail.ratio
                                height: 5; radius: 2.5
                                color: "#8562C5"
                            }
                            Rectangle {
                                objectName: "detachedSelectedRange"
                                visible: !!win.currentCue.cueId && win.totalFrames > 0 && (win.currentCue.firstFrame || 0) > 0 && (win.currentCue.lastFrame || 0) >= (win.currentCue.firstFrame || 0)
                                x: detachedSeekRail.axisLeft + ((win.currentCue.firstFrame || 1) - 1) / Math.max(1, win.totalFrames - 1) * detachedSeekRail.axisWidth
                                width: Math.max(2, Math.min(detachedSeekRail.axisWidth - (x - detachedSeekRail.axisLeft), ((win.currentCue.lastFrame || 1) - (win.currentCue.firstFrame || 1) + 1) / Math.max(1, win.totalFrames - 1) * detachedSeekRail.axisWidth))
                                height: 5; radius: 2.5
                                anchors.bottom: parent.bottom; anchors.bottomMargin: 6.5
                                color: "#458562C5"
                            }
                            MouseArea {
                                id: detachedSeekMouse
                                objectName: "detachedSeekMouse"
                                preventStealing: true
                                anchors.fill: parent
                                enabled: win.ready
                                cursorShape: Qt.PointingHandCursor
                                property bool dragging: false
                                property int dragFrame: 1
                                function frameAt(mx) {
                                    return Math.max(1, Math.min(win.totalFrames, 1 + Math.round((mx - detachedSeekRail.axisLeft) / detachedSeekRail.axisWidth * Math.max(0, win.totalFrames - 1))))
                                }
                                function finish() {
                                    if (dragging && win.totalFrames > 0) win.cmd("media.scrubEnd", {frame: dragFrame})
                                    dragging = false
                                }
                                onPressed: mouse => {
                                    if (win.totalFrames <= 0) return
                                    dragging = true
                                    dragFrame = frameAt(mouse.x)
                                    win.cmd("media.scrubBegin", {frame: dragFrame})
                                }
                                onPositionChanged: mouse => {
                                    if (dragging && win.totalFrames > 0) {
                                        dragFrame = frameAt(mouse.x)
                                        win.cmd("media.scrub", {frame: dragFrame})
                                    }
                                }
                                onReleased: finish()
                                onCanceled: finish()
                            }
                            Rectangle {
                                objectName: "detachedPlayheadThumb"
                                x: detachedSeekRail.axisLeft + detachedSeekRail.ratio * detachedSeekRail.axisWidth - width / 2
                                anchors.bottom: parent.bottom; anchors.bottomMargin: 3
                                width: 12; height: 12; radius: 6
                                color: "#FFFFFF"; border.color: "#6E4AB0"; border.width: 3
                            }
                            Repeater {
                                model: win.stableMarkers
                                Marker {
                                    required property var modelData
                                    frame: typeof modelData === "number" ? modelData : modelData.frame
                                    markerId: typeof modelData === "number" ? "" : String(modelData.id || "")
                                    x: detachedSeekRail.axisLeft + (frame - 1) / Math.max(1, win.totalFrames - 1) * detachedSeekRail.axisWidth - width / 2
                                    y: 0
                                    onSeek: frame => win.cmd("media.seek", {frame: frame})
                                    onRemove: (id, frame) => win.cmd("marker.remove", {id: id, frame: frame})
                                }
                            }
                        }
                    }
                }
            }
        }

        WindowResizeFrame {
            id: detachedResizeFrame
            objectName: "detachedWindowResizeFrame"
            namePrefix: "detached_"
            anchors.fill: parent
            targetWindow: win
            chrome: win.chrome
        }
    }
}
