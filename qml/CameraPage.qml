import QtQuick 2.12
import QtQuick.Controls 2.12
import QtQuick.Layouts 1.12
import HmiCamera 1.0
import HmiMdvr 1.0

Rectangle {
    id: cameraRoot
    color: root.bg

    readonly property int localCount: cameraController.cameraCount()
    readonly property int mdvrCount: mdvrController.mdvrPortCount
    readonly property int camNamesRev: machineBridge.cameraNamesRevision
    readonly property int enabledBncCount: {
        var rev = camNamesRev
        var count = localCount
        var n = 0
        for (var i = 1; i <= count; i++) {
            if (rev >= 0 ? machineBridge.isBncCameraEnabled(i) : true)
                n++
        }
        return n
    }
    readonly property int enabledMdvrCount: {
        var rev = camNamesRev
        var count = mdvrCount
        var n = 0
        for (var i = 1; i <= count; i++) {
            if (rev >= 0 ? machineBridge.isMdvrCameraEnabled(i) : true)
                n++
        }
        return n
    }
    // Full-screen 2-column BNC layout when 1..4 BNC cameras are visible and no MDVR camera is ticked
    readonly property bool bncFull2x2: enabledBncCount > 0 && enabledBncCount <= 4 && enabledMdvrCount === 0
    readonly property int bncRows: enabledBncCount <= 2 ? 1 : 2
    readonly property int tileWidth: Math.max(100, Math.floor((cameraRoot.width - 36) / 4))
    readonly property int tileHeight: Math.max(84, Math.round(tileWidth * 0.72))
    readonly property int bncTileWidth: bncFull2x2
        ? Math.max(160, Math.floor((cameraRoot.width - 24) / 2))
        : tileWidth
    readonly property int bncTileHeight: bncFull2x2
        ? (bncRows === 1
            ? Math.max(140, Math.floor(cameraRoot.height - 76))
            : Math.max(120, Math.floor((cameraRoot.height - 82) / 2)))
        : tileHeight

    function ensurePreviewRunning() {
        if (!cameraController.gstBlocked && !cameraController.isActive && !cameraController.isBusy)
            cameraController.launchVendorDemo()
        if (!mdvrController.isActive && !mdvrController.isBusy)
            mdvrController.startAll()
    }

    Component.onCompleted: ensurePreviewRunning()

    ScrollView {
        anchors.fill: parent
        anchors.margins: 8
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

        ColumnLayout {
            width: cameraRoot.width - 16
            spacing: 8

            Text {
                Layout.fillWidth: true
                text: cameraRoot.bncFull2x2 ? "Cameras — BNC" : "Cameras — BNC + MDVR"
                color: root.iconColor
                font.pixelSize: 18
                font.bold: true
                horizontalAlignment: Text.AlignHCenter
            }

            Text {
                id: statusText
                Layout.fillWidth: true
                visible: text.length > 0
                wrapMode: Text.WordWrap
                color: root.accentOrange
                font.pixelSize: 11
                horizontalAlignment: Text.AlignHCenter
                text: ""
            }

            // —— Row 1: onboard AHD (BNC) — 4 in one row ——
            Text {
                Layout.fillWidth: true
                text: cameraController.gstBlocked
                    ? ("BNC: " + cameraController.gstBlockHint)
                    : "BNC (local V4L2)"
                color: root.textDim
                font.pixelSize: 11
            }

            Flow {
                Layout.fillWidth: true
                spacing: 6

                Repeater {
                    model: localCount

                    delegate: Rectangle {
                        width: cameraRoot.bncTileWidth
                        height: cameraRoot.bncTileHeight
                        color: "#0a0a0a"
                        border.color: root.border
                        border.width: 1
                        radius: 4
                        clip: true

                        property int camId: index + 1
                        property bool camVisible: cameraRoot.camNamesRev >= 0 ? machineBridge.isBncCameraEnabled(camId) : true
                        property bool streamOn: cameraController.streamEnabled(camId)
                        property bool hasSignal: cameraController.channelProbeOk(camId)
                        visible: camVisible

                        Rectangle {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            height: 20
                            color: "#141414"
                            Text {
                                anchors.fill: parent
                                anchors.leftMargin: 4
                                verticalAlignment: Text.AlignVCenter
                                color: root.text
                                font.pixelSize: 9
                                elide: Text.ElideRight
                                text: cameraRoot.camNamesRev >= 0 ? machineBridge.getBncCameraName(camId) : ("BNC " + camId)
                            }
                        }

                        Loader {
                            anchors.fill: parent
                            anchors.topMargin: 20
                            active: cameraController.isActive && streamOn && hasSignal
                                && !cameraController.previewGlobalHold
                                && !cameraController.isRecordingChannel(camId)
                                && !cameraController.isChannelPreviewPaused(camId)
                            sourceComponent: Component {
                                GStreamerVideo {
                                    cameraId: camId
                                    active: true
                                    anchors.fill: parent
                                    onStatusChanged: function (message) {
                                        statusText.text = message
                                    }
                                }
                            }
                        }

                        Text {
                            anchors.centerIn: parent
                            anchors.verticalCenterOffset: 8
                            visible: !cameraController.isActive
                                || !streamOn
                                || (cameraController.isActive && !hasSignal)
                            color: root.textDim
                            font.pixelSize: 10
                            horizontalAlignment: Text.AlignHCenter
                            text: cameraController.isActive && !hasSignal
                                ? "No signal"
                                : (cameraRoot.camNamesRev >= 0 ? machineBridge.getBncCameraName(camId) : ("BNC " + camId))
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                visible: !cameraRoot.bncFull2x2
                color: root.border
            }

            // —— MDVR RTSP — 8 ports (4 columns × 2 rows) ——
            Text {
                Layout.fillWidth: true
                visible: !cameraRoot.bncFull2x2
                text: mdvrController.rtspConnected
                    ? ("MDVR · " + mdvrCount + " ch · " + mdvrController.mdvrHost
                        + " · " + mdvrController.streamProfile
                        + " (stream/av1…av" + mdvrCount + "_1)")
                    : ("MDVR · RTSP not connected (" + mdvrController.mdvrHost + ")")
                color: mdvrController.rtspConnected ? root.textDim : root.accentOrange
                font.pixelSize: 11
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 84
                visible: !cameraRoot.bncFull2x2 && (!mdvrController.rtspConnected || !mdvrController.isActive)
                color: "#121212"
                border.color: root.border
                border.width: 1
                radius: 4

                ColumnLayout {
                    anchors.centerIn: parent
                    spacing: 6

                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        color: root.textDim
                        font.pixelSize: 12
                        horizontalAlignment: Text.AlignHCenter
                        text: mdvrController.isBusy
                            ? "Checking RTSP connection…"
                            : "RTSP not connected — cameras hidden"
                    }

                    Button {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredHeight: 28
                        visible: !mdvrController.isBusy
                        text: "Retry RTSP"
                        onClicked: mdvrController.startAll()
                    }
                }
            }

            Flow {
                Layout.fillWidth: true
                visible: !cameraRoot.bncFull2x2 && mdvrController.rtspConnected && mdvrController.isActive
                spacing: 6

                Repeater {
                    model: mdvrCount

                    delegate: Rectangle {
                        width: cameraRoot.tileWidth
                        height: cameraRoot.tileHeight
                        color: "#0a0a0a"
                        border.color: "#2a4a62"
                        border.width: 1
                        radius: 4
                        clip: true

                        property int camId: index + 1
                        property bool camVisible: cameraRoot.camNamesRev >= 0 ? machineBridge.isMdvrCameraEnabled(camId) : true
                        property bool streamOn: mdvrController.streamEnabled(camId)
                        property bool hasSignal: mdvrController.channelProbeOk(camId)
                        visible: camVisible

                        Rectangle {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            height: 20
                            color: "#141820"
                            Text {
                                anchors.fill: parent
                                anchors.leftMargin: 4
                                verticalAlignment: Text.AlignVCenter
                                color: root.text
                                font.pixelSize: 9
                                elide: Text.ElideRight
                                text: cameraRoot.camNamesRev >= 0 ? machineBridge.getMdvrCameraName(camId) : ("MDVR " + camId)
                            }
                        }

                        Loader {
                            anchors.fill: parent
                            anchors.topMargin: 22
                            // Show stream only when RTSP is connected
                            active: mdvrController.rtspConnected && mdvrController.isActive && streamOn
                            sourceComponent: Component {
                                MdvrVideo {
                                    channelId: camId
                                    active: true
                                    anchors.fill: parent
                                    onStatusChanged: function (message) {
                                        statusText.text = message
                                    }
                                }
                            }
                        }

                        Text {
                            anchors.centerIn: parent
                            anchors.verticalCenterOffset: 8
                            visible: !mdvrController.rtspConnected || !mdvrController.isActive || !streamOn
                            color: root.textDim
                            font.pixelSize: 10
                            horizontalAlignment: Text.AlignHCenter
                            text: (cameraRoot.camNamesRev >= 0 ? machineBridge.getMdvrCameraName(camId) : ("MDVR " + camId))
                                + (hasSignal ? "" : " (trying…)")
                        }
                    }
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.preferredHeight: 8
                visible: !cameraRoot.bncFull2x2
            }
        }
    }

    Connections {
        target: cameraController
        onStatusChanged: function (message) {
            statusText.text = message
        }
    }
    Connections {
        target: mdvrController
        onStatusChanged: function (message) {
            statusText.text = message
        }
    }
}
