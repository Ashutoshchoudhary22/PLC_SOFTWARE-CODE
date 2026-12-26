import QtQuick 2.12

Canvas {
    id: icon
    property string iconName: ""
    property color strokeColor: "#00e5ff"
    property real strokeW: 2.0

    width: 22
    height: 22
    implicitWidth: 22
    implicitHeight: 22

    onIconNameChanged: requestPaint()
    onStrokeColorChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.reset()
        var w = width
        var h = height
        var cx = w / 2
        var cy = h / 2
        var k = Math.min(w, h) / 24.0

        ctx.strokeStyle = strokeColor
        ctx.fillStyle = strokeColor
        ctx.lineWidth = Math.max(1.5, strokeW * k)
        ctx.lineCap = "round"
        ctx.lineJoin = "round"

        if (iconName === "FollowUpPage") {
            // Circular arrows (Operations)
            ctx.beginPath()
            ctx.arc(cx, cy, 7.5 * k, 0.35 * Math.PI, 1.8 * Math.PI)
            ctx.stroke()
            // Arrow head
            var ax = cx + 7.5 * k * Math.cos(1.8 * Math.PI)
            var ay = cy + 7.5 * k * Math.sin(1.8 * Math.PI)
            ctx.beginPath()
            ctx.moveTo(ax, ay)
            ctx.lineTo(ax - 4.5 * k, ay - 0.5 * k)
            ctx.moveTo(ax, ay)
            ctx.lineTo(ax + 0.2 * k, ay - 4.5 * k)
            ctx.stroke()
            // Center dot
            ctx.beginPath()
            ctx.arc(cx, cy, 2 * k, 0, Math.PI * 2)
            ctx.fill()
        } else if (iconName === "SweeperControlsPage" || iconName === "gear") {
            // Gear (Functions / Camera Settings)
            var rOut = 8.5 * k
            var rIn = 6.2 * k
            ctx.beginPath()
            for (var i = 0; i < 8; i++) {
                var a0 = (i * Math.PI / 4) - 0.18
                var a1 = (i * Math.PI / 4) + 0.18
                var a2 = ((i + 0.5) * Math.PI / 4) - 0.18
                var a3 = ((i + 0.5) * Math.PI / 4) + 0.18
                if (i === 0) ctx.moveTo(cx + rOut * Math.cos(a0), cy + rOut * Math.sin(a0))
                else ctx.lineTo(cx + rOut * Math.cos(a0), cy + rOut * Math.sin(a0))
                ctx.lineTo(cx + rOut * Math.cos(a1), cy + rOut * Math.sin(a1))
                ctx.lineTo(cx + rIn * Math.cos(a2), cy + rIn * Math.sin(a2))
                ctx.lineTo(cx + rIn * Math.cos(a3), cy + rIn * Math.sin(a3))
            }
            ctx.closePath()
            ctx.stroke()
            ctx.beginPath()
            ctx.arc(cx, cy, 2.8 * k, 0, Math.PI * 2)
            ctx.stroke()
        } else if (iconName === "DumpingPage") {
            // Hopper / box with arrow up-out (Dumping)
            ctx.beginPath()
            ctx.moveTo(4 * k, 11 * k)
            ctx.lineTo(7 * k, 19 * k)
            ctx.lineTo(17 * k, 19 * k)
            ctx.lineTo(20 * k, 11 * k)
            ctx.closePath()
            ctx.stroke()
            // Lid / arrow
            ctx.beginPath()
            ctx.moveTo(12 * k, 11 * k)
            ctx.lineTo(12 * k, 4.5 * k)
            ctx.moveTo(8.5 * k, 8 * k)
            ctx.lineTo(12 * k, 4.5 * k)
            ctx.lineTo(15.5 * k, 8 * k)
            ctx.stroke()
        } else if (iconName === "MachineInfoPage") {
            // Clipboard / Info card
            ctx.beginPath()
            ctx.rect(5.5 * k, 5.5 * k, 13 * k, 14.5 * k)
            ctx.stroke()
            ctx.beginPath()
            ctx.rect(9 * k, 3.5 * k, 6 * k, 3.2 * k)
            ctx.fill()
            ctx.beginPath()
            ctx.moveTo(8.5 * k, 10.5 * k)
            ctx.lineTo(15.5 * k, 10.5 * k)
            ctx.moveTo(8.5 * k, 14 * k)
            ctx.lineTo(15.5 * k, 14 * k)
            ctx.moveTo(8.5 * k, 17 * k)
            ctx.lineTo(12.5 * k, 17 * k)
            ctx.stroke()
        } else if (iconName === "CameraPage") {
            // Camera body + lens
            ctx.beginPath()
            ctx.rect(3 * k, 7.5 * k, 18 * k, 12 * k)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(8 * k, 7.5 * k)
            ctx.lineTo(9.5 * k, 4.8 * k)
            ctx.lineTo(14.5 * k, 4.8 * k)
            ctx.lineTo(16 * k, 7.5 * k)
            ctx.stroke()
            ctx.beginPath()
            ctx.arc(cx, 13.5 * k, 3.6 * k, 0, Math.PI * 2)
            ctx.stroke()
        } else if (iconName === "LiveMapPage") {
            // Map pin + fold line
            ctx.beginPath()
            ctx.moveTo(3.5 * k, 6.5 * k)
            ctx.lineTo(9 * k, 4.5 * k)
            ctx.lineTo(15 * k, 7.5 * k)
            ctx.lineTo(20.5 * k, 5.5 * k)
            ctx.lineTo(20.5 * k, 17.5 * k)
            ctx.lineTo(15 * k, 19.5 * k)
            ctx.lineTo(9 * k, 16.5 * k)
            ctx.lineTo(3.5 * k, 18.5 * k)
            ctx.closePath()
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(9 * k, 4.5 * k)
            ctx.lineTo(9 * k, 16.5 * k)
            ctx.moveTo(15 * k, 7.5 * k)
            ctx.lineTo(15 * k, 19.5 * k)
            ctx.stroke()
        } else if (iconName === "edit") {
            // Pencil (Header Names edit)
            ctx.beginPath()
            ctx.moveTo(5 * k, 19 * k)
            ctx.lineTo(6.5 * k, 14 * k)
            ctx.lineTo(16 * k, 4.5 * k)
            ctx.lineTo(19.5 * k, 8 * k)
            ctx.lineTo(10 * k, 17.5 * k)
            ctx.closePath()
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(14 * k, 6.5 * k)
            ctx.lineTo(17.5 * k, 10 * k)
            ctx.stroke()
        } else if (iconName === "arrowRight") {
            ctx.beginPath()
            ctx.moveTo(9 * k, 6 * k)
            ctx.lineTo(15 * k, 12 * k)
            ctx.lineTo(9 * k, 18 * k)
            ctx.stroke()
        } else if (iconName === "arrowLeft") {
            ctx.beginPath()
            ctx.moveTo(15 * k, 6 * k)
            ctx.lineTo(9 * k, 12 * k)
            ctx.lineTo(15 * k, 18 * k)
            ctx.stroke()
        } else {
            ctx.beginPath()
            ctx.arc(cx, cy, 4 * k, 0, Math.PI * 2)
            ctx.fill()
        }
    }
}
