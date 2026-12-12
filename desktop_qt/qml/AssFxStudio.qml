import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: studio
    objectName: "fullAssFxStudio"
    required property var controller
    required property var state
    required property var currentCue
    required property var previewStage
    property var media: ({})
    property bool editable: true
    property int multiCount: 0
    property string activeCategory: "glow" // glow | grad | fad | trans | clip | svg | karaoke

    // Live slider/parameter state (solid L0 glow + unbordered L1 top color)
    property real glowBlur: 10.0
    property real glowBord: 0.0
    property string glowColor: "#B58CFF"
    property string glowTopColor: "#FFFFFF"
    property bool glowStripTopOutline: true
    property int glowAlpha: 0
    property real glowOffsetX: 0
    property real glowOffsetY: 0
    property bool glowStackMode: false

    property string gradStart: "#FF9EC4"
    property string gradEnd: "#B58CFF"
    property string gradMode: "char_1c"

    property int fadeInMs: 200
    property int fadeOutMs: 200

    property real trFrz: 0
    property real trFrx: 0
    property real trFry: 0
    property real trFscx: 100
    property real trFscy: 100
    property real trFax: 0
    property bool trUseMove: false

    // SVG preset / inline vs standalone mode
    property string svgMode: "inline" // "inline" | "standalone"
    property string selectedSvgPreset: "gold_star"
    property string svgColor: "#FFD452"
    property string svgOutlineColor: "#E67E00"
    property real svgInlineScalePct: 95
    property real svgStandaloneSize: 180
    property real svgBord: 1.5
    property int svgLayer: 1

    // ColorWheelPopup binding target
    property string activeColorTarget: ""

    readonly property var fxPresetCatalog: studio.controller && studio.controller.fxPresets ? studio.controller.fxPresets : ((state.fullReview || {}).fxPresets || [])
    readonly property var svgPresetCatalog: studio.controller && studio.controller.svgPresets ? studio.controller.svgPresets : ((state.fullReview || {}).svgPresets || [])
    readonly property var activePresets: categoryPresets(activeCategory)
    readonly property string cueSyncSignature: [
        currentCue.cueId || "",
        currentCue.assLayer !== undefined ? currentCue.assLayer : 0,
        currentCue.assPrefixTags || "",
        currentCue.assOffsetX || 0,
        currentCue.assOffsetY || 0
    ].join("\x1f")

    function cmd(name, data) { return controller ? controller.command(name, data || {}) : false }
    function ensureTargetCue() {
        if (!studio.editable) return false
        if (studio.currentCue && studio.currentCue.cueId) return true
        return !!studio.cmd("ass.createSampleCue", {})
    }
    function categoryPresets(cat) {
        var all = fxPresetCatalog || []
        var out = []
        for (var i = 0; i < all.length; ++i) if (all[i].category === cat) out.push(all[i])
        return out
    }
    function openColorWheel(targetKey, initialHex, title, anchorItem) {
        activeColorTarget = targetKey
        wheelPicker.titleText = title || "选择颜色"
        wheelPicker.selectedColor = /^#[0-9A-Fa-f]{6}$/.test(String(initialHex || "").trim()) ? String(initialHex).trim().toUpperCase() : "#FFFFFF"
        wheelPicker.parseHexToHsv(wheelPicker.selectedColor)
        if (anchorItem) {
            var pt = anchorItem.mapToItem(studio, 0, anchorItem.height + 4)
            wheelPicker.x = Math.max(8, Math.min(studio.width - wheelPicker.width - 8, pt.x))
            wheelPicker.y = Math.max(8, Math.min(studio.height - 220, pt.y))
        }
        wheelPicker.open()
    }
    function syncFromCue() {
        var cue = currentCue || ({})
        if (!assCodeInput.activeFocus) assCodeInput.text = cue.assPrefixTags || ""
        layerSpin.value = cue.assLayer !== undefined ? cue.assLayer : 0
        glowOffsetX = cue.assOffsetX || 0
        glowOffsetY = cue.assOffsetY || 0
        if (previewStage) {
            previewStage.offsetX = glowOffsetX
            previewStage.offsetY = glowOffsetY
        }
        if (controller && controller.parseAssFx && cue.assPrefixTags) {
            var parsed = controller.parseAssFx(cue.assPrefixTags)
            if (parsed.fadeInMs !== undefined) fadeInMs = parsed.fadeInMs
            if (parsed.fadeOutMs !== undefined) fadeOutMs = parsed.fadeOutMs
            if (parsed.frz !== undefined) trFrz = parsed.frz
            if (parsed.frx !== undefined) trFrx = parsed.frx
            if (parsed.fry !== undefined) trFry = parsed.fry
            if (parsed.fscx !== undefined) trFscx = parsed.fscx
            if (parsed.fscy !== undefined) trFscy = parsed.fscy
            if (parsed.fax !== undefined) trFax = parsed.fax
            if (previewStage) {
                if (parsed.moveX1 !== undefined) {
                    trUseMove = true
                    previewStage.moveX1 = parsed.moveX1; previewStage.moveY1 = parsed.moveY1
                    previewStage.moveX2 = parsed.moveX2; previewStage.moveY2 = parsed.moveY2
                }
                if (parsed.orgX !== undefined) {
                    previewStage.orgX = parsed.orgX; previewStage.orgY = parsed.orgY
                }
                if (parsed.clip) {
                    previewStage.clipX1 = parsed.clip.x1; previewStage.clipY1 = parsed.clip.y1
                    previewStage.clipX2 = parsed.clip.x2; previewStage.clipY2 = parsed.clip.y2
                    previewStage.clipInverse = !!parsed.clip.inverse
                }
            }
        }
        updateGizmoMode()
    }
    function updateGizmoMode() {
        if (!previewStage) return
        if (activeCategory === "glow") previewStage.gizmoMode = "offset"
        else if (activeCategory === "trans") previewStage.gizmoMode = "move"
        else if (activeCategory === "clip") previewStage.gizmoMode = "clip"
        else previewStage.gizmoMode = "none"
    }

    onCueSyncSignatureChanged: syncFromCue()
    onActiveCategoryChanged: updateGizmoMode()
    Component.onCompleted: syncFromCue()

    ColorWheelPopup {
        id: wheelPicker
        objectName: "studioColorWheelPopup"
        onColorPicked: hex => {
            if (studio.activeColorTarget === "glow") studio.glowColor = hex
            else if (studio.activeColorTarget === "glowTop") studio.glowTopColor = hex
            else if (studio.activeColorTarget === "gradStart") studio.gradStart = hex
            else if (studio.activeColorTarget === "gradEnd") studio.gradEnd = hex
            else if (studio.activeColorTarget === "svgFill") studio.svgColor = hex
            else if (studio.activeColorTarget === "svgOutline") studio.svgOutlineColor = hex
        }
    }

    Connections {
        target: studio.previewStage
        function onOffsetCommitted(dx, dy) {
            studio.glowOffsetX = dx; studio.glowOffsetY = dy
            if (studio.currentCue && studio.currentCue.isGlowLayer) {
                studio.cmd("ass.setCueFx", {ids: [studio.currentCue.cueId], offsetX: dx, offsetY: dy})
            } else if (studio.currentCue && studio.currentCue.cueId) {
                studio.cmd("ass.applyGlow", {
                    scope: "selected", ids: [studio.currentCue.cueId],
                    blur: studio.glowBlur, bord: studio.glowBord,
                    glowColor: studio.glowColor, glowAlpha: studio.glowAlpha,
                    topColor: studio.glowTopColor, stripTopOutline: studio.glowStripTopOutline,
                    offsetX: dx, offsetY: dy
                })
            }
        }
        function onMoveCommitted(x1, y1, x2, y2) {
            studio.trUseMove = true
            studio.cmd("ass.applyTransform", {moveX1: x1, moveY1: y1, moveX2: x2, moveY2: y2})
        }
        function onOrgCommitted(ox, oy) {
            studio.cmd("ass.applyTransform", {orgX: ox, orgY: oy})
        }
        function onClipCommitted(x1, y1, x2, y2, inv) {
            studio.cmd("ass.applyClip", {x1: x1, y1: y1, x2: x2, y2: y2, inverse: inv})
        }
    }

    radius: 10
    clip: true
    color: Theme.paper
    border.color: Theme.line
    border.width: 1
    implicitHeight: Math.max(276, mainStudioCol.implicitHeight + 16)

    ColumnLayout {
        id: mainStudioCol
        anchors.fill: parent
        anchors.margins: 8
        spacing: 5

        // 1. Header Bar: Active FX & Karaoke Tab Switcher + Confirm + Confirm Next
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Rectangle {
                radius: 6; color: Theme.lilacSoft; border.color: "#D9CCF0"
                implicitHeight: 22; implicitWidth: scopeBadge.implicitWidth + 14
                Label {
                    id: scopeBadge; anchors.centerIn: parent
                    textFormat: Text.PlainText; renderType: Text.NativeRendering
                    font.pixelSize: 11; color: Theme.lilacDark; font.weight: Font.Medium
                    text: studio.multiCount > 1 ? ("已勾选 " + studio.multiCount + " 句") : (studio.currentCue.number ? ("当前 #" + studio.currentCue.number) : (!studio.editable ? "只读候选" : "就绪 · 点特效自动建句"))
                }
            }

            ActionButton {
                objectName: "fullDuplicateLayerBtn"
                text: "同轴复制 L0"; compact: true; focusPolicy: Qt.NoFocus
                enabled: studio.editable && !studio.currentCue.locked
                onClicked: {
                    if (!studio.ensureTargetCue()) return
                    studio.cmd("ass.duplicateLayer", {targetLayer: 0, topLayer: 1, selectNew: true})
                }
            }

            Item { Layout.fillWidth: true }

            ActionButton {
                objectName: "fullConfirmBtn"
                text: studio.currentCue.confirmed ? "已确认" : "确认"
                compact: true; emphasized: !!studio.currentCue.confirmed
                focusPolicy: Qt.NoFocus
                enabled: studio.editable && !!studio.currentCue.cueId && !studio.currentCue.locked
                onClicked: studio.cmd("row.confirm", {id: studio.currentCue.cueId, value: !studio.currentCue.confirmed})
            }
            ActionButton {
                objectName: "fullConfirmNextBtn"
                text: "确认下一句"
                compact: true; primary: true
                focusPolicy: Qt.NoFocus
                enabled: studio.editable && !!studio.currentCue.cueId && !studio.currentCue.locked
                onClicked: studio.cmd("row.confirmNext", {id: studio.currentCue.cueId})
            }
        }

        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.lineSoft }

        // 2. Multi-selection batch bar
        Rectangle {
            objectName: "fullBatchActionBar"
            visible: studio.multiCount > 1
            Layout.fillWidth: true
            implicitHeight: 30
            radius: 7; color: "#F4EEFC"; border.color: "#D6C5F0"
            RowLayout {
                anchors.fill: parent; anchors.leftMargin: 8; anchors.rightMargin: 8; spacing: 6
                Label {
                    textFormat: Text.PlainText; font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.lilacDark
                    text: "批量操作 (" + studio.multiCount + " 句):"
                }
                ActionButton {
                    objectName: "fullBatchDuplicateLayerBtn"
                    text: "同轴复制为 L0"
                    compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus; enabled: studio.editable
                    onClicked: studio.cmd("ass.duplicateLayer", {targetLayer: 0, topLayer: 1, selectNew: true})
                }
                ActionButton {
                    objectName: "fullBatchConfirmBtn"
                    text: "批量确认"
                    compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus; enabled: studio.editable
                    onClicked: studio.cmd("review.confirmSelected", {confirmed: true})
                }
                ActionButton {
                    objectName: "fullBatchClearFxBtn"
                    text: "批量清特效"
                    compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus; enabled: studio.editable
                    onClicked: studio.cmd("ass.setCueFx", {clear: true})
                }
                Item { Layout.fillWidth: true }
                ActionButton {
                    text: "清空勾选"; compact: true; quiet: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                    onClicked: studio.cmd("review.clearSelection", {})
                }
            }
        }

        // 3. FX Category Tabs + Tuner (no redundant outer wrapper)
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 6

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 30
                radius: 8; color: "#F4F0FA"; border.color: "#E8DFF5"
                Flow {
                    id: fxTabBar
                    objectName: "fullFxTabBar"
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.left: parent.left; anchors.right: parent.right
                    anchors.leftMargin: 3; anchors.rightMargin: 3
                    spacing: 3
                    Repeater {
                        model: [
                            {id: "glow", label: "发光光晕"},
                            {id: "grad", label: "渐变染色"},
                            {id: "fad", label: "淡入淡出"},
                            {id: "trans", label: "位移透视"},
                            {id: "clip", label: "裁剪遮罩"},
                            {id: "svg", label: "SVG 图形"},
                            {id: "karaoke", label: "卡拉 OK"}
                        ]
                        delegate: ActionButton {
                            required property var modelData
                            objectName: "fullFxTab_" + modelData.id
                            text: modelData.label
                            compact: true; implicitHeight: 24
                            focusPolicy: Qt.NoFocus
                            emphasized: studio.activeCategory === modelData.id
                            quiet: studio.activeCategory !== modelData.id
                            onClicked: studio.activeCategory = modelData.id
                        }
                    }
                }
            }

            ColumnLayout {
                objectName: "fullFxBodyContainer"
                Layout.fillWidth: true
                spacing: 6

                // Curated presets: 5x2 uniform Grid for grad, Flow for other categories
                GridLayout {
                    visible: studio.activeCategory === "grad"
                    objectName: "gradPresetGrid"
                    Layout.fillWidth: true
                    columns: 5; columnSpacing: 5; rowSpacing: 5
                    Repeater {
                        model: studio.activeCategory === "grad" ? studio.activePresets : []
                        delegate: Rectangle {
                            required property var modelData
                            objectName: "fullPresetCard_" + modelData.id
                            Layout.fillWidth: true
                            Layout.preferredWidth: 112
                            height: 28
                            radius: 7
                            opacity: (studio.editable && !studio.currentCue.locked) ? 1.0 : 0.45
                            color: gradPresetHover.containsMouse ? "#EFE7FA" : "#F8F5FC"
                            border.color: gradPresetHover.containsMouse ? "#B599E8" : "#E5DCF4"
                            RowLayout {
                                anchors.fill: parent; anchors.leftMargin: 7; anchors.rightMargin: 7; spacing: 5
                                Label {
                                    Layout.fillWidth: true; elide: Text.ElideRight
                                    textFormat: Text.PlainText; renderType: Text.NativeRendering
                                    text: modelData.name
                                    font.pixelSize: 10; font.weight: Font.DemiBold; color: Theme.ink
                                }
                                Rectangle {
                                    implicitWidth: 28; height: 8; radius: 3
                                    border.width: 0.5; border.color: "#D4CBE6"
                                    gradient: Gradient {
                                        orientation: Gradient.Horizontal
                                        GradientStop { position: 0.0; color: (modelData.params || {}).start_color || "#FF9EC4" }
                                        GradientStop { position: 1.0; color: (modelData.params || {}).end_color || "#B58CFF" }
                                    }
                                }
                            }
                            ToolTip.visible: gradPresetHover.containsMouse && !!(modelData.description || "")
                            ToolTip.text: modelData.description || ""
                            ToolTip.delay: 500
                            MouseArea {
                                id: gradPresetHover; anchors.fill: parent; hoverEnabled: true
                                enabled: studio.editable && !studio.currentCue.locked
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    var pr = modelData.params || ({})
                                    studio.gradStart = pr.start_color || "#FF9EC4"
                                    studio.gradEnd = pr.end_color || "#B58CFF"
                                    studio.gradMode = pr.grad_mode || "char_1c"
                                    if (!studio.ensureTargetCue()) return
                                    var applyPayload = {presetId: modelData.id, scope: "selected"}
                                    if (modelData.category === "glow" && studio.glowStackMode) applyPayload.stack = true
                                    studio.cmd("ass.applyPreset", applyPayload)
                                }
                            }
                        }
                    }
                }

                Flow {
                    visible: studio.activeCategory !== "svg" && studio.activeCategory !== "grad" && studio.activeCategory !== "karaoke"
                    Layout.fillWidth: true
                    spacing: 5
                    Repeater {
                        model: (studio.activeCategory !== "grad" && studio.activeCategory !== "svg" && studio.activeCategory !== "karaoke") ? studio.activePresets : []
                        delegate: Rectangle {
                            required property var modelData
                            objectName: "fullPresetCard_" + modelData.id
                            width: Math.max(124, presetRow.implicitWidth + 18)
                            height: 28
                            radius: 7
                            opacity: (studio.editable && !studio.currentCue.locked) ? 1.0 : 0.45
                            color: presetHover.containsMouse ? "#EFE7FA" : "#F8F5FC"
                            border.color: presetHover.containsMouse ? "#B599E8" : "#E5DCF4"
                            RowLayout {
                                id: presetRow
                                anchors.fill: parent
                                anchors.leftMargin: 9; anchors.rightMargin: 9
                                spacing: 6
                                Label {
                                    textFormat: Text.PlainText
                                    renderType: Text.NativeRendering
                                    text: modelData.name
                                    font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.ink
                                }
                                Rectangle {
                                    visible: !!(modelData.badge || "")
                                    radius: 4; color: "#E7DCF8"; implicitHeight: 16; implicitWidth: badgeLbl.implicitWidth + 8
                                    Label {
                                        id: badgeLbl; anchors.centerIn: parent
                                        textFormat: Text.PlainText; renderType: Text.NativeRendering
                                        text: modelData.badge; font.pixelSize: 10; color: Theme.lilacDark
                                    }
                                }
                            }
                            ToolTip.visible: presetHover.containsMouse && !!(modelData.description || "")
                            ToolTip.text: modelData.description || ""
                            ToolTip.delay: 500
                            MouseArea {
                                id: presetHover; anchors.fill: parent; hoverEnabled: true
                                enabled: studio.editable && !studio.currentCue.locked
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    var pr = modelData.params || ({})
                                    if (modelData.category === "glow") {
                                        studio.glowBlur = pr.blur !== undefined ? pr.blur : 10
                                        studio.glowBord = pr.bord !== undefined ? pr.bord : 0
                                        studio.glowColor = pr.glow_color || "#B58CFF"
                                        studio.glowTopColor = pr.top_color || "#FFFFFF"
                                        studio.glowStripTopOutline = pr.strip_top_outline !== false
                                        studio.glowAlpha = pr.glow_alpha !== undefined ? pr.glow_alpha : 0
                                        studio.glowOffsetX = pr.offset_x || 0
                                        studio.glowOffsetY = pr.offset_y || 0
                                    } else if (modelData.category === "fad") {
                                        studio.fadeInMs = pr.fade_in_ms !== undefined ? pr.fade_in_ms : 200
                                        studio.fadeOutMs = pr.fade_out_ms !== undefined ? pr.fade_out_ms : 200
                                    }
                                    if (!studio.ensureTargetCue()) return
                                    var applyPayload = {presetId: modelData.id, scope: "selected"}
                                    if (modelData.category === "glow" && studio.glowStackMode) applyPayload.stack = true
                                    studio.cmd("ass.applyPreset", applyPayload)
                                }
                            }
                        }
                    }
                }

                // --- Category 1: Solid Two-Layer Glow + Top Color + Offset ---
                GridLayout {
                    visible: studio.activeCategory === "glow"
                    Layout.fillWidth: true
                    columns: 4; columnSpacing: 8; rowSpacing: 5
                    Label { text: "边缘虚化"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "glowBlurSlider"; Layout.fillWidth: true; Layout.minimumWidth: 136; from: 0; to: 30; stepSize: 0.5; value: studio.glowBlur; showValue: true; onMoved: studio.glowBlur = Math.round(value * 10) / 10 }
                    Label { text: "外扩描边"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "glowBordSlider"; Layout.fillWidth: true; Layout.minimumWidth: 136; from: 0; to: 20; stepSize: 0.5; value: studio.glowBord; showValue: true; onMoved: studio.glowBord = Math.round(value * 10) / 10 }

                    Label { text: "横向偏移"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider {
                        objectName: "glowOxSlider"; Layout.fillWidth: true; Layout.minimumWidth: 136; from: -40; to: 40; stepSize: 1
                        value: studio.glowOffsetX; showValue: true
                        onMoved: { studio.glowOffsetX = Math.round(value); if (studio.previewStage) studio.previewStage.offsetX = studio.glowOffsetX }
                    }
                    Label { text: "纵向偏移"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider {
                        objectName: "glowOySlider"; Layout.fillWidth: true; Layout.minimumWidth: 136; from: -40; to: 40; stepSize: 1
                        value: studio.glowOffsetY; showValue: true
                        onMoved: { studio.glowOffsetY = Math.round(value); if (studio.previewStage) studio.previewStage.offsetY = studio.glowOffsetY }
                    }

                    // Row 3: Dual color pickers (Top main text color + Solid bottom glow color)
                    Label { text: "颜色配置"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    RowLayout {
                        Layout.columnSpan: 3; Layout.fillWidth: true; spacing: 7

                        Label { text: "主字:"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                        Rectangle {
                            id: glowTopSwatch
                            objectName: "glowTopColorSwatch"
                            width: 20; height: 20; radius: 5; color: studio.glowTopColor
                            border.width: 1.5; border.color: "#B9ACD1"
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: studio.openColorWheel("glowTop", studio.glowTopColor, "选择上层主字颜色", glowTopSwatch) }
                        }
                        LilacTextField {
                            implicitWidth: 72; implicitHeight: 24; font.family: "Consolas"; font.pixelSize: 11
                            text: studio.glowTopColor
                            onEditingFinished: if (/^#[0-9A-Fa-f]{6}$/.test(text.trim())) studio.glowTopColor = text.trim().toUpperCase()
                        }
                        Check {
                            objectName: "glowStripOutlineCheck"
                            text: "去黑边"
                            checked: studio.glowStripTopOutline
                            font.pixelSize: 11
                            onToggled: studio.glowStripTopOutline = checked
                        }

                        Rectangle { width: 1; height: 14; color: Theme.lineSoft }

                        Label { text: "光晕:"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                        Rectangle {
                            id: glowColorSwatch
                            objectName: "glowColorSwatch"
                            width: 20; height: 20; radius: 5; color: studio.glowColor
                            border.width: 1.5; border.color: "#B9ACD1"
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: studio.openColorWheel("glow", studio.glowColor, "选择底层发光颜色", glowColorSwatch) }
                        }
                        LilacTextField {
                            implicitWidth: 72; implicitHeight: 24; font.family: "Consolas"; font.pixelSize: 11
                            text: studio.glowColor
                            onEditingFinished: if (/^#[0-9A-Fa-f]{6}$/.test(text.trim())) studio.glowColor = text.trim().toUpperCase()
                        }
                        ActionButton {
                            objectName: "glowColorWheelBtn"
                            text: "色盘"; compact: true; implicitHeight: 22; focusPolicy: Qt.NoFocus
                            onClicked: studio.openColorWheel("glow", studio.glowColor, "选择底层发光颜色", glowColorSwatch)
                        }
                        Check {
                            objectName: "glowStackCheck"
                            text: "叠加新层"
                            checked: studio.glowStackMode
                            font.pixelSize: 11
                            ToolTip.visible: hovered
                            ToolTip.text: "开启后点击光晕预设或「应用所选」会新增一层发光层（保留现有发光层，可多重叠加）"
                            ToolTip.delay: 450
                            onToggled: studio.glowStackMode = checked
                        }
                        Item { Layout.fillWidth: true }
                    }

                    // Row 4: Full-width glow opacity slider + apply buttons
                    Label { text: "光晕透明"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "glowAlphaSlider"; Layout.fillWidth: true; Layout.minimumWidth: 136; from: 0; to: 220; stepSize: 4; value: studio.glowAlpha; showValue: true; onMoved: studio.glowAlpha = Math.round(value) }
                    RowLayout {
                        Layout.columnSpan: 2; spacing: 6; Layout.alignment: Qt.AlignRight
                        ActionButton {
                            objectName: "fullGlowApplySelectedBtn"
                            text: "应用所选"; compact: true; emphasized: true; focusPolicy: Qt.NoFocus; enabled: studio.editable && !studio.currentCue.locked
                            onClicked: {
                                if (!studio.ensureTargetCue()) return
                                studio.cmd("ass.applyGlow", {
                                    scope: "selected", blur: studio.glowBlur, bord: studio.glowBord,
                                    glowColor: studio.glowColor, glowAlpha: studio.glowAlpha,
                                    topColor: studio.glowTopColor, stripTopOutline: studio.glowStripTopOutline,
                                    offsetX: studio.glowOffsetX, offsetY: studio.glowOffsetY,
                                    stack: studio.glowStackMode
                                })
                            }
                        }
                        ActionButton {
                            objectName: "fullGlowSyncAllBtn"
                            text: "一键同步全曲"; compact: true; primary: true; focusPolicy: Qt.NoFocus; enabled: studio.editable
                            tip: "幂等更新全曲所有主句的底层发光参数（绝不重复叠第3层）"
                            onClicked: {
                                if (!studio.ensureTargetCue()) return
                                studio.cmd("ass.applyGlow", {
                                    scope: "all", blur: studio.glowBlur, bord: studio.glowBord,
                                    glowColor: studio.glowColor, glowAlpha: studio.glowAlpha,
                                    topColor: studio.glowTopColor, stripTopOutline: studio.glowStripTopOutline,
                                    offsetX: studio.glowOffsetX, offsetY: studio.glowOffsetY
                                })
                            }
                        }
                        ActionButton {
                            objectName: "fullGlowClearAllBtn"
                            text: "清全曲发光"; compact: true; destructive: true; focusPolicy: Qt.NoFocus; enabled: studio.editable
                            onClicked: studio.cmd("ass.clearGlow", {scope: "all"})
                        }
                    }
                }

                // --- Category 2: Gradient (2 clean rows, click swatches for wheel) ---
                ColumnLayout {
                    visible: studio.activeCategory === "grad"
                    Layout.fillWidth: true; spacing: 5
                    RowLayout {
                        Layout.fillWidth: true; spacing: 6
                        Label { text: "起色:"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                        Rectangle {
                            id: gradStartSwatch; objectName: "gradStartSwatch"
                            width: 22; height: 22; radius: 5; color: studio.gradStart; border.width: 1.5; border.color: "#B9ACD1"
                            ToolTip.visible: gradStartMouse.containsMouse; ToolTip.text: "点击打开渐变起色色盘"
                            MouseArea { id: gradStartMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: studio.openColorWheel("gradStart", studio.gradStart, "选择渐变起始色", gradStartSwatch) }
                        }
                        LilacTextField { implicitWidth: 74; implicitHeight: 24; font.family: "Consolas"; font.pixelSize: 11; text: studio.gradStart; onEditingFinished: if (/^#[0-9A-Fa-f]{6}$/.test(text.trim())) studio.gradStart = text.trim().toUpperCase() }

                        ActionButton {
                            objectName: "fullSwapGradColorsBtn"
                            text: "⇄ 对调"; compact: true; implicitHeight: 23; focusPolicy: Qt.NoFocus
                            tip: "对调渐变起色与终色"
                            onClicked: { var tmp = studio.gradStart; studio.gradStart = studio.gradEnd; studio.gradEnd = tmp }
                        }

                        Label { text: "终色:"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                        Rectangle {
                            id: gradEndSwatch; objectName: "gradEndSwatch"
                            width: 22; height: 22; radius: 5; color: studio.gradEnd; border.width: 1.5; border.color: "#B9ACD1"
                            ToolTip.visible: gradEndMouse.containsMouse; ToolTip.text: "点击打开渐变终色色盘"
                            MouseArea { id: gradEndMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: studio.openColorWheel("gradEnd", studio.gradEnd, "选择渐变结束色", gradEndSwatch) }
                        }
                        LilacTextField { implicitWidth: 74; implicitHeight: 24; font.family: "Consolas"; font.pixelSize: 11; text: studio.gradEnd; onEditingFinished: if (/^#[0-9A-Fa-f]{6}$/.test(text.trim())) studio.gradEnd = text.trim().toUpperCase() }
                        Item { Layout.fillWidth: true }
                    }

                    RowLayout {
                        Layout.fillWidth: true; spacing: 6
                        Label { text: "方式:"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                        Row {
                            spacing: 4
                            Repeater {
                                model: [{id:"char_1c", name:"逐字 \\1c"}, {id:"char_3c", name:"描边 \\3c"}, {id:"time", name:"入场 \\t"}]
                                ActionButton {
                                    required property var modelData
                                    text: modelData.name; compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                                    emphasized: studio.gradMode === modelData.id
                                    onClicked: studio.gradMode = modelData.id
                                }
                            }
                        }
                        Item { Layout.fillWidth: true }
                        ActionButton {
                            objectName: "fullApplyGradientBtn"
                            text: "应用渐变"; compact: true; primary: true; focusPolicy: Qt.NoFocus; enabled: studio.editable && !studio.currentCue.locked
                            onClicked: {
                                if (!studio.ensureTargetCue()) return
                                studio.cmd("ass.applyGradient", {startColor: studio.gradStart, endColor: studio.gradEnd, mode: studio.gradMode})
                            }
                        }
                        ActionButton {
                            objectName: "fullClearGradientBtn"
                            text: "清除渐变"; compact: true; focusPolicy: Qt.NoFocus; enabled: studio.editable && !!studio.currentCue.cueId
                            onClicked: studio.cmd("ass.applyGradient", {clear: true})
                        }
                    }
                }

                // --- Category 3: Fade ---
                RowLayout {
                    visible: studio.activeCategory === "fad"
                    Layout.fillWidth: true; spacing: 8
                    Label { text: "淡入 (ms):"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "fadeInSlider"; Layout.fillWidth: true; from: 0; to: 1500; stepSize: 20; value: studio.fadeInMs; showValue: true; onMoved: studio.fadeInMs = Math.round(value) }
                    Label { text: "淡出 (ms):"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "fadeOutSlider"; Layout.fillWidth: true; from: 0; to: 1500; stepSize: 20; value: studio.fadeOutMs; showValue: true; onMoved: studio.fadeOutMs = Math.round(value) }
                    ActionButton {
                        objectName: "fullApplyFadeBtn"
                        text: "应用淡入淡出"; compact: true; primary: true; focusPolicy: Qt.NoFocus; enabled: studio.editable && !studio.currentCue.locked
                        onClicked: {
                            if (!studio.ensureTargetCue()) return
                            studio.cmd("ass.applyFade", {fadeInMs: studio.fadeInMs, fadeOutMs: studio.fadeOutMs})
                        }
                    }
                    ActionButton {
                        text: "清除"; compact: true; focusPolicy: Qt.NoFocus; enabled: studio.editable && !!studio.currentCue.cueId
                        onClicked: studio.cmd("ass.applyFade", {clear: true})
                    }
                }

                // --- Category 4: Transform & 3D Perspective (all sliders directly editable) ---
                GridLayout {
                    visible: studio.activeCategory === "trans"
                    Layout.fillWidth: true; columns: 6; columnSpacing: 6; rowSpacing: 4
                    Label { text: "Z 旋转 (°)"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "trFrzSlider"; Layout.fillWidth: true; from: -45; to: 45; stepSize: 1; value: studio.trFrz; showValue: true; onMoved: studio.trFrz = Math.round(value) }
                    Label { text: "3D X 仰俯"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "trFrxSlider"; Layout.fillWidth: true; from: -60; to: 60; stepSize: 1; value: studio.trFrx; showValue: true; onMoved: studio.trFrx = Math.round(value) }
                    Label { text: "3D Y 偏航"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "trFrySlider"; Layout.fillWidth: true; from: -60; to: 60; stepSize: 1; value: studio.trFry; showValue: true; onMoved: studio.trFry = Math.round(value) }

                    Label { text: "缩放 (%)"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "trScaleSlider"; Layout.fillWidth: true; from: 40; to: 200; stepSize: 5; value: studio.trFscx; showValue: true; onMoved: { studio.trFscx = Math.round(value); studio.trFscy = studio.trFscx } }
                    Label { text: "斜切 \\fax"; font.pixelSize: 11; color: Theme.label; renderType: Text.NativeRendering }
                    LilacSlider { objectName: "trFaxSlider"; Layout.fillWidth: true; from: -0.6; to: 0.6; stepSize: 0.05; value: studio.trFax; showValue: true; onMoved: studio.trFax = Math.round(value * 20) / 20 }
                    ActionButton {
                        objectName: "fullApplyTransformBtn"
                        text: "应用变换"; compact: true; primary: true; focusPolicy: Qt.NoFocus; enabled: studio.editable && !studio.currentCue.locked
                        onClicked: {
                            if (!studio.ensureTargetCue()) return
                            var p = {frz: studio.trFrz, frx: studio.trFrx, fry: studio.trFry, fscx: studio.trFscx, fscy: studio.trFscy, fax: studio.trFax}
                            if (studio.trUseMove && studio.previewStage) {
                                p.moveX1 = studio.previewStage.moveX1; p.moveY1 = studio.previewStage.moveY1
                                p.moveX2 = studio.previewStage.moveX2; p.moveY2 = studio.previewStage.moveY2
                            }
                            studio.cmd("ass.applyTransform", p)
                        }
                    }
                    ActionButton {
                        text: "重置归零"; compact: true; focusPolicy: Qt.NoFocus; enabled: studio.editable && !!studio.currentCue.cueId
                        onClicked: { studio.trFrz = 0; studio.trFrx = 0; studio.trFry = 0; studio.trFscx = 100; studio.trFscy = 100; studio.trFax = 0; studio.trUseMove = false; studio.cmd("ass.applyTransform", {clear: true}) }
                    }
                }

                // --- Category 5: Clip / Inverse Clip Mask ---
                RowLayout {
                    visible: studio.activeCategory === "clip"
                    Layout.fillWidth: true; spacing: 8
                    Label { textFormat: Text.PlainText; font.pixelSize: 11; color: Theme.label; text: "在左侧预览画布直接拖放矩形框：" }
                    ActionButton {
                        objectName: "fullClipNormalBtn"
                        text: "\\clip 框内保留"; compact: true; focusPolicy: Qt.NoFocus
                        enabled: studio.editable && !studio.currentCue.locked
                        emphasized: !!studio.previewStage && !studio.previewStage.clipInverse
                        onClicked: {
                            if (studio.previewStage) studio.previewStage.clipInverse = false
                            if (studio.ensureTargetCue() && studio.previewStage)
                                studio.cmd("ass.applyClip", {x1: studio.previewStage.clipX1, y1: studio.previewStage.clipY1, x2: studio.previewStage.clipX2, y2: studio.previewStage.clipY2, inverse: false})
                        }
                    }
                    ActionButton {
                        objectName: "fullClipInverseBtn"
                        text: "\\iclip 反选镂空"; compact: true; focusPolicy: Qt.NoFocus
                        enabled: studio.editable && !studio.currentCue.locked
                        emphasized: !!studio.previewStage && studio.previewStage.clipInverse
                        onClicked: {
                            if (studio.previewStage) studio.previewStage.clipInverse = true
                            if (studio.ensureTargetCue() && studio.previewStage)
                                studio.cmd("ass.applyClip", {x1: studio.previewStage.clipX1, y1: studio.previewStage.clipY1, x2: studio.previewStage.clipX2, y2: studio.previewStage.clipY2, inverse: true})
                        }
                    }
                    Item { Layout.fillWidth: true }
                    ActionButton {
                        text: "清除遮罩"; compact: true; focusPolicy: Qt.NoFocus; enabled: studio.editable && !!studio.currentCue.cueId
                        onClicked: studio.cmd("ass.applyClip", {clear: true})
                    }
                }

                // --- Category 6: SVG -> 3 compact non-clipping rows ---
                ColumnLayout {
                    visible: studio.activeCategory === "svg"
                    Layout.fillWidth: true; spacing: 5
                    RowLayout {
                        Layout.fillWidth: true; spacing: 6
                        Rectangle {
                            id: svgModeBox
                            radius: 7; color: "#EFEAF7"; border.color: "#E1D7F1"
                            implicitHeight: 24; implicitWidth: svgModeRow.implicitWidth + 4
                            property bool sliderReady: false
                            Component.onCompleted: Qt.callLater(function() { sliderReady = true })
                            readonly property Item activeSvgModeBtn: studio.svgMode === "standalone" ? svgModeStandaloneBtn : svgModeInlineBtn
                            Rectangle {
                                y: 2; height: parent.height - 4; radius: 5
                                color: "#FFFFFF"; border.width: 1; border.color: "#D6C8F0"
                                x: svgModeRow.x + svgModeBox.activeSvgModeBtn.x
                                width: svgModeBox.activeSvgModeBtn.width
                                Behavior on x {
                                    enabled: Theme.motionEnabled && svgModeBox.sliderReady
                                    SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
                                }
                                Behavior on width {
                                    enabled: Theme.motionEnabled && svgModeBox.sliderReady
                                    SpringAnimation { spring: 4.6; damping: 0.52; epsilon: 0.25 }
                                }
                            }
                            Row {
                                id: svgModeRow; x: 2; y: 2; spacing: 2
                                ActionButton {
                                    id: svgModeInlineBtn
                                    objectName: "fullSvgModeInlineBtn"
                                    text: "嵌入歌词行内"
                                    compact: true; implicitHeight: 20; focusPolicy: Qt.NoFocus
                                    emphasized: studio.svgMode === "inline"
                                    quiet: true
                                    hostedInSegment: true
                                    onClicked: studio.svgMode = "inline"
                                }
                                ActionButton {
                                    id: svgModeStandaloneBtn
                                    objectName: "fullSvgModeStandaloneBtn"
                                    text: "独立图形图层"
                                    compact: true; implicitHeight: 20; focusPolicy: Qt.NoFocus
                                    emphasized: studio.svgMode === "standalone"
                                    quiet: true
                                    hostedInSegment: true
                                    onClicked: studio.svgMode = "standalone"
                                }
                            }
                        }
                        Item { Layout.fillWidth: true }
                        ActionButton {
                            objectName: "fullImportSvgFileBtn"
                            text: "导入 .svg 文件…"; compact: true; focusPolicy: Qt.NoFocus; enabled: studio.editable
                            onClicked: {
                                if (studio.svgMode === "inline") {
                                    studio.cmd("ass.insertInlineSvg", {
                                        pickFile: true, position: "end",
                                        primaryColor: studio.svgColor, outlineColor: studio.svgOutlineColor,
                                        bord: studio.svgBord, scalePct: studio.svgInlineScalePct
                                    })
                                } else {
                                    studio.cmd("ass.insertSvg", {
                                        pickFile: true, primaryColor: studio.svgColor,
                                        outlineColor: studio.svgOutlineColor, bord: studio.svgBord,
                                        maxSize: studio.svgStandaloneSize, layer: studio.svgLayer
                                    })
                                }
                            }
                        }
                    }

                    Flow {
                        Layout.fillWidth: true; spacing: 5
                        Repeater {
                            model: studio.svgPresetCatalog
                            delegate: ActionButton {
                                required property var modelData
                                objectName: "fullSvgPreset_" + modelData.id
                                text: modelData.name; compact: true; implicitHeight: 23; focusPolicy: Qt.NoFocus
                                emphasized: studio.selectedSvgPreset === modelData.id
                                onClicked: {
                                    studio.selectedSvgPreset = modelData.id
                                    if (modelData.default_color) studio.svgColor = modelData.default_color
                                    if (modelData.outline_color) studio.svgOutlineColor = modelData.outline_color
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true; spacing: 5
                        LilacTextField {
                            id: svgCustomInput; objectName: "fullSvgInput"
                            Layout.fillWidth: true; Layout.minimumWidth: 80; implicitHeight: 24; font.pixelSize: 11
                            placeholderText: "可选：粘贴 <svg>...</svg> 或路径（留空用选中预设）"
                        }
                        Label { text: "填充:"; font.pixelSize: 11; color: Theme.label }
                        Rectangle {
                            id: svgFillSwatch; objectName: "svgFillSwatch"
                            width: 19; height: 19; radius: 5; color: studio.svgColor; border.width: 1.5; border.color: "#B9ACD1"
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: studio.openColorWheel("svgFill", studio.svgColor, "选择 SVG 填充色", svgFillSwatch) }
                        }
                        Label { text: "描边:"; font.pixelSize: 11; color: Theme.label }
                        Rectangle {
                            id: svgOutlineSwatch; objectName: "svgOutlineSwatch"
                            width: 19; height: 19; radius: 5; color: studio.svgOutlineColor; border.width: 1.5; border.color: "#B9ACD1"
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: studio.openColorWheel("svgOutline", studio.svgOutlineColor, "选择 SVG 描边色", svgOutlineSwatch) }
                        }
                        Label { text: studio.svgMode === "inline" ? "比例%" : "尺寸"; font.pixelSize: 11; color: Theme.label }
                        LilacSlider {
                            objectName: "svgSizeSlider"
                            Layout.preferredWidth: 100
                            from: 40
                            to: studio.svgMode === "inline" ? 180 : 600
                            stepSize: studio.svgMode === "inline" ? 5 : 10
                            value: studio.svgMode === "inline" ? studio.svgInlineScalePct : studio.svgStandaloneSize
                            showValue: true
                            onMoved: {
                                if (studio.svgMode === "inline") studio.svgInlineScalePct = Math.round(value)
                                else studio.svgStandaloneSize = Math.round(value)
                            }
                        }

                        ActionButton {
                            visible: studio.svgMode === "inline"
                            objectName: "fullInsertInlineSvgStartBtn"
                            text: "插句首"; compact: true; focusPolicy: Qt.NoFocus
                            enabled: studio.editable && !studio.currentCue.locked
                            onClicked: {
                                if (!studio.ensureTargetCue()) return
                                studio.cmd("ass.insertInlineSvg", {
                                    cueId: studio.currentCue.cueId,
                                    position: "start",
                                    svgText: svgCustomInput.text.trim(),
                                    svgPreset: studio.selectedSvgPreset,
                                    primaryColor: studio.svgColor,
                                    outlineColor: studio.svgOutlineColor,
                                    bord: studio.svgBord,
                                    scalePct: studio.svgInlineScalePct
                                })
                            }
                        }
                        ActionButton {
                            visible: studio.svgMode === "inline"
                            objectName: "fullInsertInlineSvgEndBtn"
                            text: "嵌句尾"; compact: true; primary: true; focusPolicy: Qt.NoFocus
                            enabled: studio.editable && !studio.currentCue.locked
                            onClicked: {
                                if (!studio.ensureTargetCue()) return
                                studio.cmd("ass.insertInlineSvg", {
                                    cueId: studio.currentCue.cueId,
                                    position: "end",
                                    svgText: svgCustomInput.text.trim(),
                                    svgPreset: studio.selectedSvgPreset,
                                    primaryColor: studio.svgColor,
                                    outlineColor: studio.svgOutlineColor,
                                    bord: studio.svgBord,
                                    scalePct: studio.svgInlineScalePct
                                })
                            }
                        }
                        ActionButton {
                            visible: studio.svgMode === "standalone"
                            objectName: "fullInsertSvgBtn"
                            text: "生成独立图形"; compact: true; primary: true; focusPolicy: Qt.NoFocus
                            enabled: studio.editable
                            onClicked: studio.cmd("ass.insertSvg", {
                                svgText: svgCustomInput.text.trim(),
                                svgPreset: studio.selectedSvgPreset,
                                primaryColor: studio.svgColor,
                                outlineColor: studio.svgOutlineColor,
                                bord: studio.svgBord,
                                maxSize: studio.svgStandaloneSize,
                                layer: studio.svgLayer
                            })
                        }
                    }
                }
                KaraokeSyllableBar {
                    id: studioKaraokeBar
                    objectName: "studioKaraokeBar"
                    visible: studio.activeCategory === "karaoke"
                    Layout.fillWidth: true
                    controller: studio.controller
                    state: studio.state
                    currentCue: studio.currentCue
                    media: studio.media
                    editable: studio.editable
                }
            }
        }

        Item { Layout.fillHeight: true }

        // 5. Always-visible Manual ASS Tag + Layer Stepper Bar
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 32
            radius: 8; color: "#F7F4FC"; border.color: "#E2D9F3"
            RowLayout {
                anchors.fill: parent; anchors.leftMargin: 9; anchors.rightMargin: 8; spacing: 6
                Label { objectName: "fullAssCodeLabel"; text: "ASS 标签:"; font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.lilacDark; renderType: Text.NativeRendering }
                LilacTextField {
                    id: assCodeInput
                    objectName: "fullAssPrefixInput"
                    Layout.fillWidth: true; implicitHeight: 25
                    font.family: "Consolas"; font.pixelSize: 11
                    placeholderText: "输入或编辑 ASS 覆盖标签，如 {\\blur10\\bord0\\shad0\\fad(150,150)}"
                    onAccepted: if (studio.editable && studio.currentCue.cueId)
                        studio.cmd("ass.setCueFx", {prefixTags: text.trim(), layer: layerSpin.value})
                }
                Label { text: "L"; font.pixelSize: 11; font.weight: Font.DemiBold; color: Theme.label }
                LilacSpinBox {
                    id: layerSpin
                    objectName: "fullAssLayerSpin"
                    from: 0; to: 999; implicitWidth: 82; implicitHeight: 25
                }
                ActionButton {
                    objectName: "fullAssApplyCodeBtn"
                    text: "应用"; compact: true; implicitHeight: 24; emphasized: true; focusPolicy: Qt.NoFocus
                    enabled: studio.editable && !studio.currentCue.locked
                    onClicked: {
                        if (!studio.ensureTargetCue()) return
                        studio.cmd("ass.setCueFx", {prefixTags: assCodeInput.text.trim(), layer: layerSpin.value})
                    }
                }
                ActionButton {
                    objectName: "fullAssClearCodeBtn"
                    text: "清空"; compact: true; implicitHeight: 24; focusPolicy: Qt.NoFocus
                    enabled: studio.editable && !!studio.currentCue.cueId
                    onClicked: studio.cmd("ass.setCueFx", {clear: true})
                }
            }
        }
    }
}
