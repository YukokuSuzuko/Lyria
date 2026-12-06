import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: palette
    objectName: "commandPalette"
    property var hostWindow: null
    property var controller: null
    property var state: ({})
    property string query: ""
    property int selectedIndex: 0

    signal actionRequested(string actionKey)

    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    width: Math.min(540, parent ? parent.width - 48 : 520)
    height: Math.min(410, innerCol.implicitHeight + 24)
    x: parent ? Math.round((parent.width - width) / 2) : 0
    y: parent ? Math.max(48, Math.round(parent.height * 0.13)) : 60
    padding: 12
    transformOrigin: Popup.Top

    Overlay.modal: Rectangle {
        color: "#44261D38"
        Behavior on opacity {
            enabled: Theme.motionEnabled
            NumberAnimation { duration: 140; easing.type: Easing.OutCubic }
        }
    }

    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: Theme.motionEnabled ? 135 : 0; easing.type: Easing.OutCubic }
        NumberAnimation { property: "scale"; from: Theme.motionEnabled ? 0.94 : 1.0; to: 1.0; duration: Theme.motionEnabled ? 205 : 0; easing.type: Easing.OutBack; easing.overshoot: 1.12 }
    }
    exit: Transition { }

    background: Rectangle {
        radius: 14
        color: "#FCFAFF"
        border.width: 1.5
        border.color: "#CBB8EC"
    }

    readonly property var allItems: [
        {key: "toggleFullWidth", title: (hostWindow && hostWindow.fullWidthReview) ? "返回四窗打轴工作台" : "切换全宽特效与卡拉 OK 工作台", hint: "四窗 / 全宽 / 特效 / 卡拉OK / 假名 / FX", shortcut: "F4"},
        {key: "stageImport", title: "前往「导入 / 画面识别」阶段", hint: "导入 / 视频 / 歌词 / OCR / 自动打轴", shortcut: ""},
        {key: "stageReview", title: "前往「歌词编辑与修轴」阶段", hint: "编辑 / 核对 / 时间轴 / 波形 / 频谱", shortcut: ""},
        {key: "stageExport", title: "前往「导出字幕与视频压制」页面", hint: "导出 / 压制 / ASS / SRT / LRC / MP4", shortcut: ""},
        {key: "quickSrt", title: "快速导出 SRT 字幕…", hint: "导出 / SRT / 字幕", shortcut: ""},
        {key: "revealExport", title: "打开上次导出文件所在文件夹", hint: "文件夹 / 目录 / 打开 / 导出位置", shortcut: ""},
        {key: "assCmd", title: "唤起底部 ASS 快捷标签命令行", hint: "ASS / 命令行 / 代码 / 标签 / fad / pos", shortcut: "Ctrl+K"},
        {key: "styleManager", title: "打开字幕样式管理器", hint: "样式 / 字体 / 描边 / 颜色 / ASS", shortcut: ""},
        {key: "subtitleLayout", title: "打开字幕位置与多句同屏排版设置…", hint: "位置 / 排版 / 双语 / 多行 / 1句 2句 3句 / 卡拉OK", shortcut: ""},
        {key: "fontPreview", title: "打开字体预览与缺字检测工具…", hint: "字体 / 预览 / 缺字 / 日文汉字", shortcut: ""},
        {key: "pairing", title: "打开原文与翻译配对工作台…", hint: "配对 / 翻译 / 双语 / 对齐", shortcut: ""},
        {key: "vocalSep", title: "打开伴奏与人声分离工具…", hint: "人声分离 / 伴奏 / UVR / 音轨", shortcut: ""},
        {key: "modelCenter", title: "打开模型下载与加速中心", hint: "模型 / 下载 / NextFire / Qwen / OCR / 权重", shortcut: ""},
        {key: "ocrSettings", title: "打开 OCR 识别参数设置", hint: "OCR / 采样 / 硬字幕 / 识别设置", shortcut: ""},
        {key: "accelSettings", title: "打开模型与硬件推理加速设置", hint: "加速 / GPU / DirectML / CUDA / CPU", shortcut: ""},
        {key: "mcpSettings", title: "打开 AI / MCP 本地接口设置…", hint: "MCP / AI / 端口 / 接口", shortcut: ""},
        {key: "projectOpen", title: "打开本地工程文件…", hint: "打开 / 工程 / lyria", shortcut: "Ctrl+O"},
        {key: "projectSave", title: "保存当前工程", hint: "保存 / 存档", shortcut: "Ctrl+S"},
        {key: "projectSaveAs", title: "当前工程另存为…", hint: "另存为 / 备份", shortcut: ""},
        {key: "projectRecover", title: "恢复自动备份快照", hint: "恢复 / 备份 / 崩溃找回", shortcut: ""},
        {key: "settingsPage", title: "打开常规与播放预览设置", hint: "设置 / 动效 / 圆角 / 输入法 / 预览", shortcut: ""},
        {key: "shortcuts", title: "查看快捷键与交互说明", hint: "快捷键 / 帮助 / 键盘 / 操作说明", shortcut: ""},
        {key: "softwareUpdate", title: "检查软件版本更新", hint: "更新 / 升级 / 新版本", shortcut: ""},
        {key: "about", title: "关于 Lyria 与版本更新日志", hint: "关于 / 更新日志 / GitHub / 版本", shortcut: ""},
        {key: "home", title: "返回欢迎启动页 / 最近工程", hint: "启动页 / 首页 / 新建 / 最近工程", shortcut: ""}
    ]

    readonly property var filteredItems: {
        var q = query.trim().toLowerCase()
        if (!q) return allItems
        var parts = q.split(/\s+/)
        var out = []
        for (var i = 0; i < allItems.length; ++i) {
            var item = allItems[i]
            var hay = (item.title + " " + item.hint + " " + item.shortcut).toLowerCase()
            var ok = true
            for (var k = 0; k < parts.length; ++k) {
                if (hay.indexOf(parts[k]) === -1) { ok = false; break }
            }
            if (ok) out.push(item)
        }
        return out
    }

    onFilteredItemsChanged: selectedIndex = 0

    function openPalette() {
        query = ""
        selectedIndex = 0
        open()
        Qt.callLater(function() {
            searchInput.forceActiveFocus()
        })
    }

    function togglePalette() {
        if (visible) close()
        else openPalette()
    }

    function triggerIndex(idx) {
        if (idx < 0 || idx >= filteredItems.length) return
        var chosen = filteredItems[idx].key
        close()
        actionRequested(chosen)
    }

    ColumnLayout {
        id: innerCol
        width: parent.width
        spacing: 8

        TextField {
            id: searchInput
            objectName: "commandPaletteInput"
            Layout.fillWidth: true
            implicitHeight: 38
            leftPadding: 12; rightPadding: 12
            font.family: Theme.fontFamily; font.pixelSize: 13
            color: Theme.ink
            placeholderText: "搜索软件功能（例如：样式、分离、全宽、导出、假名、设置…）"
            placeholderTextColor: Theme.faint
            selectByMouse: true
            text: palette.query
            onTextEdited: palette.query = text
            background: Rectangle {
                radius: 9
                color: "#FFFFFF"
                border.width: searchInput.activeFocus ? 1.5 : 1
                border.color: searchInput.activeFocus ? Theme.lilac : Theme.line
            }
            Keys.onDownPressed: event => {
                if (palette.filteredItems.length > 0) {
                    palette.selectedIndex = (palette.selectedIndex + 1) % palette.filteredItems.length
                    cmdList.positionViewAtIndex(palette.selectedIndex, ListView.Contain)
                }
                event.accepted = true
            }
            Keys.onUpPressed: event => {
                if (palette.filteredItems.length > 0) {
                    palette.selectedIndex = (palette.selectedIndex - 1 + palette.filteredItems.length) % palette.filteredItems.length
                    cmdList.positionViewAtIndex(palette.selectedIndex, ListView.Contain)
                }
                event.accepted = true
            }
            Keys.onReturnPressed: event => { palette.triggerIndex(palette.selectedIndex); event.accepted = true }
            Keys.onEnterPressed: event => { palette.triggerIndex(palette.selectedIndex); event.accepted = true }
            Keys.onEscapePressed: event => { palette.close(); event.accepted = true }
        }

        ListView {
            id: cmdList
            objectName: "commandPaletteList"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(308, Math.max(42, contentHeight))
            clip: true
            spacing: 2
            boundsBehavior: Flickable.StopAtBounds
            model: palette.filteredItems
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            delegate: Rectangle {
                id: rowItem
                required property var modelData
                required property int index
                objectName: "commandPaletteItem_" + modelData.key
                width: cmdList.width
                height: 34
                radius: 7
                readonly property bool isCurrent: index === palette.selectedIndex
                color: isCurrent ? "#EBE1FC" : (rowMouse.containsMouse ? "#F5F0FC" : "transparent")

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 10; anchors.rightMargin: 10
                    spacing: 8
                    Label {
                        Layout.fillWidth: true
                        textFormat: Text.PlainText
                        text: rowItem.modelData.title
                        font.pixelSize: 12
                        font.weight: rowItem.isCurrent ? Font.DemiBold : Font.Normal
                        color: rowItem.isCurrent ? "#482686" : Theme.ink
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        visible: rowItem.modelData.shortcut.length > 0
                        radius: 5
                        color: rowItem.isCurrent ? "#DFD0F9" : "#F1EDF8"
                        border.width: 1
                        border.color: rowItem.isCurrent ? "#C4AEEF" : "#E1DAE9"
                        implicitWidth: scText.implicitWidth + 10
                        implicitHeight: 20
                        Label {
                            id: scText
                            anchors.centerIn: parent
                            textFormat: Text.PlainText
                            text: rowItem.modelData.shortcut
                            font.family: "Consolas"
                            font.pixelSize: 10
                            color: rowItem.isCurrent ? "#4B2A8A" : Theme.label
                        }
                    }
                }
                MouseArea {
                    id: rowMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onEntered: palette.selectedIndex = rowItem.index
                    onClicked: palette.triggerIndex(rowItem.index)
                }
            }

            Label {
                anchors.centerIn: parent
                visible: palette.filteredItems.length === 0
                textFormat: Text.PlainText
                text: "没有找到匹配的功能，换个关键词试试"
                font.pixelSize: 12
                color: Theme.muted
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Label { textFormat: Text.PlainText; text: "↑↓ 选择   Enter 执行   Esc 关闭"; font.pixelSize: 10; color: Theme.muted }
            Item { Layout.fillWidth: true }
            Label { textFormat: Text.PlainText; text: palette.filteredItems.length + " 项可用操作"; font.pixelSize: 10; color: Theme.muted }
        }
    }
}
