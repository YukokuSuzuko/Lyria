import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: wheelPopup
    objectName: "colorWheelPopup"
    property string selectedColor: "#FFFFFF"
    property string titleText: "选择颜色"
    signal colorPicked(string hexColor)

    width: 264
    padding: 12
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

    property real hue: 0.72
    property real sat: 0.45
    property real val: 1.0
    property bool _syncing: false

    readonly property var swatches: [
        "#FFFFFF", "#FFF5CC", "#FFD452", "#FFB938",
        "#FF9EC4", "#FF5263", "#B58CFF", "#7C4DFF",
        "#58C4FF", "#00E5FF", "#6EF3C5", "#1F1A2C"
    ]

    function clamp01(v) { return Math.max(0, Math.min(1, v)) }

    function parseHexToHsv(hex) {
        var s = String(hex || "").trim().toUpperCase()
        if (!/^#[0-9A-F]{6}$/.test(s)) return false
        var r = parseInt(s.slice(1, 3), 16) / 255
        var g = parseInt(s.slice(3, 5), 16) / 255
        var b = parseInt(s.slice(5, 7), 16) / 255
        var max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min
        var h = 0
        if (d > 1e-5) {
            if (max === r) h = ((g - b) / d + (g < b ? 6 : 0)) / 6
            else if (max === g) h = ((b - r) / d + 2) / 6
            else h = ((r - g) / d + 4) / 6
        }
        var sv = max > 1e-5 ? d / max : 0
        _syncing = true
        hue = clamp01(h)
        sat = clamp01(sv)
        val = clamp01(max)
        _syncing = false
        hexField.text = s
        wheelCanvas.requestPaint()
        valCanvas.requestPaint()
        return true
    }

    function hsvToHex(h, s, v) {
        var i = Math.floor(h * 6)
        var f = h * 6 - i
        var p = v * (1 - s)
        var q = v * (1 - f * s)
        var t = v * (1 - (1 - f) * s)
        var r = 0, g = 0, b = 0
        switch (i % 6) {
        case 0: r = v; g = t; b = p; break
        case 1: r = q; g = v; b = p; break
        case 2: r = p; g = v; b = t; break
        case 3: r = p; g = q; b = v; break
        case 4: r = t; g = p; b = v; break
        case 5: r = v; g = p; b = q; break
        }
        function hex2(x) {
            var n = Math.max(0, Math.min(255, Math.round(x * 255))).toString(16).toUpperCase()
            return n.length < 2 ? "0" + n : n
        }
        return "#" + hex2(r) + hex2(g) + hex2(b)
    }

    function emitFromHsv() {
        if (_syncing) return
        var hex = hsvToHex(hue, sat, val)
        selectedColor = hex
        hexField.text = hex
        wheelCanvas.requestPaint()
        valCanvas.requestPaint()
        colorPicked(hex)
    }

    onOpened: parseHexToHsv(selectedColor)
    onSelectedColorChanged: if (visible) parseHexToHsv(selectedColor)

    background: Rectangle {
        radius: 12
        color: Theme.paper
        border.color: Theme.line
        border.width: 1
    }

    contentItem: ColumnLayout {
        spacing: 9

        RowLayout {
            Layout.fillWidth: true
            Label {
                textFormat: Text.PlainText
                text: wheelPopup.titleText
                font.family: Theme.fontFamily
                font.pixelSize: 12
                font.weight: Font.DemiBold
                color: Theme.ink
                Layout.fillWidth: true
            }
            Rectangle {
                width: 24; height: 16; radius: 4
                color: wheelPopup.selectedColor
                border.color: Theme.line
            }
        }

        // HSV circular color wheel
        Item {
            Layout.alignment: Qt.AlignHCenter
            width: 164; height: 164

            Canvas {
                id: wheelCanvas
                objectName: "colorWheelCanvas"
                anchors.fill: parent
                onPaint: {
                    var ctx = getContext("2d")
                    var w = width, h = height
                    var cx = w / 2, cy = h / 2, radius = Math.min(w, h) / 2 - 4
                    ctx.clearRect(0, 0, w, h)
                    var steps = 90
                    for (var a = 0; a < steps; a++) {
                        var ang1 = (a / steps) * Math.PI * 2
                        var ang2 = ((a + 1.35) / steps) * Math.PI * 2
                        var grad = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius)
                        var hueDeg = Math.round((a / steps) * 360)
                        var vPct = Math.round(wheelPopup.val * 100)
                        grad.addColorStop(0, "hsl(0, 0%, " + vPct + "%)")
                        grad.addColorStop(1, "hsl(" + hueDeg + ", 100%, " + Math.round(vPct * 0.5) + "%)")
                        ctx.beginPath()
                        ctx.moveTo(cx, cy)
                        ctx.arc(cx, cy, radius, ang1, ang2)
                        ctx.closePath()
                        ctx.fillStyle = grad
                        ctx.fill()
                    }
                    // Outer ring
                    ctx.beginPath()
                    ctx.arc(cx, cy, radius, 0, Math.PI * 2)
                    ctx.strokeStyle = "#DED4EF"
                    ctx.lineWidth = 1.5
                    ctx.stroke()
                    // Current cursor dot
                    var angle = wheelPopup.hue * Math.PI * 2
                    var r = wheelPopup.sat * radius
                    var px = cx + Math.cos(angle) * r
                    var py = cy + Math.sin(angle) * r
                    ctx.beginPath()
                    ctx.arc(px, py, 6, 0, Math.PI * 2)
                    ctx.fillStyle = wheelPopup.selectedColor
                    ctx.fill()
                    ctx.lineWidth = 2
                    ctx.strokeStyle = "#FFFFFF"
                    ctx.stroke()
                    ctx.beginPath()
                    ctx.arc(px, py, 7, 0, Math.PI * 2)
                    ctx.lineWidth = 1
                    ctx.strokeStyle = "#2E2440"
                    ctx.stroke()
                }
            }

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.CrossCursor
                function pickAt(mx, my) {
                    var cx = width / 2, cy = height / 2, radius = Math.min(width, height) / 2 - 4
                    var dx = mx - cx, dy = my - cy
                    var dist = Math.sqrt(dx * dx + dy * dy)
                    var ang = Math.atan2(dy, dx)
                    if (ang < 0) ang += Math.PI * 2
                    wheelPopup.hue = ang / (Math.PI * 2)
                    wheelPopup.sat = Math.max(0, Math.min(1, dist / Math.max(1, radius)))
                    wheelPopup.emitFromHsv()
                }
                onPressed: mouse => pickAt(mouse.x, mouse.y)
                onPositionChanged: mouse => { if (pressed) pickAt(mouse.x, mouse.y) }
            }
        }

        // Value / Brightness bar
        Item {
            Layout.fillWidth: true
            height: 18

            Canvas {
                id: valCanvas
                anchors.fill: parent
                onPaint: {
                    var ctx = getContext("2d")
                    ctx.clearRect(0, 0, width, height)
                    var pure = wheelPopup.hsvToHex(wheelPopup.hue, wheelPopup.sat, 1.0)
                    var grad = ctx.createLinearGradient(0, 0, width, 0)
                    grad.addColorStop(0, "#000000")
                    grad.addColorStop(1, pure)
                    ctx.fillStyle = grad
                    ctx.fillRect(0, 4, width, height - 8)
                    ctx.strokeStyle = "#DED4EF"
                    ctx.lineWidth = 1
                    ctx.strokeRect(0.5, 4.5, width - 1, height - 9)
                    var hx = wheelPopup.val * (width - 8) + 4
                    ctx.beginPath()
                    ctx.arc(hx, height / 2, 6, 0, Math.PI * 2)
                    ctx.fillStyle = "#FFFFFF"
                    ctx.fill()
                    ctx.lineWidth = 2
                    ctx.strokeStyle = Theme.lilac
                    ctx.stroke()
                }
            }

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                function pickVal(mx) {
                    wheelPopup.val = Math.max(0.02, Math.min(1.0, mx / Math.max(1, width)))
                    wheelPopup.emitFromHsv()
                }
                onPressed: mouse => pickVal(mouse.x)
                onPositionChanged: mouse => { if (pressed) pickVal(mouse.x) }
            }
        }

        // Curated swatches
        GridLayout {
            Layout.fillWidth: true
            columns: 6
            columnSpacing: 6
            rowSpacing: 6
            Repeater {
                model: wheelPopup.swatches
                Rectangle {
                    required property string modelData
                    width: 30; height: 20; radius: 5
                    color: modelData
                    border.width: wheelPopup.selectedColor.toUpperCase() === modelData ? 2 : 1
                    border.color: wheelPopup.selectedColor.toUpperCase() === modelData ? Theme.lilac : Theme.line
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            wheelPopup.selectedColor = modelData
                            wheelPopup.parseHexToHsv(modelData)
                            wheelPopup.colorPicked(modelData)
                        }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Label {
                textFormat: Text.PlainText
                text: "色值"
                font.pixelSize: 11
                color: Theme.label
            }
            LilacTextField {
                id: hexField
                objectName: "colorWheelHexInput"
                Layout.fillWidth: true
                text: wheelPopup.selectedColor
                maximumLength: 7
                onEditingFinished: {
                    var norm = text.trim().toUpperCase()
                    if (/^[0-9A-F]{6}$/.test(norm)) norm = "#" + norm
                    if (wheelPopup.parseHexToHsv(norm)) {
                        wheelPopup.selectedColor = norm
                        wheelPopup.colorPicked(norm)
                    } else {
                        text = wheelPopup.selectedColor
                    }
                }
            }
            ActionButton {
                text: "完成"
                compact: true
                primary: true
                focusPolicy: Qt.NoFocus
                onClicked: wheelPopup.close()
            }
        }
    }
}
