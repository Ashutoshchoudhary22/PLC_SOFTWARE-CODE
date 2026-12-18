import QtQuick 2.12
import QtQuick.Controls 2.12
import QtQuick.Layouts 1.12

Rectangle {
    id: page
    color: root.bg

    property bool plcCanConnected: false
    property string pendingYId: ""
    property bool pendingTurnOn: true

    function refreshCanStatus() {
        if (typeof machineBridge === "undefined")
            return
        page.plcCanConnected = machineBridge.isPlcCanConnected()
    }

    function refreshTxStatus(yId) {
        for (var i = 0; i < outputModel.count; i++) {
            if (outputModel.get(i).yId === yId) {
                outputModel.setProperty(i, "txStatus",
                    machineBridge.getPlcOutputTxStatus(yId))
                return
            }
        }
    }

    function refreshAllTxStatus() {
        for (var i = 0; i < outputModel.count; i++)
            refreshTxStatus(outputModel.get(i).yId)
    }

    function requestOutput(yId, turnOn) {
        if (typeof machineBridge === "undefined")
            return
        if (turnOn && machineBridge.plcOutputRequiresConfirmOn(yId)) {
            confirmDialog.yId = yId
            confirmDialog.open()
            return
        }
        machineBridge.sendPlcDigitalOutput(yId, turnOn)
    }

    ListModel {
        id: outputModel
    }

    Component.onCompleted: {
        if (typeof machineBridge !== "undefined") {
            var rows = machineBridge.getPlcDigitalOutputs()
            outputModel.clear()
            for (var r = 0; r < rows.length; r++) {
                var row = rows[r]
                outputModel.append({
                    yId: row.yId,
                    mCoil: row.mCoil,
                    description: row.description,
                    requiresConfirmOn: row.requiresConfirmOn,
                    txStatus: machineBridge.getPlcOutputTxStatus(row.yId)
                })
            }
        }
        refreshCanStatus()
    }

    Connections {
        target: (typeof machineBridge !== "undefined") ? machineBridge : null
        onPlcCanStatusChanged: page.refreshCanStatus()
        onPlcTxStatusChanged: refreshTxStatus(arguments[0])
        onCanMessageLogChanged: page.refreshCanStatus()
    }

    Timer {
        interval: 2000
        running: true
        repeat: true
        onTriggered: page.refreshCanStatus()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 10

        Column {
            Layout.alignment: Qt.AlignHCenter
            spacing: 4
            Text {
                text: "PLC DIGITAL OUTPUTS (COOLMAY CX3G)"
                color: root.iconColor
                font.pixelSize: 22
                font.bold: true
                horizontalAlignment: Text.AlignHCenter
            }
            Rectangle {
                width: 260
                height: 3
                color: root.iconColor
                anchors.horizontalCenter: parent.horizontalCenter
            }
        }

        Rectangle {
            Layout.fillWidth: true
            height: canRow.implicitHeight + 16
            color: root.bgCard
            border.color: page.plcCanConnected ? root.accentGreen : root.errorRed
            border.width: 1
            radius: 4

            RowLayout {
                id: canRow
                anchors.fill: parent
                anchors.margins: 8
                spacing: 12

                Rectangle {
                    width: 14
                    height: 14
                    radius: 7
                    color: page.plcCanConnected ? root.ledOn : root.errorRed
                }
                Text {
                    Layout.fillWidth: true
                    text: page.plcCanConnected
                        ? "CAN can0 ready (HMI32 + PLC share bus; ID 0x102 / 250 kbit/s typical)"
                        : "CAN not connected — check can0 (sudo ip link set can0 up @ 250000)"
                    color: root.text
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
            }
        }

        Text {
            Layout.fillWidth: true
            text: "Buttons send CAN commands only. Green ON/OFF here does not mean the physical Y output is verified. Ladder logic and interlocks on the PLC are unchanged."
            color: root.textDim
            font.pixelSize: 11
            wrapMode: Text.WordWrap
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: root.bgCard
            border.color: root.borderHover
            border.width: 1

            ScrollView {
                anchors.fill: parent
                anchors.margins: 6
                clip: true
                ScrollBar.vertical.policy: ScrollBar.AsNeeded

                ColumnLayout {
                    width: parent.width
                    spacing: 6

                    Repeater {
                        model: outputModel

                        Rectangle {
                            Layout.fillWidth: true
                            height: rowLay.implicitHeight + 12
                            color: root.bgCardHover
                            border.color: root.border
                            radius: 3

                            RowLayout {
                                id: rowLay
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 8

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text {
                                        text: model.yId + "  ·  " + model.mCoil
                                        color: root.text
                                        font.bold: true
                                        font.pixelSize: 14
                                    }
                                    Text {
                                        text: model.description
                                        color: root.textDim
                                        font.pixelSize: 11
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: model.txStatus
                                        color: root.textDim
                                        font.family: root.fontMono
                                        font.pixelSize: 10
                                        wrapMode: Text.WordWrap
                                    }
                                }

                                Button {
                                    text: "ON"
                                    implicitWidth: 72
                                    implicitHeight: 40
                                    background: Rectangle {
                                        color: parent.pressed ? root.accentGreenBright : root.btnBg
                                        border.color: root.accentGreen
                                        radius: 4
                                    }
                                    contentItem: Text {
                                        text: parent.text
                                        color: root.text
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.bold: true
                                    }
                                    onClicked: page.requestOutput(model.yId, true)
                                }

                                Button {
                                    text: "OFF"
                                    implicitWidth: 72
                                    implicitHeight: 40
                                    background: Rectangle {
                                        color: parent.pressed ? "#c0392b" : root.btnBg
                                        border.color: root.errorRed
                                        radius: 4
                                    }
                                    contentItem: Text {
                                        text: parent.text
                                        color: root.text
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        font.bold: true
                                    }
                                    onClicked: page.requestOutput(model.yId, false)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Dialog {
        id: confirmDialog
        modal: true
        anchors.centerIn: parent
        width: Math.min(420, page.width - 40)
        title: "Confirm PLC ON"

        property string yId: ""

        standardButtons: Dialog.Ok | Dialog.Cancel

        contentItem: Text {
            text: "Turn ON " + confirmDialog.yId + "?\n\nVerify the area is safe. This sends a CAN command to the PLC; physical output is not confirmed from the HMI."
            wrapMode: Text.WordWrap
            color: root.text
            font.pixelSize: 13
        }

        onAccepted: {
            if (confirmDialog.yId.length > 0)
                machineBridge.sendPlcDigitalOutput(confirmDialog.yId, true)
        }
    }
}