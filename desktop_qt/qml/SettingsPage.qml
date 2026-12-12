import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Panel {
    id: page
    objectName: "settingsPage"
    signal closeRequested()
    focus: visible
    Keys.onEscapePressed: event => {
        if (page.recordingActionId !== "") {
            page.recordingActionId = ""
            event.accepted = true
            return
        }
        if (event.isAutoRepeat) { event.accepted = true; return }
        event.accepted = true
        page.closeRequested()
    }
    required property var controller
    required property var state
    readonly property var settings: state.settings || ({})
    readonly property var capabilities: state.capabilities || ({})
    readonly property var shortcutsState: state.shortcuts || ({})
    readonly property var conflictGroups: shortcutsState.conflictGroups || []
    readonly property var shortcutItems: shortcutsState.items || []

    property string recordingActionId: ""
    readonly property bool recording: recordingActionId !== ""
    property bool showInactiveConflictItems: false
    property string shortcutFilterText: ""
    property string shortcutCategoryFilter: "全部"
    property var pendingConflictData: null

    function cmd(name, payload) { return controller.command(name, payload || {}) }

    function scrollToShortcuts() {
        var targetY = Math.max(0, Math.min(
            Math.max(0, settingsFlick.contentHeight - settingsFlick.height),
            shortcutsSectionCard.y - 16
        ))
        smoothWheel.scrollToY(targetY)
    }

    onVisibleChanged: {
        if (visible && Theme.motionEnabled) {
            pageEnterAnim.restart()
        } else if (visible) {
            mainCol.opacity = 1.0
            pageEnterShift.y = 0
        }
    }

    function keyEventToSequence(event) {
        var k = event.key
        if (k === Qt.Key_Control || k === Qt.Key_Shift || k === Qt.Key_Alt || k === Qt.Key_Meta || k === Qt.Key_unknown) {
            return null
        }
        var parts = []
        if (event.modifiers & Qt.ControlModifier) parts.push("Ctrl")
        if (event.modifiers & Qt.AltModifier) parts.push("Alt")
        if (event.modifiers & Qt.ShiftModifier) parts.push("Shift")
        var special = {}
        special[Qt.Key_Space] = "Space"
        special[Qt.Key_Return] = "Return"
        special[Qt.Key_Enter] = "Return"
        special[Qt.Key_Tab] = "Tab"
        special[Qt.Key_Backtab] = "Shift+Tab"
        special[Qt.Key_Backspace] = "Backspace"
        special[Qt.Key_Delete] = "Delete"
        special[Qt.Key_Insert] = "Insert"
        special[Qt.Key_Home] = "Home"
        special[Qt.Key_End] = "End"
        special[Qt.Key_PageUp] = "PgUp"
        special[Qt.Key_PageDown] = "PgDown"
        special[Qt.Key_Left] = "Left"
        special[Qt.Key_Right] = "Right"
        special[Qt.Key_Up] = "Up"
        special[Qt.Key_Down] = "Down"
        special[Qt.Key_BracketLeft] = "["
        special[Qt.Key_BracketRight] = "]"
        special[Qt.Key_Backslash] = "\\"
        special[Qt.Key_Slash] = "/"
        special[Qt.Key_Equal] = "="
        special[Qt.Key_Plus] = "+"
        special[Qt.Key_Minus] = "-"
        special[Qt.Key_QuoteLeft] = "`"
        special[Qt.Key_Comma] = ","
        special[Qt.Key_Period] = "."
        special[Qt.Key_Semicolon] = ";"
        var keyName = special[k] || ""
        if (!keyName) {
            if (k >= Qt.Key_F1 && k <= Qt.Key_F12) {
                keyName = "F" + (k - Qt.Key_F1 + 1)
            } else if (k >= Qt.Key_A && k <= Qt.Key_Z) {
                keyName = String.fromCharCode(65 + (k - Qt.Key_A))
            } else if (k >= Qt.Key_0 && k <= Qt.Key_9) {
                keyName = String.fromCharCode(48 + (k - Qt.Key_0))
            } else if (event.text && event.text.trim().length === 1) {
                keyName = event.text.trim().toUpperCase()
            }
        }
        if (!keyName) return null
        if (keyName === "Shift+Tab") return "Shift+Tab"
        parts.push(keyName)
        return parts.join("+")
    }

    function applyRecordedKey(actionId, seq) {
        if (!seq) {
            page.cmd("shortcuts.setOverride", {action: actionId, sequence: "", replaceConflicts: true})
            page.recordingActionId = ""
            return
        }
        var conflicts = (page.controller && page.controller.checkShortcutConflicts)
            ? page.controller.checkShortcutConflicts(actionId, seq)
            : []
        if (conflicts && conflicts.length > 0) {
            var names = []
            for (var i = 0; i < conflicts.length; ++i) names.push(conflicts[i].label)
            page.pendingConflictData = {
                actionId: actionId,
                sequence: seq,
                conflictNames: names.join("、")
            }
            page.recordingActionId = ""
            conflictConfirmDialog.open()
            return
        }
        page.cmd("shortcuts.setOverride", {action: actionId, sequence: seq, replaceConflicts: true})
        page.recordingActionId = ""
    }

    Item {
        id: keyRecorderGrabber
        focus: page.recordingActionId !== ""
        Keys.onPressed: event => {
            if (page.recordingActionId === "") return
            event.accepted = true
            if (event.key === Qt.Key_Escape) {
                page.recordingActionId = ""
                return
            }
            if (event.key === Qt.Key_Backspace && event.modifiers === Qt.NoModifier) {
                page.applyRecordedKey(page.recordingActionId, "")
                return
            }
            var seq = page.keyEventToSequence(event)
            if (seq) {
                page.applyRecordedKey(page.recordingActionId, seq)
            }
        }
    }

    onRecordingActionIdChanged: {
        if (recordingActionId !== "") keyRecorderGrabber.forceActiveFocus()
    }

    ThemeDialog {
        id: conflictConfirmDialog
        objectName: "shortcutConflictDialog"
        modal: true
        anchors.centerIn: parent
        width: Math.min(460, page.width - 40)
        title: "快捷键冲突提示"
        ColumnLayout {
            width: parent.width
            spacing: 12
            Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                font.pixelSize: 12
                color: Theme.ink
                text: page.pendingConflictData
                    ? ("按键「" + page.pendingConflictData.sequence + "」当前已分配给：\n• "
                       + page.pendingConflictData.conflictNames
                       + "\n\n是否替换绑定并将原功能的快捷键清空？")
                    : ""
            }
            RowLayout {
                Layout.fillWidth: true
                Item { Layout.fillWidth: true }
                ActionButton {
                    text: "取消"
                    onClicked: {
                        page.pendingConflictData = null
                        conflictConfirmDialog.close()
                    }
                }
                ActionButton {
                    objectName: "confirmReplaceShortcutBtn"
                    text: "替换绑定"
                    primary: true
                    onClicked: {
                        if (page.pendingConflictData) {
                            page.cmd("shortcuts.setOverride", {
                                action: page.pendingConflictData.actionId,
                                sequence: page.pendingConflictData.sequence,
                                replaceConflicts: true
                            })
                        }
                        page.pendingConflictData = null
                        conflictConfirmDialog.close()
                    }
                }
            }
        }
    }

    component SettingRow: Rectangle {
        id: rowCard
        required property string title
        required property string subtitle
        property alias switchControl: sw
        property alias checked: sw.checked
        property string switchObjectName: ""
        signal switchToggled(bool value)
        Layout.fillWidth: true
        implicitHeight: Math.max(50, textCol.implicitHeight + 16)
        radius: 10
        color: sw.hovered || rowHover.hovered ? "#FCFAFF" : Theme.paper
        border.width: 1
        border.color: rowHover.hovered ? "#D8CCEE" : Theme.lineSoft
        Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        Behavior on border.color { enabled: Theme.motionEnabled; ColorAnimation { duration: 140; easing.type: Easing.OutCubic } }
        HoverHandler { id: rowHover }
        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: {
                sw.checked = !sw.checked
                rowCard.switchToggled(sw.checked)
            }
        }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 14; anchors.rightMargin: 14
            spacing: 14
            ColumnLayout {
                id: textCol
                Layout.fillWidth: true
                spacing: 2
                Label {
                    textFormat: Text.PlainText
                    text: rowCard.title
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                    color: Theme.ink
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                }
                Label {
                    textFormat: Text.PlainText
                    text: rowCard.subtitle
                    font.pixelSize: 11
                    color: Theme.muted
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                }
            }
            ToggleSwitch {
                id: sw
                objectName: rowCard.switchObjectName
                Accessible.name: rowCard.title
                onToggled: rowCard.switchToggled(checked)
            }
        }
    }

    Flickable {
        id: settingsFlick
        objectName: "settingsFlickable"
        anchors.fill: parent
        anchors.leftMargin: 22
        anchors.rightMargin: 6
        anchors.topMargin: 20
        anchors.bottomMargin: 20
        contentWidth: width
        contentHeight: mainCol.implicitHeight + 36
        interactive: false
        flickableDirection: Flickable.VerticalFlick
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        ScrollBar.vertical: ScrollBar {
            id: settingsVBar
            objectName: "settingsScrollBar"
            policy: settingsFlick.contentHeight > settingsFlick.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
            minimumSize: 0.08
            width: 10
            padding: 2
            hoverEnabled: true
            background: Rectangle {
                radius: 5
                color: (settingsVBar.hovered || settingsVBar.pressed) ? "#F3EFFA" : "transparent"
            }
            contentItem: Rectangle {
                implicitWidth: 6
                implicitHeight: 24
                radius: 3
                color: settingsVBar.pressed ? "#7353B2" : (settingsVBar.hovered ? "#9B82CB" : "#C4B8DC")
                opacity: settingsVBar.size < 1.0 ? 1.0 : 0.0
                Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 120; easing.type: Easing.OutCubic } }
            }
        }
        SmoothWheelScroll {
            id: smoothWheel
            objectName: "settingsSmoothWheel"
            flickable: settingsFlick
            scrollBar: settingsVBar
        }

        ColumnLayout {
            id: mainCol
            width: Math.min(920, Math.max(0, settingsFlick.width - 16))
            x: Math.round((Math.max(0, settingsFlick.width - 16) - width) * 0.5)
            spacing: 14
            opacity: 1.0
            transform: Translate { id: pageEnterShift; y: 0 }

            ParallelAnimation {
                id: pageEnterAnim
                NumberAnimation { target: mainCol; property: "opacity"; from: 0.0; to: 1.0; duration: 190; easing.type: Easing.OutCubic }
                NumberAnimation { target: pageEnterShift; property: "y"; from: 10; to: 0; duration: 210; easing.type: Easing.OutCubic }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 16
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Label {
                        Layout.fillWidth: true
                        textFormat: Text.PlainText
                        text: "设置"
                        font.pixelSize: 20
                        font.weight: Font.Bold
                        color: Theme.ink
                    }
                    Label {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        textFormat: Text.PlainText
                        text: "调整界面动效、低配预览流畅度、AE+PR / Aegisub 快捷键配置与自动备份行为"
                        font.pixelSize: 12
                        color: Theme.label
                    }
                }
                Item { Layout.fillWidth: true }
                ActionButton {
                    objectName: "closeSettingsButton"
                    Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                    text: "返回工作台（Esc）"
                    onClicked: page.closeRequested()
                }
            }

                Label { textFormat: Text.PlainText; text: "界面与播放预览性能"; font.pixelSize: 12; font.weight: Font.DemiBold; color: Theme.lilacDark; Layout.topMargin: 2 }

                ColumnLayout {
                    Layout.fillWidth: true; spacing: 7

                    // Low-spec preview quality selector card
                    Rectangle {
                        objectName: "previewQualitySettingCard"
                        Layout.fillWidth: true
                        implicitHeight: Math.max(54, pqTextCol.implicitHeight + 18)
                        radius: 10; color: Theme.paper; border.color: Theme.lineSoft; border.width: 1
                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14; spacing: 12
                            ColumnLayout {
                                id: pqTextCol
                                Layout.fillWidth: true; spacing: 2
                                Label {
                                    textFormat: Text.PlainText
                                    text: "视频预览渲染流畅度档位（低配防卡顿）"
                                    font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.ink
                                }
                                Label {
                                    textFormat: Text.PlainText
                                    text: "播放与快进拖动时按所选档位轻量解码输出，按下暂停逐帧对轴时自动恢复原画清晰度"
                                    font.pixelSize: 11; color: Theme.muted; wrapMode: Text.Wrap; Layout.fillWidth: true
                                }
                            }
                            Md3SegmentedPill {
                                id: previewQualityPill
                                objectName: "previewQualityPill"
                                compact: true
                                currentId: page.settings.previewQuality || "auto"
                                model: [
                                    {id: "auto", label: "自动适配", tip: "播放最高 1080p、拖动 540p，暂停自动原画（推荐）"},
                                    {id: "hd", label: "原画高清", tip: "全程原始分辨率解码（适合高性能独显创作本）"},
                                    {id: "720p", label: "720p 流畅", tip: "播放按 720p 轻量解码，暂停恢复原画"},
                                    {id: "540p", label: "540p 低配极速", tip: "最大限度降低轻薄本 CPU / 核显占用"}
                                ]
                                onSelected: val => page.cmd("settings.set", {key: "previewQuality", value: val})
                            }
                        }
                    }

                    Rectangle {
                        objectName: "graphicsBackendSettingCard"
                        Layout.fillWidth: true
                        implicitHeight: Math.max(54, gbTextCol.implicitHeight + 18)
                        radius: 10; color: Theme.paper; border.color: Theme.lineSoft; border.width: 1
                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 14; spacing: 12
                            ColumnLayout {
                                id: gbTextCol
                                Layout.fillWidth: true; spacing: 2
                                Label {
                                    textFormat: Text.PlainText
                                    text: "图形渲染模式（重启生效 · 兼容防闪退）"
                                    font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.ink
                                }
                                Label {
                                    textFormat: Text.PlainText
                                    text: "若切换独立预览窗或预览特效时遇到显卡驱动 / dxgi.dll 闪退，可改选 OpenGL 兼容或软件渲染模式"
                                    font.pixelSize: 11; color: Theme.muted; wrapMode: Text.Wrap; Layout.fillWidth: true
                                }
                            }
                            Md3SegmentedPill {
                                id: graphicsBackendPill
                                objectName: "graphicsBackendPill"
                                compact: true
                                currentId: page.settings.graphicsBackend || "auto"
                                model: [
                                    {id: "auto", label: "自动 (D3D11)", tip: "Windows 默认显卡加速渲染"},
                                    {id: "opengl", label: "OpenGL 兼容", tip: "规避 D3D11 / dxgi.dll 崩溃，保留硬件加速"},
                                    {id: "software", label: "软件渲染", tip: "纯 CPU 稳定绘制，彻底隔离显卡驱动故障"}
                                ]
                                onSelected: val => page.cmd("settings.set", {key: "graphicsBackend", value: val})
                            }
                        }
                    }

                    SettingRow {
                        title: "界面过渡与交互动效"
                        subtitle: "启用面板切换、弹窗弹出与分段滑块的弹簧过渡；关闭后所有切换立即到位，不影响视频与打轴性能"
                        checked: page.settings.motion !== false
                        onSwitchToggled: val => page.cmd("settings.set", {key: "motion", value: val})
                    }
                    SettingRow {
                        title: "默认显示画面字幕预览"
                        subtitle: "在视频预览窗口实时叠加当前工程的 ASS 特效与双语字幕排版"
                        checked: page.settings.subtitlePreview !== false
                        onSwitchToggled: val => page.cmd("settings.set", {key: "subtitlePreview", value: val})
                    }
                    SettingRow {
                        title: "播放器毛玻璃质感与柔光背景"
                        subtitle: "为播放控制面板启用半透明层次感表面"
                        checked: page.settings.playerGlass !== false
                        onSwitchToggled: val => page.cmd("settings.set", {key: "playerGlass", value: val})
                    }
                    SettingRow {
                        title: "视频预览画面圆角裁切"
                        subtitle: "让视频画布四角保持柔和圆角，关闭后显示为直角原始画幅边界"
                        checked: page.settings.playerRounded !== false
                        onSwitchToggled: val => page.cmd("settings.set", {key: "playerRounded", value: val})
                    }
                    SettingRow {
                        switchObjectName: "noWinImeCheck"
                        title: "非文字编辑态自动屏蔽系统输入法"
                        subtitle: "在时间轴浏览与快捷键打点时避免中文、日文输入法误触拦截按键，双击编辑歌词时自动恢复输入"
                        checked: page.settings.noWinIme !== false
                        onSwitchToggled: val => page.cmd("settings.set", {key: "noWinIme", value: val})
                    }
                }

                // =========================================================================
                // AE + PR + Aegisub Shortcut Center
                // =========================================================================
                Label {
                    textFormat: Text.PlainText
                    text: "快捷键配置中心（AE + PR 与 Aegisub 融合流派）"
                    font.pixelSize: 12; font.weight: Font.DemiBold; color: Theme.lilacDark; Layout.topMargin: 4
                }

                Rectangle {
                    id: shortcutsSectionCard
                    objectName: "shortcutsSectionCard"
                    Layout.fillWidth: true
                    implicitHeight: scSectionCol.implicitHeight + 28
                    radius: 12; color: Theme.paper; border.color: Theme.lineSoft

                    ColumnLayout {
                        id: scSectionCol
                        anchors.fill: parent; anchors.margins: 14; spacing: 12

                        // Top Preset & Master Conflict Switch Header
                        RowLayout {
                            Layout.fillWidth: true; spacing: 8
                            ColumnLayout {
                                Layout.fillWidth: true; spacing: 2
                                Label {
                                    textFormat: Text.PlainText
                                    text: "冲突键位分流对照卡"
                                    font.pixelSize: 14; font.weight: Font.Bold; color: Theme.ink
                                }
                                Label {
                                    textFormat: Text.PlainText
                                    text: "不冲突的双方神键（如 Ctrl+[/] 调图层、Ctrl+1~4 跳/设入出点、Ctrl+Shift+D 切分）已默认同时生效；以下 6 组冲突键可一键全选或逐项左右滑切："
                                    font.pixelSize: 11; color: Theme.label; wrapMode: Text.Wrap; Layout.fillWidth: true
                                }
                            }
                        }

                        Flow {
                            Layout.fillWidth: true; spacing: 8
                            ActionButton {
                                objectName: "shortcutsAllAePrBtn"
                                text: "全部采用 AE + PR（默认）"
                                compact: true
                                emphasized: !!page.shortcutsState.allAePr && (page.shortcutsState.basePreset || "ae_pr") === "ae_pr"
                                onClicked: page.cmd("shortcuts.setConflict", {group: "all", side: "ae_pr"})
                            }
                            ActionButton {
                                objectName: "shortcutsAllAegisubBtn"
                                text: "全部采用 Aegisub"
                                compact: true
                                emphasized: !!page.shortcutsState.allAegisub
                                onClicked: page.cmd("shortcuts.setConflict", {group: "all", side: "aegisub"})
                            }
                            ActionButton {
                                objectName: "shortcutsResetClassicBtn"
                                text: "恢复 Lyria 经典键位"
                                compact: true; quiet: true
                                onClicked: page.cmd("shortcuts.resetAll", {preset: "classic"})
                            }
                            ActionButton {
                                objectName: "shortcutsClearOverridesBtn"
                                visible: (page.shortcutsState.overrideCount || 0) > 0
                                text: "清空手动改键 (" + (page.shortcutsState.overrideCount || 0) + ")"
                                compact: true; destructive: true
                                onClicked: page.cmd("shortcuts.resetAll", {preset: page.shortcutsState.basePreset || "ae_pr"})
                            }
                        }

                        // Pairing-style 6 Conflict Rows with Persistent Spring-Gliding Switch & Card Backdrop
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            Repeater {
                                model: page.conflictGroups.length
                                Rectangle {
                                    id: cRow
                                    required property int index
                                    readonly property var groupData: page.conflictGroups[index] || ({})
                                    objectName: "conflictGroupRow_" + (groupData.id || index)
                                    readonly property bool isAegisub: groupData.side === "aegisub"
                                    property bool motionReady: false
                                    Component.onCompleted: Qt.callLater(function() { cRow.motionReady = true })

                                    Layout.fillWidth: true
                                    implicitHeight: Math.max(54, Math.max(aeCol.implicitHeight, aegCol.implicitHeight) + 18)
                                    radius: 9
                                    color: "#FAF8FD"
                                    border.color: "#E4DCF3"
                                    border.width: 1

                                    // Spring-gliding active card highlight that physically slides Left (AE+PR) <-> Right (Aegisub)
                                    Rectangle {
                                        id: conflictActiveBackdrop
                                        objectName: "conflictBackdrop_" + (cRow.groupData.id || cRow.index)
                                        readonly property Item activeCard: cRow.isAegisub ? aegCard : aeCard
                                        x: cRowLayout.x + activeCard.x
                                        y: cRowLayout.y + activeCard.y
                                        width: activeCard.width
                                        height: activeCard.height
                                        radius: 7
                                        color: cRow.isAegisub ? "#E4F0FE" : "#EDE4FC"
                                        border.width: 1
                                        border.color: cRow.isAegisub ? "#8BB8EE" : "#B497E7"

                                        Behavior on x {
                                            enabled: Theme.motionEnabled && cRow.motionReady
                                            SpringAnimation { spring: 4.3; damping: 0.56; epsilon: 0.25 }
                                        }
                                        Behavior on width {
                                            enabled: Theme.motionEnabled && cRow.motionReady
                                            SpringAnimation { spring: 4.3; damping: 0.56; epsilon: 0.25 }
                                        }
                                        Behavior on color {
                                            enabled: Theme.motionEnabled && cRow.motionReady
                                            ColorAnimation { duration: 185; easing.type: Easing.OutCubic }
                                        }
                                        Behavior on border.color {
                                            enabled: Theme.motionEnabled && cRow.motionReady
                                            ColorAnimation { duration: 185; easing.type: Easing.OutCubic }
                                        }
                                    }

                                    RowLayout {
                                        id: cRowLayout
                                        anchors.fill: parent
                                        anchors.leftMargin: 10; anchors.rightMargin: 10
                                        spacing: 10

                                        // Keycap Badge
                                        Rectangle {
                                            Layout.preferredWidth: 124
                                            implicitHeight: 28
                                            radius: 6
                                            color: "#EFE9FA"
                                            border.color: "#D3C4EE"
                                            Label {
                                                anchors.centerIn: parent
                                                textFormat: Text.PlainText
                                                text: cRow.groupData.keyLabel || ""
                                                font.family: "Consolas"
                                                font.pixelSize: 11
                                                font.weight: Font.Bold
                                                color: Theme.lilacDark
                                            }
                                        }

                                        // Left Side: AE + PR card
                                        Rectangle {
                                            id: aeCard
                                            Layout.fillWidth: true
                                            Layout.preferredWidth: 220
                                            implicitHeight: Math.max(aeCol.implicitHeight, aegCol.implicitHeight) + 10
                                            radius: 7
                                            color: cRow.isAegisub && aeHover.hovered ? "#22EDE4FC" : "transparent"
                                            Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 130 } }
                                            HoverHandler { id: aeHover }
                                            MouseArea {
                                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                                onClicked: if (cRow.groupData.id) page.cmd("shortcuts.setConflict", {group: cRow.groupData.id, side: "ae_pr"})
                                            }
                                            ColumnLayout {
                                                id: aeCol
                                                anchors.left: parent.left; anchors.right: parent.right
                                                anchors.verticalCenter: parent.verticalCenter
                                                anchors.margins: 7; spacing: 1
                                                Label {
                                                    textFormat: Text.PlainText
                                                    text: "AE + PR"
                                                    font.pixelSize: 10; font.weight: Font.Bold
                                                    color: !cRow.isAegisub ? "#4B2A8A" : Theme.muted
                                                    Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 160 } }
                                                }
                                                Label {
                                                    textFormat: Text.PlainText
                                                    text: cRow.groupData.aePrDesc || ""
                                                    font.pixelSize: 11
                                                    color: !cRow.isAegisub ? Theme.ink : Theme.muted
                                                    Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 160 } }
                                                    wrapMode: Text.Wrap; Layout.fillWidth: true
                                                }
                                            }
                                        }

                                        // Center Sliding Pill Switch
                                        Md3SegmentedPill {
                                            objectName: "conflictSwitch_" + (cRow.groupData.id || cRow.index)
                                            compact: true
                                            currentId: cRow.isAegisub ? "aegisub" : "ae_pr"
                                            model: [
                                                {id: "ae_pr", label: "◀ PR/AE"},
                                                {id: "aegisub", label: "Aegisub ▶"}
                                            ]
                                            onSelected: sideVal => {
                                                if (cRow.groupData.id) page.cmd("shortcuts.setConflict", {group: cRow.groupData.id, side: sideVal})
                                            }
                                        }

                                        // Right Side: Aegisub card
                                        Rectangle {
                                            id: aegCard
                                            Layout.fillWidth: true
                                            Layout.preferredWidth: 220
                                            implicitHeight: Math.max(aeCol.implicitHeight, aegCol.implicitHeight) + 10
                                            radius: 7
                                            color: !cRow.isAegisub && aegHover.hovered ? "#22E4F0FE" : "transparent"
                                            Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 130 } }
                                            HoverHandler { id: aegHover }
                                            MouseArea {
                                                anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                                                onClicked: if (cRow.groupData.id) page.cmd("shortcuts.setConflict", {group: cRow.groupData.id, side: "aegisub"})
                                            }
                                            ColumnLayout {
                                                id: aegCol
                                                anchors.left: parent.left; anchors.right: parent.right
                                                anchors.verticalCenter: parent.verticalCenter
                                                anchors.margins: 7; spacing: 1
                                                Label {
                                                    textFormat: Text.PlainText
                                                    text: "Aegisub"
                                                    font.pixelSize: 10; font.weight: Font.Bold
                                                    color: cRow.isAegisub ? "#1B4F91" : Theme.muted
                                                    Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 160 } }
                                                }
                                                Label {
                                                    textFormat: Text.PlainText
                                                    text: cRow.groupData.aegisubDesc || ""
                                                    font.pixelSize: 11
                                                    color: cRow.isAegisub ? Theme.ink : Theme.muted
                                                    Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 160 } }
                                                    wrapMode: Text.Wrap; Layout.fillWidth: true
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.lineSoft; Layout.topMargin: 4; Layout.bottomMargin: 2 }

                        // Full Custom Key Recorder Section
                        RowLayout {
                            Layout.fillWidth: true; spacing: 8
                            Label {
                                textFormat: Text.PlainText
                                text: "全量快捷键自由录制（点击键帽后按键盘即可修改，Backspace 置空）"
                                font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.ink
                                Layout.fillWidth: true
                            }
                            ActionButton {
                                objectName: "toggleInactiveShortcutsBtn"
                                visible: (page.shortcutsState.inactiveCount || 0) > 0 && page.shortcutFilterText.trim() === ""
                                compact: true
                                implicitHeight: 26
                                quiet: !page.showInactiveConflictItems
                                emphasized: page.showInactiveConflictItems
                                text: (page.showInactiveConflictItems ? "收起另一流派闲置项" : "显示另一流派闲置项")
                                      + " (" + (page.shortcutsState.inactiveCount || 0) + ")"
                                tip: "只看当前流派生效键位，或展开另一软件流派的未启用槽位以便单独改绑"
                                onClicked: page.showInactiveConflictItems = !page.showInactiveConflictItems
                            }
                            TextField {
                                id: scSearchField
                                objectName: "shortcutFilterInput"
                                Layout.preferredWidth: 190
                                implicitHeight: 28
                                placeholderText: "筛选功能或按键…"
                                font.pixelSize: 12
                                text: page.shortcutFilterText
                                onTextEdited: page.shortcutFilterText = text
                            }
                        }

                        Md3SegmentedPill {
                            id: shortcutCategoryPill
                            objectName: "shortcutCategoryPill"
                            compact: true
                            currentId: page.shortcutCategoryFilter
                            model: [
                                {id: "全部", label: "全部"},
                                {id: "播放与试听", label: "播放与试听"},
                                {id: "时间轴与打轴", label: "时间轴与打轴"},
                                {id: "歌词与图层特效", label: "歌词与图层特效"},
                                {id: "视图与全局工程", label: "视图与全局工程"}
                            ]
                            onSelected: catId => page.shortcutCategoryFilter = catId
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Repeater {
                                model: {
                                    var q = page.shortcutFilterText.trim().toLowerCase()
                                    var cat = page.shortcutCategoryFilter
                                    var out = []
                                    var all = page.shortcutItems
                                    for (var i = 0; i < all.length; ++i) {
                                        var it = all[i]
                                        if (!q && !page.showInactiveConflictItems && it.inactiveByConflict === true) continue
                                        if (cat !== "全部" && it.category !== cat) continue
                                        if (q && String(it.label).toLowerCase().indexOf(q) < 0
                                            && String(it.sequence || "").toLowerCase().indexOf(q) < 0) continue
                                        out.push(it)
                                    }
                                    return out
                                }
                                Rectangle {
                                    id: actRow
                                    required property var modelData
                                    readonly property bool isRec: page.recordingActionId === modelData.id
                                    Layout.fillWidth: true
                                    implicitHeight: 34
                                    radius: 7
                                    color: isRec ? "#F2EBFE" : (actRowHover.hovered ? "#F8F5FD" : "#FCFBFD")
                                    border.color: isRec ? Theme.lilac : (actRowHover.hovered ? "#DCCFF2" : "#ECE6F6")
                                    border.width: 1
                                    Behavior on color { enabled: Theme.motionEnabled; ColorAnimation { duration: 130 } }
                                    Behavior on border.color { enabled: Theme.motionEnabled; ColorAnimation { duration: 130 } }
                                    HoverHandler { id: actRowHover }

                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: 10; anchors.rightMargin: 10
                                        spacing: 8
                                        Label {
                                            textFormat: Text.PlainText
                                            text: actRow.modelData.category
                                            font.pixelSize: 10
                                            color: Theme.lilacDark
                                            Layout.preferredWidth: 88
                                        }
                                        Label {
                                            textFormat: Text.PlainText
                                            text: actRow.modelData.label
                                            font.pixelSize: 12
                                            color: Theme.ink
                                            Layout.fillWidth: true
                                            elide: Text.ElideRight
                                        }
                                        ActionButton {
                                            visible: !!actRow.modelData.isOverridden
                                            text: "恢复默认"
                                            compact: true; quiet: true; implicitHeight: 22
                                            onClicked: page.cmd("shortcuts.setOverride", {action: actRow.modelData.id, reset: true})
                                        }
                                        ActionButton {
                                            objectName: "shortcutRecordBtn_" + actRow.modelData.id
                                            Layout.preferredWidth: 176
                                            implicitHeight: 25
                                            compact: true
                                            emphasized: actRow.isRec || !!actRow.modelData.isOverridden
                                            text: actRow.isRec
                                                ? "请按键… (Esc取消)"
                                                : (actRow.modelData.sequence
                                                    ? actRow.modelData.sequence
                                                    : (actRow.modelData.inactiveByConflict ? "随分流未启用（点击绑定）" : "已置空（点击绑定）"))
                                            onClicked: {
                                                if (actRow.isRec) page.recordingActionId = ""
                                                else page.recordingActionId = actRow.modelData.id
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: backupCol.implicitHeight + 24
                    radius: 12; color: Theme.paper; border.color: Theme.lineSoft
                    ColumnLayout {
                        id: backupCol
                        anchors.fill: parent; anchors.margins: 14; spacing: 8
                        Label { textFormat: Text.PlainText; text: "工程管理与自动备份"; font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.ink }
                        Label { textFormat: Text.PlainText; text: "编辑过程中会按工程与独立会话自动生成本地安全快照，异常退出后可通过「恢复备份」选择分支找回；正式保存工程请使用 Ctrl + S。"; color: Theme.label; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
                        Flow {
                            Layout.fillWidth: true; spacing: 8
                            ActionButton { text: "打开工程"; onClicked: page.cmd("project.open") }
                            ActionButton { text: "恢复自动备份"; enabled: page.capabilities["project.recover"] === true; onClicked: page.cmd("project.recover") }
                            ActionButton { text: "KTV 字幕转换"; enabled: page.capabilities["ktv.convert"] === true; onClicked: page.cmd("ktv.convert") }
                            ActionButton { objectName: "settingsOnboardingButton"; text: "打开新手操作指引"; onClicked: page.cmd("onboarding.open") }
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: diagCol.implicitHeight + 24
                    radius: 12; color: Theme.paper; border.color: Theme.lineSoft
                    ColumnLayout {
                        id: diagCol
                        anchors.fill: parent; anchors.margins: 14; spacing: 8
                        Label { textFormat: Text.PlainText; text: "运行日志与问题诊断"; font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.ink }
                        Label { textFormat: Text.PlainText; text: "诊断日志仅记录程序运行状态与版本号，不包含歌词内容、文件路径或密钥信息，可供反馈问题时手动导出。"; color: Theme.label; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
                        Label {
                            textFormat: Text.PlainText
                            text: (page.state.diagnostics || {}).persistent === false ? "日志无法写入磁盘，本次仍可手动导出最近记录。" : (page.state.diagnostics || {}).temporary === true ? "默认日志目录无法写入，已改存至系统临时目录。" : "运行日志已安全保存在本地。"
                            color: Theme.muted; font.pixelSize: 11; wrapMode: Text.Wrap; Layout.fillWidth: true
                        }
                        Flow {
                            Layout.fillWidth: true; spacing: 8
                            ActionButton { objectName: "exportDiagnosticsButton"; text: "导出诊断日志"; glyph: "export"; enabled: page.capabilities["diagnostics.export"] === true; onClicked: page.cmd("diagnostics.export") }
                        }
                    }
                }
            }
    }
}
