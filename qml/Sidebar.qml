import QtQuick 2.12
import QtQuick.Controls 2.12
import QtQuick.Layouts 1.12

Rectangle {
    id: sidebar

    signal pageRequested(string pageName)

    property color bg: "#050d14"
    property color bgCard: "#0f1c28"
    property color bgCardHover: "#152536"
    property color bgCardActive: "#0d1a28"
    property color iconColor: "#00e5ff"
    property color iconHover: "#00b8d4"
    property color text: "#FFFFFF"
    property color textDim: "#78909c"
    property color border: "#1a3a52"
    property color borderHover: "#00b8d4"
    property color btnBg: "#263d52"
    property color btnBgHover: "#345066"

    color: sidebar.bg
    property string activeItem: appController.currentPage
    property bool showLabels: false
    property int navLabelRev: 0

    function navLabel(pageName, fallbackText) {
        var _r = navLabelRev
        if (typeof machineBridge !== "undefined")
            return machineBridge.getNavLabel(pageName, fallbackText)
        return fallbackText
    }

    Connections {
        target: (typeof machineBridge !== "undefined") ? machineBridge : null
        function onCameraNamesChanged() {
            sidebar.navLabelRev += 1
        }
    }

    // Bottom hairline divider
    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 1
        color: sidebar.border
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        spacing: 8

        // Brand mark
        Text {
            text: "DYNACLEAN"
            color: sidebar.iconColor
            font.pixelSize: 16
            font.bold: true
            Layout.rightMargin: 6
            verticalAlignment: Text.AlignVCenter
        }

        // Arrow button beside icons to expand/collapse labels
        Rectangle {
            id: labelToggleBtn
            Layout.preferredWidth: 36
            Layout.preferredHeight: 40
            radius: 6
            color: labelToggleMouse.pressed ? sidebar.bgCardHover : sidebar.bgCard
            border.color: sidebar.showLabels ? sidebar.iconColor : sidebar.border
            border.width: 1

            NavIcon {
                anchors.centerIn: parent
                width: 20
                height: 20
                iconName: sidebar.showLabels ? "arrowLeft" : "arrowRight"
                strokeColor: sidebar.iconColor
                strokeW: 2.5
            }

            ToolTip.visible: labelToggleMouse.containsMouse
            ToolTip.text: sidebar.showLabels ? "Hide labels" : "Show labels"

            MouseArea {
                id: labelToggleMouse
                anchors.fill: parent
                hoverEnabled: true
                onClicked: sidebar.showLabels = !sidebar.showLabels
            }
        }

        // Horizontal scrollable icon + label strip
        Flickable {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: navRow.implicitWidth
            boundsBehavior: Flickable.StopAtBounds

            RowLayout {
                id: navRow
                height: parent.height
                spacing: 8

                SidebarItem {
                    iconText: "🔄"
                    labelText: sidebar.navLabel("FollowUpPage", "Operations")
                    pageName: "FollowUpPage"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "FollowUpPage"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("FollowUpPage")
                }

                SidebarItem {
                    iconText: "⚙"
                    labelText: sidebar.navLabel("SweeperControlsPage", "Functions")
                    pageName: "SweeperControlsPage"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "SweeperControlsPage"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("SweeperControlsPage")
                }

                SidebarItem {
                    iconText: "📦"
                    labelText: sidebar.navLabel("DumpingPage", "Dumping")
                    pageName: "DumpingPage"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "DumpingPage"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("DumpingPage")
                }

                /* Reports — hidden from header
                SidebarItem {
                    iconText: "📊"
                    labelText: sidebar.navLabel("ReportsPage", "Reports")
                    pageName: "ReportsPage"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "ReportsPage"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("ReportsPage")
                }
                */

                SidebarItem {
                    iconText: "📋"
                    labelText: sidebar.navLabel("MachineInfoPage", "Machine Info")
                    pageName: "MachineInfoPage"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "MachineInfoPage"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: {
                        if (sidebar.activeItem === "MachineInfoPage") {
                            machineBridge.refreshMachineInfoFromApiNow()
                        }
                        sidebar.pageRequested("MachineInfoPage")
                    }
                }

                /* HMI32 Monitor — hidden
                SidebarItem {
                    iconText: "📡"
                    labelText: "HMI32 Monitor"
                    pageName: "Hmi32Monitor"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "Hmi32Monitor"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("Hmi32Monitor")
                }
                */

                /* A25 Sensor — hidden
                SidebarItem {
                    iconText: "📏"
                    labelText: "A25 Sensor"
                    pageName: "A25Sensor"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "A25Sensor"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("A25Sensor")
                }
                */

                /* Water Pressure — hidden
                SidebarItem {
                    iconText: "💧"
                    labelText: "Water Pressure"
                    pageName: "WaterPressurePage"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "WaterPressurePage"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("WaterPressurePage")
                }
                */

                SidebarItem {
                    iconText: "📷"
                    labelText: sidebar.navLabel("CameraPage", "Camera")
                    pageName: "CameraPage"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "CameraPage"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("CameraPage")
                }

                SidebarItem {
                    iconText: "🗺"
                    labelText: sidebar.navLabel("LiveMapPage", "Map")
                    pageName: "LiveMapPage"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "LiveMapPage"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("LiveMapPage")
                }

                /* GPS Track — hidden
                SidebarItem {
                    iconText: "📍"
                    labelText: "GPS Track"
                    pageName: "GpsTrackPage"
                    showLabel: sidebar.showLabels
                    isActive: sidebar.activeItem === "GpsTrackPage"
                    bg: sidebar.bg; bgCard: sidebar.bgCard; bgCardHover: sidebar.bgCardHover
                    bgCardActive: sidebar.bgCardActive; iconColor: sidebar.iconColor
                    iconHover: sidebar.iconHover; text: sidebar.text
                    onClicked: sidebar.pageRequested("GpsTrackPage")
                }
                */
            }
        }
    }

    /* Emergency button — hidden from header
    Item {
        id: emergencyFooter
        ...
    }
    */
}
