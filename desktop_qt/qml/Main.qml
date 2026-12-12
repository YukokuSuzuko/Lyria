import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: window
    objectName: "lyriaMainWindow"
    visible: false
    width: 1400; height: 940
    minimumWidth: 760; minimumHeight: 600
    title: "Lyria " + Qt.application.version + " · " + (startup ? "欢迎使用" : ((state.project || {}).name || "未命名工程")) + " — Lyria · Moonlit Lilac"
    color: Theme.canvas
    font.family: Theme.fontFamily
    font.pixelSize: 12
    // Tests/embedded hosts without the optional policy keep native decoration.
    readonly property var chrome: typeof windowChrome !== "undefined" ? windowChrome : null
    readonly property bool integratedTitlebar: !!chrome && chrome.enabled
    readonly property real resizeBorder: 0 // Resize hit regions overlay the flush opaque client edge.
    flags: Qt.Window | Qt.WindowTitleHint | Qt.WindowSystemMenuHint | Qt.WindowMinMaxButtonsHint | Qt.WindowCloseButtonHint | (integratedTitlebar ? Qt.FramelessWindowHint : 0)
    readonly property var state: bridge ? bridge.uiState || ({}) : ({})
    readonly property var media: bridge ? bridge.media || ({}) : ({})
    readonly property var project: state.project || ({})
    readonly property var current: state.selection ? state.selection.current || ({}) : ({})
    readonly property var task: state.task || ({})
    readonly property var capabilities: state.capabilities || ({})
    readonly property string stage: state.stage || "import"
    property int stageSlideDirection: 0
    property int _lastStageOrder: 0
    onStageChanged: {
        var orderMap = {"import": 0, "ocr": 0, "review": 1, "export": 2}
        var nextOrder = orderMap[stage] !== undefined ? orderMap[stage] : 0
        stageSlideDirection = nextOrder > _lastStageOrder ? 1 : (nextOrder < _lastStageOrder ? -1 : 0)
        _lastStageOrder = nextOrder
        releaseWorkspaceFocus()
        if (stage !== "review") fullWidthReview = false
    }
    readonly property bool narrow: width < 1040
    readonly property bool reviewWorkspace: !startup && workspace === "make" && stage === "review"
    readonly property var panelLayout: state.workspaceLayout || ({})
    readonly property bool videoDetached: !!((state.view || {}).videoDetached)
    readonly property bool previewShown: (!reviewWorkspace || panelLayout.previewVisible !== false) && !videoDetached
    property bool reviewTimecodes: false
    readonly property bool reviewShown: !reviewWorkspace || panelLayout.reviewVisible !== false
    readonly property bool audioShown: panelLayout.audioVisible !== false
    readonly property bool timelineShown: panelLayout.timelineVisible !== false
    readonly property bool writableReview: reviewWorkspace && !state.candidateReadOnly && !(state.alignmentPreview || {}).active
    readonly property var shortcutBindings: ((state.shortcuts || {}).bindings) || ({})
    function sc(actionId, fallbackSeq) {
        if (actionId in shortcutBindings) return String(shortcutBindings[actionId] || "")
        return String(fallbackSeq || "")
    }
    readonly property bool recordingShortcut: window.workspace === "settings" && !!settingsPageView && settingsPageView.recording === true
    function isTitleMenuOpen(m) {
        return !!m && ((m.visible && !m.closing) || m.reopenPending)
    }
    readonly property bool anyTitleMenuOpened: isTitleMenuOpen(fileMenu) || isTitleMenuOpen(editMenu) || isTitleMenuOpen(subtitleMenu) || isTitleMenuOpen(viewMenu) || isTitleMenuOpen(toolsMenu) || isTitleMenuOpen(settingsMenu) || isTitleMenuOpen(helpMenu)
    function switchOpenTitleMenu(targetMenu) {
        if (!targetMenu || isTitleMenuOpen(targetMenu)) return
        var menus = [fileMenu, editMenu, subtitleMenu, viewMenu, toolsMenu, settingsMenu, helpMenu]
        var active = false
        for (var i = 0; i < menus.length; i++) {
            var m = menus[i]
            if (m && m !== targetMenu && isTitleMenuOpen(m)) {
                m.reopenPending = false
                m.close()
                active = true
            }
        }
        if (active) targetMenu.showMenu()
    }
    readonly property bool karaokeTapReady: !window.startup
        && !window.textFocus
        && !commandPalette.visible
        && window.workspace === "make"
        && window.stage === "review"
        && !window.state.candidateReadOnly
        && !(window.state.alignmentPreview || {}).active
        && !!window.current.cueId
        && !window.current.locked
        && (window.fullWidthReview ? fullReview.karaokeActive : timeline.karaokeMode)
    function triggerKaraokeTap() {
        if (!karaokeTapReady) return
        if (!(window.current.karaokeUnits && window.current.karaokeUnits.length >= 2)) return
        window.cmd("karaoke.tapNextBoundary", {cueId: window.current.cueId})
    }
    readonly property int shownPanelCount: (previewShown ? 1 : 0) + (reviewShown ? 1 : 0) + (audioShown ? 1 : 0) + (timelineShown ? 1 : 0)
    function togglePanel(key, value) { var change = {}; change[key] = value; cmd("view.layout", change) }
    function resetLayout() {
        cmd("view.layout", {reset: true})
        mainSplit.previewFraction = 0.52; verticalSplit.topFraction = 0.58
        verticalSplit.timelineResized = false; timeline.collapsed = false
        previewPanel.SplitView.preferredWidth = mainSplit.width * 0.52
        previewPanel.SplitView.preferredHeight = 420
        verticalSplit.restoreTimelineHeightBinding()
    }
    readonly property bool textFocus: !!activeFocusItem && ("cursorPosition" in activeFocusItem)
    readonly property bool audioControlFocus: !!activeFocusItem && activeFocusItem.objectName === "audioPositionSlider"
    readonly property bool timelineEdgeFocus: !!activeFocusItem && activeFocusItem.objectName.indexOf("cueEdge_") === 0
    readonly property bool windowControlFocus: !!activeFocusItem && ["windowMinimize", "windowMaximize", "windowClose"].indexOf(activeFocusItem.objectName) !== -1
    function canDeleteCue() {
        if ((state.alignmentPreview || {}).active || state.candidateReadOnly) return false
        if (!active || workspace !== "make" || stage !== "review" || !current.cueId) return false
        var item = activeFocusItem
        while (item) {
            if (item.objectName.indexOf("fixedMarker_") === 0) return false
            if ("cursorPosition" in item || ("inputMethodComposing" in item && item.inputMethodComposing)) return false
            if (item === workspaceArea) return true
            item = item.parent
        }
        return false
    }
    readonly property bool startup: state.startupVisible === true
    property bool fullWidthReview: false
    onFullWidthReviewChanged: if (bridge) cmd("view.setFullWidth", {active: fullWidthReview})
    property string workspace: "make"
    property string previousWorkspace: "make"
    onWorkspaceChanged: {
        if (workspace !== "make") fullWidthReview = false
        releaseWorkspaceFocus()
        if (workspace !== "settings" && workspace !== "models") previousWorkspace = workspace
    }
    function releaseWorkspaceFocus() {
        if (!workspaceArea || !activeFocusItem) return
        var item = activeFocusItem
        while (item) {
            if (item === workspaceArea) { workspaceArea.forceActiveFocus(); return }
            item = item.parent
        }
    }
    function revealLyricCaret(editor) { /* Each editing panel owns its local viewport. */ }
    function reviewBrowseFocus() {
        if (timeline.interacting || timeline.keyboardEditing) return false
        if (startup || workspace !== "make" || stage !== "review" || !activeFocusItem) return false
        var item = activeFocusItem
        while (item) {
            if ("cursorPosition" in item || ("inputMethodComposing" in item && item.inputMethodComposing)) return false
            if (item === review || item === timeline || item.objectName === "fullWidthReviewWorkspace") return true
            item = item.parent
        }
        return false
    }
    property bool allowClose: false
    property bool _closingOrDestroyed: false
    Component.onDestruction: _closingOrDestroyed = true
    property string noticeText: ""
    property string noticeLevel: "info"
    onNoticeTextChanged: if (noticeText.length > 0) {
        toast.displayedText = noticeText
        toastTimer.restart()
        if (Theme.motionEnabled && toastOpacity.initialized) {
            toastOpacity.currentValue = 0.01
            toastOpacity.update()
            toastOffset.currentValue = 34
            toastOffset.update()
        }
    }
    Binding { target: Theme; property: "motionEnabled"; value: (window.state.settings || {}).motion !== false }
    readonly property bool motionEnabled: Theme.motionEnabled
    function updateWindowIme() {
        if (_closingOrDestroyed || allowClose || !visible) return
        var editing = false
        var item = window.activeFocusItem
        while (item) {
            if (("cursorPosition" in item && !item.readOnly) || ("inputMethodComposing" in item && item.inputMethodComposing)) {
                editing = true
                break
            }
            item = item.parent
        }
        if (bridge && bridge.syncImeEditingState)
            bridge.syncImeEditingState(!window.active || editing)
    }
    function cmd(name, payload) { return bridge.command(name, payload || {}) }
    function navigate(stage) { cmd("project.resume"); workspace = "make"; cmd("stage.set", {stage: stage}) }
    function showNotice(level, message) {
        if (!message) return
        noticeLevel = level; noticeText = message; toastTimer.restart()
    }
    Component.onCompleted: {
        if (chrome && chrome.prepareWindow) chrome.prepareWindow(window)
        visible = true
        if (chrome && chrome.applyWindowCorners) chrome.applyWindowCorners(window)
        if (bridge && bridge.registerImeWindow) bridge.registerImeWindow(window)
    }
    onVisibilityChanged: if (chrome && chrome.applyWindowCorners) chrome.applyWindowCorners(window)
    onClosing: close => {
        close.accepted = allowClose || bridge.requestClose()
        if (close.accepted) {
            _closingOrDestroyed = true
            detachedVideoWin.allowHardClose = true
            detachedVideoWin.activeOpen = false
            detachedVideoWin.close()
            if (bridge && bridge.unregisterImeWindow)
                bridge.unregisterImeWindow()
        }
    }
    Connections {
        target: bridge
        ignoreUnknownSignals: true
        function onNotice(level, message) { window.showNotice(level, message) }
        function onMessage(message) { window.showNotice("error", message) }
        function onCloseDialogRequested(details) { closeDialog.open() }
        function onQuitRequested() { window.allowClose = true; window.close() }
    }
    Connections {
        target: window.chrome
        function onFallbackTriggered(message) { window.showNotice("info", message) }
    }
    Shortcut { sequence: window.sc("saveProject", "Ctrl+S"); enabled: !!sequence && !window.recordingShortcut; onActivated: window.cmd("project.save") }
    Shortcut { sequence: window.sc("saveProjectAlt", ""); enabled: !!sequence && !window.recordingShortcut && !window.textFocus && !commandPalette.visible; onActivated: window.cmd("project.save") }
    Shortcut { sequence: window.sc("saveProjectAs", "Ctrl+Shift+S"); enabled: !!sequence && !window.recordingShortcut; onActivated: window.cmd("project.saveAs") }
    Shortcut { sequence: window.sc("openProject", "Ctrl+O"); enabled: !!sequence && !window.recordingShortcut; onActivated: window.cmd("project.open") }
    Shortcut { sequence: window.sc("undoAction", "Ctrl+Z"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus; onActivated: window.cmd("history.undo") }
    Shortcut { sequences: [StandardKey.Redo]; enabled: !window.recordingShortcut && !window.startup && !window.textFocus; onActivated: window.cmd("history.redo") }
    Shortcut { sequence: window.sc("redoAction", "Ctrl+Shift+Z"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus; onActivated: window.cmd("history.redo") }
    Shortcut { sequence: window.sc("playPause", "Space"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.windowControlFocus && !!window.media.ready; onActivated: window.cmd("media.play") }
    Shortcut { sequence: window.sc("playPauseAlt", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.play") }
    Shortcut { sequence: window.sc("pauseMedia", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.pause") }
    Shortcut { sequence: window.sc("stepPrevFrame", "Left"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.timelineEdgeFocus && !window.audioControlFocus && !!window.media.ready; onActivated: window.cmd("media.step", {delta: -1}) }
    Shortcut { sequence: window.sc("stepNextFrame", "Right"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.timelineEdgeFocus && !window.audioControlFocus && !!window.media.ready; onActivated: window.cmd("media.step", {delta: 1}) }
    Shortcut { sequence: window.sc("stepPrev5Frames", "Shift+Left"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.timelineEdgeFocus && !window.audioControlFocus && !!window.media.ready; onActivated: window.cmd("media.step", {delta: -5}) }
    Shortcut { sequence: window.sc("stepNext5Frames", "Shift+Right"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.timelineEdgeFocus && !window.audioControlFocus && !!window.media.ready; onActivated: window.cmd("media.step", {delta: 5}) }
    Shortcut { sequence: window.sc("stepPrev10Frames", "Ctrl+Shift+Left"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.step", {delta: -10}) }
    Shortcut { sequence: window.sc("stepNext10Frames", "Ctrl+Shift+Right"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.step", {delta: 10}) }
    Shortcut { sequence: window.sc("ctrlArrowLeft", "Ctrl+Left"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.step", {delta: -1}) }
    Shortcut { sequence: window.sc("ctrlArrowRight", "Ctrl+Right"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.step", {delta: 1}) }
    Shortcut { sequence: window.sc("jumpPrevBoundary", "Up"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.jumpBoundary", {direction: -1}) }
    Shortcut { sequence: window.sc("jumpNextBoundary", "Down"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.jumpBoundary", {direction: 1}) }
    Shortcut { sequence: window.sc("jumpCueIn", "Ctrl+1"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.cueFirst") }
    Shortcut { sequence: window.sc("jumpCueOut", "Ctrl+2"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.cueLast") }
    Shortcut { sequence: window.sc("speedDown", "Alt+-"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible; onActivated: window.cmd("media.stepRate", {delta: -1}) }
    Shortcut { sequence: window.sc("speedUp", "Alt+="); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible; onActivated: window.cmd("media.stepRate", {delta: 1}) }
    Shortcut { sequence: window.sc("speedReset", "Alt+Backspace"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible; onActivated: window.cmd("media.resetRate") }
    Shortcut { sequence: window.sc("auditionLine", "Shift+Space"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.playCue") }
    Shortcut { sequence: window.sc("auditionLineAlt", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.playCue") }
    Shortcut { sequence: window.sc("auditionBeforeIn", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.playBeforeIn") }
    Shortcut { sequence: window.sc("auditionAfterOut", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.playAfterOut") }
    Shortcut { sequence: window.sc("auditionBegin", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.playBegin") }
    Shortcut { sequence: window.sc("auditionEnd", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("media.playEnd") }
    Shortcut { sequence: window.sc("toggleFullWidth", "F4"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && window.workspace === "make" && window.stage === "review"; onActivated: window.fullWidthReview = !window.fullWidthReview }
    Shortcut { sequence: window.sc("toggleFullWidthTilde", "`"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.workspace === "make" && window.stage === "review"; onActivated: window.fullWidthReview = !window.fullWidthReview }
    Shortcut { sequence: window.sc("toggleDetachedVideo", "Ctrl+Shift+W"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && window.workspace === "make" && window.stage !== "export"; onActivated: window.cmd("view.setVideoDetached", {detached: !window.videoDetached}) }
    Shortcut { sequence: window.sc("revealSplitTarget", "Shift+F6"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && window.workspace === "make" && window.stage === "review"; onActivated: review.revealSplitTarget() }
    Shortcut { sequence: window.sc("toggleAssBar", "Ctrl+K"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && window.workspace === "make"; onActivated: assCommandBar.toggleBar() }
    Shortcut { sequence: window.sc("commandPalette", "Ctrl+P"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut; onActivated: commandPalette.togglePalette() }
    Shortcut { sequence: window.sc("openShortcutSettings", "Ctrl+Alt+K"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut; onActivated: window.workspace = "settings" }
    Shortcut { sequence: window.sc("editRowText", "F2"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.workspace === "make" && window.stage === "review"; onActivated: window.fullWidthReview ? fullReview.editSelectedRow() : review.editSelectedRow() }
    Shortcut { sequence: window.sc("addMarker", "M"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!window.media.ready; onActivated: window.cmd("marker.add", {frame: window.media.displayedFrame}) }
    Shortcut { sequence: window.sc("toolSelect", "V"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.workspace === "make" && window.stage === "review"; onActivated: timeline.selectTool("select") }
    Shortcut { sequence: window.sc("toolHand", "H"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.workspace === "make" && window.stage === "review"; onActivated: timeline.selectTool("hand") }
    Shortcut { sequence: window.sc("toolRazor", "C"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.workspace === "make" && window.stage === "review"; onActivated: timeline.selectTool("razor") }
    Shortcut { sequence: window.sc("toggleSnap", "S"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.workspace === "make" && window.stage === "review"; onActivated: timeline.snapEnabled = !timeline.snapEnabled }
    Shortcut { sequence: window.sc("manualMark", "D"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.workspace === "make" && window.stage === "review" && !!window.media.ready && !!(window.state.manualTiming || {}).enabled; onActivated: window.cmd("timeline.manualMark") }
    Shortcut { sequence: window.sc("karaokeTap", "B"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && window.karaokeTapReady; onActivated: window.triggerKaraokeTap() }
    Shortcut { sequence: window.sc("razorAtPlayhead", "Ctrl+Shift+D"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.writableReview && !!window.media.ready; onActivated: window.cmd("timeline.razorAtPlayhead") }
    Shortcut { sequence: window.sc("trimInToPlayhead", "Alt+["); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.state.candidateReadOnly && !(window.state.alignmentPreview || {}).active && !!window.current.cueId; onActivated: window.cmd("row.setCurrent", {edge: "first"}) }
    Shortcut { sequence: window.sc("trimOutToPlayhead", "Alt+]"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.state.candidateReadOnly && !(window.state.alignmentPreview || {}).active && !!window.current.cueId; onActivated: window.cmd("row.setCurrent", {edge: "last"}) }
    Shortcut { sequence: window.sc("setInAtVideo", "Ctrl+3"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.state.candidateReadOnly && !(window.state.alignmentPreview || {}).active && !!window.current.cueId; onActivated: window.cmd("row.setCurrent", {edge: "first"}) }
    Shortcut { sequence: window.sc("setOutAtVideo", "Ctrl+4"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.state.candidateReadOnly && !(window.state.alignmentPreview || {}).active && !!window.current.cueId; onActivated: window.cmd("row.setCurrent", {edge: "last"}) }
    Shortcut { sequence: window.sc("shiftInToPlayhead", "["); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.state.candidateReadOnly && !(window.state.alignmentPreview || {}).active && !!window.current.cueId; onActivated: window.cmd("row.shiftToPlayhead", {edge: "first"}) }
    Shortcut { sequence: window.sc("shiftOutToPlayhead", "]"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.state.candidateReadOnly && !(window.state.alignmentPreview || {}).active && !!window.current.cueId; onActivated: window.cmd("row.shiftToPlayhead", {edge: "last"}) }
    Shortcut { sequence: window.sc("leadInExtend", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.writableReview && !!window.current.cueId; onActivated: window.cmd("row.leadInOut", {edge: "in"}) }
    Shortcut { sequence: window.sc("leadOutExtend", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.writableReview && !!window.current.cueId; onActivated: window.cmd("row.leadInOut", {edge: "out"}) }
    Shortcut { sequence: window.sc("timelineZoomIn", "="); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.reviewWorkspace && window.timelineShown && timeline.total > 0; onActivated: timeline.zoom(1 / 1.5) }
    Shortcut { sequence: window.sc("timelineZoomOut", "-"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.reviewWorkspace && window.timelineShown && timeline.total > 0; onActivated: timeline.zoom(1.5) }
    Shortcut { sequence: window.sc("timelineFit", "\\"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.reviewWorkspace && window.timelineShown && timeline.total > 0; onActivated: timeline.fit() }
    Shortcut { sequence: window.sc("layerUp", "Ctrl+]"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.writableReview && !!window.current.cueId; onActivated: window.cmd("ass.adjustLayer", {delta: 1}) }
    Shortcut { sequence: window.sc("layerDown", "Ctrl+["); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && window.writableReview && !!window.current.cueId; onActivated: window.cmd("ass.adjustLayer", {delta: -1}) }
    Shortcut { sequence: window.sc("prevRow", "Alt+Up"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !!(window.state.selection || {}).previousVisible; onActivated: { var cue = window.state.selection.previousVisible; if (cue && cue.cueId) window.cmd("row.select", {id: cue.cueId}) } }
    Shortcut { sequence: window.sc("nextRow", "Alt+Down"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !!(window.state.selection || {}).nextVisible; onActivated: { var cue = window.state.selection.nextVisible; if (cue && cue.cueId) window.cmd("row.select", {id: cue.cueId}) } }
    Shortcut { sequence: window.sc("prevRowQuick", ""); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!(window.state.selection || {}).previousVisible; onActivated: { var cue = window.state.selection.previousVisible; if (cue && cue.cueId) window.cmd("row.select", {id: cue.cueId}) } }
    Shortcut { sequence: window.sc("nextRowQuick", ""); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !!(window.state.selection || {}).nextVisible; onActivated: { var cue = window.state.selection.nextVisible; if (cue && cue.cueId) window.cmd("row.select", {id: cue.cueId}) } }
    Shortcut { sequence: window.sc("confirmNext", "Ctrl+Return"); enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !window.state.candidateReadOnly && !(window.state.alignmentPreview || {}).active && !!window.current.cueId; onActivated: window.cmd("row.confirmNext", {id: window.current.cueId}) }
    Shortcut { sequence: window.sc("confirmNextQuick", ""); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && !window.textFocus && !commandPalette.visible && !window.state.candidateReadOnly && !(window.state.alignmentPreview || {}).active && !!window.current.cueId; onActivated: window.cmd("row.confirmNext", {id: window.current.cueId}) }
    Shortcut { sequence: window.sc("deleteSelected", "Delete"); autoRepeat: false; enabled: !!sequence && !window.recordingShortcut && !window.startup && window.canDeleteCue(); onActivated: window.cmd("row.deleteSelected", {ids: (window.state.multiSelectedIds || []).length ? window.state.multiSelectedIds : [window.current.cueId]}) }
    Shortcut { sequence: "Ctrl+A"; enabled: !window.recordingShortcut && window.reviewBrowseFocus(); onActivated: window.cmd("review.selectAll") }
    Shortcut { sequence: "Escape"; enabled: !window.recordingShortcut && window.reviewBrowseFocus(); onActivated: window.cmd("review.clearSelection") }
    Shortcut { sequence: "Escape"; autoRepeat: false; enabled: !window.recordingShortcut && (window.workspace === "models" || window.workspace === "settings") && !window.textFocus; onActivated: window.workspace = window.previousWorkspace }
    Shortcut { sequence: "Alt+0"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:0}) }
    Shortcut { sequence: "Alt+1"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:1}) }
    Shortcut { sequence: "Alt+2"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:2}) }
    Shortcut { sequence: "Alt+3"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:3}) }
    Shortcut { sequence: "Alt+4"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:4}) }
    Shortcut { sequence: "Alt+5"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:5}) }
    Shortcut { sequence: "Alt+6"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:6}) }
    Shortcut { sequence: "Alt+7"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:7}) }
    Shortcut { sequence: "Alt+8"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:8}) }
    Shortcut { sequence: "Alt+9"; autoRepeat: false; enabled: !window.recordingShortcut && window.reviewBrowseFocus() && !window.state.candidateReadOnly; onActivated: window.cmd("review.speakerShortcut", {number:9}) }
    ColumnLayout {
        anchors.fill: parent; anchors.margins: window.resizeBorder; spacing: 0
        Rectangle {
            objectName: "integratedTitlebarStrip"
            Layout.fillWidth: true; Layout.preferredHeight: 43
            color: Theme.paper
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.line }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: window.integratedTitlebar ? 12 : 20
                anchors.rightMargin: window.integratedTitlebar ? 6 : 20
                spacing: window.integratedTitlebar && window.width < 900 ? 5 : 8
                Item {
                    id: mainTitlebarDragZone
                    objectName: "mainTitlebarDragZone"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    DragHandler {
                        id: mainTitlebarDragHandler
                        target: null
                        enabled: window.integratedTitlebar && !window.anyTitleMenuOpened
                        acceptedButtons: Qt.LeftButton
                        dragThreshold: Qt.styleHints.startDragDistance
                        grabPermissions: PointerHandler.CanTakeOverFromItems | PointerHandler.CanTakeOverFromHandlersOfDifferentType
                        onActiveChanged: {
                            if (active && window.chrome) window.chrome.startMove(window)
                        }
                    }
                    RowLayout {
                        anchors.fill: parent
                        spacing: window.integratedTitlebar && window.width < 900 ? 5 : 8
                        Item {
                            id: leftTitleNavStrip
                            objectName: "leftTitleNavStrip"
                            Layout.fillHeight: true
                            implicitWidth: leftNavRow.implicitWidth
                            property var activeTarget: {
                                if (fileMenuAnchor.hovered) return fileMenuAnchor
                                if (editMenuAnchor.hovered) return editMenuAnchor
                                if (subtitleMenuAnchor.hovered) return subtitleMenuAnchor
                                if (viewMenuAnchor.hovered) return viewMenuAnchor
                                if (toolsMenuAnchor.hovered) return toolsMenuAnchor
                                if (settingsMenuAnchor.hovered) return settingsMenuAnchor
                                if (helpMenuAnchor.hovered) return helpMenuAnchor
                                if (window.isTitleMenuOpen(fileMenu)) return fileMenuAnchor
                                if (window.isTitleMenuOpen(editMenu)) return editMenuAnchor
                                if (window.isTitleMenuOpen(subtitleMenu)) return subtitleMenuAnchor
                                if (window.isTitleMenuOpen(viewMenu)) return viewMenuAnchor
                                if (window.isTitleMenuOpen(toolsMenu)) return toolsMenuAnchor
                                if (window.isTitleMenuOpen(settingsMenu)) return settingsMenuAnchor
                                if (window.isTitleMenuOpen(helpMenu)) return helpMenuAnchor
                                return null
                            }
                            property real glideX: 0
                            property real glideW: 0
                            property bool glideActive: false
                            onActiveTargetChanged: {
                                if (activeTarget) {
                                    leftGlideHold.stop()
                                    var pos = activeTarget.mapToItem(leftTitleNavStrip, 0, 0)
                                    var inset = window.width < 960 ? 5 : 8
                                    glideX = pos.x + inset
                                    glideW = Math.max(18, activeTarget.width - inset * 2)
                                    glideActive = true
                                } else {
                                    leftGlideHold.restart()
                                }
                            }
                            Timer {
                                id: leftGlideHold
                                interval: 180
                                onTriggered: if (!leftTitleNavStrip.activeTarget) leftTitleNavStrip.glideActive = false
                            }
                            RowLayout {
                                id: leftNavRow
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: window.integratedTitlebar && window.width < 900 ? 5 : 8
                                ActionButton {
                                    id: homeButton
                                    objectName: "homeButton"; text: window.width < 960 ? "Lyria" : "Lyria STUDIO"
                                    quiet: true; compact: true; underlineStyle: true; tip: "返回启动页"; implicitWidth: window.width < 960 ? 63 : 112
                                    Layout.alignment: Qt.AlignVCenter
                                    onClicked: { window.workspace = "make"; window.cmd("project.home") }
                                    contentItem: Row {
                                        spacing: 5
                                        Image {
                                            objectName: "lyriaTitlebarIcon"; width: 21; height: 21; source: "../assets/app/lyria.png"; sourceSize.width: 63; sourceSize.height: 63
                                            scale: homeButton.hovered && !homeButton.down ? 1.05 : 1.0
                                            Behavior on scale { enabled: Theme.motionEnabled; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                                        }
                                        Text {
                                            text: window.width < 960 ? "Lyria" : "Lyria STUDIO"
                                            anchors.verticalCenter: parent.verticalCenter
                                            color: (homeButton.hovered || homeButton.down) ? "#53348D" : Theme.ink
                                            font.pixelSize: 11; font.bold: true
                                            Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
                                        }
                                    }
                                }
                                Rectangle { width: 1; height: 16; color: Theme.line; Layout.leftMargin: 2; Layout.rightMargin: 2; Layout.alignment: Qt.AlignVCenter }
                                ActionButton { id: fileMenuAnchor; objectName: "fileMenuButton"; text: "文件"; quiet: true; compact: true; underlineStyle: true; checked: window.isTitleMenuOpen(fileMenu); implicitWidth: window.width < 960 ? 34 : 43; padding: window.width < 960 ? 3 : 6; Layout.alignment: Qt.AlignVCenter; onClicked: fileMenu.showMenu(); onHoveredChanged: if (hovered) window.switchOpenTitleMenu(fileMenu) }
                                ActionButton { id: editMenuAnchor; objectName: "editMenuButton"; text: "编辑"; quiet: true; compact: true; underlineStyle: true; checked: window.isTitleMenuOpen(editMenu); implicitWidth: window.width < 960 ? 34 : 43; padding: window.width < 960 ? 3 : 6; Layout.alignment: Qt.AlignVCenter; onClicked: editMenu.showMenu(); onHoveredChanged: if (hovered) window.switchOpenTitleMenu(editMenu) }
                                ActionButton { id: subtitleMenuAnchor; objectName: "subtitleMenuButton"; text: "字幕"; quiet: true; compact: true; underlineStyle: true; checked: window.isTitleMenuOpen(subtitleMenu); implicitWidth: window.width < 960 ? 34 : 43; padding: window.width < 960 ? 3 : 6; Layout.alignment: Qt.AlignVCenter; onClicked: subtitleMenu.showMenu(); onHoveredChanged: if (hovered) window.switchOpenTitleMenu(subtitleMenu) }
                                ActionButton { id: viewMenuAnchor; objectName: "viewMenuButton"; text: "视图"; quiet: true; compact: true; underlineStyle: true; checked: window.isTitleMenuOpen(viewMenu); implicitWidth: window.width < 960 ? 34 : 43; padding: window.width < 960 ? 3 : 6; Layout.alignment: Qt.AlignVCenter; onClicked: viewMenu.showMenu(); onHoveredChanged: if (hovered) window.switchOpenTitleMenu(viewMenu) }
                                ActionButton { id: toolsMenuAnchor; objectName: "toolsMenuButton"; text: "工具"; quiet: true; compact: true; underlineStyle: true; checked: window.isTitleMenuOpen(toolsMenu); implicitWidth: window.width < 960 ? 34 : 43; padding: window.width < 960 ? 3 : 6; Layout.alignment: Qt.AlignVCenter; onClicked: toolsMenu.showMenu(); onHoveredChanged: if (hovered) window.switchOpenTitleMenu(toolsMenu) }
                                ActionButton { id: settingsMenuAnchor; objectName: "settingsMenuButton"; text: "设置"; quiet: true; compact: true; underlineStyle: true; checked: window.isTitleMenuOpen(settingsMenu); implicitWidth: window.width < 960 ? 34 : 43; padding: window.width < 960 ? 3 : 6; Layout.alignment: Qt.AlignVCenter; onClicked: settingsMenu.showMenu(); onHoveredChanged: if (hovered) window.switchOpenTitleMenu(settingsMenu) }
                                ActionButton { id: helpMenuAnchor; objectName: "helpMenuButton"; text: "帮助"; quiet: true; compact: true; underlineStyle: true; checked: window.isTitleMenuOpen(helpMenu); implicitWidth: window.width < 960 ? 34 : 43; padding: window.width < 960 ? 3 : 6; Layout.alignment: Qt.AlignVCenter; onClicked: helpMenu.showMenu(); onHoveredChanged: if (hovered) window.switchOpenTitleMenu(helpMenu) }
                            }
                            Rectangle {
                                id: leftTitleUnderline
                                objectName: "leftTitleUnderline"
                                y: leftTitleNavStrip.height - 6
                                height: 2.2
                                radius: 1.1
                                color: "#6B46B8"
                                x: leftTitleNavStrip.glideX
                                width: leftTitleNavStrip.glideW
                                opacity: leftTitleNavStrip.glideActive ? 1.0 : 0.0
                                visible: opacity > 0.01
                                Behavior on x {
                                    enabled: Theme.motionEnabled && leftTitleNavStrip.glideActive
                                    SpringAnimation { spring: 4.8; damping: 0.34; epsilon: 0.25 }
                                }
                                Behavior on width {
                                    enabled: Theme.motionEnabled && leftTitleNavStrip.glideActive
                                    SpringAnimation { spring: 4.8; damping: 0.34; epsilon: 0.25 }
                                }
                                Behavior on opacity {
                                    enabled: Theme.motionEnabled
                                    NumberAnimation { duration: 140; easing.type: Easing.OutCubic }
                                }
                            }
                        }
                        TitlebarCaption {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            Layout.minimumWidth: window.integratedTitlebar ? 48 : 0
                            targetWindow: window; chrome: window.chrome
                            externalDragHandled: true
                        }
                        Item {
                            id: rightTitleActionStrip
                            objectName: "rightTitleActionStrip"
                            Layout.fillHeight: true
                            implicitWidth: rightActRow.implicitWidth
                            property var activeTarget: {
                                if (titleUndoButton.hovered && titleUndoButton.enabled) return titleUndoButton
                                if (titleRedoButton.hovered && titleRedoButton.enabled) return titleRedoButton
                                if (titleSaveButton.hovered && titleSaveButton.enabled) return titleSaveButton
                                return null
                            }
                            property real glideX: 0
                            property real glideW: 0
                            property bool glideActive: false
                            onActiveTargetChanged: {
                                if (activeTarget) {
                                    rightGlideHold.stop()
                                    var pos = activeTarget.mapToItem(rightTitleActionStrip, 0, 0)
                                    var inset = window.narrow ? 4 : 6
                                    glideX = pos.x + inset
                                    glideW = Math.max(16, activeTarget.width - inset * 2)
                                    glideActive = true
                                } else {
                                    rightGlideHold.restart()
                                }
                            }
                            Timer {
                                id: rightGlideHold
                                interval: 180
                                onTriggered: if (!rightTitleActionStrip.activeTarget) rightTitleActionStrip.glideActive = false
                            }
                            RowLayout {
                                id: rightActRow
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: window.integratedTitlebar && window.width < 900 ? 5 : 8
                                ActionButton { id: titleUndoButton; objectName: "titleUndoButton"; text: window.narrow ? "" : "撤销"; glyph: "undo"; compact: true; underlineStyle: true; enabled: (window.state.history || {}).canUndo === true; Layout.alignment: Qt.AlignVCenter; onClicked: window.cmd("history.undo"); tip: "撤销（Ctrl+Z）" }
                                ActionButton { id: titleRedoButton; objectName: "titleRedoButton"; text: window.narrow ? "" : "重做"; glyph: "redo"; compact: true; underlineStyle: true; enabled: (window.state.history || {}).canRedo === true; Layout.alignment: Qt.AlignVCenter; onClicked: window.cmd("history.redo"); tip: "重做（Ctrl+Shift+Z）" }
                                ActionButton { id: titleSaveButton; objectName: "titleSaveButton"; text: window.integratedTitlebar && window.width < 900 ? "保存" : "保存工程"; glyph: "save"; compact: true; underlineStyle: true; accentText: !!window.project.dirty; Layout.alignment: Qt.AlignVCenter; onClicked: window.cmd("project.save"); tip: "保存工程（Ctrl+S）" }
                            }
                            Rectangle {
                                id: rightTitleUnderline
                                objectName: "rightTitleUnderline"
                                y: rightTitleActionStrip.height - 6
                                height: 2.2
                                radius: 1.1
                                color: "#6B46B8"
                                x: rightTitleActionStrip.glideX
                                width: rightTitleActionStrip.glideW
                                opacity: rightTitleActionStrip.glideActive ? 1.0 : 0.0
                                visible: opacity > 0.01
                                Behavior on x {
                                    enabled: Theme.motionEnabled && rightTitleActionStrip.glideActive
                                    SpringAnimation { spring: 4.8; damping: 0.34; epsilon: 0.25 }
                                }
                                Behavior on width {
                                    enabled: Theme.motionEnabled && rightTitleActionStrip.glideActive
                                    SpringAnimation { spring: 4.8; damping: 0.34; epsilon: 0.25 }
                                }
                                Behavior on opacity {
                                    enabled: Theme.motionEnabled
                                    NumberAnimation { duration: 140; easing.type: Easing.OutCubic }
                                }
                            }
                        }
                        Label {
                            id: titleProjectSaveState
                            objectName: "titleProjectSaveState"
                            textFormat: Text.PlainText
                            text: window.project.dirty ? "●  未保存" : "●  已保存"
                            color: window.project.dirty ? Theme.amber : Theme.green
                            font.pixelSize: 10
                            visible: window.width > 1190 && (!!window.project.dirty || !!window.project.path)
                            Layout.leftMargin: 5
                        }
                    }
                }
                WindowControls { targetWindow: window; chrome: window.chrome; visible: window.integratedTitlebar }
            }
        }
        Item {
            id: projectHeaderContainer
            objectName: "projectHeader"
            visible: (!window.startup || window.workspace === "settings" || window.workspace === "models") && window.workspace !== "models"
            Layout.fillWidth: true; Layout.preferredHeight: 44
            DragHandler {
                id: projectHeaderDragHandler
                target: null
                enabled: window.integratedTitlebar && !window.anyTitleMenuOpened && !headerModeMenu.opened
                acceptedButtons: Qt.LeftButton
                dragThreshold: Qt.styleHints.startDragDistance
                grabPermissions: PointerHandler.CanTakeOverFromItems | PointerHandler.CanTakeOverFromHandlersOfDifferentType
                onActiveChanged: {
                    if (active && window.chrome) window.chrome.startMove(window)
                }
            }
            MouseArea {
                z: -1
                anchors.fill: parent
                enabled: window.integratedTitlebar && !window.anyTitleMenuOpened && !headerModeMenu.opened
                acceptedButtons: Qt.LeftButton
                onDoubleClicked: {
                    if (window.chrome && window.chrome.toggleMaximize(window)) return
                    if (window.visibility === Window.Maximized) window.showNormal()
                    else window.showMaximized()
                }
            }
            RowLayout {
                anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: 22; anchors.rightMargin: 22
                ColumnLayout {
                    Layout.maximumWidth: Math.max(0, parent.width - rightHeaderStrip.implicitWidth - 28); Layout.minimumWidth: 0; spacing: 0
                    RowLayout {
                        spacing: 8
                        Label { textFormat: Text.PlainText; text: window.project.name || "未命名工程"; font.pixelSize: 18; font.weight: Font.Bold; color: Theme.ink; elide: Text.ElideRight; Layout.minimumWidth: 0; Layout.maximumWidth: Math.min(240, Math.max(0, window.width - rightHeaderStrip.implicitWidth - 360)); Layout.fillWidth: true }
                        Md3SegmentedPill {
                            id: headerEntryModePill
                            objectName: "headerEntryModePill"
                            visible: window.workspace === "make" && !window.startup && window.width >= 1040 && window.stage !== "export"
                            compact: true
                            tone: (window.stage === "import" || window.stage === "ocr") ? "lilac" : "surface"
                            opacity: (window.stage === "import" || window.stage === "ocr" || headerPillHover.hovered) ? 1.0 : 0.78
                            HoverHandler { id: headerPillHover }
                            currentId: window.state.entryMode || "ocr"
                            model: [
                                {id: "audio", label: "AI 自动对轴", tip: "音频自动对轴与卡拉 OK 逐字生成"},
                                {id: "ocr", label: "画面 OCR", tip: "视频硬字幕提取与配对"},
                                {id: "edit", label: "手动模式", tip: "纯手动打轴、导入与压制"}
                            ]
                            onSelected: id => window.cmd("editor.start", {mode: id})
                        }
                        Button {
                            id: modeBadgeBtn
                            objectName: "entryModeBadge"
                            visible: window.workspace === "make" && !window.startup && (window.width < 1040 || window.stage === "export")
                            text: ({audio:"AI 自动对轴 ▾", ocr:"画面字幕 OCR ▾", edit:"手动模式 ▾", separate:"人声分离 ▾"})[window.state.entryMode || "ocr"] || "手动模式 ▾"
                            implicitHeight: 22
                            padding: 2
                            horizontalPadding: 6
                            hoverEnabled: true
                            focusPolicy: Qt.NoFocus
                            Accessible.name: text
                            ToolTip.visible: hovered && visible && !down && !!window.active
                            ToolTip.text: "切换当前工作模式"
                            ToolTip.delay: 650
                            background: Rectangle {
                                radius: 6
                                color: modeBadgeBtn.down ? "#E7DFF6" : (modeBadgeBtn.hovered || headerModeMenu.opened ? "#EFEAF8" : "transparent")
                                border.width: 0
                            }
                            contentItem: Label {
                                text: modeBadgeBtn.text
                                textFormat: Text.PlainText
                                font.family: Theme.fontFamily
                                font.pixelSize: 11
                                font.weight: Font.Medium
                                color: modeBadgeBtn.hovered || headerModeMenu.opened ? "#5E3B9E" : Theme.label
                                verticalAlignment: Text.AlignVCenter
                            }
                            onClicked: headerModeMenu.showMenu()
                            MotionMenu {
                                id: headerModeMenu
                                objectName: "headerEntryModeMenu"
                                y: modeBadgeBtn.height + 4
                                ownerActive: window.active && modeBadgeBtn.visible
                                background: Rectangle {
                                    implicitWidth: 156
                                    radius: 10
                                    color: Theme.paper
                                    border.color: Theme.line
                                }
                                component ModeOption: MenuItem {
                                    id: opt
                                    required property string modeKey
                                    required property string titleText
                                    readonly property bool activeMode: (window.state.entryMode || "ocr") === modeKey
                                    text: titleText
                                    checkable: false
                                    background: Rectangle {
                                        radius: 6
                                        color: opt.activeMode ? "#F1EAFE" : (opt.highlighted ? "#F6F3FC" : "transparent")
                                    }
                                    contentItem: RowLayout {
                                        spacing: 8
                                        Label {
                                            Layout.fillWidth: true
                                            text: opt.titleText
                                            textFormat: Text.PlainText
                                            font.family: Theme.fontFamily; font.pixelSize: 12
                                            font.weight: opt.activeMode ? Font.DemiBold : Font.Normal
                                            color: opt.activeMode ? "#5E3B9E" : Theme.ink
                                        }
                                        Label {
                                            visible: opt.activeMode
                                            text: "当前"
                                            textFormat: Text.PlainText
                                            font.pixelSize: 10
                                            color: "#6E4AB0"
                                        }
                                    }
                                    onTriggered: window.cmd("editor.start", {mode: modeKey})
                                }
                                ModeOption { objectName: "headerModeAudio"; modeKey: "audio"; titleText: "AI 自动对轴" }
                                ModeOption { objectName: "headerModeOcr"; modeKey: "ocr"; titleText: "画面字幕 OCR" }
                                ModeOption { objectName: "headerModeEdit"; modeKey: "edit"; titleText: "手动模式" }
                            }
                        }
                        Label { textFormat: Text.PlainText; text: (window.state.rowCount || 0) + " 条歌词" + (window.media.fpsLabel ? "  ·  " + window.media.fpsLabel : ""); color: Theme.label; font.pixelSize: 11; visible: window.width > 1280 }
                    }
                }
                Item { Layout.fillWidth: true }
                Rectangle {
                    id: workspaceSwitch; objectName: "workspaceSwitch"; visible: false
                    Layout.preferredWidth: switchRow.implicitWidth + 8; Layout.preferredHeight: 38; radius: 10; color: "#EDE9F5"; border.color: "#E5DFEF"
                    Rectangle {
                        id: switchHighlight
                        objectName: "workspaceSwitchHighlight"
                        visible: window.workspace !== "settings"
                        x: switchX.value
                        MotionNumber { id: switchX; targetValue: switchRow.x + (window.workspace === "qc" ? qcTab.x : makeTab.x); duration: 180 }
                        y: switchRow.y; width: switchWidth.value
                        MotionNumber { id: switchWidth; targetValue: window.workspace === "qc" ? qcTab.width : makeTab.width; duration: 180 }
                        height: makeTab.height; radius: 7; color: "white"
                    }
                    Row {
                        id: switchRow; anchors.centerIn: parent; spacing: 3
                        ActionButton { id: makeTab; objectName: "makeWorkspaceButton"; text: "字幕制作"; glyph: "sub"; compact: true; checked: window.workspace === "make"; background: Rectangle { color: "transparent" } onClicked: window.workspace = "make" }
                        ActionButton { id: qcTab; objectName: "qcWorkspaceButton"; visible: false; text: "成片质检"; glyph: "qc"; compact: true; checked: window.workspace === "qc"; background: Rectangle { color: "transparent" } onClicked: window.workspace = "qc" }
                        ActionButton { objectName: "settingsWorkspaceButton"; glyph: "settings"; compact: true; checked: window.workspace === "settings"; tip: "设置"; onClicked: window.workspace = window.workspace === "settings" ? window.previousWorkspace : "settings" }
                    }
                }
            }
            Row {
                id: rightHeaderStrip
                objectName: "rightHeaderStrip"
                visible: window.workspace === "make"
                anchors.right: parent.right; anchors.rightMargin: 22
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                ActionButton {
                    id: headerDockVideoBackBtn
                    objectName: "headerDockVideoBackBtn"
                    visible: !window.startup && window.videoDetached && window.stage !== "export"
                    text: "归位视频窗"
                    compact: true
                    implicitHeight: 32
                    emphasized: true
                    focusPolicy: Qt.NoFocus
                    anchors.verticalCenter: parent.verticalCenter
                    tip: "关闭独立悬浮视频窗并将画面与播放控件嵌回主窗口（Ctrl+Shift+W）"
                    onClicked: window.cmd("view.setVideoDetached", {detached: false})
                }
                ActionButton {
                    id: headerFullWidthToggleBtn
                    objectName: "reviewToggleFullWidthBtn"
                    visible: !window.startup && window.stage === "review"
                    text: window.fullWidthReview ? "返回四窗" : "全宽特效"
                    compact: true
                    implicitHeight: 32
                    implicitWidth: 82
                    emphasized: window.fullWidthReview
                    focusPolicy: Qt.NoFocus
                    anchors.verticalCenter: parent.verticalCenter
                    tip: window.fullWidthReview ? "返回四窗打轴视图（F4）" : "切换全宽特效与卡拉 OK 工作台（F4）"
                    onClicked: window.fullWidthReview = !window.fullWidthReview
                }
                Rectangle {
                    id: workflowStageBar
                    objectName: "workflowStageBar"
                    width: steps.implicitWidth + 14; height: 36; radius: 10; color: Theme.paper; border.color: Theme.line
                    readonly property int activeStageOrder: window.stage === "export" ? 2 : (window.stage === "review" ? 1 : 0)
                    readonly property Item activeStepTarget: activeStageOrder < 2 ? stepRepeater.itemAt(activeStageOrder) : null
                    property bool pillReady: false
                    Component.onCompleted: Qt.callLater(function() { pillReady = true })
                    // Sliding highlight pill across Import <-> Review (export button stays distinct primary)
                    Rectangle {
                        id: stageBarSlider
                        objectName: "workflowStageSlider"
                        visible: parent.activeStepTarget !== null
                        x: parent.activeStepTarget ? (steps.x + parent.activeStepTarget.x) : 6
                        width: parent.activeStepTarget ? parent.activeStepTarget.width : 0
                        y: parent.activeStepTarget ? (steps.y + parent.activeStepTarget.y) : 4
                        height: parent.activeStepTarget ? parent.activeStepTarget.height : 26
                        radius: 8
                        color: "#EFE9FC"
                        border.width: 1; border.color: "#D3C2F3"
                        Behavior on x {
                            enabled: Theme.motionEnabled && workflowStageBar.pillReady
                            SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
                        }
                        Behavior on width {
                            enabled: Theme.motionEnabled && workflowStageBar.pillReady
                            SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
                        }
                    }
                    Rectangle {
                        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
                        anchors.leftMargin: 9; anchors.rightMargin: 9; anchors.bottomMargin: 2
                        height: 2; radius: 1; color: "#EEE8F7"; visible: (window.state.rowCount || 0) > 0
                        Rectangle { id: progressFill; objectName: "confirmationProgressFill"; height: parent.height; radius: 1; color: Theme.lilac; width: progressMotion.value; MotionNumber { id: progressMotion; targetValue: progressFill.parent.width * Math.min(1, (window.state.confirmedCount || 0) / Math.max(1, window.state.rowCount || 0)); duration: 220 } }
                    }
                    Row {
                        id: steps; anchors.centerIn: parent; spacing: 3
                        Repeater {
                            id: stepRepeater
                            model: [{key: "import", title: (window.state.entryMode === "audio" ? "导入 / AI 对轴" : (window.state.entryMode === "edit" ? "素材导入" : "导入 / 画面识别")), number: 1}, {key: "review", title: window.state.entryMode === "edit" ? "歌词编辑" : "逐句核对", number: 2}]
                            StepButton { required property var modelData; objectName: "stageButton_" + modelData.key; text: modelData.title; stepNumber: modelData.number; completed: (window.state.stageCompletion || {})[modelData.key] === true || (modelData.key === "review" && window.stage === "export"); checked: window.stage === modelData.key || (modelData.key === "import" && window.stage === "ocr"); onClicked: window.navigate(modelData.key) }
                        }
                        Rectangle { width: 1; height: 16; color: Theme.line; anchors.verticalCenter: parent.verticalCenter }
                        Label { textFormat: Text.PlainText; text: "已确认 " + (window.state.confirmedCount || 0) + "/" + (window.state.rowCount || 0); color: Theme.label; font.pixelSize: 10; anchors.verticalCenter: parent.verticalCenter; leftPadding: 5; rightPadding: 5 }
                        ActionButton { id: exportStageButton; objectName: "exportStageButton"; primary: true; text: "导出 / 压制"; compact: true; focusPolicy: Qt.NoFocus; checked: window.stage === "export"; onClicked: window.navigate("export") }
                    }
                }
            }
        }
        Item {
            id: workspaceArea
            objectName: "workspaceArea"
            Layout.fillWidth: true; Layout.fillHeight: true
            Layout.leftMargin: window.narrow ? 14 : 22; Layout.rightMargin: window.narrow ? 14 : 22; Layout.bottomMargin: 12
            StartupPage {
                anchors.fill: parent; visible: window.startup && window.workspace === "make"; active: visible
                controller: bridge; state: window.state
                onQcRequested: window.workspace = "qc"
                onModelsRequested: { window.cmd("models.rescan"); window.workspace = "models" }
            }
            MotionSurface {
                objectName: "makeWorkspaceMotion"
                anchors.fill: parent
                active: !window.fullWidthReview && !window.startup && window.workspace === "make" && window.stage !== "export"
                pageKey: window.stage
                slideDirection: 0
            Item {
                id: makeScroll
                objectName: "makeScroll"
                anchors.fill: parent
                readonly property real availableWidth: width
                readonly property real availableHeight: height
                clip: true
                Row {
                    id: compactPlayer; objectName: "audioOnlyPlayback"; visible: window.reviewWorkspace && !window.previewShown && !window.videoDetached
                    height: 30; spacing: 6; anchors.horizontalCenter: parent.horizontalCenter
                    TransportButton { glyph: "previous-cue"; tip: "上一句"; onClicked: window.cmd("row.select", {id: ((window.state.selection || {}).previousTimed || {}).cueId}); enabled: !!((window.state.selection || {}).previousTimed || {}).cueId }
                    TransportButton { glyph: window.media.playing ? "pause":"play"; tip: "播放 / 暂停"; onClicked: window.cmd("media.play"); enabled: !!window.media.ready }
                    TransportButton { glyph: "play-cue"; tip: "试听本句" + ((window.state.shortcuts || {}).auditionHint || ""); onClicked: window.cmd("media.playCue"); enabled: !!window.media.ready }
                    Label { text: "F " + (window.media.displayedFrame || 0) + " / " + (window.media.totalFrames || 0); height: parent.height; verticalAlignment: Text.AlignVCenter; color: Theme.label }
                }
                Item {
                    id: makeContent
                    width: makeScroll.availableWidth
                    y: compactPlayer.visible ? compactPlayer.height + 4 : 0
                    height: makeScroll.height - y
                    SplitView {
                        id: verticalSplit
                        objectName: "verticalSplit"
                        property real topFraction: (window.state.workspaceLayout || {}).topFraction || 0.58
                        property bool timelineResized: false
                        onHeightChanged: if (timeline) timeline.workspaceAudioHeight = -1
                        anchors.fill: parent; orientation: Qt.Vertical
                        // Keep row-mode/header/window changes declarative. Assigning a
                        // number from onHeightChanged severed this binding and left a
                        // stale preference (visible as a 6px fold/unfold height jump).
                        readonly property real requestedTimelineHeight: timeline.collapsed ? timeline.implicitHeight :
                            Math.max(timeline.minimumExpandedHeight, Math.round(height * (1-topFraction)))
                        function restoreTimelineHeightBinding() {
                            timeline.SplitView.preferredHeight = Qt.binding(function() { return verticalSplit.requestedTimelineHeight })
                        }
                        onResizingChanged: {
                            if (resizing) { timelineResized = true; timeline.holdAudioHeightForWorkspaceResize() }
                            else {
                                if (timeline.visible && height > 0) { topFraction = (mainSplit.height + 8) / height; window.cmd("view.layout", {topFraction: topFraction}) }
                                restoreTimelineHeightBinding()
                            }
                        }
                        // Native boundary belongs to the fixed outer split, above the audio/timeline region.
                        handle: Rectangle {
                            objectName: "timelineSplitHandle"; implicitHeight: 8; color: Theme.canvas
                            Rectangle { anchors.centerIn: parent; width: 44; height: 3; radius: 2; color: Theme.lilac; opacity: parent.SplitHandle.pressed || topGripHover.hovered ? 1 : .72 }
                            HoverHandler { id: topGripHover; cursorShape: Qt.SplitVCursor }
                        }
                        SplitView {
                            id: mainSplit
                            visible: window.previewShown || window.reviewShown
                            objectName: "mainSplit"
                            property real previewFraction: (window.state.workspaceLayout || {}).previewFraction || 0.52
                            // Keep both panes inside the fixed workspace; ImportPanel scrolls internally.
                            orientation: Qt.Horizontal
                            onWidthChanged: if (orientation === Qt.Horizontal && !resizing) previewPanel.SplitView.preferredWidth = width * previewFraction
                            onOrientationChanged: if (orientation === Qt.Horizontal) previewPanel.SplitView.preferredWidth = width * previewFraction
                            onResizingChanged: if (!resizing) {
                                if (window.previewShown && window.reviewShown && orientation === Qt.Horizontal && width > 0) { previewFraction = previewPanel.width / width; window.cmd("view.layout", {previewFraction: previewFraction}) }
                                else if (window.previewShown && window.reviewShown) window.cmd("view.layout", {previewHeight: previewPanel.height})
                            }
                            SplitView.fillHeight: true
                            SplitView.minimumHeight: orientation === Qt.Vertical ? (previewPanel.visible ? previewPanel.SplitView.minimumHeight : 0) + (sideWorkspace.visible ? sideWorkspace.SplitView.minimumHeight : 0) + 12 : Math.max(previewPanel.visible ? previewPanel.SplitView.minimumHeight : 0, sideWorkspace.visible ? sideWorkspace.SplitView.minimumHeight : 0)
                            handle: Rectangle {
                                id: horizontalGrip; objectName: "mainSplitHandle"; implicitWidth: 8; implicitHeight: 6; color: Theme.canvas
                                Rectangle { objectName: "mainSplitIndicator"; anchors.centerIn: parent; width: mainSplit.orientation === Qt.Horizontal ? 3 : 36; height: mainSplit.orientation === Qt.Horizontal ? 36 : 3; radius: 2; color: Theme.lilac; opacity: horizontalGripHover.hovered || horizontalGrip.SplitHandle.pressed ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 140 } } }
                                HoverHandler { id: horizontalGripHover; cursorShape: mainSplit.orientation === Qt.Horizontal ? Qt.SplitHCursor : Qt.SplitVCursor }
                                ToolTip.visible: horizontalGripHover.hovered && window.active
                                ToolTip.text: "拖动调整视频播放器大小"; ToolTip.delay: 650
                            }
                            PreviewPanel {
                                id: previewPanel
                                visible: window.previewShown
                                objectName: "mainPreviewPanel"
                                controlsExtraHeight: (window.state.workspaceLayout || {}).controlsHeight || 0
                                onControlsHeightEdited: value => window.cmd("view.layout", {controlsHeight: value})
                                controller: bridge; state: window.state; media: window.media; review: window.stage === "review"; windowActive: !window.fullWidthReview && !window.startup && window.active && window.visible && window.workspace === "make" && window.stage !== "export"
                                SplitView.preferredWidth: mainSplit.width * mainSplit.previewFraction
                                SplitView.minimumWidth: 330
                                SplitView.minimumHeight: previewPanel.minimumPanelHeight
                                SplitView.preferredHeight: (window.state.workspaceLayout || {}).previewHeight || 420
                                SplitView.fillHeight: true
                            }
                            Item {
                                id: sideWorkspace
                                objectName: "sideWorkspace"
                                visible: window.reviewShown
                                SplitView.fillWidth: true; SplitView.fillHeight: true
                                SplitView.minimumWidth: 380
                                SplitView.minimumHeight: window.stage === "review" ? review.minimumPanelHeight : Math.min(400, mainSplit.height)
                                ReviewPanel { id: review; showTimecodes: window.reviewTimecodes; onTimeFormatRequested: window.reviewTimecodes = !window.reviewTimecodes; anchors.fill: parent; viewportTop: 0; viewportHeight: height; visible: window.stage === "review"; controller: bridge; state: window.state; media: window.media; onFullWidthRequested: window.fullWidthReview = true; onEditingStarted: editor => window.revealLyricCaret(editor); onNextStep: window.navigate("export"); onFeedback: message => window.showNotice("info", message) }
                                ImportPanel { anchors.fill: parent; visible: window.stage !== "review"; controller: bridge; state: window.state; media: window.media; ocrMode: window.stage === "ocr"; onReviewRequested: window.navigate("review"); onModelCenterRequested: { window.cmd("models.rescan"); window.workspace = "models" } regionsVisible: previewPanel.cropVisible; onVisibilityRequested: value => previewPanel.cropVisible = value; onShowRegions: previewPanel.cropVisible = true; onRoiSetupRequested: previewPanel.beginRoiSetup(); onRoiManualRequested: { if (previewPanel.ready && !previewPanel.nonVideo) { previewPanel.drawingNewRegion = true; previewPanel.roiSelecting = true; previewPanel.cropVisible = true } } }
                            }
                        }
                        FrameTimeline {
                            id: timeline
                            objectName: "frameTimeline"
                            visible: window.stage === "review" && (window.timelineShown || window.audioShown)
                            lyricVisible: window.timelineShown
                            showTimecodes: window.reviewTimecodes
                            controller: bridge; state: window.state; media: window.media
                            windowActive: !window.fullWidthReview && !window.startup && window.active && window.visible && window.workspace === "make" && window.stage !== "export"
                            SplitView.preferredHeight: verticalSplit.requestedTimelineHeight
                            SplitView.minimumHeight: collapsed ? implicitHeight : minimumExpandedHeight
                            SplitView.maximumHeight: collapsed ? implicitHeight : Math.max(minimumExpandedHeight, verticalSplit.height - mainSplit.SplitView.minimumHeight - 8)
                        }
                    }

                }
            }
            }
            MotionSurface {
                objectName: "fullWidthWorkspaceMotion"
                anchors.fill: parent
                active: window.fullWidthReview && !window.startup && window.workspace === "make" && window.stage === "review"
                pageKey: "fullWidth"
                slideDirection: 1
                FullWidthReview {
                    id: fullReview; timecodes:window.reviewTimecodes; onTimeFormatRequested:window.reviewTimecodes=!window.reviewTimecodes; objectName: "fullWidthReviewWorkspace"; anchors.fill: parent
                    controller: bridge; state: window.state; media: window.media
                    onCloseRequested: window.fullWidthReview = false
                }
            }
            MotionSurface {
                objectName: "exportWorkspaceMotion"; anchors.fill: parent
                active: !window.startup && window.workspace === "make" && window.stage === "export"
                slideDirection: window.stageSlideDirection
                ExportPage { anchors.fill: parent; controller: bridge; state: window.state; onReturnToReview: window.navigate("review") }
            }
            MotionSurface {
                objectName: "qcWorkspaceMotion"; anchors.fill: parent; active: window.workspace === "qc"
                QCPage { anchors.fill: parent; controller: bridge; state: window.state }
            }
            MotionSurface {
                objectName: "settingsWorkspaceMotion"; anchors.fill: parent; active: window.workspace === "settings"
                SettingsPage { id: settingsPageView; anchors.fill: parent; controller: bridge; state: window.state; onCloseRequested: window.workspace = window.previousWorkspace }
            }
            MotionSurface {
                objectName: "modelsWorkspaceMotion"; anchors.fill: parent; active: window.workspace === "models"
                ModelDownloadPage { anchors.fill: parent; controller: bridge; state: window.state; onCloseRequested: window.workspace = window.previousWorkspace }
            }
        }
        Rectangle {
            Layout.fillWidth: true; Layout.preferredHeight: 29
            color: "#F5F2FA"
            Rectangle { width: parent.width; height: 1; color: Theme.line }
            RowLayout {
                anchors.fill: parent; anchors.leftMargin: 22; anchors.rightMargin: 22; spacing: 14
                ShimmerText { running: !!window.task.running; text: window.task.running ? window.task.label || "正在处理…" : (window.state.status || "就绪") + " · " + (window.project.autosaveStatus || "自动备份已开启"); color: "#4A3F60"; fontPixelSize: 12; Layout.fillWidth: true }
                ActionButton { objectName: "apiProgressDetailsButton"; visible: !!window.task.running && !!window.task.details; text: "详情"; compact: true; implicitHeight: 23; onClicked: taskDetailsDialog.open() }
                Rectangle {
                    id: mcpStatusBadge
                    objectName: "mcpStatusBadge"
                    readonly property var mcpState: window.state.mcp || ({})
                    readonly property bool mcpRunning: !!mcpState.running
                    implicitHeight: 22
                    implicitWidth: mcpBadgeRow.implicitWidth + 16
                    radius: 6
                    color: mcpRunning ? (mcpState.readOnly ? "#F1ECFB" : "#E6F5EE") : "#F5F2FA"
                    border.width: 1
                    border.color: mcpRunning ? (mcpState.readOnly ? "#D9CCF0" : "#BEE6D2") : "#E5DFF2"
                    Row {
                        id: mcpBadgeRow
                        anchors.centerIn: parent
                        spacing: 6
                        Rectangle {
                            width: 7; height: 7; radius: 3.5; anchors.verticalCenter: parent.verticalCenter
                            color: mcpStatusBadge.mcpRunning ? (mcpStatusBadge.mcpState.readOnly ? "#63419C" : "#1E7A56") : "#9D8EB8"
                        }
                        Label {
                            text: mcpStatusBadge.mcpRunning
                                ? ((mcpStatusBadge.mcpState.readOnly ? "MCP 只读" : "MCP 可写") + " :" + (mcpStatusBadge.mcpState.port || 11451))
                                : "MCP 未开启"
                            font.pixelSize: 11
                            font.weight: Font.Medium
                            color: mcpStatusBadge.mcpRunning ? (mcpStatusBadge.mcpState.readOnly ? "#5E3B9E" : "#1E7A56") : "#736985"
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: window.cmd("settings.mcp")
                    }
                }
                ActionButton {
                    objectName: "assCommandButton"
                    visible: !window.startup && window.workspace === "make"
                    text: ">_ ASS"; compact: true; implicitHeight: 22; focusPolicy: Qt.NoFocus
                    tip: "ASS 快捷命令行 (Ctrl+K) · 也支持直接在字幕框中输入 {\\...} 代码"
                    onClicked: assCommandBar.toggleBar()
                }
                ThemeProgressBar { objectName: "foregroundTaskProgress"; visible: !!window.task.running && !!window.task.api; Layout.preferredWidth: 110; from: 0; to: 1; value: window.task.progress || 0 }
                ActionButton { visible: !!window.task.running; text: window.task.api ? "停止后续请求" : "取消"; enabled: !window.task.cancelling; compact: true; implicitHeight: 23; onClicked: window.cmd("task.cancel") }
                Label { textFormat: Text.PlainText; renderType: Text.NativeRendering; text: "Space 播放   ← → 逐帧   [ ] 设入/出点   M 标记点   Ctrl+Z 撤销"; color: "#655A7C"; font.pixelSize: 12; visible: window.width > 1100 }

            }
        }
    }
    OnboardingOverlay { id: onboardingOverlay; anchors.fill: parent; controller: bridge; state: window.state; suppressed: window.workspace === "models" }
    DetachedVideoWindow {
        id: detachedVideoWin
        objectName: "detachedVideoWin"
        controller: bridge
        chrome: window.chrome
        state: window.state
        media: window.media
        recordingShortcut: window.recordingShortcut
        karaokeTapReady: window.karaokeTapReady
        activeOpen: window.videoDetached && !window.startup && window.workspace === "make" && window.stage !== "export"
        onShortcutForwarded: actionId => {
            if (actionId === "karaokeTap") window.triggerKaraokeTap()
            else if (actionId === "ctrlLeft") {
                if (window.sc("ctrlArrowLeft")) window.cmd("media.step", {delta: -1})
                else window.cmd("media.jumpBoundary", {direction: -1})
            } else if (actionId === "ctrlRight") {
                if (window.sc("ctrlArrowRight")) window.cmd("media.step", {delta: 1})
                else window.cmd("media.jumpBoundary", {direction: 1})
            }
        }
    }
    AssCommandBar { id: assCommandBar; anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 42; controller: bridge; state: window.state; activeFocusRestoreTarget: workspaceArea }
    CommandPalette {
        id: commandPalette
        parent: Overlay.overlay
        hostWindow: window
        controller: bridge
        state: window.state
        onActionRequested: key => {
            if (key === "toggleFullWidth") { window.navigate("review"); window.fullWidthReview = !window.fullWidthReview }
            else if (key === "toggleDetachedVideo") { window.workspace = "make"; window.cmd("view.setVideoDetached", {detached: !window.videoDetached}) }
            else if (key === "resetSpeed") window.cmd("media.resetRate")
            else if (key === "halfSpeed") window.cmd("media.setRate", {rate: 0.5})
            else if (key === "stageImport") window.navigate("import")
            else if (key === "stageReview") { window.fullWidthReview = false; window.navigate("review") }
            else if (key === "stageExport") window.navigate("export")
            else if (key === "quickSrt") { var cm = ((window.state.view || {}).subtitleContentMode) || "main"; window.cmd("export.ass", {contentMode: cm, draft: true, format: "srt", directSrt: true, srtBom: true, srtMode: cm}) }
            else if (key === "revealExport") { if (!window.cmd("export.revealLast")) window.showNotice("info", "本次会话尚未导出字幕或视频") }
            else if (key === "assCmd") { window.workspace = "make"; assCommandBar.openBar() }
            else if (key === "styleManager") window.cmd("style.manager")
            else if (key === "subtitleLayout") window.cmd("settings.subtitleStyle")
            else if (key === "fontPreview") window.cmd("font.preview")
            else if (key === "pairing") window.cmd("pairing.workbench")
            else if (key === "vocalSep") window.cmd("separation.open")
            else if (key === "modelCenter") { window.cmd("models.rescan"); window.workspace = "models" }
            else if (key === "ocrSettings") window.cmd("settings.ocr")
            else if (key === "accelSettings") window.cmd("settings.acceleration")
            else if (key === "mcpSettings") window.cmd("settings.mcp")
            else if (key === "projectOpen") window.cmd("project.open")
            else if (key === "projectSave") window.cmd("project.save")
            else if (key === "projectSaveAs") window.cmd("project.saveAs")
            else if (key === "projectRecover") window.cmd("project.recover")
            else if (key === "settingsPage") window.workspace = "settings"
            else if (key === "shortcuts") shortcutsDialog.open()
            else if (key === "softwareUpdate") window.cmd("software.update")
            else if (key === "about") { aboutDialog.tabIndex = 0; aboutDialog.open() }
            else if (key === "home") { window.workspace = "make"; window.cmd("project.home") }
        }
    }
    WindowResizeFrame { anchors.fill: parent; targetWindow: window; chrome: window.chrome }
    Rectangle {
        id: toast
        objectName: "noticeToast"
        property string displayedText: ""
        readonly property bool canRevealExport: window.noticeLevel !== "error" && !!((window.state.export || {}).lastExportedPath) && (displayedText.indexOf("已导出：") !== -1 || displayedText.indexOf("已压制完成") !== -1)
        anchors.bottom: parent.bottom; anchors.bottomMargin: toastOffset.value; anchors.horizontalCenter: parent.horizontalCenter
        width: Math.min(window.width - 40, toastRow.implicitWidth + 32)
        height: Math.max(toastLabel.implicitHeight + 24, canRevealExport ? 40 : 0)
        opacity: toastOpacity.value
        visible: opacity > 0
        MotionNumber { id: toastOpacity; targetValue: window.noticeText.length > 0 ? 1 : 0; duration: 160 }
        MotionNumber { id: toastOffset; targetValue: window.noticeText.length > 0 ? 44 : 34; duration: 160 }
        radius: 10; color: window.noticeLevel === "error" ? "#FCF0F5" : "#F1ECFB"; border.color: window.noticeLevel === "error" ? "#E7BAD0" : "#D6C5EB"; z: 1000
        MouseArea { anchors.fill: parent; onClicked: { window.noticeText = ""; toastTimer.stop() } }
        Row {
            id: toastRow
            anchors.centerIn: parent
            spacing: 10
            Label {
                textFormat: Text.PlainText; renderType: Text.NativeRendering
                id: toastLabel
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, window.width - (toast.canRevealExport ? 200 : 72))
                text: toast.displayedText; wrapMode: Text.Wrap
                color: window.noticeLevel === "error" ? "#A24C75" : Theme.lilacDark
                font.pixelSize: 12
            }
            ActionButton {
                objectName: "toastRevealExportBtn"
                visible: toast.canRevealExport
                anchors.verticalCenter: parent.verticalCenter
                text: "打开所在文件夹"
                compact: true; emphasized: true; focusPolicy: Qt.NoFocus
                onClicked: {
                    window.cmd("export.revealLast")
                    window.noticeText = ""
                    toastTimer.stop()
                }
            }
        }
        HoverHandler { id: toastHover; onHoveredChanged: { if (hovered) toastTimer.stop(); else if (window.noticeText.length > 0) toastTimer.restart() } }
    }
    ThemeDialog {
        id: taskDetailsDialog; objectName: "taskDetailsDialog"
        anchors.centerIn: parent; modal: true; title: "任务详情"
        width: Math.min(540, window.width - 40)
        standardButtons: Dialog.Close
        Label { width: parent.width; text: window.task.details || window.task.label || "任务已结束"; wrapMode: Text.Wrap; textFormat: Text.PlainText; color: Theme.label }
    }
    Timer { id: toastTimer; interval: 9000; onTriggered: if (!toastHover.hovered) window.noticeText = "" }
    MotionMenu {
        id: fileMenu; objectName: "fileMenu"; parent: fileMenuAnchor; y: fileMenuAnchor.height + 4
        MenuItem { text: "启动页 / 最近工程"; onTriggered: { window.workspace = "make"; window.cmd("project.home") } }
        MenuItem { objectName: "newProjectMenuAction"; text: "新建工程"; onTriggered: { const review = window.reviewWorkspace; window.workspace = "make"; window.cmd(review ? "project.newFromReview" : "project.home") } }
        MenuItem { text: "打开工程    Ctrl+O"; onTriggered: window.cmd("project.open") }
        MenuSeparator { }
        MenuItem { text: "导入音视频"; onTriggered: window.cmd("media.open") }
        MenuItem { text: "导入中文字幕 / 译文"; onTriggered: window.cmd("input.import", {role: "translation"}) }
        MenuItem { text: "导入原文 / KTV"; onTriggered: window.cmd("input.import", {role: "source"}) }
        MenuSeparator { }
        MenuItem { text: "保存工程    Ctrl+S"; onTriggered: window.cmd("project.save") }
        MenuItem { text: "工程另存为"; onTriggered: window.cmd("project.saveAs") }
        MenuItem { text: "导出与压制"; onTriggered: window.navigate("export") }
        MenuItem { objectName: "quickExportSrtAction"; text: "快速导出 SRT…"; enabled: (window.state.rowCount || 0) > 0; onTriggered: { var cm = ((window.state.view || {}).subtitleContentMode) || "main"; window.cmd("export.ass", {contentMode: cm, draft: true, format: "srt", directSrt: true, srtBom: true, srtMode: cm}) } }
        MenuSeparator { }
        MenuItem { objectName: "relocateSourcesAction"; text: "重新关联素材文件"; enabled: window.capabilities["project.relocate"] === true; onTriggered: window.cmd("project.relocate") }
        MenuItem { text: "恢复自动备份"; enabled: window.capabilities["project.recover"] === true; onTriggered: window.cmd("project.recover") }
        MenuSeparator { }
        MenuItem { text: "退出"; onTriggered: window.close() }
    }
    MotionMenu {
        id: editMenu; objectName: "editMenu"; parent: editMenuAnchor; y: editMenuAnchor.height + 4
        MenuItem { text: "撤销    Ctrl+Z"; enabled: (window.state.history || {}).canUndo === true; onTriggered: window.cmd("history.undo") }
        MenuItem { text: "重做    Ctrl+Shift+Z"; enabled: (window.state.history || {}).canRedo === true; onTriggered: window.cmd("history.redo") }
        MenuItem { objectName: "clearCandidateHistoryMenuAction"; text: "清理识别历史…"; onTriggered: bridge.clearOldCandidates() }
        MenuItem { text: "编辑历史"; enabled: window.capabilities["history.show"] === true; onTriggered: window.cmd("history.show") }
        MenuSeparator { }
        MenuItem { text: "清空所有标记点"; enabled: window.writableReview && (window.state.markers || []).length > 0; onTriggered: window.cmd("marker.clear") }
    }
    MotionMenu {
        id: subtitleMenu; objectName: "subtitleMenu"; parent: subtitleMenuAnchor; y: subtitleMenuAnchor.height + 4
        MenuItem { text: "样式管理"; enabled: !window.state.candidateReadOnly; onTriggered: window.cmd("style.manager") }
        MenuItem { objectName: "fontPreviewMenuAction"; text: "字体预览器…"; onTriggered: window.cmd("font.preview") }
        Menu {
            id: currentStyleMenu; title: "当前样式"; enabled: window.writableReview
            Instantiator {
                model: (window.state.styles || {}).items || []
                delegate: MenuItem { required property var modelData; text: modelData.name; checkable: true; checked: modelData.id === (window.state.styles || {}).currentId; onTriggered: window.cmd("style.select", {id: modelData.id}) }
                onObjectAdded: (index, object) => currentStyleMenu.insertItem(index, object)
                onObjectRemoved: (index, object) => currentStyleMenu.removeItem(object)
            }
        }
        MenuItem { text: "应用样式到所选句（替换个人覆盖）"; enabled: window.writableReview && !!window.current.cueId && !!(window.state.styles || {}).currentId; onTriggered: window.cmd("style.apply") }
        MenuItem { objectName: "subtitlePlacementMenu"; text: "字幕位置与排版…"; enabled: !window.state.candidateReadOnly; onTriggered: window.cmd("settings.subtitleStyle") }
        MenuItem { text: "批量应用样式"; enabled: window.writableReview && (window.state.rowCount || 0) > 0; onTriggered: window.cmd("style.manager", {batch: true}) }
        MenuSeparator { }
        MenuItem { text: "新建空白句"; enabled: window.writableReview; onTriggered: window.cmd("row.add", {after: window.current.cueId || ""}) }
        MenuItem { text: "删除所选句    Delete"; enabled: window.writableReview && !!window.current.cueId; onTriggered: window.cmd("row.deleteSelected", {ids: (window.state.multiSelectedIds || []).length ? window.state.multiSelectedIds : [window.current.cueId]}) }
        MenuItem { text: "重新匹配原文（保留已锁定句）"; enabled: window.writableReview && window.capabilities["project.rematch"] === true; onTriggered: window.cmd("project.rematch") }
        MenuItem { objectName: "compareRecognitionResults"; text: "对比与应用识别/打轴结果…"; enabled: !!window.state.candidateComparisonAvailable; onTriggered: bridge.compareCandidates() }
        MenuItem { text: "切换/管理保留时间轴…"; enabled: !!window.state.timelineSwitchAvailable; onTriggered: bridge.manageTimelines() }
        MenuItem { text: (window.state.pairingLabel || "与翻译配对") + "…"; enabled: window.writableReview; onTriggered: window.cmd("pairing.workbench") }
        MenuItem { text: "复制为手动时间轴"; enabled: window.writableReview && (window.state.rowCount || 0) > 0; onTriggered: window.cmd("timeline.copyManual") }
    }
    MotionMenu {
        id: viewMenu; objectName: "viewMenu"; parent: viewMenuAnchor; y: viewMenuAnchor.height + 4
        MenuItem { objectName: "toggleFullWidthMenuAction"; text: window.fullWidthReview ? "返回四窗打轴    F4" : "切换全宽特效台    F4"; enabled: window.reviewWorkspace; onTriggered: window.fullWidthReview = !window.fullWidthReview }
        MenuItem { objectName: "toggleDetachedVideoMenuAction"; text: (window.videoDetached ? "归位独立悬浮视频窗" : "拆出独立悬浮视频窗") + "    " + (window.sc("toggleDetachedVideo", "Ctrl+Shift+W")); checkable: true; checked: window.videoDetached; enabled: !window.startup && window.workspace === "make" && window.stage !== "export"; onTriggered: window.cmd("view.setVideoDetached", {detached: !window.videoDetached}) }
        MenuSeparator { }
        MenuItem { objectName: "togglePicturePanel"; visible: false; height: 0; enabled: false; text: "画面预览"; checkable: true; checked: window.previewShown }
        MenuItem { objectName: "toggleReviewPanel"; text: window.state.entryMode === "edit" ? "歌词编辑" : "歌词核对"; checkable: true; checked: window.reviewShown; enabled: window.reviewWorkspace && (!checked || window.shownPanelCount > 1); onTriggered: window.togglePanel("reviewVisible", !window.reviewShown) }
        MenuItem { objectName: "toggleSpectrumPanel"; text: "频谱图"; checkable: true; checked: window.audioShown; enabled: window.reviewWorkspace && (!checked || window.shownPanelCount > 1); onTriggered: window.togglePanel("audioVisible", !window.audioShown) }
        MenuItem { objectName: "toggleTimelinePanel"; text: "时间轴"; checkable: true; checked: window.timelineShown; enabled: window.reviewWorkspace && (!checked || window.shownPanelCount > 1); onTriggered: window.togglePanel("timelineVisible", !window.timelineShown) }
        MenuSeparator { }
        MenuItem { objectName: "resetWorkspaceLayout"; text: "恢复默认布局"; enabled: window.reviewWorkspace; onTriggered: window.resetLayout() }
        MenuSeparator { }
        MenuItem { text: "时间轴放大"; enabled: window.reviewWorkspace && window.timelineShown && timeline.total > 0; onTriggered: timeline.zoom(1 / 1.5) }
        MenuItem { text: "时间轴缩小"; enabled: window.reviewWorkspace && window.timelineShown && timeline.total > 0; onTriggered: timeline.zoom(1.5) }
        MenuItem { text: "时间轴适应窗口"; enabled: window.reviewWorkspace && window.timelineShown && timeline.total > 0; onTriggered: timeline.fit() }
    }
    MotionMenu {
        id: toolsMenu; objectName: "toolsMenu"; parent: toolsMenuAnchor; y: toolsMenuAnchor.height + 4
        MenuItem { objectName: "toolsCommandPaletteAction"; text: "快捷命令搜索…    Ctrl+P"; onTriggered: commandPalette.openPalette() }
        MenuSeparator { }
        MenuItem { objectName: "toolsModelCenterAction"; text: "模型下载中心"; onTriggered: { window.cmd("models.rescan"); window.workspace = "models" } }
        MenuItem { objectName: "toolsVocalSeparationAction"; text: "人声分离…"; enabled: window.capabilities["separation.open"] === true; onTriggered: window.cmd("separation.open") }
        MenuItem { objectName: "toolsFontPreviewAction"; text: "字体预览器…"; onTriggered: window.cmd("font.preview") }
        MenuSeparator { }
        MenuItem { text: "KTV 字幕转换"; enabled: window.capabilities["ktv.convert"] === true; onTriggered: window.cmd("ktv.convert") }
    }
    MotionMenu {
        id: settingsMenu; objectName: "settingsMenu"; parent: settingsMenuAnchor; y: settingsMenuAnchor.height + 4
        MenuItem { objectName: "settingsMenuAction"; text: "常规、画质与快捷键设置"; onTriggered: window.workspace = "settings" }
        MenuSeparator { }
        MenuItem { text: "OCR 识别设置"; enabled: window.capabilities["settings.ocr"] === true; onTriggered: window.cmd("settings.ocr") }
        MenuItem { text: "字幕样式设置"; enabled: !window.state.candidateReadOnly; onTriggered: window.cmd("style.manager") }
        Menu {
            id: settingsModelsSubmenu
            objectName: "settingsModelsSubmenu"
            title: "模型下载与推理加速"
            MenuItem { objectName: "settingsModelCenterAction"; text: "模型下载中心"; onTriggered: { window.cmd("models.rescan"); window.workspace = "models" } }
            MenuItem { objectName: "settingsAcceleration"; text: "硬件推理加速设置"; onTriggered: window.cmd("settings.acceleration") }
            MenuItem { text: "本地模型管理"; onTriggered: window.cmd("vocal.configure") }
        }
        MenuItem { objectName: "settingsMcpAction"; text: "AI / MCP 本地接口…"; onTriggered: window.cmd("settings.mcp") }
        MenuSeparator { }
        MenuItem { objectName: "settingsOnboardingAction"; text: "新手操作指引…"; onTriggered: window.cmd("onboarding.open") }
    }
    MotionMenu {
        id: helpMenu; objectName: "helpMenu"; parent: helpMenuAnchor; y: helpMenuAnchor.height + 4
        MenuItem { objectName: "helpOnboardingAction"; text: "新手操作指引…"; onTriggered: window.cmd("onboarding.open") }
        MenuItem { text: "快捷键说明"; onTriggered: shortcutsDialog.open() }
        MenuSeparator { }
        MenuItem { text: "运行日志"; enabled: window.capabilities["log.show"] === true; onTriggered: window.cmd("log.show") }
        MenuItem { objectName: "exportDiagnosticsMenuAction"; text: "导出诊断日志"; enabled: window.capabilities["diagnostics.export"] === true; onTriggered: window.cmd("diagnostics.export") }
        MenuSeparator { }
        MenuItem { objectName: "softwareUpdateMenuAction"; text: "软件更新"; onTriggered: window.cmd("software.update") }
        MenuItem { objectName: "aboutMenuAction"; text: "关于与更新日志"; onTriggered: { aboutDialog.tabIndex = 0; aboutDialog.open() } }
    }
    ThemeDialog {
        id: aboutDialog; objectName: "aboutDialog"
        modal: true; anchors.centerIn: parent; width: Math.min(540, window.width - 40); title: "关于 Lyria STUDIO"; standardButtons: Dialog.Close
        property int tabIndex: 0
        readonly property string repoUrl: "https://github.com/YukokuSuzuko/Lyria"
        ColumnLayout {
            width: parent.width; spacing: 10
            Rectangle {
                Layout.fillWidth: true; implicitHeight: 32; radius: 8; color: "#F1ECF9"; border.color: "#E2D7F3"
                Rectangle {
                    id: aboutTabPill
                    width: (parent.width - 6) / 2; height: parent.height - 6; y: 3; radius: 6; color: "#FFFFFF"; border.color: "#DFD3F2"
                    x: aboutTabX.value
                    MotionNumber { id: aboutTabX; targetValue: 3 + aboutDialog.tabIndex * ((aboutTabPill.parent.width - 6) / 2); duration: 160 }
                }
                Row {
                    anchors.fill: parent; anchors.margins: 3
                    MouseArea {
                        objectName: "aboutTabInfo"
                        width: parent.width / 2; height: parent.height; cursorShape: Qt.PointingHandCursor
                        onClicked: aboutDialog.tabIndex = 0
                        Label { anchors.centerIn: parent; textFormat: Text.PlainText; text: "关于软件"; font.pixelSize: 12; font.weight: aboutDialog.tabIndex === 0 ? Font.DemiBold : Font.Normal; color: aboutDialog.tabIndex === 0 ? Theme.lilacDark : Theme.label }
                    }
                    MouseArea {
                        objectName: "aboutTabChangelog"
                        width: parent.width / 2; height: parent.height; cursorShape: Qt.PointingHandCursor
                        onClicked: aboutDialog.tabIndex = 1
                        Label { anchors.centerIn: parent; textFormat: Text.PlainText; text: "更新日志"; font.pixelSize: 12; font.weight: aboutDialog.tabIndex === 1 ? Font.DemiBold : Font.Normal; color: aboutDialog.tabIndex === 1 ? Theme.lilacDark : Theme.label }
                    }
                }
            }
            ColumnLayout {
                objectName: "aboutInfoPage"
                visible: aboutDialog.tabIndex === 0
                Layout.fillWidth: true; spacing: 8
                Label { textFormat: Text.PlainText; text: "Lyria STUDIO " + Qt.application.version; font.pixelSize: 16; font.weight: Font.DemiBold; color: Theme.ink }
                Label { textFormat: Text.PlainText; text: "面向 Windows 的本地歌词打轴、硬字幕 OCR 提取、双语校对与卡拉 OK ASS 特效工作室。所有工程与模型权重默认均在本地处理，基于 GNU GPL v3.0 协议开源。"; font.pixelSize: 12; color: Theme.label; wrapMode: Text.Wrap; Layout.fillWidth: true; lineHeight: 1.5 }
                Rectangle {
                    Layout.fillWidth: true; implicitHeight: repoRow.implicitHeight + 14; radius: 8; color: Theme.slab; border.color: Theme.lineSoft
                    RowLayout {
                        id: repoRow; anchors.fill: parent; anchors.margins: 7; spacing: 8
                        Label { textFormat: Text.PlainText; text: aboutDialog.repoUrl; font.family: "Consolas"; font.pixelSize: 11; color: Theme.lilacDark; Layout.fillWidth: true; elide: Text.ElideRight }
                        ActionButton {
                            objectName: "aboutCopyRepoBtn"
                            text: "复制链接"; compact: true
                            onClicked: { if (bridge && bridge.copyToClipboard) bridge.copyToClipboard(aboutDialog.repoUrl); window.showNotice("info", "已复制 GitHub 仓库链接") }
                        }
                        ActionButton {
                            objectName: "aboutOpenRepoBtn"
                            text: "访问 GitHub"; compact: true; primary: true
                            onClicked: Qt.openUrlExternally(aboutDialog.repoUrl)
                        }
                    }
                }
            }
            Rectangle {
                objectName: "aboutChangelogPage"
                visible: aboutDialog.tabIndex === 1
                Layout.fillWidth: true; Layout.preferredHeight: 230
                radius: 8; color: Theme.slab; border.color: Theme.lineSoft; clip: true
                Flickable {
                    id: changelogFlick
                    anchors.fill: parent; anchors.margins: 10
                    contentWidth: width
                    contentHeight: changelogTextLabel.implicitHeight
                    interactive: false
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { id: changelogVBar; policy: ScrollBar.AsNeeded }
                    SmoothWheelScroll { flickable: changelogFlick; scrollBar: changelogVBar }
                    Label {
                        id: changelogTextLabel
                        objectName: "changelogTextLabel"
                        width: changelogFlick.width
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        font.pixelSize: 11; color: Theme.label; lineHeight: 1.45
                        text: "Lyria v0.7.3 测试版\n\n" +
                              "【新增功能】\n" +
                              "• 新增了独立悬浮视频预览窗：现在支持从四窗或全宽工作台一键拆出原生级悬浮视频窗口（支持跨显示器拖拽、自由缩放、始终置顶、1×/2.5× 滚轮特写与画面字幕直接拖拽），拆出后主界面内嵌视频栏自动折叠让出更大编辑空间。\n" +
                              "• 新增了 AE + PR + Aegisub 融合快捷键中心：现在支持 Ctrl + [ / ] 调整 ASS 图层、Ctrl + ← / → 逐帧或切点跳转、[ / ] 与 Alt + [ / ] 平移与裁切对齐指针、Aegisub 左手 Q W E D R 边界 500ms 试听，并提供配对式冲突键位左右滑块卡片与全键位录制自定义。\n" +
                              "• 新增了 0.25x ～ 2.0x 视频/音频倍速播放（保持原调不变声）：单句试听与慢速 B 键敲拍逐字打点全程精准同步，右键倍速胶囊可一键恢复 1.0x 原速。\n" +
                              "• 新增了 ASS / SSA 卡拉 OK 逐字标签（\\kf / \\K / \\k / \\ko）无损导入：支持完整保留句首空拍（如 {\\kf351}）、休止段、行内特效与假名注音，导入后直接可在音节条微调。\n\n" +
                              "【体验优化与安全加固】\n" +
                              "• 大幅优化了低配置设备播放与字幕渲染流畅度：采用紧致局部更新消除预览字幕渲染时的多余全屏内存占用，并新增「自动 / 原画 / 720p 流畅 / 540p 极速」四档预览画质，播放拖动丝滑轻快、暂停瞬间自动呈现高清原帧。\n" +
                              "• 优化了卡拉 OK 逐字精修闭环：主时间轴内置紧凑音节栏，注音支持拼音/粤拼/罗马音及 Tab 连续跳转与失焦自动保存，新增等宽录入模式与多字音节自由切分，B 键顺序敲拍自动顺延后续未敲音节。\n" +
                              "• 加固了多窗口会话自动备份隔离、流程快照校验、卡拉 OK 语种归属保护与在线更新器 SHA-256 实盘核验及回滚安全机制。\n\n\n" +
                              "Lyria v0.7.1 测试版\n\n" +
                              "【新增功能】\n" +
                              "• 新增了全流程卡拉 OK 逐字歌词与多行排版支持：现在支持在自动对轴时直接生成卡拉 OK 逐字歌词，支持按日语读音自动切分音节、修改假名注音，可自由设置画面同时显示 1 至 3 句歌词，并提供单行扫字与双层注音导出样式。\n" +
                              "• 新增了主时间轴逐字微调模式：现在支持在时间轴直接切换「整句 / 逐字精修」，可对照音频波形拖动调整单字时长，或按 B 键跟随播放节奏打点切分。\n" +
                              "• 新增了预览画面字幕移动范围开关：现在支持在预览窗顶部切换「全曲位置 / 单句位置」，并对单独移动过的句子提供一键恢复默认位置功能。\n" +
                              "• 新增了彩色与发光硬字幕识别能力：现在面对复杂背景、彩色字体及带外发光的视频硬字幕时，识别准确率显著提升。\n" +
                              "• 新增了全局快捷命令搜索面板与导出直达：现在支持按 Ctrl + P 通过关键词快速检索并直达全软件各项功能，且导出字幕或压制视频完成后支持从提示条一键打开所在文件夹。\n" +
                              "• 新增了软件内在线更新功能：现在支持在软件内直接检查新版本，并下载轻量更新包一键完成原地升级。\n\n" +
                              "【体验优化】\n" +
                              "• 优化了画面预览画质与进度拖动响应：现在预览字幕更加清晰锐利，快速拖动或往回拖动时间轴与音频波形时，播放指针和画面预览更加跟手顺畅。\n" +
                              "• 优化了界面布局、设置页与全局动效体验：现在顶部导航栏与预览窗顶栏高度保持固定不再跳动；重构了卡片式拨杆设置页与圆角翻转下拉框，升级了开关按钮切换过渡、时间轴三工具互斥高亮与全软件弹窗弹出动效，并分类补全了快捷键说明。\n" +
                              "• 优化了时间轴快捷键与输入法兼容性：现在在时间轴浏览与按键打点时会自动避免中文、日文输入法误触拦截快捷键，双击编辑歌词文字时自动恢复正常输入。\n\n" +
                              "【问题修复】\n" +
                              "• 修复了工程保存与多窗口协作的多项稳定性问题：现在新增了同文件占用与冲突校验，多开窗口或异步加载工程时不会互相覆盖存档，并完善了「另存为」及异常退出后的自动备份恢复机制。\n" +
                              "• 修复了导出与歌词编辑过程中的数据安全问题：现在导出字幕时不会误覆盖正在使用的译文原文件，合并歌词行时不会偶发丢字或丢失特殊括号，关闭软件时不会残留结果弹窗，后台压制视频时也不会卡住主界面。\n" +
                              "• 修复了全宽特效与逐字时间同步的细节问题：现在在空白工程下进入全宽特效点击预设会自动创建示例字幕句；补充生成卡拉 OK 时默认保护已手动精修过的单字时长不被覆盖，且多层特效句在移动或切分时会自动同步单字时间。\n\n\n" +
                              "Lyria v0.6.4 测试版\n\n" +
                              "• 优化了音频自动对轴与日语读音核对流程，新增了软件版本更新检查入口。\n\n" +
                              "（更早版本的历史更新记录请通过「关于软件 → 访问 GitHub」前往 Releases 页面查阅。）"
                    }
                }
            }
        }
    }
    ThemeDialog {
        id: closeDialog
        objectName: "closeDialog"
        anchors.centerIn: parent; width: Math.min(490, window.width - 40); modal: true
        readonly property var details: window.state.closeDialog || ({})
        readonly property bool shutdownFailure: details.shutdownFailure === true
        title: details.newFromReview ? "新建工程" : shutdownFailure ? "保存工程失败" : details.switching ? "切换工程确认" : "关闭窗口确认"
        closePolicy: Popup.NoAutoClose
        ColumnLayout {
            width: parent.width; spacing: 14
            Label { objectName: "closeDialogMessage"; textFormat: Text.PlainText; text: closeDialog.details.newFromReview ? "当前工程有未保存的修改。要先保存再新建工程吗？" : closeDialog.shutdownFailure ? String(closeDialog.details.message || "保存工程失败，请重试保存，或选择不保存并退出。") : (window.project.dirty ? "• 工程尚未保存\n" : "") + (window.project.unexported ? "• 当前修改尚未导出字幕\n" : "") + (closeDialog.details.switching ? "切换工程前" : "关闭窗口前") + "是否先保存工程或导出主时间轴字幕？\n导出目标始终是主时间轴，不是正在预览的只读候选。"; Layout.fillWidth: true; wrapMode: Text.Wrap; color: Theme.label; font.pixelSize: 12 }
            Flow {
                Layout.fillWidth: true; spacing: 8
                ActionButton { objectName: "closeSave"; text: closeDialog.shutdownFailure ? "重试保存" : window.project.dirty ? "保存工程" : "工程已保存"; enabled: closeDialog.shutdownFailure || window.project.dirty; primary: true; onClicked: { closeDialog.close(); window.cmd("close.resolve", {choice: "save"}) } }
                ActionButton { objectName: "closeExport"; visible: !closeDialog.shutdownFailure && !closeDialog.details.newFromReview; text: "导出主时间轴字幕"; onClicked: { closeDialog.close(); window.cmd("close.resolve", {choice: "export"}) } }
                ActionButton { objectName: "closeDiscard"; destructive: true; text: closeDialog.details.newFromReview ? "放弃修改" : closeDialog.shutdownFailure ? "不保存并退出" : (window.project.dirty ? "不保存并" : "不导出并") + (closeDialog.details.switching ? "切换工程" : "关闭窗口"); onClicked: { closeDialog.close(); window.cmd("close.resolve", {choice: "discard"}) } }
                ActionButton { objectName: "closeCancel"; visible: !closeDialog.shutdownFailure; text: "取消"; onClicked: { closeDialog.close(); window.cmd("close.resolve", {choice: "cancel"}) } }
            }
        }
    }
    ThemeDialog {
        id: shortcutsDialog
        objectName: "shortcutsDialog"
        anchors.centerIn: parent
        width: Math.min(620, window.width - 40)
        modal: true
        title: "快捷键与交互说明"
        standardButtons: Dialog.Close
        readonly property var scCategories: ["播放与试听", "时间轴与打轴", "歌词与图层特效", "视图与全局工程"]
        function itemsForCategory(cat) {
            var all = ((window.state.shortcuts || {}).items) || []
            var out = []
            for (var i = 0; i < all.length; ++i) {
                if (all[i].category === cat && all[i].sequence) out.push(all[i])
            }
            return out
        }
        ColumnLayout {
            width: parent.width
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Label {
                    Layout.fillWidth: true
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    font.pixelSize: 12
                    color: Theme.label
                    text: "当前方案：" + ((((window.state.shortcuts || {}).allAegisub) ? "Aegisub 打轴习惯" : (((window.state.shortcuts || {}).allAePr) ? "AE + PR 剪辑习惯" : "AE+PR / Aegisub 混合配置")))
                          + ((((window.state.shortcuts || {}).overrideCount || 0) > 0) ? (" · 含 " + window.state.shortcuts.overrideCount + " 项自定义键位") : "")
                }
                ActionButton {
                    objectName: "shortcutsOpenSettingsBtn"
                    text: "自定义与冲突键位设置…"
                    compact: true
                    primary: true
                    focusPolicy: Qt.NoFocus
                    onClicked: {
                        shortcutsDialog.close()
                        window.workspace = "settings"
                    }
                }
            }
            Rectangle {
                id: shortcutsBodyCard
                objectName: "shortcutsBodyCard"
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(410, Math.max(250, window.height - 250))
                implicitHeight: Layout.preferredHeight
                radius: 10
                color: Theme.slab
                border.color: Theme.lineSoft
                clip: true
                Flickable {
                    id: shortcutsFlick
                    objectName: "shortcutsDialogFlickable"
                    anchors.fill: parent
                    anchors.margins: 12
                    contentWidth: width
                    contentHeight: shortcutsVisualCol.implicitHeight
                    interactive: false
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { id: shortcutsDialogVBar; policy: ScrollBar.AsNeeded }
                    SmoothWheelScroll { flickable: shortcutsFlick; scrollBar: shortcutsDialogVBar }
                    ColumnLayout {
                        id: shortcutsVisualCol
                        width: shortcutsFlick.width
                        spacing: 10
                        Repeater {
                            model: shortcutsDialog.scCategories
                            ColumnLayout {
                                required property string modelData
                                Layout.fillWidth: true
                                spacing: 4
                                Label {
                                    textFormat: Text.PlainText
                                    text: "【" + modelData + "】"
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    color: Theme.lilacDark
                                }
                                Repeater {
                                    model: shortcutsDialog.itemsForCategory(modelData)
                                    Rectangle {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        implicitHeight: 28
                                        radius: 6
                                        color: "#FFFFFF"
                                        border.color: "#EAE3F5"
                                        RowLayout {
                                            anchors.fill: parent
                                            anchors.leftMargin: 10
                                            anchors.rightMargin: 10
                                            spacing: 8
                                            Label {
                                                Layout.fillWidth: true
                                                textFormat: Text.PlainText
                                                text: modelData.label
                                                font.pixelSize: 12
                                                color: Theme.ink
                                                elide: Text.ElideRight
                                            }
                                            Rectangle {
                                                radius: 5
                                                color: modelData.isOverridden ? "#EFE7FD" : "#F5F2FA"
                                                border.color: modelData.isOverridden ? "#C7B0EE" : "#DED5EE"
                                                implicitHeight: 20
                                                implicitWidth: keycapText.implicitWidth + 14
                                                Label {
                                                    id: keycapText
                                                    anchors.centerIn: parent
                                                    textFormat: Text.PlainText
                                                    font.family: "Consolas"
                                                    font.pixelSize: 11
                                                    font.weight: Font.DemiBold
                                                    color: Theme.lilacDark
                                                    text: modelData.sequence
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        Label {
                            Layout.fillWidth: true
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            font.pixelSize: 11
                            color: Theme.label
                            lineHeight: 1.5
                            text: "【鼠标与组合交互】\n" +
                                  "• Alt + 拖动预览字幕：临时反转「全曲位置 ↔ 单句位置」移动范围\n" +
                                  "• 鼠标滚轮 / Shift + 拖动（或中键拖动）：时间轴缩放 / 横向平移视野\n" +
                                  "• Alt + 1–9 / Alt + 0：快速指定或清除当前句说话人并跳至下一句"
                        }
                        Label {
                            id: shortcutsContentLabel
                            objectName: "shortcutsContentLabel"
                            visible: false
                            width: shortcutsFlick.width
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            text: "【播放与打轴定位】\n" +
                                  "• Space：播放 / 暂停\n" +
                                  "• ← / →：后退 / 前进 1 帧（Ctrl + ← / → 可在设置切换 AE 逐帧或 Aegisub 切点跳转）\n" +
                                  "• Shift + ← / Shift + →：后退 / 前进 5 帧（Ctrl + Shift + ← / → 后退 / 前进 10 帧）\n" +
                                  "• [ / ] 与 Alt + [ / ]：整句平移对齐指针 / 裁切当前句入点出点（Ctrl + [ / ] 调整 ASS 图层）\n" +
                                  "• D：打轴模式下依次打下当前句入点、出点并推进（Aegisub 模式下 Q W E D R 试听边界 500ms）\n" +
                                  "• B：时间轴与全宽「逐字精修」模式下，按当前播放位置顺序敲拍切分下一个字界\n" +
                                  "• M：在当前帧添加参考标记点\n" +
                                  "• Alt + V：切换原声与分离后人声轨道\n\n" +
                                  "【歌词与时间轴编辑】\n" +
                                  "• F4 或 `：切换「四窗打轴 ↔ 全宽特效与卡拉 OK 工作台」\n" +
                                  "• Ctrl + Shift + W：拆出 / 归位独立悬浮视频预览窗\n" +
                                  "• V / H / C：切换时间轴「选择 / 手形抓手 / 剃刀切分」工具\n" +
                                  "• F2 或双击歌词：编辑当前句文字（Enter 完成 / Esc 退出）\n" +
                                  "• F6 / Shift + F6：在光标处按最近标记点切分句子 / 预览切分目标\n" +
                                  "• Alt + ↑ / Alt + ↓：切换选中上一句 / 下一句\n" +
                                  "• Ctrl + Enter：确认当前句并自动跳至下一句\n" +
                                  "• Ctrl + A / Esc：全选歌词行 / 取消多选状态\n" +
                                  "• Delete：删除当前选中句（支持 Ctrl / Shift 多选批量删除）\n\n" +
                                  "【画面拖拽与全局操作】\n" +
                                  "• Ctrl + P：打开全局快捷命令搜索面板，输入关键词一键直达任意功能\n" +
                                  "• Alt + 拖动预览字幕：临时反转「全曲位置 ↔ 单句位置」移动范围\n" +
                                  "• Ctrl + K：唤起 / 收起底部 >_ ASS 快捷标签命令行\n" +
                                  "• Ctrl + O / Ctrl + S：打开工程 / 保存工程\n" +
                                  "• Ctrl + Z / Ctrl + Shift + Z（或 Ctrl + Y）：撤销 / 重做"
                        }
                    }
                }
            }
        }
    }
}
