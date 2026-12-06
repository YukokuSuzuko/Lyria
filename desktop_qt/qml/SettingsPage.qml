import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Panel {
    id: page
    objectName: "settingsPage"
    signal closeRequested()
    focus: visible
    Keys.onEscapePressed: event => {
        if (event.isAutoRepeat) { event.accepted = true; return }
        event.accepted = true
        page.closeRequested()
    }
    required property var controller
    required property var state
    readonly property var settings: state.settings || ({})
    readonly property var capabilities: state.capabilities || ({})
    function cmd(name, payload) { controller.command(name, payload || {}) }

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

    ScrollView {
        id: settingsScroll
        anchors.fill: parent; anchors.margins: 22
        contentWidth: availableWidth; clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        Item {
            width: settingsScroll.availableWidth
            implicitHeight: mainCol.implicitHeight + 16
            ColumnLayout {
                id: mainCol
                width: Math.min(880, parent.width)
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    ColumnLayout {
                        Layout.fillWidth: true; spacing: 2
                        Label { textFormat: Text.PlainText; text: "设置"; font.pixelSize: 20; font.weight: Font.Bold; color: Theme.ink }
                        Label { textFormat: Text.PlainText; text: "调整界面动效、播放预览、输入法保护与本地工程备份行为"; font.pixelSize: 12; color: Theme.label }
                    }
                    ActionButton { objectName: "closeSettingsButton"; text: "返回工作台（Esc）"; onClicked: page.closeRequested() }
                }

                Label { textFormat: Text.PlainText; text: "界面与播放预览"; font.pixelSize: 12; font.weight: Font.DemiBold; color: Theme.lilacDark; Layout.topMargin: 2 }

                ColumnLayout {
                    Layout.fillWidth: true; spacing: 7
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

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: backupCol.implicitHeight + 24
                    radius: 12; color: Theme.paper; border.color: Theme.lineSoft
                    ColumnLayout {
                        id: backupCol
                        anchors.fill: parent; anchors.margins: 14; spacing: 8
                        Label { textFormat: Text.PlainText; text: "工程管理与自动备份"; font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.ink }
                        Label { textFormat: Text.PlainText; text: "编辑过程中会自动生成本地安全快照，异常退出后可通过「恢复备份」找回；正式保存工程请使用 Ctrl + S。"; color: Theme.label; font.pixelSize: 12; wrapMode: Text.Wrap; Layout.fillWidth: true }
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
}
