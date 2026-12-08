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

    readonly property bool isStartup: state.startupVisible === true
    readonly property var scBindings: ((state.shortcuts || {}).bindings) || ({})
    function scLabel(actId, fallback) {
        return (actId in scBindings) ? String(scBindings[actId] || "") : String(fallback || "")
    }

    readonly property var allItems: [
        {key: "toggleFullWidth", available: !isStartup, title: (hostWindow && hostWindow.fullWidthReview) ? "返回四窗打轴工作台" : "切换全宽特效与卡拉 OK 工作台", hint: "四窗 / 全宽 / 特效 / 卡拉OK / 假名 / FX", keywords: "fullwidth karaoke ktv fx quanKuan kalaok jiaming qk kl", shortcut: scLabel("toggleFullWidth", "F4")},
        {key: "toggleDetachedVideo", available: !isStartup, title: (((state.view || {}).videoDetached) ? "归位嵌回独立悬浮视频窗" : "拆出独立悬浮视频预览窗"), hint: "独立窗 / 悬浮 / 双屏 / 置顶 / 视频预览", keywords: "detach float popout video window duli xuanfu shipinchuang dl xf", shortcut: scLabel("toggleDetachedVideo", "Ctrl+Shift+W")},
        {key: "halfSpeed", available: !isStartup, title: "切换 0.5x 慢速播放（卡拉 OK 精修推荐）", hint: "倍速 / 慢放 / 0.5x / 打轴 / 敲拍", keywords: "speed slow rate 0.5x beisu mansu bs mf", shortcut: ""},
        {key: "resetSpeed", available: !isStartup, title: "恢复 1.0x 正常播放倍速", hint: "倍速 / 原速 / 1.0x / 播放速度", keywords: "speed normal reset 1.0x beisu yuansu bs ys", shortcut: scLabel("speedReset", "Alt+Backspace")},
        {key: "stageImport", available: !isStartup, title: "前往「导入 / 画面识别」阶段", hint: "导入 / 视频 / 歌词 / OCR / 自动打轴", keywords: "import video ocr daoru shipin dr", shortcut: ""},
        {key: "stageReview", available: !isStartup, title: "前往「歌词编辑与修轴」阶段", hint: "编辑 / 核对 / 时间轴 / 波形 / 频谱", keywords: "review edit timeline waveform bianji hedui shijianzhou bj hd", shortcut: ""},
        {key: "stageExport", available: !isStartup, title: "前往「导出字幕与视频压制」页面", hint: "导出 / 压制 / ASS / SRT / LRC / MP4", keywords: "export burn hardsub ass srt mp4 daochu yazhi dc yz", shortcut: ""},
        {key: "quickSrt", available: !isStartup && (state.rowCount || 0) > 0, title: "快速导出 SRT 字幕…", hint: "导出 / SRT / 字幕", keywords: "quick export srt daochu zimu dc", shortcut: ""},
        {key: "revealExport", available: true, title: "打开上次导出文件所在文件夹", hint: "文件夹 / 目录 / 打开 / 导出位置", keywords: "reveal folder directory export wenjianjia mulu daochu wjj", shortcut: ""},
        {key: "assCmd", available: !isStartup, title: "唤起底部 ASS 快捷标签命令行", hint: "ASS / 命令行 / 代码 / 标签 / fad / pos", keywords: "ass command tag bar minglinghang biaoqian", shortcut: scLabel("toggleAssBar", "Ctrl+K")},
        {key: "styleManager", available: !isStartup && !state.candidateReadOnly, title: "打开字幕样式管理器", hint: "样式 / 字体 / 描边 / 颜色 / ASS", keywords: "style font color outline yangshi ziti ys zt", shortcut: ""},
        {key: "subtitleLayout", available: !isStartup && !state.candidateReadOnly, title: "打开字幕位置与多句同屏排版设置…", hint: "位置 / 排版 / 双语 / 多行 / 1句 2句 3句 / 卡拉OK", keywords: "layout position bilingual ktv weizhi paiban shuangyu wz pb", shortcut: ""},
        {key: "fontPreview", available: true, title: "打开字体预览与缺字检测工具…", hint: "字体 / 预览 / 缺字 / 日文汉字", keywords: "font preview missing glyph ziti yulan quezi zt yl", shortcut: ""},
        {key: "pairing", available: !isStartup && !state.candidateReadOnly, title: "打开原文与翻译配对工作台…", hint: "配对 / 翻译 / 双语 / 对齐", keywords: "pair align translation bilingual peidui fanyi pd fy", shortcut: ""},
        {key: "vocalSep", available: true, title: "打开伴奏与人声分离工具…", hint: "人声分离 / 伴奏 / UVR / 音轨", keywords: "vocal separate stem uvr rensheng fenli banzou rs fl", shortcut: ""},
        {key: "modelCenter", available: true, title: "打开模型下载与加速中心", hint: "模型 / 下载 / NextFire / Qwen / OCR / 权重", keywords: "model download center nextfire qwen moxing xiazai mx xz", shortcut: ""},
        {key: "ocrSettings", available: !isStartup, title: "打开 OCR 识别参数设置", hint: "OCR / 采样 / 硬字幕 / 识别设置", keywords: "ocr setting region shibie canshu", shortcut: ""},
        {key: "accelSettings", available: true, title: "打开模型与硬件推理加速设置", hint: "加速 / GPU / DirectML / CUDA / CPU", keywords: "gpu cuda directml cpu acceleration jiasu yingjian js", shortcut: ""},
        {key: "mcpSettings", available: true, title: "打开 AI / MCP 本地接口设置…", hint: "MCP / AI / 端口 / 接口", keywords: "mcp ai server port jiekou duankou", shortcut: ""},
        {key: "projectOpen", available: true, title: "打开本地工程文件…", hint: "打开 / 工程 / lyria", keywords: "open project file dakai gongcheng dk gc", shortcut: scLabel("openProject", "Ctrl+O")},
        {key: "projectSave", available: !isStartup, title: "保存当前工程", hint: "保存 / 存档", keywords: "save project baocun cundang bc", shortcut: scLabel("saveProject", "Ctrl+S")},
        {key: "projectSaveAs", available: !isStartup, title: "当前工程另存为…", hint: "另存为 / 备份", keywords: "save as copy lingcunwei lcw", shortcut: scLabel("saveProjectAs", "Ctrl+Shift+S")},
        {key: "projectRecover", available: true, title: "恢复自动备份快照", hint: "恢复 / 备份 / 崩溃找回", keywords: "recover backup crash huifu beifen hf bf", shortcut: ""},
        {key: "settingsPage", available: true, title: "打开常规、低配画质与快捷键设置", hint: "设置 / 快捷键 / Aegisub / PR / AE / 画质 / 动效", keywords: "settings preferences shortcut keymap aegisub pr ae lowspec quality shezhi kuaijiejian huazhi sz kjj", shortcut: scLabel("openShortcutSettings", "Ctrl+Alt+K")},
        {key: "shortcuts", available: true, title: "查看快捷键与交互说明", hint: "快捷键 / 帮助 / 键盘 / 操作说明", keywords: "shortcuts hotkeys help keyboard kuaijiejian bangzhu kjj", shortcut: ""},
        {key: "softwareUpdate", available: true, title: "检查软件版本更新", hint: "更新 / 升级 / 新版本", keywords: "update upgrade version gengxin shengji gx", shortcut: ""},
        {key: "about", available: true, title: "关于 Lyria 与版本更新日志", hint: "关于 / 更新日志 / GitHub / 版本", keywords: "about changelog github version guanyu rizhi gy", shortcut: ""},
        {key: "home", available: !isStartup, title: "返回欢迎启动页 / 最近工程", hint: "启动页 / 首页 / 新建 / 最近工程", keywords: "home welcome start recent shouye qidongye sy", shortcut: ""}
    ]

    readonly property var filteredItems: {
        var q = query.trim().toLowerCase()
        var avail = []
        for (var a = 0; a < allItems.length; ++a) {
            if (allItems[a].available !== false) avail.push(allItems[a])
        }
        if (!q) return avail
        var parts = q.split(/\s+/)
        var out = []
        for (var i = 0; i < avail.length; ++i) {
            var item = avail[i]
            var hay = (item.title + " " + item.hint + " " + (item.keywords || "") + " " + item.shortcut).toLowerCase()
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
