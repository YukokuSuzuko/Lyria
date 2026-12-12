import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
import QtMultimedia
import Lyria 1.0

Rectangle {
    id: stage
    objectName: "fullPreviewStage"
    required property var controller
    required property var state
    required property var media
    required property var currentCue
    property bool editable: true
    property bool checkerboardOnly: false
    property string gizmoMode: "none" // "none" | "offset" | "move" | "org" | "clip"

    // Interactive parameters synchronized with AssFxStudio
    property real offsetX: 0
    property real offsetY: 0
    property real moveX1: 960
    property real moveY1: 940
    property real moveX2: 960
    property real moveY2: 900
    property real orgX: 960
    property real orgY: 540
    property real clipX1: 240
    property real clipY1: 680
    property real clipX2: 1680
    property real clipY2: 1020
    property bool clipInverse: false

    // Zoom & pan state for inspecting details
    property real zoomScale: 1.0
    property real panX: 0.0
    property real panY: 0.0

    // Direct cue / SVG / global subtitle dragging state (when gizmoMode === "none")
    readonly property string dragScopeMode: ((state.view || {}).dragScopeMode) || ((state.settings || {}).dragScopeMode) || "global" // "global" | "single"
    readonly property real playbackRate: Number(media.playbackRate || 1.0)
    property string hoveredBoxId: ""
    property string draggingBoxId: ""
    property string draggingBoxLabel: ""
    property bool globalDragging: false
    property real globalDragStartMouseX: 0
    property real globalDragStartMouseY: 0
    property real globalDragStartDx: 0
    property real globalDragStartDy: 0
    property real globalDragDx: 0
    property real globalDragDy: 0
    property bool globalSnapX: false
    property bool globalSnapY: false
    property real dragStartMouseX: 0
    property real dragStartMouseY: 0
    property real dragBaseVideoX: 960
    property real dragBaseVideoY: 920
    property real dragDeltaCanvasX: 0
    property real dragDeltaCanvasY: 0
    property real dragBoxCanvasX: 0
    property real dragBoxCanvasY: 0
    property real dragBoxCanvasW: 0
    property real dragBoxCanvasH: 0

    signal offsetCommitted(real dx, real dy)
    signal moveCommitted(real x1, real y1, real x2, real y2)
    signal orgCommitted(real ox, real oy)
    signal clipCommitted(real x1, real y1, real x2, real y2, bool inverse)
    signal cueMoved(string cueId, real x, real y)

    readonly property int videoWidth: Math.max(64, (media.width || 1920))
    readonly property int videoHeight: Math.max(64, (media.height || 1080))
    readonly property int totalFrames: Math.max(0, media.totalFrames || 0)
    readonly property int currentFrame: Math.max(0, media.displayedFrame || 0)
    readonly property bool nonVideo: media.mediaKind === "audio" || media.mediaKind === "virtual"
    readonly property bool hasVideoPicture: !!media.ready && !nonVideo && (media.displayedFrame || 0) > 0
    readonly property real stageDpr: Window.window ? Math.max(1.0, Window.window.devicePixelRatio || 1.0) : 1.0
    readonly property var cueBoxes: media.interactiveCueBoxes || []
    readonly property int displayTimestampMs: {
        var pos = Number(media.positionSeconds || 0)
        if (media.ready) return Math.max(0, Math.round(pos * 1000))
        var s = Number(currentCue.startSeconds)
        var e = Number(currentCue.endSeconds)
        if (!isNaN(s) && s >= 0 && !isNaN(e) && e > s) {
            return Math.max(0, Math.round(((s + e) * 0.5) * 1000))
        }
        return Math.max(0, Math.round(pos * 1000))
    }


    component AudioTextOverlay: Item {
        id: words
        required property var snapshot
        required property var styleSettings
        readonly property var rows: snapshot.subtitleRows || []
        readonly property var fallback: styleSettings.subtitleFallbackStyle || ({})
        Repeater {
            model: words.visible ? words.rows : []
            Label {
                required property var modelData
                width: words.width * .87
                x: (modelData.xNormalized ?? .5) * words.width - width / 2
                y: (modelData.yNormalized ?? .9) * words.height - (modelData.alignment === 2 ? implicitHeight : 0)
                text: modelData.text || ""; textFormat: Text.PlainText; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter
                color: modelData.color || "white"; style: Text.Outline; styleColor: "#29213A"
                font.family: modelData.fontFamily || Theme.fontFamily
                font.pixelSize: Math.max(1, (modelData.fontSizeNormalized || .044) * words.height)
                font.bold: modelData.bold === true; font.italic: modelData.italic === true
            }
        }
        Label {
            visible: !words.rows.length
            width: words.width * .87
            x: (words.fallback.x ?? .5) * words.width - width / 2
            y: (words.fallback.y ?? .9) * words.height - (words.fallback.alignment === 8 ? 0 : implicitHeight)
            text: words.snapshot.subtitleText || ""; textFormat: Text.PlainText; wrapMode: Text.Wrap; horizontalAlignment: Text.AlignHCenter
            color: "white"; style: Text.Outline; styleColor: "#29213A"
            font.family: words.fallback.font || Theme.fontFamily
            font.pixelSize: Math.max(1, (words.fallback.size || .044) * words.height)
        }
    }
    readonly property bool audioReady: !!media.ready && media.mediaKind === "audio"
    readonly property var previewSettings: state.settings || ({})
    readonly property bool showAudioSubtitles: !audioReady || previewSettings.subtitlePreview !== false
    readonly property bool useAudioLibass: !audioReady || previewSettings.libassPreview !== false

    function toCanvasX(vx) { return stageBox.width * (vx / videoWidth) }
    function toCanvasY(vy) { return stageBox.height * (vy / videoHeight) }
    function toVideoX(cx) { return Math.round(Math.max(-200, Math.min(videoWidth + 200, (cx / Math.max(1, stageBox.width)) * videoWidth))) }
    function toVideoY(cy) { return Math.round(Math.max(-200, Math.min(videoHeight + 200, (cy / Math.max(1, stageBox.height)) * videoHeight))) }

    function formatTime(seconds) {
        var n = Math.max(0, Math.floor(seconds || 0))
        var h = Math.floor(n / 3600)
        var m = Math.floor(n / 60) % 60
        var s = n % 60
        function pad(v) { return (v < 10 ? "0" : "") + v }
        return (h ? pad(h) + ":" : "") + pad(m) + ":" + pad(s)
    }

    function setZoomPreset(scale) {
        zoomScale = Math.max(1.0, Math.min(4.0, scale))
        if (zoomScale <= 1.02) {
            zoomScale = 1.0
            panX = 0
            panY = 0
        } else {
            // Center near bottom subtitle area when jumping to 2.5x detail view
            panX = 0
            panY = -viewportClip.height * 0.28 * (zoomScale - 1.0)
            clampPan()
        }
    }

    function clampPan() {
        var maxPx = Math.max(0, (stageBox.width * zoomScale - viewportClip.width) * 0.5 + 32)
        var maxPy = Math.max(0, (stageBox.height * zoomScale - viewportClip.height) * 0.5 + 32)
        panX = Math.max(-maxPx, Math.min(maxPx, panX))
        panY = Math.max(-maxPy, Math.min(maxPy, panY))
    }

    function hitCueBox(cx, cy) {
        var list = cueBoxes || []
        for (var i = list.length - 1; i >= 0; --i) {
            var b = list[i]
            var bx = b.xNormalized * stageBox.width
            var by = b.yNormalized * stageBox.height
            var bw = Math.max(28, b.widthNormalized * stageBox.width)
            var bh = Math.max(22, b.heightNormalized * stageBox.height)
            if (cx >= bx - 8 && cx <= bx + bw + 8 && cy >= by - 8 && cy <= by + bh + 8) {
                return b
            }
        }
        return null
    }

    radius: 10
    color: "#FAF8FD"
    border.color: Theme.line
    border.width: 1

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 7
        spacing: 5

        // Top mini toolbar: Zoom 1x / 2.5x + Pan reset + Checkerboard + Popout preview
        RowLayout {
            Layout.fillWidth: true
            spacing: 4

            Rectangle {
                id: zoomSegmentBox
                radius: 7; color: "#EFEAF7"; border.color: "#E1D7F1"
                implicitHeight: 24; implicitWidth: zoomRow.implicitWidth + 4
                property bool sliderReady: false
                Component.onCompleted: Qt.callLater(function() { sliderReady = true })
                readonly property Item activeZoomBtn: stage.zoomScale >= 2.0 ? zoom25xBtn : zoom1xBtn
                Rectangle {
                    y: 2; height: parent.height - 4; radius: 5
                    color: "#FFFFFF"; border.width: 1; border.color: "#D6C8F0"
                    x: zoomRow.x + zoomSegmentBox.activeZoomBtn.x
                    width: zoomSegmentBox.activeZoomBtn.width
                    Behavior on x {
                        enabled: Theme.motionEnabled && zoomSegmentBox.sliderReady
                        SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
                    }
                    Behavior on width {
                        enabled: Theme.motionEnabled && zoomSegmentBox.sliderReady
                        SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
                    }
                }
                Row {
                    id: zoomRow; x: 2; y: 2; spacing: 2
                    ActionButton {
                        id: zoom1xBtn
                        objectName: "fullStageZoom1xBtn"
                        text: "1× 全景"
                        compact: true; implicitHeight: 20
                        focusPolicy: Qt.NoFocus
                        emphasized: Math.abs(stage.zoomScale - 1.0) < 0.05
                        quiet: true
                        hostedInSegment: true
                        onClicked: stage.setZoomPreset(1.0)
                    }
                    ActionButton {
                        id: zoom25xBtn
                        objectName: "fullStageZoom25xBtn"
                        text: "2.5× 特写"
                        compact: true; implicitHeight: 20
                        focusPolicy: Qt.NoFocus
                        emphasized: stage.zoomScale >= 2.0
                        quiet: true
                        hostedInSegment: true
                        onClicked: stage.setZoomPreset(2.5)
                    }
                }
            }

            Label {
                textFormat: Text.PlainText
                font.pixelSize: 10
                color: Theme.muted
                text: stage.zoomScale > 1.05 ? (stage.zoomScale.toFixed(1) + "× · 滚轮缩放") : "按住 Alt 可临时反切拖动范围"
                elide: Text.ElideRight
                Layout.fillWidth: true
            }

            ActionButton {
                objectName: "fullStageCheckerBtn"
                text: "棋盘底"
                compact: true; implicitHeight: 24
                focusPolicy: Qt.NoFocus
                visible: stage.hasVideoPicture
                emphasized: stage.checkerboardOnly
                quiet: !stage.checkerboardOnly
                tip: "在视频实景与透明棋盘格之间切换"
                onClicked: stage.checkerboardOnly = !stage.checkerboardOnly
            }

            ActionButton {
                objectName: "fullStagePopoutBtn"
                text: "独立窗"
                compact: true; implicitHeight: 24
                focusPolicy: Qt.NoFocus
                tip: "拆出可跨屏自由缩放、置顶的独立悬浮视频预览窗（Ctrl+Shift+W）"
                onClicked: {
                    if (stage.controller && stage.controller.command)
                        stage.controller.command("view.setVideoDetached", {detached: true})
                }
            }

            Md3SegmentedPill {
                id: fullStageDragScopePill
                objectName: "fullStageDragScopePill"
                compact: true
                visible: stage.gizmoMode === "none"
                currentId: stage.dragScopeMode === "single" ? "single" : "global"
                model: [
                    {id: "global", label: "全曲位置", tip: "直接拖动调整全曲默认位置（按住 Alt 可临时拖单句）"},
                    {id: "single", label: "单句位置", tip: "直接拖动调整当前句 \\pos(x,y) 独立坐标（按住 Alt 可临时拖全曲）"}
                ]
                onSelected: value => {
                    if (stage.controller && stage.controller.command)
                        stage.controller.command("view.setDragScope", {scope: value})
                }
            }

            ActionButton {
                objectName: "fullStageResetCuePosBtn"
                visible: !!stage.currentCue.hasPositionOverride && stage.editable
                text: "恢复跟随全曲"
                compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                tip: "清除当前句独立 \\pos 坐标，回到全曲默认位置"
                onClicked: if (stage.controller && stage.controller.command) stage.controller.command("subtitle.resetCuePosition", {cueId: stage.currentCue.cueId})
            }
        }

        // Live Preview Viewport + Zoomable Canvas + Interactive Gizmos
        Item {
            id: viewportClip
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true

            Rectangle {
                id: stageBox
                readonly property real aspect: stage.videoWidth / Math.max(1, stage.videoHeight)
                readonly property real baseWidth: Math.min(viewportClip.width, viewportClip.height * aspect)
                readonly property real baseHeight: baseWidth / Math.max(0.1, aspect)
                width: Math.max(1, baseWidth)
                height: Math.max(1, baseHeight)
                x: (viewportClip.width - width) / 2 + stage.panX
                y: (viewportClip.height - height) / 2 + stage.panY
                scale: stage.zoomScale
                transformOrigin: Item.Center
                radius: 7
                clip: true
                color: "#1B1626"
                border.color: "#362C4A"

                // Subtle dark checkerboard stage
                Canvas {
                    anchors.fill: parent
                    visible: !stage.audioReady && (!stage.hasVideoPicture || stage.checkerboardOnly)
                    onPaint: {
                        var ctx = getContext("2d")
                        ctx.fillStyle = "#1B1626"
                        ctx.fillRect(0, 0, width, height)
                        ctx.fillStyle = "#221C30"
                        var cell = 14
                        for (var y = 0; y < height; y += cell) {
                            for (var x = (Math.floor(y / cell) % 2) * cell; x < width; x += cell * 2) {
                                ctx.fillRect(x, y, cell, cell)
                            }
                        }
                    }
                }

                // Real video picture synced with main media controller
                VideoOutput {
                    id: stageVideo
                    objectName: "fullStageVideo"
                    anchors.fill: parent
                    fillMode: VideoOutput.PreserveAspectFit
                    visible: stage.hasVideoPicture && !stage.checkerboardOnly
                    function syncStageSink() {
                        if (!stage.controller) return
                        if (stageVideo.visible) {
                            if (stage.controller.attachVideoSink) stage.controller.attachVideoSink(stageVideo.videoSink)
                        } else {
                            if (stage.controller.detachVideoSink) stage.controller.detachVideoSink(stageVideo.videoSink)
                        }
                    }
                    onVisibleChanged: syncStageSink()
                    Component.onCompleted: if (visible) syncStageSink()
                    Component.onDestruction: if (stage.controller && stage.controller.detachVideoSink) stage.controller.detachVideoSink(stageVideo.videoSink)
                }

                FrameSurface {
                    id: stageFrameSurface
                    objectName: "fullStageFrameSurface"
                    anchors.fill: stageVideo
                    visible: (stage.controller ? stage.controller.softwareRendering : false) && stage.hasVideoPicture && !stage.checkerboardOnly
                    Component.onCompleted: if (stage.controller && stage.controller.attachFrameSurface) stage.controller.attachFrameSurface(this)
                }

                PreviewPanel.AudioWaveStage {
                    objectName: "fullAudioWaveStage"
                    anchors.fill: parent
                    bridge: stage.controller; audioMedia: stage.media
                    visible: stage.audioReady && !enlargedModal.visible
                }

                // Native libass frame renderer scaled by zoomScale for razor-sharp closeups
                AssSubtitleOverlay {
                    id: fullPreviewOverlay
                    objectName: "fullPreviewOverlay"
                    anchors.fill: parent
                    readonly property string activeAssScript: stage.controller ? (stage.controller.previewAssText || "") : (stage.media.previewAssText || "")
                    readonly property string qualityTier: String((stage.previewSettings.previewQuality) || "auto")
                    readonly property real qualityCapH: qualityTier === "540p" ? 540.0 : (qualityTier === "720p" ? 720.0 : 2160.0)
                    readonly property real minHdScale: (qualityTier === "540p" || qualityTier === "720p")
                        ? Math.min(1.0, qualityCapH / Math.max(1, stage.videoHeight))
                        : Math.max(1.0, 1080.0 / Math.max(1, stage.videoHeight))
                    readonly property real stageTargetScale: Math.min(
                        qualityCapH / Math.max(1, stage.videoHeight),
                        Math.max(minHdScale, (Math.max(1, stageBox.width) / Math.max(1, stage.videoWidth)) * stage.stageDpr * stage.zoomScale)
                    )
                    readonly property real clampedScale: Math.min(3840.0 / Math.max(1, stage.videoWidth), Math.min(2160.0 / Math.max(1, stage.videoHeight), stageTargetScale))
                    readonly property bool scrubFast: !!stage.media.scrubbing
                    readonly property real scrubScale: Math.min(1.0, Math.min(960.0 / Math.max(1, stage.videoWidth), 540.0 / Math.max(1, stage.videoHeight)))
                    visible: stage.visible && stage.showAudioSubtitles && stage.useAudioLibass && available && !!activeAssScript
                    enabled: visible
                    renderWidth: Math.max(320, Math.round(stage.videoWidth * (scrubFast ? scrubScale : clampedScale)))
                    renderHeight: Math.max(180, Math.round(stage.videoHeight * (scrubFast ? scrubScale : clampedScale)))
                    scriptText: activeAssScript
                    timestampMs: stage.displayTimestampMs
                }

                AudioTextOverlay {
                    objectName: "fullAudioSubtitleFallback"; anchors.fill: parent
                    visible: stage.audioReady && stage.showAudioSubtitles && !fullPreviewOverlay.visible
                    snapshot: stage.media; styleSettings: stage.previewSettings
                }
                Label {
                    anchors.centerIn: parent
                    visible: !stage.audioReady && !stage.hasVideoPicture && !fullPreviewOverlay.visible
                    text: stage.currentCue.chinese ? "字幕排版更新中…" : "选中字幕句即可实时预览特效"
                    color: "#9A8EB5"
                    font.pixelSize: 11
                }

                // Direct per-cue / per-SVG interactive drag overlay (when gizmoMode === "none")
                MouseArea {
                    id: directCueDragArea
                    objectName: "fullDirectCueDragArea"
                    anchors.fill: parent
                    visible: stage.gizmoMode === "none"
                    hoverEnabled: true
                    acceptedButtons: Qt.LeftButton | Qt.MiddleButton
                    property bool panning: false
                    property real panStartX: 0
                    property real panStartY: 0
                    property real basePanX: 0
                    property real basePanY: 0

                    cursorShape: stage.draggingBoxId || stage.globalDragging || panning ? Qt.ClosedHandCursor : (stage.hoveredBoxId ? Qt.SizeAllCursor : (stage.zoomScale > 1.05 ? Qt.OpenHandCursor : Qt.ArrowCursor))

                    onWheel: wheel => {
                        var delta = wheel.angleDelta.y > 0 ? 0.3 : -0.3
                        var next = Math.max(1.0, Math.min(4.0, stage.zoomScale + delta))
                        if (Math.abs(next - stage.zoomScale) > 0.01) {
                            stage.zoomScale = next
                            if (stage.zoomScale <= 1.05) {
                                stage.zoomScale = 1.0
                                stage.panX = 0
                                stage.panY = 0
                            } else {
                                stage.clampPan()
                            }
                        }
                        wheel.accepted = true
                    }

                    onPositionChanged: mouse => {
                        if (panning) {
                            var ptView = mapToItem(viewportClip, mouse.x, mouse.y)
                            stage.panX = basePanX + (ptView.x - panStartX)
                            stage.panY = basePanY + (ptView.y - panStartY)
                            stage.clampPan()
                            return
                        }
                        if (pressed && stage.globalDragging) {
                            var gdx = mouse.x - stage.globalDragStartMouseX
                            var gdy = mouse.y - stage.globalDragStartMouseY
                            var centerX = stageBox.width * 0.5
                            var centerY = stageBox.height * 0.5
                            var fallbackStyle = ((stage.state || {}).settings || {}).subtitleFallbackStyle || ({})
                            var baseAx = (fallbackStyle.x ?? 0.5) * stageBox.width
                            var baseAy = (fallbackStyle.y ?? 0.9) * stageBox.height
                            stage.globalSnapX = Math.abs((baseAx + gdx) - centerX) <= (stage.globalSnapX ? 12 : 8)
                            stage.globalSnapY = Math.abs((baseAy + gdy) - centerY) <= (stage.globalSnapY ? 12 : 8)
                            if (stage.globalSnapX) gdx = centerX - baseAx
                            if (stage.globalSnapY) gdy = centerY - baseAy
                            stage.globalDragDx = gdx
                            stage.globalDragDy = gdy
                            if (fullPreviewOverlay.visible && fullPreviewOverlay.setInteractiveDrag) {
                                var gdvx = (gdx / Math.max(1, stageBox.width)) * stage.videoWidth
                                var gdvy = (gdy / Math.max(1, stageBox.height)) * stage.videoHeight
                                fullPreviewOverlay.setInteractiveDrag(baseAx / Math.max(1, stageBox.width) * stage.videoWidth, baseAy / Math.max(1, stageBox.height) * stage.videoHeight, gdvx, gdvy, true, "")
                            }
                            return
                        }
                        if (pressed && stage.draggingBoxId) {
                            stage.dragDeltaCanvasX = mouse.x - stage.dragStartMouseX
                            stage.dragDeltaCanvasY = mouse.y - stage.dragStartMouseY
                            if (fullPreviewOverlay.visible && fullPreviewOverlay.setInteractiveDrag) {
                                var dvx = (stage.dragDeltaCanvasX / Math.max(1, stageBox.width)) * stage.videoWidth
                                var dvy = (stage.dragDeltaCanvasY / Math.max(1, stageBox.height)) * stage.videoHeight
                                fullPreviewOverlay.setInteractiveDrag(stage.dragBaseVideoX, stage.dragBaseVideoY, dvx, dvy, false, stage.draggingBoxLabel, stage.draggingBoxId)
                            }
                            return
                        }
                        var hit = stage.hitCueBox(mouse.x, mouse.y)
                        stage.hoveredBoxId = hit ? String(hit.cueId || "") : ""
                    }

                    onPressed: mouse => {
                        var hit = stage.hitCueBox(mouse.x, mouse.y)
                        if (hit && mouse.button === Qt.LeftButton && stage.editable) {
                            var baseSingle = stage.dragScopeMode === "single"
                            var useSingle = (mouse.modifiers & Qt.AltModifier) ? !baseSingle : baseSingle
                            if (!useSingle && !hit.isSvg) {
                                stage.globalDragging = true
                                stage.globalDragStartMouseX = mouse.x
                                stage.globalDragStartMouseY = mouse.y
                                stage.globalDragDx = 0
                                stage.globalDragDy = 0
                                stage.globalSnapX = false
                                stage.globalSnapY = false
                                stage.draggingBoxId = ""
                                return
                            }
                            stage.globalDragging = false
                            stage.draggingBoxId = String(hit.cueId || "")
                            stage.draggingBoxLabel = String(hit.label || "")
                            stage.dragStartMouseX = mouse.x
                            stage.dragStartMouseY = mouse.y
                            stage.dragBaseVideoX = (hit.anchorX !== undefined && hit.anchorX !== null && !isNaN(Number(hit.anchorX))) ? Number(hit.anchorX) : 960
                            stage.dragBaseVideoY = (hit.anchorY !== undefined && hit.anchorY !== null && !isNaN(Number(hit.anchorY))) ? Number(hit.anchorY) : 920
                            stage.dragBoxCanvasX = hit.xNormalized * stageBox.width
                            stage.dragBoxCanvasY = hit.yNormalized * stageBox.height
                            stage.dragBoxCanvasW = Math.max(28, hit.widthNormalized * stageBox.width)
                            stage.dragBoxCanvasH = Math.max(22, hit.heightNormalized * stageBox.height)
                            stage.dragDeltaCanvasX = 0
                            stage.dragDeltaCanvasY = 0
                            return
                        }
                        if (stage.zoomScale > 1.02) {
                            panning = true
                            var ptView = mapToItem(viewportClip, mouse.x, mouse.y)
                            panStartX = ptView.x
                            panStartY = ptView.y
                            basePanX = stage.panX
                            basePanY = stage.panY
                            return
                        }
                        mouse.accepted = false
                    }

                    onReleased: mouse => {
                        if (panning) {
                            panning = false
                            return
                        }
                        if (stage.globalDragging) {
                            var ndx = stage.globalDragDx / Math.max(1, stageBox.width)
                            var ndy = stage.globalDragDy / Math.max(1, stageBox.height)
                            stage.globalDragging = false
                            stage.globalSnapX = false
                            stage.globalSnapY = false
                            if (fullPreviewOverlay.clearInteractiveDrag) fullPreviewOverlay.clearInteractiveDrag()
                            if ((Math.abs(stage.globalDragDx) > 2 || Math.abs(stage.globalDragDy) > 2) && stage.controller && stage.controller.command) {
                                stage.controller.command("subtitle.move", {dx: ndx, dy: ndy})
                            }
                            stage.globalDragDx = 0
                            stage.globalDragDy = 0
                            return
                        }
                        if (stage.draggingBoxId) {
                            var cid = stage.draggingBoxId
                            var dxVideo = (stage.dragDeltaCanvasX / Math.max(1, stageBox.width)) * stage.videoWidth
                            var dyVideo = (stage.dragDeltaCanvasY / Math.max(1, stageBox.height)) * stage.videoHeight
                            var finalVx = Math.round((stage.dragBaseVideoX + dxVideo) * 10) / 10
                            var finalVy = Math.round((stage.dragBaseVideoY + dyVideo) * 10) / 10
                            stage.draggingBoxId = ""
                            stage.draggingBoxLabel = ""
                            if (fullPreviewOverlay.clearInteractiveDrag) fullPreviewOverlay.clearInteractiveDrag()
                            if (Math.abs(stage.dragDeltaCanvasX) > 2 || Math.abs(stage.dragDeltaCanvasY) > 2) {
                                stage.cueMoved(cid, finalVx, finalVy)
                                if (stage.controller && stage.controller.command) {
                                    stage.controller.command("subtitle.moveCue", {cueId: cid, x: finalVx, y: finalVy})
                                }
                            } else if (stage.controller && stage.controller.command) {
                                stage.controller.command("row.select", {id: cid})
                            }
                            stage.dragDeltaCanvasX = 0
                            stage.dragDeltaCanvasY = 0
                        }
                    }

                    onCanceled: {
                        panning = false
                        stage.globalDragging = false
                        stage.globalSnapX = false
                        stage.globalSnapY = false
                        stage.globalDragDx = 0
                        stage.globalDragDy = 0
                        stage.draggingBoxId = ""
                        stage.draggingBoxLabel = ""
                        if (fullPreviewOverlay.clearInteractiveDrag) fullPreviewOverlay.clearInteractiveDrag()
                        stage.dragDeltaCanvasX = 0
                        stage.dragDeltaCanvasY = 0
                    }
                }

                // Global center snap guides
                Rectangle {
                    visible: stage.globalDragging && stage.globalSnapX
                    x: stageBox.width / 2 - 0.5; y: 0; width: 1; height: stageBox.height; color: "#C5DECFFE"
                }
                Rectangle {
                    visible: stage.globalDragging && stage.globalSnapY
                    x: 0; y: stageBox.height / 2 - 0.5; width: stageBox.width; height: 1; color: "#C5DECFFE"
                }

                // Ghost outline showing individual dragged lyric / SVG
                Rectangle {
                    objectName: "fullDirectDragOutline"
                    visible: !!stage.draggingBoxId
                    x: stage.dragBoxCanvasX + stage.dragDeltaCanvasX
                    y: stage.dragBoxCanvasY + stage.dragDeltaCanvasY
                    width: stage.dragBoxCanvasW
                    height: stage.dragBoxCanvasH
                    radius: 4
                    color: "#229E7BE0"
                    border.width: 1.5
                    border.color: "#DECFFE"
                }

                // Gizmo 1: Glow/Offset fine non-occluding crosshair ring
                Rectangle {
                    visible: stage.gizmoMode === "offset"
                    anchors.fill: parent
                    color: "transparent"
                    readonly property real anchorCx: stage.toCanvasX(stage.videoWidth * 0.5)
                    readonly property real anchorCy: stage.toCanvasY(stage.videoHeight * 0.85)
                    readonly property real handleCx: stage.toCanvasX(stage.videoWidth * 0.5 + stage.offsetX * 2)
                    readonly property real handleCy: stage.toCanvasY(stage.videoHeight * 0.85 + stage.offsetY * 2)
                    Canvas {
                        anchors.fill: parent
                        readonly property real ax: parent.anchorCx
                        readonly property real ay: parent.anchorCy
                        readonly property real hx: parent.handleCx
                        readonly property real hy: parent.handleCy
                        onAxChanged: requestPaint(); onAyChanged: requestPaint()
                        onHxChanged: requestPaint(); onHyChanged: requestPaint()
                        onPaint: {
                            var ctx = getContext("2d"); ctx.reset()
                            ctx.strokeStyle = "#88C1A7F2"; ctx.lineWidth = 1.2; ctx.setLineDash([4, 3])
                            ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(hx, hy); ctx.stroke()
                        }
                    }
                    Rectangle { x: parent.anchorCx - 3; y: parent.anchorCy - 3; width: 6; height: 6; radius: 3; color: "#88DECFFE" }
                    Rectangle {
                        id: offsetHandle
                        objectName: "fullGizmoOffsetHandle"
                        x: parent.handleCx - 6; y: parent.handleCy - 6; width: 12; height: 12; radius: 6
                        color: "#338562C5"; border.color: "#DDEAF6"; border.width: 1.5
                        Rectangle { anchors.centerIn: parent; width: 6; height: 1; color: "#FFFFFF"; opacity: 0.85 }
                        Rectangle { anchors.centerIn: parent; width: 1; height: 6; color: "#FFFFFF"; opacity: 0.85 }
                    }
                    MouseArea {
                        anchors.fill: parent
                        enabled: stage.editable
                        cursorShape: Qt.SizeAllCursor
                        property real startMouseX: 0
                        property real startMouseY: 0
                        property real startOx: 0
                        property real startOy: 0
                        onPressed: mouse => {
                            startMouseX = mouse.x; startMouseY = mouse.y
                            startOx = stage.offsetX; startOy = stage.offsetY
                        }
                        onPositionChanged: mouse => {
                            if (!pressed) return
                            var dx = ((mouse.x - startMouseX) / Math.max(1, stageBox.width)) * stage.videoWidth * 0.5
                            var dy = ((mouse.y - startMouseY) / Math.max(1, stageBox.height)) * stage.videoHeight * 0.5
                            stage.offsetX = Math.max(-100, Math.min(100, Math.round(startOx + dx)))
                            stage.offsetY = Math.max(-100, Math.min(100, Math.round(startOy + dy)))
                        }
                        onReleased: stage.offsetCommitted(stage.offsetX, stage.offsetY)
                    }
                }

                // Gizmo 2: \move(x1,y1,x2,y2) & \org(x,y) semi-transparent handles
                Item {
                    visible: stage.gizmoMode === "move" || stage.gizmoMode === "org"
                    anchors.fill: parent
                    Canvas {
                        anchors.fill: parent
                        readonly property real p1x: stage.toCanvasX(stage.moveX1)
                        readonly property real p1y: stage.toCanvasY(stage.moveY1)
                        readonly property real p2x: stage.toCanvasX(stage.moveX2)
                        readonly property real p2y: stage.toCanvasY(stage.moveY2)
                        onP1xChanged: requestPaint(); onP1yChanged: requestPaint()
                        onP2xChanged: requestPaint(); onP2yChanged: requestPaint()
                        onPaint: {
                            var ctx = getContext("2d"); ctx.reset()
                            ctx.strokeStyle = "#888EE3C8"; ctx.lineWidth = 1.2; ctx.setLineDash([4, 3])
                            ctx.beginPath(); ctx.moveTo(p1x, p1y); ctx.lineTo(p2x, p2y); ctx.stroke()
                        }
                    }
                    Rectangle {
                        objectName: "fullGizmoMoveStart"
                        x: stage.toCanvasX(stage.moveX1) - 6; y: stage.toCanvasY(stage.moveY1) - 6
                        width: 12; height: 12; radius: 6; color: "#444E947D"; border.color: "#E0FFF4"; border.width: 1.5
                        MouseArea {
                            anchors.fill: parent; anchors.margins: -5; enabled: stage.editable; cursorShape: Qt.SizeAllCursor
                            onPositionChanged: mouse => {
                                if (!pressed) return
                                var pt = mapToItem(stageBox, mouse.x, mouse.y)
                                stage.moveX1 = stage.toVideoX(pt.x); stage.moveY1 = stage.toVideoY(pt.y)
                            }
                            onReleased: stage.moveCommitted(stage.moveX1, stage.moveY1, stage.moveX2, stage.moveY2)
                        }
                    }
                    Rectangle {
                        objectName: "fullGizmoMoveEnd"
                        x: stage.toCanvasX(stage.moveX2) - 6; y: stage.toCanvasY(stage.moveY2) - 6
                        width: 12; height: 12; radius: 6; color: "#448562C5"; border.color: "#FFFFFF"; border.width: 1.5
                        MouseArea {
                            anchors.fill: parent; anchors.margins: -5; enabled: stage.editable; cursorShape: Qt.SizeAllCursor
                            onPositionChanged: mouse => {
                                if (!pressed) return
                                var pt = mapToItem(stageBox, mouse.x, mouse.y)
                                stage.moveX2 = stage.toVideoX(pt.x); stage.moveY2 = stage.toVideoY(pt.y)
                            }
                            onReleased: stage.moveCommitted(stage.moveX1, stage.moveY1, stage.moveX2, stage.moveY2)
                        }
                    }
                    Rectangle {
                        objectName: "fullGizmoOrgHandle"
                        x: stage.toCanvasX(stage.orgX) - 6; y: stage.toCanvasY(stage.orgY) - 6
                        width: 12; height: 12; rotation: 45; radius: 2
                        color: "#55F3B65B"; border.color: "#FFFFFF"; border.width: 1.5
                        MouseArea {
                            anchors.fill: parent; anchors.margins: -6; enabled: stage.editable; cursorShape: Qt.SizeAllCursor
                            onPositionChanged: mouse => {
                                if (!pressed) return
                                var pt = mapToItem(stageBox, mouse.x, mouse.y)
                                stage.orgX = stage.toVideoX(pt.x); stage.orgY = stage.toVideoY(pt.y)
                            }
                            onReleased: stage.orgCommitted(stage.orgX, stage.orgY)
                        }
                    }
                }

                // Gizmo 3: \clip / \iclip interactive box
                Item {
                    visible: stage.gizmoMode === "clip"
                    anchors.fill: parent
                    readonly property real bx1: stage.toCanvasX(Math.min(stage.clipX1, stage.clipX2))
                    readonly property real by1: stage.toCanvasY(Math.min(stage.clipY1, stage.clipY2))
                    readonly property real bx2: stage.toCanvasX(Math.max(stage.clipX1, stage.clipX2))
                    readonly property real by2: stage.toCanvasY(Math.max(stage.clipY1, stage.clipY2))
                    Rectangle {
                        objectName: "fullGizmoClipRect"
                        x: parent.bx1; y: parent.by1
                        width: Math.max(8, parent.bx2 - parent.bx1)
                        height: Math.max(8, parent.by2 - parent.by1)
                        color: stage.clipInverse ? "#33E06088" : "#1D8562C5"
                        border.color: stage.clipInverse ? "#F28BA8" : "#C1A7F2"
                        border.width: 1.5; radius: 3
                        MouseArea {
                            anchors.fill: parent; enabled: stage.editable; cursorShape: Qt.SizeAllCursor
                            property real sx: 0; property real sy: 0
                            property real rx1: 0; property real ry1: 0; property real rx2: 0; property real ry2: 0
                            onPressed: mouse => {
                                var pt = mapToItem(stageBox, mouse.x, mouse.y)
                                sx = pt.x; sy = pt.y
                                rx1 = stage.clipX1; ry1 = stage.clipY1; rx2 = stage.clipX2; ry2 = stage.clipY2
                            }
                            onPositionChanged: mouse => {
                                if (!pressed) return
                                var pt = mapToItem(stageBox, mouse.x, mouse.y)
                                var dx = ((pt.x - sx) / Math.max(1, stageBox.width)) * stage.videoWidth
                                var dy = ((pt.y - sy) / Math.max(1, stageBox.height)) * stage.videoHeight
                                stage.clipX1 = Math.round(rx1 + dx); stage.clipX2 = Math.round(rx2 + dx)
                                stage.clipY1 = Math.round(ry1 + dy); stage.clipY2 = Math.round(ry2 + dy)
                            }
                            onReleased: stage.clipCommitted(stage.clipX1, stage.clipY1, stage.clipX2, stage.clipY2, stage.clipInverse)
                        }
                    }
                    Rectangle {
                        x: parent.bx2 - 5; y: parent.by2 - 5; width: 10; height: 10; radius: 2
                        color: "#CCFFFFFF"; border.color: stage.clipInverse ? "#F28BA8" : "#8562C5"; border.width: 1.5
                        MouseArea {
                            anchors.fill: parent; anchors.margins: -5; enabled: stage.editable; cursorShape: Qt.SizeFDiagCursor
                            onPositionChanged: mouse => {
                                if (!pressed) return
                                var pt = mapToItem(stageBox, mouse.x, mouse.y)
                                stage.clipX2 = Math.max(stage.clipX1 + 20, stage.toVideoX(pt.x))
                                stage.clipY2 = Math.max(stage.clipY1 + 20, stage.toVideoY(pt.y))
                            }
                            onReleased: stage.clipCommitted(stage.clipX1, stage.clipY1, stage.clipX2, stage.clipY2, stage.clipInverse)
                        }
                    }
                }

                // Floating subtle corner badge
                Rectangle {
                    anchors.top: parent.top; anchors.left: parent.left; anchors.margins: 6
                    visible: stage.gizmoMode !== "none" || stage.globalDragging || !!stage.draggingBoxId || (stage.currentCue.assLayer || 0) > 0 || !!stage.currentCue.isGlowLayer
                    height: 20; radius: 6
                    width: gizmoHintLabel.implicitWidth + 14
                    color: "#CC251D36"
                    Label {
                        id: gizmoHintLabel; anchors.centerIn: parent
                        textFormat: Text.PlainText; font.pixelSize: 10; color: "#EFE6FF"
                        text: stage.globalDragging ? "正在调整：全曲默认字幕位置（单独定位句除外）"
                            : stage.draggingBoxId ? ("正在调整：仅当前句独立位置 \\pos("
                                + Math.round(stage.dragBaseVideoX + (stage.dragDeltaCanvasX / Math.max(1, stageBox.width)) * stage.videoWidth)
                                + ", "
                                + Math.round(stage.dragBaseVideoY + (stage.dragDeltaCanvasY / Math.max(1, stageBox.height)) * stage.videoHeight) + ")")
                            : stage.gizmoMode === "offset" ? "微调发光偏移 Δ(" + stage.offsetX + "," + stage.offsetY + ")"
                            : stage.gizmoMode === "move" || stage.gizmoMode === "org" ? "绿/紫圈设 \\move · 菱形设 \\org 透视中心"
                            : stage.gizmoMode === "clip" ? "调整 " + (stage.clipInverse ? "\\iclip 反选镂空" : "\\clip 裁剪窗")
                            : (stage.currentCue.isGlowLayer ? "L" + (stage.currentCue.assLayer || 0) + " 发光底层" : "L" + (stage.currentCue.assLayer || 0))
                    }
                }
            }
        }

        // Video seek bar row (always lets user scrub back & forth cleanly)
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            visible: !!stage.media.ready

            Item {
                id: fullSeekRail
                objectName: "fullStageSeekRail"
                Layout.fillWidth: true
                height: 18
                readonly property real shownFrame: fullSeekMouse.dragging ? fullSeekMouse.dragFrame
                    : (stage.media.playing && stage.controller && stage.controller.playbackCursor !== undefined ? stage.controller.playbackCursor
                    : (stage.media.playheadFrame !== undefined ? stage.media.playheadFrame : stage.currentFrame))
                readonly property real ratio: stage.totalFrames > 1
                    ? Math.max(0, Math.min(1, (shownFrame - 1) / (stage.totalFrames - 1)))
                    : ((stage.media.durationSeconds || 0) > 0 ? Math.max(0, Math.min(1, (stage.media.positionSeconds || 0) / stage.media.durationSeconds)) : 0)

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width; height: 5; radius: 2.5
                    color: "#DFD7EE"
                    Rectangle {
                        width: parent.width * fullSeekRail.ratio
                        height: parent.height; radius: 2.5
                        color: Theme.lilac
                    }
                }
                Rectangle {
                    objectName: "fullStagePlayheadThumb"
                    anchors.verticalCenter: parent.verticalCenter
                    x: Math.max(0, Math.min(parent.width - width, fullSeekRail.ratio * parent.width - width / 2))
                    width: 12; height: 12; radius: 6
                    color: "#FFFFFF"; border.color: Theme.lilacDark; border.width: 2.5
                }
                MouseArea {
                    id: fullSeekMouse
                    objectName: "fullStageSeekMouse"
                    anchors.fill: parent
                    enabled: !!stage.media.ready
                    preventStealing: true
                    cursorShape: Qt.PointingHandCursor
                    property bool dragging: false
                    property int dragFrame: 1
                    function frameForX(mx) {
                        var norm = Math.max(0, Math.min(1, mx / Math.max(1, width)))
                        return Math.max(1, Math.min(Math.max(1, stage.totalFrames), 1 + Math.round(norm * Math.max(0, stage.totalFrames - 1))))
                    }
                    function secondsForX(mx) {
                        var norm = Math.max(0, Math.min(1, mx / Math.max(1, width)))
                        return norm * Math.max(0, Number(stage.media.durationSeconds || 0))
                    }
                    onPressed: mouse => {
                        dragging = true
                        if (stage.totalFrames > 0) {
                            dragFrame = frameForX(mouse.x)
                            stage.controller.command("media.scrubBegin", {frame: dragFrame})
                        } else {
                            stage.controller.command("media.seekSeconds", {seconds: secondsForX(mouse.x)})
                        }
                    }
                    onPositionChanged: mouse => {
                        if (!dragging) return
                        if (stage.totalFrames > 0) {
                            dragFrame = frameForX(mouse.x)
                            stage.controller.command("media.scrub", {frame: dragFrame})
                        } else {
                            stage.controller.command("media.seekSeconds", {seconds: secondsForX(mouse.x)})
                        }
                    }
                    onReleased: {
                        if (dragging && stage.totalFrames > 0) {
                            stage.controller.command("media.scrubEnd", {frame: dragFrame})
                        }
                        dragging = false
                    }
                    onCanceled: dragging = false
                }
            }

            Label {
                objectName: "fullStageTimeLabel"
                textFormat: Text.PlainText
                font.pixelSize: 10
                color: Theme.label
                text: stage.formatTime(stage.media.positionSeconds || 0) + " / " + stage.formatTime(stage.media.durationSeconds || 0)
            }
        }

        // Transport bar below seek rail (play/pause + cue in/out jumps; redundant play-cue removed)
        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            ActionButton {
                objectName: "fullStagePlayPause"
                glyph: stage.media.playing ? "pause" : "play"
                compact: true; tip: "播放 / 暂停（Space）"
                focusPolicy: Qt.NoFocus
                enabled: !!stage.media.ready
                onClicked: stage.controller.command("media.play", {})
            }
            ActionButton {
                text: "入点"; compact: true; tip: "跳到本句入点"
                focusPolicy: Qt.NoFocus
                enabled: !!stage.media.ready && (stage.currentCue.firstFrame || 0) > 0
                onClicked: stage.controller.command("media.cueFirst", {})
            }
            ActionButton {
                text: "出点"; compact: true; tip: "跳到本句出点"
                focusPolicy: Qt.NoFocus
                enabled: !!stage.media.ready && (stage.currentCue.lastFrame || 0) > 0
                onClicked: stage.controller.command("media.cueLast", {})
            }
            ActionButton {
                objectName: "fullStagePlayCueBtn"
                text: "播本句"; compact: true; tip: "按当前倍速试听本句" + ((stage.state.shortcuts || {}).auditionHint || "")
                focusPolicy: Qt.NoFocus
                enabled: !!stage.media.ready && !!stage.currentCue.cueId
                onClicked: stage.controller.command("media.playCue", {})
            }
            ActionButton {
                id: fullStageSpeedBtn
                objectName: "fullStageSpeedBtn"
                text: Number(stage.playbackRate).toFixed(2).replace(/\.00$/, ".0").replace(/(\.\d)0$/, "$1") + "x"
                compact: true
                focusPolicy: Qt.NoFocus
                emphasized: Math.abs(stage.playbackRate - 1.0) > 0.01
                quiet: Math.abs(stage.playbackRate - 1.0) <= 0.01
                tip: "播放倍速（慢速精修卡拉 OK 字界 · 右键一键恢复 1.0x）"
                onClicked: fullStageSpeedMenu.showMenu()
                MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.RightButton
                    onClicked: stage.controller.command("media.resetRate", {})
                }
                MotionMenu {
                    id: fullStageSpeedMenu
                    y: -implicitHeight - 4
                    ownerActive: stage.visible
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
                            checked: Math.abs(stage.playbackRate - modelData.rate) < 0.01
                            onTriggered: stage.controller.command("media.setRate", {rate: modelData.rate})
                        }
                    }
                }
            }
            Item { Layout.fillWidth: true }
            Label {
                textFormat: Text.PlainText
                font.pixelSize: 10; color: Theme.label
                text: (stage.hasVideoPicture ? ("F" + stage.currentFrame + " · ") : "")
                    + (stage.currentCue.number ? "#" + stage.currentCue.number : "未选")
                    + " · L" + (stage.currentCue.assLayer || 0)
                    + (stage.currentCue.isGlowLayer ? " (发光)" : "")
            }
        }
    }

    // Popout Enlarged Preview Modal
    Popup {
        id: enlargedModal
        objectName: "fullStageEnlargedPopup"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: parent ? Math.min(parent.width * 0.86, 1220) : 960
        height: parent ? Math.min(parent.height * 0.86, 760) : 600
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle { radius: 14; color: Theme.paper; border.color: Theme.line; border.width: 1 }

        ColumnLayout {
            anchors.fill: parent; anchors.margins: 12; spacing: 8
            RowLayout {
                Layout.fillWidth: true
                Label { textFormat: Text.PlainText; text: "高清放大预览"; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink; Layout.fillWidth: true }
                ActionButton {
                    text: stage.media.playing ? "暂停" : "播放"
                    compact: true; focusPolicy: Qt.NoFocus
                    enabled: !!stage.media.ready
                    onClicked: stage.controller.command("media.play", {})
                }
                ActionButton {
                    text: "关闭"
                    compact: true; primary: true; focusPolicy: Qt.NoFocus
                    onClicked: enlargedModal.close()
                }
            }
            Rectangle {
                id: modalBox
                Layout.fillWidth: true; Layout.fillHeight: true
                radius: 8; color: "#1B1626"; clip: true
                readonly property real aspect: stage.videoWidth / Math.max(1, stage.videoHeight)
                readonly property real fitW: Math.min(width, height * aspect)
                readonly property real fitH: fitW / Math.max(0.1, aspect)

                Item {
                    anchors.centerIn: parent
                    width: modalBox.fitW; height: modalBox.fitH
                    VideoOutput {
                        id: modalVideo
                        anchors.fill: parent
                        fillMode: VideoOutput.PreserveAspectFit
                        visible: enlargedModal.visible && stage.hasVideoPicture && !stage.checkerboardOnly
                        function syncModalSink() {
                            if (!stage.controller) return
                            if (modalVideo.visible) {
                                if (stage.controller.attachVideoSink) stage.controller.attachVideoSink(modalVideo.videoSink)
                            } else {
                                if (stage.controller.detachVideoSink) stage.controller.detachVideoSink(modalVideo.videoSink)
                            }
                        }
                        onVisibleChanged: syncModalSink()
                        Component.onCompleted: if (visible) syncModalSink()
                        Component.onDestruction: if (stage.controller && stage.controller.detachVideoSink) stage.controller.detachVideoSink(modalVideo.videoSink)
                    }
                    PreviewPanel.AudioWaveStage {
                        objectName: "enlargedAudioWaveStage"; anchors.fill: parent
                        bridge: stage.controller; audioMedia: stage.media
                        visible: enlargedModal.visible && stage.audioReady
                    }
                    AudioTextOverlay {
                        anchors.fill: parent
                        visible: enlargedModal.visible && stage.audioReady && stage.showAudioSubtitles && !enlargedNative.visible
                        snapshot: stage.media; styleSettings: stage.previewSettings
                    }
                    AssSubtitleOverlay {
                        id: enlargedNative; anchors.fill: parent
                        readonly property real hdModalScale: Math.min(3840.0 / Math.max(1, stage.videoWidth), Math.max(1.0, 1080.0 / Math.max(1, stage.videoHeight)))
                        visible: enlargedModal.visible && stage.showAudioSubtitles && stage.useAudioLibass && available && !!scriptText
                        enabled: visible
                        renderWidth: Math.max(640, Math.round(stage.videoWidth * hdModalScale))
                        renderHeight: Math.max(360, Math.round(stage.videoHeight * hdModalScale))
                        scriptText: stage.controller ? (stage.controller.previewAssText || "") : (stage.media.previewAssText || "")
                        timestampMs: stage.displayTimestampMs
                    }
                }
            }
        }
    }
}
