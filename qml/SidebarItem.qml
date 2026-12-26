import QtQuick 2.12
import QtQuick.Controls 2.12
import QtQuick.Layouts 1.12

Rectangle {
    id: root

    signal clicked()

    property string iconText: ""
    property string labelText: ""
    property string pageName: ""
    property bool isActive: false
    property bool showLabel: true

    property color bg: "#050d14"
    property color bgCard: "#0f1c28"
    property color bgCardHover: "#152536"
    property color bgCardActive: "#0d1a28"
    property color iconColor: "#00e5ff"
    property color iconHover: "#00b8d4"
    property color text: "#FFFFFF"

    implicitWidth: itemRow.implicitWidth + (showLabel ? 22 : 16)
    implicitHeight: 44
    Layout.preferredHeight: 44
    Layout.preferredWidth: implicitWidth

    radius: 8
    color: isActive ? bgCardActive : (mouseArea.pressed ? bgCardHover : bgCard)
    border.color: isActive ? iconColor : "#1a3a52"
    border.width: isActive ? 2 : 1

    ToolTip.visible: !showLabel && mouseArea.containsMouse
    ToolTip.text: root.labelText

    RowLayout {
        id: itemRow
        anchors.centerIn: parent
        spacing: 7

        NavIcon {
            width: 22
            height: 22
            iconName: root.pageName
            strokeColor: root.isActive ? root.iconColor : root.text
            Layout.alignment: Qt.AlignVCenter
        }

        Text {
            visible: root.showLabel
            text: root.labelText
            color: root.isActive ? root.iconColor : root.text
            font.pixelSize: 13
            font.bold: root.isActive
            verticalAlignment: Text.AlignVCenter
        }
    }

    MouseArea {
        id: mouseArea
        anchors.fill: parent
        hoverEnabled: true
        onClicked: root.clicked()
    }
}
