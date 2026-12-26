import QtQuick 2.12
import QtQuick.Controls 2.12
import QtQuick.Layouts 1.12

Rectangle {
    id: arrowSettingsPage
    color: root.bg

    readonly property var arrowItems: [
        { key: "side_L1", side: "arrowLeft", def: "Left 1" },
        { key: "side_R1", side: "arrowRight", def: "Right 1" },
        { key: "side_L2", side: "arrowLeft", def: "Left 2" },
        { key: "side_R2", side: "arrowRight", def: "Right 2" },
        { key: "side_L3", side: "arrowLeft", def: "Left 3" },
        { key: "side_R3", side: "arrowRight", def: "Right 3" },
        { key: "side_L4", side: "arrowLeft", def: "Left 4" },
        { key: "side_R4", side: "arrowRight", def: "Right 4" },
        { key: "side_L5", side: "arrowLeft", def: "Left 5" },
        { key: "side_R5", side: "arrowRight", def: "Right 5" }
    ]

    property var labelValues: ({})
    property string status: ""
    property color statusColor: root.textDim

    function loadLabels() {
        var next = {}
        for (var i = 0; i < arrowItems.length; i++) {
            var it = arrowItems[i]
            var cur = machineBridge.getNavLabel(it.key, "")
            next[it.key] = (cur && cur !== it.def) ? cur : ""
        }
        labelValues = next
    }

    function setLabel(key, val) {
        var next = {}
        for (var k in labelValues) next[k] = labelValues[k]
        next[key] = val
        labelValues = next
    }

    function saveLabels() {
        var ok = machineBridge.saveNavLabelsJson(JSON.stringify(labelValues))
        if (ok) {
            status = "Saved — Operations side arrow names updated live"
            statusColor = root.accentGreenBright
        } else {
            status = "Failed to save arrow names"
            statusColor = root.errorRed
        }
    }

    function resetDefaults() {
        var ok = machineBridge.saveNavLabelsJson("{}")
        if (ok) {
            labelValues = ({})
            status = "Reset to defaults (Left 1–5, Right 1–5)"
            statusColor = root.iconColor
        } else {
            status = "Failed to reset arrow names"
            statusColor = root.errorRed
        }
    }

    Component.onCompleted: loadLabels()

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 14

        Column {
            Layout.fillWidth: true
            spacing: 4

            Text {
                text: "OPERATIONS SIDE ARROW NAMES"
                color: root.iconColor
                font.pixelSize: 22
                font.bold: true
            }

            Rectangle {
                width: 220
                height: 3
                color: root.iconColor
            }

            Text {
                text: "Rename the 5 Left and 5 Right arrow labels shown on the Operations page. Leave blank for default."
                color: root.textDim
                font.pixelSize: 12
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: root.bgCard
            border.color: root.borderHover
            border.width: 1

            ScrollView {
                id: scroll
                anchors.fill: parent
                anchors.margins: 14
                clip: true
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ScrollBar.vertical: ScrollBar {
                    parent: scroll
                    x: scroll.width - width
                    y: 0
                    height: scroll.height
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

                GridLayout {
                    width: Math.max(200, scroll.availableWidth - 22)
                    columns: 2
                    columnSpacing: 20
                    rowSpacing: 12

                    Repeater {
                        model: arrowSettingsPage.arrowItems

                        delegate: ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4

                            RowLayout {
                                spacing: 6
                                NavIcon {
                                    width: 18
                                    height: 18
                                    iconName: modelData.side
                                    strokeColor: root.iconColor
                                    strokeW: 2.5
                                }
                                Text {
                                    text: modelData.def
                                    color: root.textDim
                                    font.pixelSize: 11
                                    font.bold: true
                                }
                            }

                            TextField {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 40
                                placeholderText: modelData.def
                                text: arrowSettingsPage.labelValues[modelData.key] || ""
                                color: root.text
                                placeholderTextColor: root.textDim
                                background: Rectangle {
                                    anchors.fill: parent
                                    color: root.bg
                                    border.color: parent.activeFocus ? root.iconColor : root.border
                                    border.width: 1
                                }
                                onTextEdited: arrowSettingsPage.setLabel(modelData.key, text)
                            }
                        }
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            Button {
                text: "SAVE"
                Layout.preferredWidth: 150
                Layout.preferredHeight: 46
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
                onClicked: arrowSettingsPage.saveLabels()
            }

            Button {
                text: "RESET DEFAULTS"
                Layout.preferredWidth: 150
                Layout.preferredHeight: 46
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
                onClicked: arrowSettingsPage.resetDefaults()
            }

            Text {
                Layout.fillWidth: true
                Layout.leftMargin: 8
                text: arrowSettingsPage.status
                color: arrowSettingsPage.statusColor
                font.pixelSize: 12
                elide: Text.ElideRight
            }

            Button {
                text: "← BACK"
                Layout.preferredWidth: 120
                Layout.preferredHeight: 46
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
