import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtMultimedia
import Lyria 1.0

Panel {
    id: panel
    color: "transparent"
    border.width: 0
    required property var controller
    required property var media
    required property var state
    property real controlsExtraHeight: 0
    property real controlsResizePreview: NaN
    readonly property real requestedControlsHeight: isNaN(controlsResizePreview) ? controlsExtraHeight : controlsResizePreview
    readonly property real compression: Math.min(1, Math.max(0, -requestedControlsHeight / 52))
    readonly property real playerButtonHeight: 31 - 7 * compression
    readonly property bool compactControls: true // Reflow depends on available width, never a drag-height threshold.
    readonly property real effectiveControlsExtraHeight: Math.max(-52, Math.min(0, requestedControlsHeight))
    signal controlsHeightEdited(real value)
    property bool review: false
    property bool windowActive: true
    property bool cropVisible: false
    readonly property bool hasStoredRegions: !!state.roi || (state.regionCards || []).length > 0
    onShowRoiToolsChanged: {
        roiSelecting = false
        cropVisible = showRoiTools && hasStoredRegions
    }
    onHasStoredRegionsChanged: if (showRoiTools) cropVisible = hasStoredRegions
    property bool roiSelecting: false
    property bool drawingNewRegion: false
    property int hiddenRepeaterLabels: 0
    property var stableMarkers: []
    property string markersSignature: ""
    property var stableSubtitleRows: []
    property var subtitlePreviewOffsets: []
    property string subtitlePreviewLayoutKey: ""
    property bool subtitlePreservePreviewLayout: false
    property real subtitleDragX: 0
    property real subtitleDragY: 0
    property bool subtitleDragging: false
    property bool subtitleCommitPending: false
    property string subtitleCommitCues: ""
    property bool subtitleSnapX: false
    property bool subtitleSnapY: false
    property string singleDragCueId: ""
    property string singleDragLabel: ""
    property real singleDragAnchorX: 0
    property real singleDragAnchorY: 0
    property real singleDragBoxX: 0
    property real singleDragBoxY: 0
    property real singleDragBoxW: 0
    property real singleDragBoxH: 0
    property real singleDragDx: 0
    property real singleDragDy: 0
    property string dragScopeMode: "global" // "global" | "single" | "auto"
    property string _syncedRemoteScope: "global"
    readonly property real playbackRate: Number(media.playbackRate || 1.0)
    readonly property var interactiveBoxes: media.interactiveCueBoxes || []
    readonly property bool useIndependentCueDrag: dragScopeMode === "single"
        ? (interactiveBoxes.length > 0)
        : (dragScopeMode === "global" ? false : (interactiveBoxes.length > 1 || (interactiveBoxes.length === 1 && (!!interactiveBoxes[0].isSvg || !!interactiveBoxes[0].hasFx))))
    property string subtitleSignature: ""
    property string subtitleCueSignature: ""
    property string dismissedLayoutWarning: ""
    readonly property string layoutWarningKey: String(media.subtitleLayoutRevision || 0) + ":" + (media.subtitleLayoutError || "")
    readonly property var selected: state.selection ? state.selection.current || ({}) : ({})
    readonly property var previousCue: state.selection ? state.selection.previousTimed || state.selection.previous || ({}) : ({})
    readonly property var nextCue: state.selection ? state.selection.next || ({}) : ({})
    readonly property var settings: state.settings || ({})
    readonly property var fallbackStyle: settings.subtitleFallbackStyle || ({})
    readonly property bool ready: !!media.ready
    readonly property int frame: media.displayedFrame || 0
    readonly property int total: media.totalFrames || 0
    readonly property bool showRoiTools: !review && (state.entryMode || "ocr") === "ocr" && !nonVideo
    readonly property bool nonVideo: media.mediaKind === "audio" || media.mediaKind === "virtual"
    readonly property bool hasPicture: !nonVideo && ready && frame > 0 && video.contentRect.width > 0 && video.contentRect.height > 0

    // Shared with the full-width stage. Keep one rendering and sampling path; no
    // extra QML import/module or packaged resource is needed for the audio view.
    component AudioWaveStage: Rectangle {
        id: wave
        required property var bridge
        required property var audioMedia
        property bool rounded: true
        readonly property real position: Number(audioMedia.positionSeconds || 0)
        readonly property bool playing: !!audioMedia.playing
        readonly property int barCount: 48
        property var amplitudes: []
        radius: rounded ? 9 : 0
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
            objectName: "audioWaveCanvas"
            anchors.fill: parent
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            onPaint: {
                var c = getContext("2d")
                c.reset()
                if (width < 3 || height < 3) return
                var n = wave.barCount, margin = width * .08, step = (width - 2 * margin) / n
                var cy = height * .5, lw = Math.max(.6, Math.min(7, step * .48))
                c.lineWidth = 1; c.strokeStyle = "#5B486E"; c.globalAlpha = .65
                c.beginPath(); c.moveTo(margin, cy); c.lineTo(width - margin, cy); c.stroke()
                c.globalAlpha = 1; c.lineCap = "round"
                // Each segment is mirrored about the zero line. A quiet track stays
                // flat; the bright central pair marks the current instant.
                for (var i = 0; i < n; ++i) {
                    var x = margin + (i + .5) * step
                    var h = Math.max(.35, Math.min(1, Math.max(0, Number(wave.amplitudes[i]) || 0)) * height * .28)
                    var center = Math.abs(i + .5 - n / 2) < 1.5
                    if (center) {
                        c.lineWidth = lw + 5; c.strokeStyle = "#B58CFF"; c.globalAlpha = .16
                        c.beginPath(); c.moveTo(x, cy - h); c.lineTo(x, cy + h); c.stroke()
                    }
                    c.globalAlpha = center ? 1 : .84; c.lineWidth = lw; c.strokeStyle = center ? "#DECFFE" : "#B58CFF"
                    c.beginPath(); c.moveTo(x, cy - h); c.lineTo(x, cy + h); c.stroke()
                }
            }
        }
        Label {
            objectName: "audioStageTimeBadge"
            anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 8
            visible: parent.width > 175 && parent.height > 80
            textFormat: Text.PlainText
            readonly property int seconds: Math.max(0, Math.floor(wave.position))
            text: (wave.playing ? "播放中" : "音频打轴") + "  ·  " + Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0")
            color: "#D2C1E7"; font.pixelSize: 10; leftPadding: 6; rightPadding: 6; topPadding: 2; bottomPadding: 2
            background: Rectangle { radius: 4; color: "#30263F" }
        }
    }

    readonly property bool hasSubtitleStage: hasPicture || (nonVideo && ready)
    readonly property rect stagePictureRect: {
        if (!nonVideo) return video.contentRect
        if (!ready) return Qt.rect(0, 0, 0, 0)
        var aspect = media.width > 0 && media.height > 0 ? media.width / media.height : 16 / 9
        var w = Math.max(0, Math.min(stage.width, stage.height * aspect)), h = w / aspect
        return Qt.rect((stage.width - w) / 2, (stage.height - h) / 2, w, h)
    }
    onStagePictureRectChanged: { cancelSubtitleDrag(); scheduleSubtitlePreviewLayout() }
    onWindowActiveChanged: if (!windowActive) { if (seekMouse.dragging) seekMouse.finish(); cancelSubtitleDrag() }
    onVisibleChanged: {
        if (!visible) { if (seekMouse.dragging) seekMouse.finish(); cancelSubtitleDrag() }
        else { syncMarkers(); syncSubtitles() }
    }
    onHasSubtitleStageChanged: if (!hasSubtitleStage) cancelSubtitleDrag()
    onRoiSelectingChanged: { if (roiSelecting) cancelSubtitleDrag(); else drawingNewRegion = false }
    onSettingsChanged: if (settings.subtitlePreview === false) cancelSubtitleDrag()
    function beginRoiSetup() { if (!ready || !showRoiTools) return; regionSetup.open() }
    function cmd(name, payload) { return controller.command(name, payload || {}) }
    function cancelSubtitleDrag(keepPreviewLayout) {
        if (!keepPreviewLayout) subtitlePreservePreviewLayout = false
        subtitleDragging = false; subtitleCommitPending = false
        subtitleDragX = 0; subtitleDragY = 0; subtitleSnapX = false; subtitleSnapY = false
        singleDragCueId = ""; singleDragLabel = ""; singleDragDx = 0; singleDragDy = 0
        if (typeof assSubtitleOverlay !== "undefined" && assSubtitleOverlay && assSubtitleOverlay.clearInteractiveDrag) {
            assSubtitleOverlay.clearInteractiveDrag()
        }
    }
    function scheduleSubtitlePreviewLayout() { Qt.callLater(layoutSubtitlePreview) }
    function layoutSubtitlePreview() {
        if (subtitleDragging || subtitleCommitPending) return
        var rows = [], keyRows = []
        var area = panel.stagePictureRect, gap = 4
        for (var n = 0; n < subtitleRepeater.count; ++n) {
            var item = subtitleRepeater.itemAt(n)
            rows.push({top: item.sourceTop, height: item.height})
            keyRows.push([item.sourceTop, item.height])
        }
        var key = JSON.stringify([subtitleCueSignature, area.x, area.y, area.width, area.height, keyRows])
        if (key === subtitlePreviewLayoutKey) { subtitlePreservePreviewLayout = false; return }
        // Only simultaneous cues receive reading offsets. A single cue always
        // returns to its exact user/export anchor, including intentional overflow.
        var offsets = [], occupied = [], needsPacking = false
        function fits(top, height) {
            if (top < area.y - .01 || top + height > area.y + area.height + .01) return false
            for (var k = 0; k < occupied.length; ++k)
                if (top < occupied[k].bottom + gap - .01 && top + height > occupied[k].top - gap + .01) return false
            return true
        }
        var preserve = subtitlePreservePreviewLayout && subtitlePreviewOffsets.length === rows.length
        if (preserve) {
            for (n = 0; n < rows.length; ++n) {
                var kept = rows[n].top + subtitlePreviewOffsets[n]
                if (!fits(kept, rows[n].height)) { preserve = false; break }
                occupied.push({top: kept, bottom: kept + rows[n].height})
            }
        }
        occupied = []
        for (n = 0; n < rows.length; ++n) {
            var row = rows[n], chosen = row.top
            if (rows.length > 1) {
                if (preserve) chosen += subtitlePreviewOffsets[n]
                else {
                    var candidates = [Math.max(area.y, Math.min(area.y + area.height - row.height, row.top))]
                    for (var j = 0; j < occupied.length; ++j) {
                        candidates.push(occupied[j].top - gap - row.height)
                        candidates.push(occupied[j].bottom + gap)
                    }
                    var distance = Infinity, found = false
                    for (j = 0; j < candidates.length; ++j) {
                        var candidate = candidates[j], d = Math.abs(candidate - row.top)
                        if (fits(candidate, row.height) && (d < distance || (d === distance && candidate < chosen))) {
                            chosen = candidate; distance = d; found = true
                        }
                    }
                    if (!found) {
                        needsPacking = true
                        // Establish a stable visual order first. The second pass
                        // below repairs fragmented space whenever all rows fit.
                        if (occupied.length) chosen = Math.min.apply(null, occupied.map(function(r) { return r.top })) - gap - row.height
                    }
                }
            }
            offsets.push(chosen - row.top)
            occupied.push({index: n, top: chosen, bottom: chosen + row.height})
        }
        var totalHeight = Math.max(0, rows.length - 1) * gap
        for (n = 0; n < rows.length; ++n) totalHeight += rows[n].height
        if (needsPacking && rows.length > 1 && totalHeight <= area.height) {
            // A short row at the anchor can divide ample space into two gaps
            // too small for a tall row. Pack the full group, keeping its visual
            // order, before considering the text genuinely too tall to fit.
            var order = occupied.slice().sort(function(a, b) { return a.top - b.top || a.index - b.index })
            var packedTop = Math.max(area.y, Math.min(area.y + area.height - totalHeight, order[0].top))
            for (n = 0; n < order.length; ++n) {
                var index = order[n].index
                offsets[index] = packedTop - rows[index].top
                packedTop += rows[index].height + gap
            }
        }
        subtitlePreviewOffsets = offsets
        subtitlePreviewLayoutKey = key
        subtitlePreservePreviewLayout = false
    }
    function formatTime(seconds) { var n = Math.max(0, Math.floor(seconds)); var h = Math.floor(n / 3600); var m = Math.floor(n / 60) % 60; var s = n % 60; function pad(v) { return (v < 10 ? "0" : "") + v } return (h ? pad(h) + ":" : "") + pad(m) + ":" + pad(s) }
    function syncMarkers() {
        if (!panel.visible) return
        var values = state.markers || []
        var signature = JSON.stringify(values)
        if (signature !== markersSignature) { markersSignature = signature; stableMarkers = values }
    }
    function syncSubtitles() {
        if (!panel.visible) return
        var cues = JSON.stringify(media.activeCueIds || [])
        // Repeated lyric text can have identical layout rows in two cues.
        // Identity, not only text/geometry, invalidates a grabbed preview.
        if (cues !== subtitleCueSignature) { cancelSubtitleDrag(); subtitleCueSignature = cues; subtitlePreviewOffsets = []; subtitlePreviewLayoutKey = "" }
        var values = media.subtitleRows || []
        var signature = JSON.stringify(values)
        // Keep the exact dragged pixels while the committed layout is built.
        // A different active cue, failure or source must never inherit them.
        if (subtitleCommitPending && (signature === "[]" || media.subtitleLayoutBuffered) && media.subtitleLayoutPending &&
                subtitleCommitCues === JSON.stringify(media.activeCueIds || []) && hasSubtitleStage) return
        var committedLayout = subtitleCommitPending && signature !== "[]"
        if (committedLayout) cancelSubtitleDrag(true)
        // Repeater replacement destroys the grabbed MouseArea without always
        // sending onCanceled. Never carry its uncommitted offset to a new cue.
        if (signature !== subtitleSignature) { cancelSubtitleDrag(committedLayout); subtitleSignature = signature; stableSubtitleRows = values }
        scheduleSubtitlePreviewLayout()
        if (typeof fallbackCaption !== "undefined" && fallbackCaption) fallbackCaption.update()
        if (typeof stage !== "undefined" && stage) stage.update()
    }
    onStateChanged: {
        var rs = ((state.view || {}).dragScopeMode) || ""
        if (rs && rs !== _syncedRemoteScope) {
            _syncedRemoteScope = rs
            dragScopeMode = rs
        }
        syncMarkers()
    }
    onMediaChanged: syncSubtitles()
    Component.onCompleted: { syncMarkers(); syncSubtitles() }
    implicitHeight: 430
    readonly property real minimumPanelHeight: 28 + (roiSetupHint.visible ? roiSetupHint.implicitHeight + 3 : 0) + (review ? 24 : Math.min(150, videoViewport.Layout.preferredHeight)) + controlContent.implicitHeight + 35
    ColumnLayout {
        id: previewContents
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8; anchors.topMargin: 4; spacing: 3
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 0
        RowLayout {
            id: previewHeader; objectName: "previewHeader"
            Layout.fillWidth: true
            Layout.minimumHeight: 28; Layout.preferredHeight: 28; Layout.maximumHeight: 28
            Label { objectName: "previewHeading"; textFormat: Text.PlainText; text: (panel.nonVideo ? "播放与定位" : "画面预览") + (panel.media.subtitleTextRoleLabel ? " · " + panel.media.subtitleTextRoleLabel : ""); font.pixelSize: 14; font.weight: Font.DemiBold; color: Theme.ink; Layout.minimumWidth: implicitWidth; Layout.fillWidth: !hiddenCueHint.visible }
            // Reuse the existing title line: a transient hint must neither
            // reserve empty control space nor resize the painted video.
            Label {
                id: hiddenCueHint; objectName: "hiddenCueHint"
                visible: (panel.media.hiddenCueCount || 0) > 0
                textFormat: Text.PlainText; text: visible ? panel.media.frameMessage || "" : ""
                color: Theme.amber; font.pixelSize: 10
                Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.preferredWidth: 0
                elide: Text.ElideRight; maximumLineCount: 1
                ToolTip.visible: hintHover.hovered && hiddenCueHint.visible; ToolTip.text: text
                HoverHandler { id: hintHover }
            }
            ActionButton {
                objectName: "previewDetachVideoBtn"
                text: "独立窗"
                compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                tip: "拆出可跨屏拖拽、自由缩放与置顶的独立悬浮视频预览窗（Ctrl+Shift+W）"
                onClicked: panel.cmd("view.setVideoDetached", {detached: true})
            }
            Md3SegmentedPill {
                id: previewDragScopePill
                objectName: "previewDragScopePill"
                compact: true
                readonly property bool scopeAvailable: panel.hasSubtitleStage && panel.settings.subtitlePreview !== false && !panel.roiSelecting
                opacity: scopeAvailable ? 1.0 : 0.0
                visible: opacity > 0.01
                enabled: scopeAvailable
                Behavior on opacity {
                    enabled: Theme.motionEnabled
                    NumberAnimation { duration: 140; easing.type: Easing.OutCubic }
                }
                currentId: panel.dragScopeMode === "single" ? "single" : "global"
                model: [
                    {id: "global", label: "全曲位置", tip: "在画面上拖动可调整全曲默认字幕位置（按住 Alt 拖动可临时单句微调）"},
                    {id: "single", label: "单句位置", tip: "在画面上拖动仅移动当前句 \\pos(x,y) 独立坐标（按住 Alt 可临时移动全曲）"}
                ]
                onSelected: value => {
                    panel._syncedRemoteScope = value
                    panel.dragScopeMode = value
                    panel.cmd("view.setDragScope", {scope: value})
                }
            }
            ActionButton {
                objectName: "quickResetCuePosBtn"
                visible: !!panel.selected.hasPositionOverride && !panel.state.candidateReadOnly
                text: "恢复跟随全曲"
                compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                tip: "清除本句独立 \\pos 坐标，回到全曲默认字幕位置"
                onClicked: panel.cmd("subtitle.resetCuePosition", {cueId: panel.selected.cueId})
            }
            ThemeDialog {
                id: regionSetup; objectName: "regionSetupDialog"; parent: Overlay.overlay; anchors.centerIn: parent; width: Math.min(380, parent.width - 24); modal: true; title: "设置字幕识别选区"
                standardButtons: Dialog.Cancel
                contentItem: ColumnLayout {
                    Label { text: "可自动检测硬字幕位置，也可直接在画面上手动框选。"; color: Theme.label; wrapMode: Text.Wrap; Layout.preferredWidth: 320 }
                    Flow {
                        Layout.fillWidth: true; spacing: 5
                        ActionButton { objectName: "autoRoiChoice"; text: "自动检测区域"; compact: true; onClicked: { regionSetup.close(); panel.cropVisible = true; panel.cmd("roi.auto") } }
                        ActionButton { objectName: "drawNewRegionChoice"; text: "＋ 手动框选"; compact: true; enabled: (panel.state.regionCards || []).length < 4; onClicked: { regionSetup.close(); panel.drawingNewRegion = true; panel.roiSelecting = true; panel.cropVisible = true } }
                        ActionButton { text: "清空选区"; compact: true; enabled: (panel.state.regionCards || []).length > 0; onClicked: { regionSetup.close(); panel.cmd("roi.multi", {action:"clear"}) } }
                        ActionButton { objectName: "manualRoiChoice"; text: "手动框选"; compact: true; visible: !panel.state.ocrMultiRegion || (panel.state.multiRois || []).length === 1; onClicked: { regionSetup.close(); panel.roiSelecting = true; panel.cropVisible = true } }
                        ActionButton { text: "管理选区…"; compact: true; onClicked: { regionSetup.close(); panel.cropVisible = true; panel.cmd("roi.multi") } }
                    }
                }
            }
        }
        Label {
            id: roiSetupHint; objectName: "roiSetupHint"
            visible: panel.showRoiTools && panel.ready && (!panel.state.roi || panel.roiSelecting)
            Layout.fillWidth: true
            textFormat: Text.PlainText; wrapMode: Text.Wrap
            text: panel.roiSelecting ? "请在画面上拖动鼠标框住硬字幕区域" : "尚未设置字幕选区。可自动检测硬字幕位置，也可直接在画面上手动框选。"
            color: Theme.lilacDark; font.pixelSize: 11
        }
        Item {
            visible: panel.ready && !panel.nonVideo
            Layout.fillHeight: true; Layout.preferredHeight: 0
        }
        Item {
            Layout.fillWidth: true; Layout.fillHeight: true
            Layout.maximumHeight: panel.ready && !panel.nonVideo ? Math.max(Layout.minimumHeight, Layout.preferredHeight) : Infinity
            Layout.preferredHeight: panel.ready && !panel.nonVideo && panel.media.width > 0 ? width * panel.media.height / panel.media.width + tagClearance : 150
            Layout.minimumHeight: panel.review ? 24 : Math.max(24, Math.min(150, Layout.preferredHeight))
            id: videoViewport; objectName: "videoViewport"
            clip: true
            readonly property bool showRegionTags: panel.showRoiTools && panel.cropVisible && ((panel.state.regionCards || []).length > 0 || panel.roiSelecting)
            readonly property int tagClearance: showRegionTags && (panel.state.regionCards || []).some(r => r.y * height < 21 && (r.y+r.height) * height > height-21) ? 22 : 0
            // Fit the complete picture, including intrinsic bars, at the center
            // of the available viewport. No cropping or bottom-only anchoring.
            Rectangle {
            id: stage
            objectName: "videoStage"
            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            height: panel.ready && !panel.nonVideo && panel.media.width > 0
                    ? Math.min(Math.max(1, parent.height - videoViewport.tagClearance), width * panel.media.height / panel.media.width) : parent.height
            color: "transparent"; radius: 0
            border.width: 0
            clip: !videoViewport.showRegionTags
            VideoOutput {
                id: video
                objectName: "videoPreview"
                anchors.fill: parent
                fillMode: VideoOutput.PreserveAspectFit
                property bool sinkReady: false
                function syncOutput() {
                    if (!sinkReady || !panel.controller) return
                    if (visible) panel.controller.attachVideoSink(video.videoSink)
                    else panel.controller.detachVideoSink(video.videoSink)
                }
                Component.onCompleted: { sinkReady = true; syncOutput() }
                onVisibleChanged: syncOutput()
                Component.onDestruction: {
                    sinkReady = false
                    if (panel.controller && panel.controller.detachVideoSink)
                        panel.controller.detachVideoSink(video.videoSink)
                }
            }
            FrameSurface {
                anchors.fill: video
                visible: panel.controller ? panel.controller.softwareRendering : false
                Component.onCompleted: panel.controller.attachFrameSurface(this)
            }

            Rectangle {
                objectName: "virtualSubtitleStage"
                visible: panel.ready && panel.media.mediaKind === "virtual"
                x: panel.stagePictureRect.x; y: panel.stagePictureRect.y
                width: panel.stagePictureRect.width; height: panel.stagePictureRect.height
                radius: panel.settings.playerRounded !== false ? 9 : 0; color: "#1B1626"
                Label {
                    anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 8
                    color: "#C3B4D4"; font.pixelSize: 10; text: "纯时间轴"
                }
            }
            AudioWaveStage {
                objectName: "audioWaveStage"
                bridge: panel.controller; audioMedia: panel.media
                visible: panel.ready && panel.media.mediaKind === "audio"
                rounded: panel.settings.playerRounded !== false
                x: panel.stagePictureRect.x; y: panel.stagePictureRect.y
                width: panel.stagePictureRect.width; height: panel.stagePictureRect.height
            }
            Canvas {
                id: cornerMask
                objectName: "videoRoundedCorners"
                // Canvas textures use integer sizes. Extend the paint surface
                // past fractional video edges so no uncovered square strip can
                // remain at the right/bottom edge at fractional Windows DPI.
                x: Math.floor(video.contentRect.x) - 1; y: Math.floor(video.contentRect.y) - 1
                width: Math.ceil(video.contentRect.x + video.contentRect.width - x) + 1
                height: Math.ceil(video.contentRect.y + video.contentRect.height - y) + 1
                readonly property rect pictureRect: Qt.rect(video.contentRect.x-x, video.contentRect.y-y, video.contentRect.width, video.contentRect.height)
                onPictureRectChanged: requestPaint()
                visible: !panel.nonVideo && panel.ready && panel.settings.playerRounded !== false && width > 24 && height > 24
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                onVisibleChanged: if (visible) requestPaint()
                onPaint: {
                    var c = getContext("2d"); c.reset(); c.fillStyle = Theme.canvas
                    var p = pictureRect, l = p.x, t = p.y, rr = l+p.width, b = t+p.height
                    var r = Math.min(12, p.width / 2, p.height / 2)
                    c.beginPath(); c.moveTo(l, t+r); c.quadraticCurveTo(l, t, l+r, t); c.lineTo(l+r, 0); c.lineTo(0, 0); c.lineTo(0, t+r); c.closePath(); c.fill()
                    c.beginPath(); c.moveTo(rr-r, t); c.quadraticCurveTo(rr, t, rr, t+r); c.lineTo(width, t+r); c.lineTo(width, 0); c.lineTo(rr-r, 0); c.closePath(); c.fill()
                    c.beginPath(); c.moveTo(l, b-r); c.quadraticCurveTo(l, b, l+r, b); c.lineTo(l+r, height); c.lineTo(0, height); c.lineTo(0, b-r); c.closePath(); c.fill()
                    c.beginPath(); c.moveTo(rr-r, b); c.quadraticCurveTo(rr, b, rr, b-r); c.lineTo(width, b-r); c.lineTo(width, height); c.lineTo(rr-r, height); c.closePath(); c.fill()
                }
            }
            Column {
                anchors.centerIn: parent; spacing: 8; visible: !panel.ready
                Rectangle {
                    width: 52; height: 52; radius: 15; color: Theme.lilacSoft; anchors.horizontalCenter: parent.horizontalCenter
                    Image { anchors.centerIn: parent; width: 25; height: 25; source: "../assets/icons/sub.svg" }
                }
                Label { textFormat: Text.PlainText; text: "让每一句歌词，落在正确的画面"; color: Theme.label; font.pixelSize: 13; anchors.horizontalCenter: parent.horizontalCenter }
                Label { textFormat: Text.PlainText; text: panel.media.status || "导入本地音视频即可开始 · 本地处理不上传"; color: Theme.muted; font.pixelSize: 11; anchors.horizontalCenter: parent.horizontalCenter }
            }
            OcrRegionOverlay {
                z: panel.roiSelecting ? 0 : 4
                x: video.contentRect.x; y: video.contentRect.y; width: video.contentRect.width; height: video.contentRect.height
                visible: panel.showRoiTools && panel.ready && panel.cropVisible && ((panel.state.regionCards || []).length > 0)
                editable: panel.showRoiTools && visible && !panel.roiSelecting && !panel.state.candidateReadOnly && !(panel.state.candidateTask || {}).running
                controller: panel.controller; regions: panel.state.regionCards || []
            }
            Rectangle {
                id: crop
                objectName: "roiOverlay"
                opacity: (panel.state.regionCards || []).length ? 0 : 1
                visible: panel.showRoiTools && panel.ready && panel.cropVisible && !!panel.state.roi && !panel.state.ocrMultiRegion
                property var roi: panel.state.roi || ({x: 0.1, y: 0.7, width: 0.8, height: 0.2})
                x: video.contentRect.x + roi.x * video.contentRect.width
                y: video.contentRect.y + roi.y * video.contentRect.height
                width: roi.width * video.contentRect.width; height: roi.height * video.contentRect.height
                color: "#108562C5"; radius: 4
                Canvas {
                    anchors.fill: parent
                    onWidthChanged: requestPaint()
                    onHeightChanged: requestPaint()
                    onPaint: {
                        var ctx = getContext("2d"); ctx.reset(); ctx.strokeStyle = "#C1A7F2"; ctx.lineWidth = 1; ctx.setLineDash([5, 4])
                        var r = Math.min(4, width / 2, height / 2)
                        ctx.beginPath(); ctx.moveTo(r, 0.5); ctx.lineTo(width - r, 0.5)
                        ctx.quadraticCurveTo(width - 0.5, 0.5, width - 0.5, r); ctx.lineTo(width - 0.5, height - r)
                        ctx.quadraticCurveTo(width - 0.5, height - 0.5, width - r, height - 0.5); ctx.lineTo(r, height - 0.5)
                        ctx.quadraticCurveTo(0.5, height - 0.5, 0.5, height - r); ctx.lineTo(0.5, r)
                        ctx.quadraticCurveTo(0.5, 0.5, r, 0.5); ctx.closePath(); ctx.stroke()
                    }
                }
                Rectangle { x: -1; y: -1; width: 11; height: 2; color: "#DECFFE" }
                Rectangle { x: -1; y: -1; width: 2; height: 11; color: "#DECFFE" }
                Rectangle { anchors.right: parent.right; anchors.bottom: parent.bottom; width: 11; height: 2; color: "#DECFFE" }
                Rectangle { anchors.right: parent.right; anchors.bottom: parent.bottom; width: 2; height: 11; color: "#DECFFE" }
                Badge { text: "OCR 选区"; y: -27; fill: "#EADFFB" }
            }
            MouseArea {
                id: roiSelector
                anchors.fill: parent
                visible: panel.showRoiTools && panel.roiSelecting && panel.ready
                cursorShape: Qt.CrossCursor
                property real startX: 0
                property real startY: 0
                property real endX: 0
                property real endY: 0
                function boundedX(x) { return Math.max(video.contentRect.x, Math.min(video.contentRect.x + video.contentRect.width, x)) }
                function boundedY(y) { return Math.max(video.contentRect.y, Math.min(video.contentRect.y + video.contentRect.height, y)) }
                onPressed: mouse => { startX = endX = boundedX(mouse.x); startY = endY = boundedY(mouse.y) }
                onPositionChanged: mouse => { if (pressed) { endX = boundedX(mouse.x); endY = boundedY(mouse.y) } }
                onReleased: {
                    if (Math.abs(endX - startX) > 3 && Math.abs(endY - startY) > 3) {
                        var x = (Math.min(startX,endX)-video.contentRect.x)/video.contentRect.width
                        var y = (Math.min(startY,endY)-video.contentRect.y)/video.contentRect.height
                        var w = Math.abs(endX-startX)/video.contentRect.width
                        var h = Math.abs(endY-startY)/video.contentRect.height
                        var rect = [x,y,Math.min(1,x+w),Math.min(1,y+h)]
                        var active = panel.state.multiRois || []
                        if (panel.drawingNewRegion) panel.cmd("roi.multi", {action:"add", box:rect})
                        else if (panel.state.ocrMultiRegion && active.length === 1) panel.cmd("roi.multi", {action:"geometry", id:active[0].id, box:rect})
                        else panel.cmd("roi.set", {x:x,y:y,width:w,height:h})
                        panel.roiSelecting = false
                    }
                }
                Rectangle { visible: roiSelector.pressed; x: Math.min(roiSelector.startX, roiSelector.endX); y: Math.min(roiSelector.startY, roiSelector.endY); width: Math.abs(roiSelector.endX - roiSelector.startX); height: Math.abs(roiSelector.endY - roiSelector.startY); color: "#268562C5"; border.color: "#DECFFE"; border.width: 2; radius: 3 }
                Badge { anchors.horizontalCenter: parent.horizontalCenter; y: 12; text: "在视频画面内拖动框选字幕区域" }
            }
            Rectangle {
                visible: false // Keep frame state available, but do not cover the picture.
                x: 10; y: 10; width: frameCaption.implicitWidth + 18; height: 24; radius: 6; color: "#B32D263B"
                Label { objectName: "presentedFrameCaption"; textFormat: Text.PlainText; id: frameCaption; anchors.centerIn: parent; text: "当前画面  F " + panel.frame + (panel.media.frameMessage ? " · " + panel.media.frameMessage : ""); color: "#EFE5FF"; font.pixelSize: 11 }
            }
            Label { textFormat: Text.PlainText;
                visible: false // Seeking remains active; only its visual status is hidden.
                anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12
                text: (panel.media.playPending ? "定位后播放 · " : "正在定位 ") + "F" + panel.media.requestedFrame; color: "#E8DDF8"; font.pixelSize: 10
            }
            AssSubtitleOverlay {
                id: assSubtitleOverlay
                objectName: "assSubtitleOverlay"
                x: panel.stagePictureRect.x + panel.subtitleDragX; y: panel.stagePictureRect.y + panel.subtitleDragY
                width: panel.stagePictureRect.width; height: panel.stagePictureRect.height
                readonly property string activeAssScript: panel.controller ? (panel.controller.previewAssText || "") : (panel.media.previewAssText || "")
                readonly property int srcRenderWidth: Math.max(1, panel.media.width || Math.round(width))
                readonly property int srcRenderHeight: Math.max(1, panel.media.height || Math.round(height))
                readonly property string qualityTier: String((panel.settings.previewQuality) || "auto")
                readonly property real hdRenderScale: qualityTier === "540p"
                    ? Math.min(1.0, Math.min(960.0 / srcRenderWidth, 540.0 / srcRenderHeight))
                    : (qualityTier === "720p"
                        ? Math.min(1.0, Math.min(1280.0 / srcRenderWidth, 720.0 / srcRenderHeight))
                        : Math.min(3840.0 / srcRenderWidth, Math.max(1.0, 1080.0 / srcRenderHeight)))
                readonly property bool scrubFast: !!panel.media.scrubbing
                readonly property real scrubScale: Math.min(1.0, Math.min(960.0 / srcRenderWidth, 540.0 / srcRenderHeight))
                visible: panel.visible && panel.hasSubtitleStage && panel.settings.subtitlePreview !== false && panel.settings.libassPreview !== false && !panel.media.subtitleLayoutError && available && !!activeAssScript && !(subtitleRepeater.count > 0 && panel.hiddenRepeaterLabels >= subtitleRepeater.count)
                enabled: visible
                renderWidth: Math.max(1, Math.round(srcRenderWidth * (scrubFast ? scrubScale : hdRenderScale)))
                renderHeight: Math.max(1, Math.round(srcRenderHeight * (scrubFast ? scrubScale : hdRenderScale)))
                scriptText: activeAssScript
                timestampMs: Math.max(0, Math.round((panel.media.positionSeconds || 0) * 1000))
            }
            Label { id: fallbackCaption; textFormat: Text.PlainText;
                // The stage can contain large letter/pillar boxes. During
                // asynchronous layout (or its error fallback), keep the text
                // on the actual picture just like the fully laid-out rows.
                x: panel.stagePictureRect.x + panel.stagePictureRect.width * (panel.fallbackStyle.x ?? .5) - width/2 + panel.subtitleDragX
                y: panel.stagePictureRect.y + panel.stagePictureRect.height * (panel.fallbackStyle.y ?? .9) - (panel.fallbackStyle.alignment === 8 ? 0 : implicitHeight) + panel.subtitleDragY
                width: panel.stagePictureRect.width * 0.87
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                text: panel.media.subtitleText || ""
                objectName: "subtitleFallback"
                visible: panel.hasSubtitleStage && panel.settings.subtitlePreview !== false && !!panel.media.subtitleText && panel.stableSubtitleRows.length === 0
                opacity: assSubtitleOverlay.visible ? 0 : 1
                color: "white"; style: Text.Outline; styleColor: "#29213A"
                font.family: panel.fallbackStyle.font || Theme.fontFamily
                font.pixelSize: Math.max(1, (panel.fallbackStyle.size || .044) * panel.stagePictureRect.height)
            }
            Repeater {
                id: subtitleRepeater
                model: panel.hasSubtitleStage && panel.settings.subtitlePreview !== false ? panel.stableSubtitleRows : []
                Label { textFormat: Text.PlainText;
                    required property var modelData
                    required property int index
                    objectName: "previewSubtitle_" + index
                    property bool _countedHidden: false
                    function _syncHiddenCount() {
                        var nowHidden = !visible
                        if (nowHidden !== _countedHidden) {
                            _countedHidden = nowHidden
                            panel.hiddenRepeaterLabels = Math.max(0, panel.hiddenRepeaterLabels + (nowHidden ? 1 : -1))
                        }
                    }
                    onVisibleChanged: _syncHiddenCount()
                    Component.onCompleted: _syncHiddenCount()
                    Component.onDestruction: if (_countedHidden) { _countedHidden = false; panel.hiddenRepeaterLabels = Math.max(0, panel.hiddenRepeaterLabels - 1) }
                    width: panel.stagePictureRect.width * 0.87
                    x: panel.stagePictureRect.x + (modelData.xNormalized ?? 0.5) * panel.stagePictureRect.width - width / 2 + panel.subtitleDragX
                    readonly property real sourceTop: panel.stagePictureRect.y + modelData.yNormalized * panel.stagePictureRect.height - (modelData.alignment === 2 ? implicitHeight : 0)
                    y: sourceTop + (panel.subtitlePreviewOffsets[index] || 0) + panel.subtitleDragY
                    onHeightChanged: panel.scheduleSubtitlePreviewLayout()
                    text: modelData.text || ""
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    opacity: assSubtitleOverlay.visible ? 0 : 1
                    color: modelData.color || "white"; style: Text.Outline; styleColor: "#29213A"
                    font.bold: modelData.bold === true
                    font.italic: modelData.italic === true
                    font.family: modelData.fontFamily || Theme.fontFamily
                    font.pixelSize: Math.max(1, modelData.fontSizeNormalized * panel.stagePictureRect.height)
                }
            }
            // A stationary receiver keeps pointer displacement independent of snapped text.
            MouseArea {
                id: subtitleDragArea
                // Retain accepted subtitle gestures inside the outer workspace Flickable.
                preventStealing: true
                anchors.fill: parent
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                enabled: panel.hasSubtitleStage && panel.settings.subtitlePreview !== false && !panel.roiSelecting && !panel.subtitleCommitPending && !panel.state.candidateReadOnly && !(panel.state.alignmentPreview || {}).active && panel.stagePictureRect.width > 0 && panel.stagePictureRect.height > 0
                hoverEnabled: true
                cursorShape: pressed || !!panel.singleDragCueId || hitInteractiveBox(mouseX, mouseY) !== null || hitRow(mouseX, mouseY) >= 0 ? Qt.SizeAllCursor : Qt.ArrowCursor
                property string contextCueId: ""
                MotionMenu {
                    id: subtitleContextMenu
                    objectName: "subtitleContextMenu"
                    ownerActive: panel.visible
                    MenuItem {
                        objectName: "dragScopeAutoAction"
                        text: "智能拖拽（默认）"
                        checkable: true; checked: panel.dragScopeMode === "auto"
                        onTriggered: { panel._syncedRemoteScope = "auto"; panel.dragScopeMode = "auto"; panel.cmd("view.setDragScope", {scope: "auto"}) }
                    }
                    MenuItem {
                        objectName: "dragScopeGlobalAction"
                        text: "始终拖动全曲统一位置"
                        checkable: true; checked: panel.dragScopeMode === "global"
                        onTriggered: { panel._syncedRemoteScope = "global"; panel.dragScopeMode = "global"; panel.cmd("view.setDragScope", {scope: "global"}) }
                    }
                    MenuItem {
                        objectName: "dragScopeSingleAction"
                        text: "始终仅拖动当前单句"
                        checkable: true; checked: panel.dragScopeMode === "single"
                        onTriggered: { panel._syncedRemoteScope = "single"; panel.dragScopeMode = "single"; panel.cmd("view.setDragScope", {scope: "single"}) }
                    }
                    MenuSeparator { }
                    MenuItem {
                        objectName: "resetCuePositionMenuAction"
                        text: "恢复本句跟随全曲位置"
                        enabled: !!(subtitleDragArea.contextCueId || panel.selected.cueId)
                        onTriggered: panel.cmd("subtitle.resetCuePosition", {cueId: subtitleDragArea.contextCueId || panel.selected.cueId})
                    }
                    MenuItem {
                        text: "字幕位置与排版…"
                        onTriggered: panel.cmd("settings.subtitleStyle")
                    }
                }
                function hitInteractiveBox(x, y) {
                    var list = panel.interactiveBoxes || []
                    var area = panel.stagePictureRect
                    for (var n = list.length - 1; n >= 0; --n) {
                        var b = list[n]
                        var bx = area.x + b.xNormalized * area.width
                        var by = area.y + b.yNormalized * area.height
                        var bw = Math.max(24, b.widthNormalized * area.width)
                        var bh = Math.max(20, b.heightNormalized * area.height)
                        if (x >= bx - 8 && x <= bx + bw + 8 && y >= by - 8 && y <= by + bh + 8) return b
                    }
                    return null
                }
                function hitRow(x, y) {
                    for (var n = subtitleRepeater.count - 1; n >= 0; --n) {
                        var row = subtitleRepeater.itemAt(n)
                        var w = Math.min(row.width, Math.max(24, row.implicitWidth))
                        if (x >= row.x + (row.width-w)/2 - 8 && x <= row.x + (row.width+w)/2 + 8 &&
                                y >= row.y - 8 && y <= row.y + row.height + 8) return n
                    }
                    if (subtitleRepeater.count === 0 && fallbackCaption.visible) {
                        var fw = Math.min(fallbackCaption.width, Math.max(24, fallbackCaption.implicitWidth))
                        var cx = fallbackCaption.x + fallbackCaption.width / 2
                        if (Math.abs(x - cx) <= fw / 2 + 8 && y >= fallbackCaption.y - 8 &&
                                y <= fallbackCaption.y + fallbackCaption.height + 8) return 0
                    }
                    return -1
                }
                objectName: "subtitleDragArea"
                property point startPoint: Qt.point(0,0)
                property point startCenter: Qt.point(0,0)
                property real startTop: 0
                property real startBottom: 0
                property int lockedAxis: 0
                onPressed: mouse => {
                    if (mouse.button === Qt.RightButton) {
                        var rbox = hitInteractiveBox(mouse.x, mouse.y)
                        if (!rbox && hitRow(mouse.x, mouse.y) < 0) { mouse.accepted = false; return }
                        contextCueId = rbox ? String(rbox.cueId || "") : String(panel.selected.cueId || "")
                        subtitleContextMenu.popup(mouse.x, mouse.y)
                        return
                    }
                    var rawHitBox = hitInteractiveBox(mouse.x, mouse.y)
                    var baseSingle = panel.useIndependentCueDrag
                    var useSingle = (mouse.modifiers & Qt.AltModifier) ? !baseSingle : baseSingle
                    var hitBox = (useSingle || (rawHitBox && rawHitBox.isSvg)) ? rawHitBox : null
                    if (hitBox) {
                        panel.cancelSubtitleDrag()
                        startPoint = Qt.point(mouse.x, mouse.y)
                        var area = panel.stagePictureRect
                        panel.singleDragCueId = String(hitBox.cueId || "")
                        panel.singleDragLabel = String(hitBox.label || "")
                        panel.singleDragAnchorX = (hitBox.anchorX !== undefined && hitBox.anchorX !== null && !isNaN(Number(hitBox.anchorX))) ? Number(hitBox.anchorX) : 960
                        panel.singleDragAnchorY = (hitBox.anchorY !== undefined && hitBox.anchorY !== null && !isNaN(Number(hitBox.anchorY))) ? Number(hitBox.anchorY) : 920
                        panel.singleDragBoxX = area.x + hitBox.xNormalized * area.width
                        panel.singleDragBoxY = area.y + hitBox.yNormalized * area.height
                        panel.singleDragBoxW = Math.max(24, hitBox.widthNormalized * area.width)
                        panel.singleDragBoxH = Math.max(20, hitBox.heightNormalized * area.height)
                        panel.singleDragDx = 0; panel.singleDragDy = 0
                        return
                    }
                    if (hitRow(mouse.x, mouse.y) < 0) { mouse.accepted = false; return }
                    startPoint = Qt.point(mouse.x, mouse.y)
                    panel.cancelSubtitleDrag(); lockedAxis = 0
                    var top = Infinity, bottom = -Infinity
                    for (var n = 0; n < subtitleRepeater.count; ++n) {
                        var row = subtitleRepeater.itemAt(n)
                        top = Math.min(top, row.y); bottom = Math.max(bottom, row.y + row.height)
                    }
                    var first = subtitleRepeater.count ? subtitleRepeater.itemAt(0) : fallbackCaption
                    if (!subtitleRepeater.count) { top = first.y; bottom = top + first.height }
                    startTop = top; startBottom = bottom
                    startCenter = Qt.point(first.x + first.width / 2, (top + bottom) / 2)
                    panel.subtitleDragging = true
                }
                onPositionChanged: mouse => {
                    if (pressed && panel.singleDragCueId) {
                        panel.singleDragDx = mouse.x - startPoint.x
                        panel.singleDragDy = mouse.y - startPoint.y
                        if (assSubtitleOverlay.visible && assSubtitleOverlay.setInteractiveDrag) {
                            var vw = Math.max(1, panel.media.width || 1920)
                            var vh = Math.max(1, panel.media.height || 1080)
                            var dxScript = (panel.singleDragDx / Math.max(1, panel.stagePictureRect.width)) * vw
                            var dyScript = (panel.singleDragDy / Math.max(1, panel.stagePictureRect.height)) * vh
                            assSubtitleOverlay.setInteractiveDrag(panel.singleDragAnchorX, panel.singleDragAnchorY, dxScript, dyScript, false, panel.singleDragLabel, panel.singleDragCueId)
                        }
                        return
                    }
                    if (!pressed || !panel.subtitleDragging) return
                    var pt = Qt.point(mouse.x, mouse.y)
                    var dx = pt.x - startPoint.x, dy = pt.y - startPoint.y
                    if (mouse.modifiers & Qt.ShiftModifier) {
                        if (!lockedAxis && Math.max(Math.abs(dx), Math.abs(dy)) >= 3) lockedAxis = Math.abs(dx) >= Math.abs(dy) ? 1 : 2
                        if (lockedAxis === 1) dy = 0
                        if (lockedAxis === 2) dx = 0
                    } else lockedAxis = 0
                    var cx = panel.stagePictureRect.x + panel.stagePictureRect.width / 2
                    var cy = panel.stagePictureRect.y + panel.stagePictureRect.height / 2
                    panel.subtitleSnapX = lockedAxis !== 2 && Math.abs(startCenter.x + dx - cx) <= (panel.subtitleSnapX ? 12 : 8)
                    panel.subtitleSnapY = lockedAxis !== 1 && Math.abs(startCenter.y + dy - cy) <= (panel.subtitleSnapY ? 12 : 8)
                    if (panel.subtitleSnapX) dx = cx - startCenter.x
                    if (panel.subtitleSnapY) dy = cy - startCenter.y
                    // Match the backend anchor limits during the gesture,
                    // so release cannot jump back from an out-of-range preview.
                    var ax = (panel.fallbackStyle.x ?? .5) * panel.stagePictureRect.width
                    var ay = (panel.fallbackStyle.y ?? .9) * panel.stagePictureRect.height
                    panel.subtitleDragX = Math.max(.05 * panel.stagePictureRect.width - ax, Math.min(.95 * panel.stagePictureRect.width - ax, dx))
                    var minY = .05 * panel.stagePictureRect.height - ay, maxY = .95 * panel.stagePictureRect.height - ay
                    // Keep the entire readable overlap group inside the picture.
                    if (subtitleRepeater.count > 1 && startBottom - startTop <= panel.stagePictureRect.height) {
                        minY = Math.max(minY, panel.stagePictureRect.y - startTop)
                        maxY = Math.min(maxY, panel.stagePictureRect.y + panel.stagePictureRect.height - startBottom)
                    }
                    panel.subtitleDragY = Math.max(minY, Math.min(maxY, dy))
                }
                onReleased: {
                    if (panel.singleDragCueId) {
                        var cid = panel.singleDragCueId
                        var vw = Math.max(1, panel.media.width || 1920)
                        var vh = Math.max(1, panel.media.height || 1080)
                        var vx = panel.singleDragAnchorX + (panel.singleDragDx / Math.max(1, panel.stagePictureRect.width)) * vw
                        var vy = panel.singleDragAnchorY + (panel.singleDragDy / Math.max(1, panel.stagePictureRect.height)) * vh
                        var movedEnough = Math.abs(panel.singleDragDx) > 2 || Math.abs(panel.singleDragDy) > 2
                        panel.cancelSubtitleDrag()
                        if (movedEnough) panel.cmd("subtitle.moveCue", {cueId: cid, x: vx, y: vy})
                        else panel.cmd("row.select", {id: cid})
                        return
                    }
                    var commit = panel.subtitleDragging
                    var dx = panel.subtitleDragX / panel.stagePictureRect.width, dy = panel.subtitleDragY / panel.stagePictureRect.height
                    panel.subtitleDragging = false; panel.subtitleSnapX = false; panel.subtitleSnapY = false
                    if (commit && (Math.abs(dx) > 0.001 || Math.abs(dy) > 0.001)) {
                        panel.subtitleCommitCues = JSON.stringify(panel.media.activeCueIds || [])
                        panel.subtitleCommitPending = true
                        panel.subtitlePreservePreviewLayout = true
                        if (!panel.cmd("subtitle.move", {dx: dx, dy: dy})) panel.cancelSubtitleDrag()
                    } else panel.cancelSubtitleDrag()
                }
                onCanceled: panel.cancelSubtitleDrag()
            }

            Rectangle {
                objectName: "singleCueDragOutline"
                visible: !!panel.singleDragCueId
                x: panel.singleDragBoxX + panel.singleDragDx
                y: panel.singleDragBoxY + panel.singleDragDy
                width: panel.singleDragBoxW
                height: panel.singleDragBoxH
                radius: 4
                color: "#229E7BE0"
                border.width: 1.5
                border.color: "#DECFFE"
            }

            Rectangle {
                objectName: "subtitleCenterGuideX"
                visible: panel.subtitleDragging && panel.subtitleSnapX
                x: panel.stagePictureRect.x + panel.stagePictureRect.width / 2 - width / 2
                y: panel.stagePictureRect.y; width: 1; height: panel.stagePictureRect.height; color: "#B5DECFFE"
            }
            Rectangle {
                objectName: "subtitleCenterGuideY"
                visible: panel.subtitleDragging && panel.subtitleSnapY
                x: panel.stagePictureRect.x; y: panel.stagePictureRect.y + panel.stagePictureRect.height / 2 - height / 2
                width: panel.stagePictureRect.width; height: 1; color: "#B5DECFFE"
            }
            Rectangle {
                objectName: "previewDragModeBadge"
                visible: panel.subtitleDragging || !!panel.singleDragCueId
                x: panel.stagePictureRect.x + 8
                y: panel.stagePictureRect.y + 8
                height: 22; radius: 6
                width: previewDragBadgeText.implicitWidth + 16
                color: "#CC241C35"
                border.width: 1; border.color: "#88C1A7F2"
                Label {
                    id: previewDragBadgeText
                    anchors.centerIn: parent
                    textFormat: Text.PlainText
                    font.pixelSize: 11; color: "#F2EBFF"
                    text: panel.singleDragCueId
                        ? ("正在调整：仅当前句独立位置 \\pos("
                            + Math.round(panel.singleDragAnchorX + (panel.singleDragDx / Math.max(1, panel.stagePictureRect.width)) * (panel.media.width || 1920))
                            + ", "
                            + Math.round(panel.singleDragAnchorY + (panel.singleDragDy / Math.max(1, panel.stagePictureRect.height)) * (panel.media.height || 1080)) + ")")
                        : "正在调整：全曲默认字幕位置（已单句定位的句子除外）"
                }
            }
            Badge {
                id: pendingLayout
                objectName: "subtitleLayoutPendingBadge"
                anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 8
                readonly property bool waiting: panel.hasSubtitleStage && !!panel.media.subtitleLayoutPending && panel.settings.subtitlePreview !== false
                property bool prolonged: false
                onWaitingChanged: if (!waiting) prolonged = false
                Timer {
                    interval: 400
                    running: pendingLayout.waiting && !pendingLayout.prolonged
                    onTriggered: pendingLayout.prolonged = true
                }
                visible: waiting && (!panel.media.subtitleLayoutBuffered || prolonged)
                text: "更新字幕预览…"
            }
            Row {
                anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 8; spacing: 3
                visible: panel.hasSubtitleStage && !panel.media.subtitleLayoutPending && !!panel.media.subtitleLayoutError && panel.settings.subtitlePreview !== false && panel.dismissedLayoutWarning !== panel.layoutWarningKey
                Badge { objectName: "subtitleLayoutErrorBadge"; text: panel.stableSubtitleRows.length ? "字幕超出画面 · 点击调整样式" : "字幕排版异常 · 点击调整样式"; ToolTip.visible: layoutWarningMouse.containsMouse && panel.windowActive; ToolTip.text: panel.media.subtitleLayoutError || ""; MouseArea { id: layoutWarningMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: panel.cmd("settings.subtitleStyle") } }
                ActionButton { objectName: "dismissSubtitleLayoutWarning"; text: "×"; compact: true; implicitWidth: 25; implicitHeight: 25; tip: "关闭本次样式提示"; Accessible.name: "关闭本次样式提示"; onClicked: panel.dismissedLayoutWarning = panel.layoutWarningKey }
            }
        }
        }
        Rectangle {
            id: playerControls
            objectName: "playerControls"
            Layout.fillWidth: true
            implicitHeight: controlContent.implicitHeight + 10 - 5 * panel.compression
            Layout.minimumHeight: implicitHeight
            Layout.maximumHeight: implicitHeight
            radius: 12
            color: "#F8F6FC"
            // Frosted tint, internal reflected light and a bright beveled rim.
            // The application window stays opaque; no platform blur is required.
            gradient: panel.settings.playerGlass !== false ? glassTint : null
            Gradient { id: glassTint; objectName: "playerGlassGradient"
                GradientStop { position: 0; color: "#F5F2FF" }
                GradientStop { position: 0.46; color: "#DDE4E0F5" }
                GradientStop { position: 1; color: "#F7EEF7" }
            }
            Rectangle { anchors.fill: parent; anchors.margins: 2; radius: 10; color: "transparent"; border.color: "#A8FFFFFF"; visible: panel.settings.playerGlass !== false }
            // No full-width white highlight: it read as a stray separator above playback.
            border.width: panel.settings.playerGlass !== false ? 1 : 0
            border.color: "#80FFFFFF"
            MouseArea {
                id: controlsResizeHandle; objectName: "playerControlsResizeHandle"
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                height: 8; z: 30; hoverEnabled: true; preventStealing: true
                cursorShape: Qt.SizeVerCursor
                property real pressY: 0
                property real pressHeight: 0
                onPressed: mouse => { pressY = mapToItem(null, mouse.x, mouse.y).y; pressHeight = panel.effectiveControlsExtraHeight; panel.controlsResizePreview = pressHeight }
                onPositionChanged: mouse => { if (pressed) panel.controlsResizePreview = Math.max(-52, Math.min(0, pressHeight + pressY - mapToItem(null, mouse.x, mouse.y).y)) }
                onReleased: { panel.controlsHeightEdited(panel.effectiveControlsExtraHeight); panel.controlsResizePreview = NaN }
                onCanceled: panel.controlsResizePreview = NaN
                onDoubleClicked: { panel.controlsResizePreview = NaN; panel.controlsHeightEdited(0) }
                ToolTip.visible: containsMouse && !pressed; ToolTip.text: "向下拖动可收紧控制栏以放大画面，双击恢复默认"; ToolTip.delay: 650
                Rectangle { anchors.centerIn: parent; width: 40; height: 3; radius: 1.5; color: Theme.lilac; opacity: parent.containsMouse || parent.pressed ? 1 : 0.7 }
            }
            ColumnLayout {
                id: controlContent
                anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 5
                anchors.bottomMargin: 5 - 3 * panel.compression
                height: implicitHeight; spacing: 1
        Item {
            id: transportSummary
            objectName: "transportSummary"
            Layout.fillWidth: true
            Layout.preferredHeight: (frameSummary.height + (2 - 1.5 * panel.compression)) + transportButtons.implicitHeight + (stacked ? Math.max(leftPlayerTools.implicitHeight, rightPlayerTools.implicitHeight) + 3 : 0)
            // Side tools never participate in the central transport's anchoring.
            // On narrow panes they use the next line instead of displacing it.
            readonly property bool stacked: width < transportButtons.width + leftPlayerTools.width + rightPlayerTools.width + 8
            readonly property real sideWidth: Math.max(0, width / 2 - 16)
            Item {
                id: frameSummary
                objectName: "frameSummary"
                anchors.left: parent.left; anchors.leftMargin: 10
                y: 0
                width: transportSummary.sideWidth
                height: Math.max(18, currentFrameLabel.implicitHeight, totalFrameLabel.implicitHeight)
                clip: true
                readonly property real numberWidth: Math.max(0, width - framePrefix.width - 4)
                Row {
                    anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter; spacing: 2
                    Label { id: framePrefix; textFormat: Text.PlainText; text: "F"; color: Theme.label; font.pixelSize: 11; anchors.baseline: currentFrameLabel.baseline }
                    Label {
                        id: currentFrameLabel; objectName: "currentFrameLabel"
                        textFormat: Text.PlainText; text: panel.frame.toLocaleString(Qt.locale(), "f", 0)
                        color: Theme.label; font.pixelSize: 14
                        width: Math.min(implicitWidth, frameSummary.numberWidth - Math.min(totalFrameLabel.implicitWidth, frameSummary.numberWidth * 0.4))
                        elide: Text.ElideRight
                    }
                    Label {
                        id: totalFrameLabel; objectName: "totalFrameLabel"
                        textFormat: Text.PlainText; text: "/ " + panel.total.toLocaleString(Qt.locale(), "f", 0)
                        color: Theme.label; font.pixelSize: 11
                        width: Math.min(implicitWidth, Math.max(0, frameSummary.numberWidth - currentFrameLabel.width))
                        anchors.baseline: currentFrameLabel.baseline; elide: Text.ElideRight
                    }
                }
            }
            Row {
                id: transportButtons; objectName: "transportButtons"
                readonly property real buttonWidth: Math.min(32 - 8 * panel.compression, Math.max(24, (parent.width - 8 * spacing) / 9))
                x: transportSummary.stacked ? (parent.width - width) / 2 : Math.max(leftPlayerTools.width + 4, Math.min((parent.width - width) / 2, parent.width - rightPlayerTools.width - width - 4))
                y: frameSummary.height + 2; spacing: 4 - 2 * panel.compression
            TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportButtons.buttonWidth; objectName: "transportPreviousCue"; glyph: "previous-cue"; tip: "上一句句首"; enabled: panel.ready && !!panel.previousCue.cueId && panel.previousCue.firstFrame > 0; windowActive: panel.windowActive; onClicked: panel.cmd("row.select", {id: panel.previousCue.cueId}) }
            TransportButton { implicitHeight: panel.playerButtonHeight; objectName: "transportCueFirst"; implicitWidth: transportButtons.buttonWidth; glyph: "prev"; tip: "跳到本句入点" + (panel.selected.firstFrame > 0 ? "（F" + panel.selected.firstFrame + "）" : ""); enabled: panel.ready && panel.selected.firstFrame > 0; windowActive: panel.windowActive; onClicked: panel.cmd("media.cueFirst") }
            TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportButtons.buttonWidth; glyph: "back-five"; tip: "后退 5 帧（长按连续）"; delta: -5; enabled: panel.ready; windowActive: panel.windowActive; onStep: delta => panel.cmd("media.step", {delta: delta}) }
            TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportButtons.buttonWidth; glyph: "step-back"; tip: "后退 1 帧（长按连续）"; delta: -1; enabled: panel.ready; windowActive: panel.windowActive; onStep: delta => panel.cmd("media.step", {delta: delta}) }
            TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportButtons.buttonWidth; objectName: "transportPlayPause"; glyph: (panel.media.playing || panel.media.playPending) ? "pause" : "play"; tip: panel.media.playPending ? "正在定位帧，再次点击取消播放" : "播放 / 暂停（Space）"; enabled: panel.ready; windowActive: panel.windowActive; onClicked: panel.cmd("media.play") }
            TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportButtons.buttonWidth; objectName: "transportForwardOne"; glyph: "step-forward"; tip: "前进 1 帧（长按连续）"; delta: 1; enabled: panel.ready; windowActive: panel.windowActive; onStep: delta => panel.cmd("media.step", {delta: delta}) }
            TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportButtons.buttonWidth; glyph: "forward-five"; tip: "前进 5 帧（长按连续）"; delta: 5; enabled: panel.ready; windowActive: panel.windowActive; onStep: delta => panel.cmd("media.step", {delta: delta}) }
            TransportButton { implicitHeight: panel.playerButtonHeight; objectName: "transportCueLast"; implicitWidth: transportButtons.buttonWidth; glyph: "next"; tip: "跳到本句出点" + (panel.selected.lastFrame > 0 ? "（F" + panel.selected.lastFrame + "）" : ""); enabled: panel.ready && panel.selected.lastFrame > 0; windowActive: panel.windowActive; onClicked: panel.cmd("media.cueLast") }
            TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportButtons.buttonWidth; objectName: "transportNextCue"; glyph: "next-cue"; tip: "下一句句首"; enabled: panel.ready && !!panel.nextCue.cueId && panel.nextCue.firstFrame > 0; windowActive: panel.windowActive; onClicked: panel.cmd("row.select", {id: panel.nextCue.cueId}) }
            }
            Label {
                objectName: "playbackTimeLabel"
                anchors.right: parent.right; anchors.rightMargin: 10
                y: 0
                width: transportSummary.sideWidth
                textFormat: Text.PlainText; text: panel.formatTime(panel.media.positionSeconds || 0) + " / " + panel.formatTime(panel.media.durationSeconds || 0)
                color: Theme.label; font.pixelSize: 11; horizontalAlignment: Text.AlignRight; elide: Text.ElideLeft
            }
            Row {
                id: leftPlayerTools; objectName: "playerToolRow"
                anchors.left: parent.left
                y: transportSummary.stacked ? transportButtons.y + transportButtons.height + 3 : transportButtons.y
                spacing: 2
                TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportSummary.width < 350 ? 28 : 32; objectName: "playCurrentCueButton"; glyph: "play-cue"; tip: "播放本句（前后各 5 帧）" + ((panel.state.shortcuts || {}).auditionHint || ""); visible: panel.review; enabled: panel.ready && !!panel.selected.cueId; onClicked: panel.cmd("media.playCue") }
                TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportSummary.width < 350 ? 28 : 32; objectName: "muteButton"; glyph: panel.media.muted ? "volume-muted" : "volume"; tip: panel.media.audioStatus === "无音轨" ? "无音轨" : panel.media.muted ? "取消静音" : "静音"; checkable: true; checked: panel.media.muted === true; enabled: panel.ready && panel.media.audioStatus !== "无音轨"; Accessible.description: panel.media.audioStatus || ""; onClicked: panel.cmd("media.mute", {value: checked}) }
                TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportSummary.width < 350 ? 28 : 32; objectName: "addMarkerButton"; glyph: "bookmark"; enabled: panel.ready; tip: "在当前帧添加标记点（M）· 拖至歌词字间可切分句子"; onClicked: panel.cmd("marker.add", {frame: panel.frame}) }
                ActionButton {
                    id: previewSpeedBtn
                    objectName: "previewPlaybackSpeedBtn"
                    implicitHeight: panel.playerButtonHeight
                    compact: true
                    padding: 4
                    horizontalPadding: 6
                    focusPolicy: Qt.NoFocus
                    enabled: panel.ready
                    text: Number(panel.playbackRate).toFixed(2).replace(/\.00$/, ".0").replace(/(\.\d)0$/, "$1") + "x"
                    emphasized: Math.abs(panel.playbackRate - 1.0) > 0.01
                    quiet: Math.abs(panel.playbackRate - 1.0) <= 0.01
                    tip: "播放倍速（慢速精修打轴 · 右键一键恢复 1.0x）"
                    onClicked: previewSpeedMenu.showMenu()
                    MouseArea {
                        anchors.fill: parent
                        acceptedButtons: Qt.RightButton
                        onClicked: panel.cmd("media.resetRate", {})
                    }
                    MotionMenu {
                        id: previewSpeedMenu
                        y: -implicitHeight - 4
                        ownerActive: panel.visible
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
                                checked: Math.abs(panel.playbackRate - modelData.rate) < 0.01
                                onTriggered: panel.cmd("media.setRate", {rate: modelData.rate})
                            }
                        }
                    }
                }
                ThemeDialog {
                    id: clearMarkersDialog; objectName: "clearMarkersDialog"
                    parent: Overlay.overlay; anchors.centerIn: parent; modal: true
                    title: "清空全部标记点？"; standardButtons: Dialog.Yes | Dialog.No
                    Label { text: "将清空所有时间轴标记点，不影响歌词内容（可撤销）。"; color: Theme.label }
                    onAccepted: panel.cmd("marker.clear")
                }
            }
            Row {
                id: rightPlayerTools; objectName: "playerRightTools"
                anchors.right: parent.right
                y: leftPlayerTools.y; spacing: 2
                readonly property bool foldTools: panel.compression > .6 && transportSummary.width < 600
                TransportButton {
                    visible: true; implicitWidth: 25; height: panel.playerButtonHeight
                    objectName: "morePlaybackTools"; glyph: "more"; tip: "更多播放工具"; onClicked: compactTools.showMenu()
                    MotionMenu {
                        id: compactTools
                        ownerActive: panel.visible
                        MenuItem { objectName: "clearMarkersButton"; text: "清空标记点…"; enabled: (panel.state.markers || []).length > 0; onTriggered: clearMarkersDialog.open() }
                        MenuItem { text: "字幕预览"; checkable: true; checked: panel.settings.subtitlePreview !== false; onTriggered: panel.cmd("settings.set", {key:"subtitlePreview", value:checked}) }
                        MenuItem { objectName: "libassPreviewMenuItem"; text: "libass 特效实时渲染"; checkable: true; checked: panel.settings.libassPreview !== false; onTriggered: panel.cmd("settings.set", {key:"libassPreview", value:checked}) }
                        MenuItem { objectName: "toggleDragScopeMenuItem"; text: panel.dragScopeMode === "single" ? "拖拽位置：当前仅单句（切换）" : (panel.dragScopeMode === "global" ? "拖拽位置：当前全曲统一（切换）" : "拖拽位置：智能自适应（切换）"); onTriggered: { var nextScope = panel.dragScopeMode === "auto" ? "single" : (panel.dragScopeMode === "single" ? "global" : "auto"); panel._syncedRemoteScope = nextScope; panel.dragScopeMode = nextScope; panel.cmd("view.setDragScope", {scope: nextScope}) } }
                        MenuItem { objectName: "detachVideoMenuItem"; text: "拆出独立悬浮视频窗（Ctrl+Shift+W）"; onTriggered: panel.cmd("view.setVideoDetached", {detached: true}) }
                        MenuItem { text: "字幕位置与排版"; enabled: !(panel.state.alignmentPreview || {}).active; onTriggered: panel.cmd("settings.subtitleStyle") }
                        MenuItem { visible: panel.showRoiTools; height: visible ? implicitHeight : 0; text: panel.roiSelecting ? "取消框选" : "设置选区"; enabled: panel.ready && !panel.nonVideo && !(panel.state.candidateTask || {}).running; onTriggered: { if (panel.roiSelecting) panel.roiSelecting = false; else panel.beginRoiSetup() } }
                        MenuItem { visible: panel.showRoiTools; height: visible ? implicitHeight : 0; text: "显示 OCR 选区"; enabled: !panel.nonVideo; checkable: true; checked: panel.cropVisible; onTriggered: panel.cropVisible = checked }
                    }
                }
                Check { objectName: "subtitlePreviewToggle"; text: "字幕预览"; visible: !rightPlayerTools.foldTools; height: panel.playerButtonHeight; checked: panel.settings.subtitlePreview !== false; font.pixelSize: 10; ToolTip.visible: hovered; ToolTip.text: panel.settings.libassPreview !== false ? "字幕实时预览（当前由 libass 渲染 ASS 特效）" : "字幕基础预览"; onToggled: panel.cmd("settings.set", {key: "subtitlePreview", value: checked}) }
                TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportSummary.width < 350 ? 28 : 32; objectName: "subtitleStyleButton"; visible: !rightPlayerTools.foldTools; glyph: "gear"; compact: true; tip: "字幕位置与排版"; Accessible.name: "字幕位置与排版"; enabled: !(panel.state.alignmentPreview || {}).active; onClicked: panel.cmd("settings.subtitleStyle") }
                TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportSummary.width < 350 ? 28 : 32; objectName: "selectRoiButton"; tip: panel.roiSelecting ? "取消框选" : (panel.state.roi ? "重新框选字幕区域" : "设置选区"); glyph: "roi-settings"; compact: true; visible: !rightPlayerTools.foldTools && panel.showRoiTools; enabled: panel.ready && !(panel.state.candidateTask || {}).running; checked: panel.roiSelecting; onClicked: { if (panel.roiSelecting) panel.roiSelecting = false; else panel.beginRoiSetup() } }
                TransportButton { implicitHeight: panel.playerButtonHeight; implicitWidth: transportSummary.width < 350 ? 28 : 32; objectName: "showRoiButton"; visible: !rightPlayerTools.foldTools && panel.showRoiTools; tip: "显示 OCR 选区"; glyph: "ocr-region"; compact: true; checkable: true; checked: panel.cropVisible; onClicked: panel.cropVisible = checked; motion: panel.settings.motion !== false }
            }
        }
        Item {
            id: seekRail
            objectName: "playerSeekRail"
            Layout.fillWidth: true; Layout.preferredHeight: panel.stableMarkers.length ? 40 : 18 - 4 * panel.compression
            property real shownFrame: seekMouse.dragging ? seekMouse.dragFrame : panel.media.playing && panel.controller && panel.controller.playbackCursor !== undefined ? panel.controller.playbackCursor : panel.media.playheadFrame !== undefined ? panel.media.playheadFrame : (panel.media.scrubbing ? panel.media.requestedFrame : panel.frame)
            property real ratio: panel.total > 1 ? (shownFrame - 1) / (panel.total - 1) : 0
            readonly property real axisLeft: 5
            readonly property real axisWidth: Math.max(1, width - 10)
            Rectangle { x: seekRail.axisLeft; anchors.bottom: parent.bottom; anchors.bottomMargin: 6.5; width: seekRail.axisWidth; height: 5; radius: 2.5; color: "#DFD7EE" }
            Rectangle { x: seekRail.axisLeft; anchors.bottom: parent.bottom; anchors.bottomMargin: 6.5; width: seekRail.axisWidth * seekRail.ratio; height: 5; radius: 2.5; color: "#8562C5" }
            Rectangle {
                objectName: "playerSelectedRange"
                visible: !!panel.selected.cueId && panel.total > 0 && panel.selected.firstFrame > 0 && panel.selected.lastFrame >= panel.selected.firstFrame
                x: seekRail.axisLeft + ((panel.selected.firstFrame || 1) - 1) / Math.max(1, panel.total - 1) * seekRail.axisWidth
                width: Math.max(2, Math.min(seekRail.axisWidth - (x - seekRail.axisLeft), ((panel.selected.lastFrame || 1) - (panel.selected.firstFrame || 1) + 1) / Math.max(1, panel.total - 1) * seekRail.axisWidth))
                height: 5; radius: 2.5; anchors.bottom: parent.bottom; anchors.bottomMargin: 6.5; color: "#458562C5"
            }
            MouseArea {
                id: seekMouse
                preventStealing: true
                objectName: "upperSeekMouse"
                anchors.fill: parent; enabled: panel.ready
                property bool dragging: false
                property int dragFrame: 1
                function frameAt(x) { return Math.max(1, Math.min(panel.total, 1 + Math.round((x - seekRail.axisLeft) / seekRail.axisWidth * (panel.total - 1)))) }
                function finish() { if (dragging) panel.cmd("media.scrubEnd", {frame: dragFrame}); dragging = false }
                onPressed: mouse => { dragging = true; dragFrame = frameAt(mouse.x); panel.cmd("media.scrubBegin", {frame: dragFrame}) }
                onPositionChanged: mouse => { if (dragging) { dragFrame = frameAt(mouse.x); panel.cmd("media.scrub", {frame: dragFrame}) } }
                onReleased: finish()
                onCanceled: finish()
            }
            Rectangle { objectName: "upperPlayheadThumb"; x: seekRail.axisLeft + seekRail.ratio * seekRail.axisWidth - width / 2; anchors.bottom: parent.bottom; anchors.bottomMargin: 3; width: 12; height: 12; radius: 6; color: "#FFFFFF"; border.color: "#6E4AB0"; border.width: 3 }
            Repeater {
                model: panel.stableMarkers
                Marker {
                    required property var modelData
                    frame: typeof modelData === "number" ? modelData : modelData.frame
                    markerId: typeof modelData === "number" ? "" : String(modelData.id || "")
                    x: seekRail.axisLeft + (frame - 1) / Math.max(1, panel.total - 1) * seekRail.axisWidth - width / 2
                    y: 0
                    onSeek: frame => panel.cmd("media.seek", {frame: frame})
                    onRemove: (id, frame) => panel.cmd("marker.remove", {id: id, frame: frame})
                }
            }
        }

            }
        }
        Item {
            visible: !panel.review && panel.ready && !panel.nonVideo
            Layout.fillHeight: true; Layout.preferredHeight: 0
        }
    }
}
