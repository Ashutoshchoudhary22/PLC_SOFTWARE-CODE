import QtQuick 2.12
import QtQuick.Controls 2.12
import QtQuick.Layouts 1.12

Rectangle {
    id: settingsPage
    color: root.bg

    readonly property int bncCount: cameraController.cameraCount()
    readonly property int mdvrCount: mdvrController.mdvrPortCount

    property var bncNames: ({})
    property var mdvrNames: ({})
    property var bncEnabled: ({})
    property var mdvrEnabled: ({})
    property int gpsSaveIntervalSec: 2
    property int screenshotIntervalMin: 5
    property real rpmToKmhFactor: 1.0
    property real pressureMultiplier: 1.0
    property string status: ""
    property color statusColor: root.textDim

    function loadNames() {
        var raw = machineBridge.getCameraNamesJson()
        var parsed = {}
        try {
            parsed = JSON.parse(raw || "{}")
        } catch (e) {
            parsed = {}
        }
        var bnc = {}
        var mdvr = {}
        var bncEn = {}
        var mdvrEn = {}
        var srcBnc = parsed.bnc || {}
        var srcMdvr = parsed.mdvr || {}
        var srcBncEn = parsed.bnc_enabled || {}
        var srcMdvrEn = parsed.mdvr_enabled || {}
        for (var i = 1; i <= bncCount; i++) {
            var bk = String(i)
            bnc[bk] = srcBnc[bk] ? String(srcBnc[bk]) : ""
            bncEn[bk] = (srcBncEn[bk] === undefined) ? true : Boolean(srcBncEn[bk])
        }
        for (var j = 1; j <= mdvrCount; j++) {
            var mk = String(j)
            mdvr[mk] = srcMdvr[mk] ? String(srcMdvr[mk]) : ""
            mdvrEn[mk] = (srcMdvrEn[mk] === undefined) ? true : Boolean(srcMdvrEn[mk])
        }
        bncNames = bnc
        mdvrNames = mdvr
        bncEnabled = bncEn
        mdvrEnabled = mdvrEn
        var iv = parseInt(parsed.gps_save_interval_sec, 10)
        gpsSaveIntervalSec = (!isNaN(iv) && iv >= 1 && iv <= 3600) ? iv : 2
        gpsIntervalInput.text = String(gpsSaveIntervalSec)
        var siv = parseInt(parsed.screenshot_interval_min, 10)
        screenshotIntervalMin = (!isNaN(siv) && siv >= 1 && siv <= 120) ? siv : 5
        screenshotIntervalInput.text = String(screenshotIntervalMin)
        var rf = parseFloat(parsed.rpm_to_kmh_factor)
        rpmToKmhFactor = (!isNaN(rf) && rf > 0 && rf <= 1000) ? rf : 1.0
        rpmKmhFactorInput.text = String(rpmToKmhFactor)
        var pm = parseFloat(parsed.pressure_multiplier)
        pressureMultiplier = (!isNaN(pm) && pm > 0 && pm <= 1000) ? pm : 1.0
        pressureMultInput.text = String(pressureMultiplier)
    }

    function setBncName(camId, val) {
        var next = {}
        for (var k in bncNames) next[k] = bncNames[k]
        next[String(camId)] = val
        bncNames = next
    }

    function setMdvrName(camId, val) {
        var next = {}
        for (var k in mdvrNames) next[k] = mdvrNames[k]
        next[String(camId)] = val
        mdvrNames = next
    }

    function setBncEnabled(camId, val) {
        var next = {}
        for (var k in bncEnabled) next[k] = bncEnabled[k]
        next[String(camId)] = Boolean(val)
        bncEnabled = next
    }

    function setMdvrEnabled(camId, val) {
        var next = {}
        for (var k in mdvrEnabled) next[k] = mdvrEnabled[k]
        next[String(camId)] = Boolean(val)
        mdvrEnabled = next
    }

    function saveNames() {
        var iv = parseInt(gpsIntervalInput.text, 10)
        if (isNaN(iv) || iv < 1) iv = 1
        if (iv > 3600) iv = 3600
        gpsSaveIntervalSec = iv
        gpsIntervalInput.text = String(iv)

        var siv = parseInt(screenshotIntervalInput.text, 10)
        if (isNaN(siv) || siv < 1) siv = 1
        if (siv > 120) siv = 120
        screenshotIntervalMin = siv
        screenshotIntervalInput.text = String(siv)

        var rf = parseFloat(rpmKmhFactorInput.text)
        if (isNaN(rf) || rf <= 0) rf = 1.0
        if (rf > 1000) rf = 1000.0
        rpmToKmhFactor = rf
        rpmKmhFactorInput.text = String(rf)

        var pm = parseFloat(pressureMultInput.text)
        if (isNaN(pm) || pm <= 0) pm = 1.0
        if (pm > 1000) pm = 1000.0
        pressureMultiplier = pm
        pressureMultInput.text = String(pm)

        var payload = {
            bnc: bncNames,
            mdvr: mdvrNames,
            bnc_enabled: bncEnabled,
            mdvr_enabled: mdvrEnabled,
            gps_save_interval_sec: iv,
            screenshot_interval_min: siv,
            rpm_to_kmh_factor: rf,
            pressure_multiplier: pm
        }
        var ok = machineBridge.saveCameraNamesJson(JSON.stringify(payload))
        if (ok) {
            status = "Saved — Cameras, GPS (" + iv + "s), Screenshots (" + siv + "m), Speed (×" + rf + "), Pressure (×" + pm + ") updated live"
            statusColor = root.accentGreenBright
        } else {
            status = "Failed to save settings"
            statusColor = root.errorRed
        }
    }

    function resetDefaults() {
        var bnc = {}
        var mdvr = {}
        var bncEn = {}
        var mdvrEn = {}
        for (var i = 1; i <= bncCount; i++) {
            bnc[String(i)] = ""
            bncEn[String(i)] = true
        }
        for (var j = 1; j <= mdvrCount; j++) {
            mdvr[String(j)] = ""
            mdvrEn[String(j)] = true
        }
        bncNames = bnc
        mdvrNames = mdvr
        bncEnabled = bncEn
        mdvrEnabled = mdvrEn
        gpsSaveIntervalSec = 2
        gpsIntervalInput.text = "2"
        screenshotIntervalMin = 5
        screenshotIntervalInput.text = "5"
        rpmToKmhFactor = 1.0
        rpmKmhFactorInput.text = "1"
        pressureMultiplier = 1.0
        pressureMultInput.text = "1"
        var ok = machineBridge.saveCameraNamesJson(JSON.stringify({
            bnc: {},
            mdvr: {},
            bnc_enabled: {},
            mdvr_enabled: {},
            gps_save_interval_sec: 2,
            screenshot_interval_min: 5,
            rpm_to_kmh_factor: 1.0,
            pressure_multiplier: 1.0
        }))
        if (ok) {
            status = "Reset to defaults (all cameras visible, GPS 2s, Screenshots 5m, Speed ×1, Pressure ×1)"
            statusColor = root.iconColor
        } else {
            status = "Failed to reset settings"
            statusColor = root.errorRed
        }
    }

    Component.onCompleted: loadNames()

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 14

        // Header
        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Column {
                Layout.fillWidth: true
                spacing: 4

                Text {
                    text: "CAMERA SETTINGS"
                    color: root.iconColor
                    font.pixelSize: 24
                    font.bold: true
                }

                Rectangle {
                    width: 180
                    height: 3
                    color: root.iconColor
                }

                Text {
                    text: "Tick to show a camera on the Camera page & web UI; untick to hide. Blank name uses default. GPS save interval applies live."
                    color: root.textDim
                    font.pixelSize: 12
                }
            }
        }

        // Scrollable form card
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: root.bgCard
            border.color: root.borderHover
            border.width: 1

            ScrollView {
                id: formScroll
                anchors.fill: parent
                anchors.margins: 12
                clip: true
                contentWidth: availableWidth
                contentHeight: formCol.implicitHeight + 20
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ScrollBar.vertical: ScrollBar {
                    parent: formScroll
                    x: formScroll.width - width
                    y: 0
                    height: formScroll.height
                    policy: ScrollBar.AlwaysOn
                    active: true
                    interactive: true
                    contentItem: Rectangle {
                        implicitWidth: 10
                        radius: 5
                        color: root.iconColor
                        opacity: 0.75
                    }
                    background: Rectangle {
                        implicitWidth: 10
                        radius: 5
                        color: "#1a2a36"
                    }
                }

                ColumnLayout {
                    id: formCol
                    width: Math.max(200, formScroll.availableWidth - 20)
                    spacing: 14

                    // BNC Cameras
                    Text {
                        text: "BNC CAMERAS"
                        color: root.iconColor
                        font.pixelSize: 13
                        font.bold: true
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 20
                        rowSpacing: 12

                        Repeater {
                            model: settingsPage.bncCount

                            delegate: ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                property int camId: index + 1
                                property bool isShown: settingsPage.bncEnabled[String(camId)] !== false

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8

                                    CheckBox {
                                        id: bncTick
                                        checked: isShown
                                        padding: 0
                                        spacing: 6
                                        indicator: Rectangle {
                                            implicitWidth: 20
                                            implicitHeight: 20
                                            radius: 3
                                            color: bncTick.checked ? root.accentGreen : root.bg
                                            border.color: bncTick.checked ? root.accentGreenBright : root.borderHover
                                            border.width: 2
                                            Text {
                                                anchors.centerIn: parent
                                                text: "✓"
                                                color: root.bg
                                                font.pixelSize: 14
                                                font.bold: true
                                                visible: bncTick.checked
                                            }
                                        }
                                        contentItem: Text {
                                            text: "BNC " + camId
                                            color: bncTick.checked ? root.text : root.textDim
                                            font.pixelSize: 11
                                            font.bold: bncTick.checked
                                            verticalAlignment: Text.AlignVCenter
                                            leftPadding: bncTick.indicator.width + bncTick.spacing
                                        }
                                        onToggled: settingsPage.setBncEnabled(camId, checked)
                                    }

                                    Item { Layout.fillWidth: true }

                                    Text {
                                        text: isShown ? "Visible" : "Hidden"
                                        color: isShown ? root.accentGreenBright : root.accentOrange
                                        font.pixelSize: 10
                                    }
                                }

                                TextField {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 42
                                    placeholderText: "BNC " + camId
                                    text: settingsPage.bncNames[String(camId)] || ""
                                    color: isShown ? root.text : root.textDim
                                    opacity: isShown ? 1.0 : 0.6
                                    placeholderTextColor: root.textDim
                                    background: Rectangle {
                                        anchors.fill: parent
                                        color: root.bg
                                        border.color: root.border
                                        border.width: 1
                                    }
                                    onTextEdited: settingsPage.setBncName(camId, text)
                                }
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: root.border
                    }

                    // MDVR Cameras
                    Text {
                        text: "MDVR CAMERAS"
                        color: root.iconColor
                        font.pixelSize: 13
                        font.bold: true
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 20
                        rowSpacing: 12

                        Repeater {
                            model: settingsPage.mdvrCount

                            delegate: ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                property int camId: index + 1
                                property bool isShown: settingsPage.mdvrEnabled[String(camId)] !== false

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8

                                    CheckBox {
                                        id: mdvrTick
                                        checked: isShown
                                        padding: 0
                                        spacing: 6
                                        indicator: Rectangle {
                                            implicitWidth: 20
                                            implicitHeight: 20
                                            radius: 3
                                            color: mdvrTick.checked ? root.accentGreen : root.bg
                                            border.color: mdvrTick.checked ? root.accentGreenBright : root.borderHover
                                            border.width: 2
                                            Text {
                                                anchors.centerIn: parent
                                                text: "✓"
                                                color: root.bg
                                                font.pixelSize: 14
                                                font.bold: true
                                                visible: mdvrTick.checked
                                            }
                                        }
                                        contentItem: Text {
                                            text: "MDVR " + camId
                                            color: mdvrTick.checked ? root.text : root.textDim
                                            font.pixelSize: 11
                                            font.bold: mdvrTick.checked
                                            verticalAlignment: Text.AlignVCenter
                                            leftPadding: mdvrTick.indicator.width + mdvrTick.spacing
                                        }
                                        onToggled: settingsPage.setMdvrEnabled(camId, checked)
                                    }

                                    Item { Layout.fillWidth: true }

                                    Text {
                                        text: isShown ? "Visible" : "Hidden"
                                        color: isShown ? root.accentGreenBright : root.accentOrange
                                        font.pixelSize: 10
                                    }
                                }

                                TextField {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 42
                                    placeholderText: "MDVR " + camId
                                    text: settingsPage.mdvrNames[String(camId)] || ""
                                    color: isShown ? root.text : root.textDim
                                    opacity: isShown ? 1.0 : 0.6
                                    placeholderTextColor: root.textDim
                                    background: Rectangle {
                                        anchors.fill: parent
                                        color: root.bg
                                        border.color: root.border
                                        border.width: 1
                                    }
                                    onTextEdited: settingsPage.setMdvrName(camId, text)
                                }
                            }
                        }
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: root.border
                    }

                    // GPS Data Save Interval
                    Text {
                        text: "GPS DATA SAVE INTERVAL (SECONDS)"
                        color: root.iconColor
                        font.pixelSize: 13
                        font.bold: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        TextField {
                            id: gpsIntervalInput
                            Layout.preferredWidth: 110
                            Layout.preferredHeight: 42
                            text: String(settingsPage.gpsSaveIntervalSec)
                            placeholderText: "2"
                            color: root.text
                            placeholderTextColor: root.textDim
                            validator: IntValidator { bottom: 1; top: 3600 }
                            inputMethodHints: Qt.ImhDigitsOnly
                            background: Rectangle {
                                anchors.fill: parent
                                color: root.bg
                                border.color: root.border
                                border.width: 1
                            }
                            onTextEdited: {
                                var v = parseInt(text, 10)
                                if (!isNaN(v) && v >= 1 && v <= 3600)
                                    settingsPage.gpsSaveIntervalSec = v
                            }
                        }

                        Text {
                            text: "sec"
                            color: root.textDim
                            font.pixelSize: 12
                        }

                        Repeater {
                            model: [2, 5, 10, 30, 60]
                            delegate: Button {
                                Layout.preferredWidth: 54
                                Layout.preferredHeight: 36
                                text: modelData + "s"
                                font.pixelSize: 11
                                font.bold: true
                                background: Rectangle {
                                    color: settingsPage.gpsSaveIntervalSec === modelData ? root.iconColor : root.btnBg
                                    border.color: root.borderHover
                                    border.width: 1
                                    radius: 3
                                }
                                contentItem: Text {
                                    text: parent.text
                                    color: settingsPage.gpsSaveIntervalSec === modelData ? root.bg : root.text
                                    font: parent.font
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                onClicked: {
                                    settingsPage.gpsSaveIntervalSec = modelData
                                    gpsIntervalInput.text = String(modelData)
                                }
                            }
                        }

                        Item { Layout.fillWidth: true }
                    }

                    Text {
                        text: "GPS JSON file (data/gps_data/gpsDD-MM-YYYY.json) saves every " + settingsPage.gpsSaveIntervalSec + " sec (min 1s, max 3600s)."
                        color: root.textDim
                        font.pixelSize: 11
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: root.border
                    }

                    // Camera Screenshot Interval (minutes)
                    Text {
                        text: "CAMERA SCREENSHOT INTERVAL (MINUTES)"
                        color: root.iconColor
                        font.pixelSize: 13
                        font.bold: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        TextField {
                            id: screenshotIntervalInput
                            Layout.preferredWidth: 110
                            Layout.preferredHeight: 42
                            text: String(settingsPage.screenshotIntervalMin)
                            placeholderText: "5"
                            color: root.text
                            placeholderTextColor: root.textDim
                            validator: IntValidator { bottom: 1; top: 120 }
                            inputMethodHints: Qt.ImhDigitsOnly
                            background: Rectangle {
                                anchors.fill: parent
                                color: root.bg
                                border.color: root.border
                                border.width: 1
                            }
                            onTextEdited: {
                                var v = parseInt(text, 10)
                                if (!isNaN(v) && v >= 1 && v <= 120)
                                    settingsPage.screenshotIntervalMin = v
                            }
                        }

                        Text {
                            text: "min"
                            color: root.textDim
                            font.pixelSize: 12
                        }

                        Repeater {
                            model: [1, 2, 5, 10, 30]
                            delegate: Button {
                                Layout.preferredWidth: 54
                                Layout.preferredHeight: 36
                                text: modelData + "m"
                                font.pixelSize: 11
                                font.bold: true
                                background: Rectangle {
                                    color: settingsPage.screenshotIntervalMin === modelData ? root.iconColor : root.btnBg
                                    border.color: root.borderHover
                                    border.width: 1
                                    radius: 3
                                }
                                contentItem: Text {
                                    text: parent.text
                                    color: settingsPage.screenshotIntervalMin === modelData ? root.bg : root.text
                                    font: parent.font
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                onClicked: {
                                    settingsPage.screenshotIntervalMin = modelData
                                    screenshotIntervalInput.text = String(modelData)
                                }
                            }
                        }

                        Item { Layout.fillWidth: true }
                    }

                    Text {
                        text: "Screenshots save every " + settingsPage.screenshotIntervalMin + " min in data/saved_images/ (max 3 GB, oldest auto-deleted)."
                        color: root.textDim
                        font.pixelSize: 11
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: root.border
                    }

                    // RPM to km/h conversion factor
                    Text {
                        text: "SWEEPING SPEED FACTOR (RPM → KM/H)"
                        color: root.iconColor
                        font.pixelSize: 13
                        font.bold: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        TextField {
                            id: rpmKmhFactorInput
                            Layout.preferredWidth: 110
                            Layout.preferredHeight: 42
                            text: String(settingsPage.rpmToKmhFactor)
                            placeholderText: "1"
                            color: root.text
                            placeholderTextColor: root.textDim
                            validator: DoubleValidator { bottom: 0.0001; top: 1000.0; decimals: 4 }
                            inputMethodHints: Qt.ImhFormattedNumbersOnly
                            background: Rectangle {
                                anchors.fill: parent
                                color: root.bg
                                border.color: root.border
                                border.width: 1
                            }
                            onTextEdited: {
                                var v = parseFloat(text)
                                if (!isNaN(v) && v > 0 && v <= 1000)
                                    settingsPage.rpmToKmhFactor = v
                            }
                        }

                        Text {
                            text: "km/h per RPM"
                            color: root.textDim
                            font.pixelSize: 12
                        }

                        Repeater {
                            model: [0.5, 1, 1.5, 2, 5]
                            delegate: Button {
                                Layout.preferredWidth: 54
                                Layout.preferredHeight: 36
                                text: "×" + modelData
                                font.pixelSize: 11
                                font.bold: true
                                background: Rectangle {
                                    color: Math.abs(settingsPage.rpmToKmhFactor - modelData) < 0.0001 ? root.iconColor : root.btnBg
                                    border.color: root.borderHover
                                    border.width: 1
                                    radius: 3
                                }
                                contentItem: Text {
                                    text: parent.text
                                    color: Math.abs(settingsPage.rpmToKmhFactor - modelData) < 0.0001 ? root.bg : root.text
                                    font: parent.font
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                onClicked: {
                                    settingsPage.rpmToKmhFactor = modelData
                                    rpmKmhFactorInput.text = String(modelData)
                                }
                            }
                        }

                        Item { Layout.fillWidth: true }
                    }

                    Text {
                        text: "Operations speed = RPM × " + settingsPage.rpmToKmhFactor + " (default: 1)."
                        color: root.textDim
                        font.pixelSize: 11
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: root.border
                    }

                    // Pressure / Water level multiplier
                    Text {
                        text: "PRESSURE MULTIPLIER"
                        color: root.iconColor
                        font.pixelSize: 13
                        font.bold: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        TextField {
                            id: pressureMultInput
                            Layout.preferredWidth: 110
                            Layout.preferredHeight: 42
                            text: String(settingsPage.pressureMultiplier)
                            placeholderText: "1"
                            color: root.text
                            placeholderTextColor: root.textDim
                            validator: DoubleValidator { bottom: 0.0001; top: 1000.0; decimals: 4 }
                            inputMethodHints: Qt.ImhFormattedNumbersOnly
                            background: Rectangle {
                                anchors.fill: parent
                                color: root.bg
                                border.color: root.border
                                border.width: 1
                            }
                            onTextEdited: {
                                var v = parseFloat(text)
                                if (!isNaN(v) && v > 0 && v <= 1000)
                                    settingsPage.pressureMultiplier = v
                            }
                        }

                        Text {
                            text: "× multiplier"
                            color: root.textDim
                            font.pixelSize: 12
                        }

                        Repeater {
                            model: [0.5, 1, 1.5, 2, 5]
                            delegate: Button {
                                Layout.preferredWidth: 54
                                Layout.preferredHeight: 36
                                text: "×" + modelData
                                font.pixelSize: 11
                                font.bold: true
                                background: Rectangle {
                                    color: Math.abs(settingsPage.pressureMultiplier - modelData) < 0.0001 ? root.iconColor : root.btnBg
                                    border.color: root.borderHover
                                    border.width: 1
                                    radius: 3
                                }
                                contentItem: Text {
                                    text: parent.text
                                    color: Math.abs(settingsPage.pressureMultiplier - modelData) < 0.0001 ? root.bg : root.text
                                    font: parent.font
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                onClicked: {
                                    settingsPage.pressureMultiplier = modelData
                                    pressureMultInput.text = String(modelData)
                                }
                            }
                        }

                        Item { Layout.fillWidth: true }
                    }

                    Text {
                        text: "Applies to Water/Pressure reading × " + settingsPage.pressureMultiplier + " (default: 1)."
                        color: root.textDim
                        font.pixelSize: 11
                    }
                }
            }
        }

        // Actions
        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            Button {
                text: "SAVE"
                Layout.preferredWidth: 150
                Layout.preferredHeight: 48
                font.pixelSize: 13
                font.bold: true
                background: Rectangle {
                    color: parent.pressed ? root.accentGreenBright : root.accentGreen
                    radius: 3
                }
                contentItem: Text {
                    text: parent.text
                    color: root.bg
                    font: parent.font
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                onClicked: settingsPage.saveNames()
            }

            Button {
                text: "RESET DEFAULTS"
                Layout.preferredWidth: 150
                Layout.preferredHeight: 48
                font.pixelSize: 12
                font.bold: true
                background: Rectangle {
                    color: parent.pressed ? root.bgCardHover : root.btnBg
                    border.color: root.borderHover
                    border.width: 1
                    radius: 3
                }
                contentItem: Text {
                    text: parent.text
                    color: root.text
                    font: parent.font
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                onClicked: settingsPage.resetDefaults()
            }

            Text {
                Layout.fillWidth: true
                Layout.leftMargin: 8
                text: settingsPage.status
                color: settingsPage.statusColor
                font.pixelSize: 12
                elide: Text.ElideRight
            }

            Button {
                text: "OPEN CAMERAS"
                Layout.preferredWidth: 140
                Layout.preferredHeight: 48
                font.pixelSize: 12
                font.bold: true
                background: Rectangle {
                    color: root.iconColor
                    radius: 3
                }
                contentItem: Text {
                    text: parent.text
                    color: root.bg
                    font: parent.font
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                onClicked: appController.showPage("CameraPage")
            }

            Button {
                text: "← BACK"
                Layout.preferredWidth: 120
                Layout.preferredHeight: 48
                font.pixelSize: 12
                font.bold: true
                background: Rectangle {
                    color: parent.pressed ? root.bgCardHover : root.bg
                    border.color: root.borderHover
                    border.width: 2
                    radius: 3
                }
                contentItem: Text {
                    text: parent.text
                    color: root.iconColor
                    font: parent.font
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                onClicked: appController.showPage("MachineInfoPage")
            }
        }
    }
}
