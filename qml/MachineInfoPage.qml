import QtQuick 2.12
import QtQuick.Controls 2.12
import QtQuick.Layouts 1.12

Rectangle {
    id: page
    color: root.bg

    property bool unlocked: false
    property string machineId: machineBridge.getMachineId()
    property string clientName: ""
    property string location: ""
    property string vehiclePlateNo: ""
    property string password: ""
    property string confirmPassword: ""
    property string status: ""
    property color statusColor: root.textDim
    property bool isPageVisible: appController.currentPage === "MachineInfoPage"
    property bool syncInProgress: false

    function beginServerSync() {
        syncInProgress = true
        status = "Syncing from server..."
        statusColor = root.textDim
        machineBridge.refreshMachineInfoFromApiNow()
    }

    function afterServerSync(ok) {
        syncInProgress = false
        loadData()
        if (ok) {
            status = "Synced from server"
            statusColor = root.accentGreenBright
        } else {
            status = "Sync failed — showing last saved data"
            statusColor = root.errorRed
        }
        if (machineBridge.hasMachinePasswordSet() && !unlocked) {
            passwordOverlay.visible = true
        }
    }

    Component.onCompleted: beginServerSync()

    Connections {
        target: machineBridge
        function onMachineInfoApiFinished(operation, result) {
            if (operation === "save" || operation === "submit" || operation === "update") {
                handleSaveResult(result)
            }
        }
        function onMachineInfoSyncFinished(ok) {
            if (isPageVisible) {
                afterServerSync(ok)
            }
        }
    }

    onIsPageVisibleChanged: {
        if (isPageVisible && !syncInProgress) {
            beginServerSync()
        }
    }

    function loadData() {
        var data = machineBridge.loadMachineInfo()
        if (data) {
            machineId = data.machineId || data.machine_id || machineBridge.getMachineId()
            clientName = data.clientName || data.client_name || ""
            location = data.location || ""
            vehiclePlateNo = data.vehiclePlateNo || data.vehicle_plate_no || ""
            password = data.password || ""
            confirmPassword = data.confirmPassword || data.password || ""
        }
    }

    // Password Overlay
    Rectangle {
        id: passwordOverlay
        anchors.fill: parent
        color: "#0a0a0f"
        visible: machineBridge.hasMachinePasswordSet() && !unlocked
        z: 100

        onVisibleChanged: {
            if (visible) {
                passwordInput.text = ""
                passwordInput.focus = true
                passwordError.text = ""
            }
        }

        Rectangle {
            id: passwordPopup
            anchors.centerIn: parent
            width: 400
            color: root.bgCard
            border.color: root.borderHover
            border.width: 2

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 32
                spacing: 16

                Text {
                    text: "ENTER PASSWORD"
                    color: root.iconColor
                    font.pixelSize: 18
                    font.bold: true
                    Layout.alignment: Qt.AlignHCenter
                }

                TextField {
                    id: passwordInput
                    Layout.fillWidth: true
                    Layout.preferredHeight: 48
                    placeholderText: "Password"
                    echoMode: TextInput.Password
                    color: root.text
                    placeholderTextColor: root.textDim
                    background: Rectangle {
                        anchors.fill: parent
                        color: root.bg
                        border.color: root.border
                        border.width: 1
                    }
                    onAccepted: verifyPassword()
                }

                Text {
                    id: passwordError
                    text: ""
                    color: root.errorRed
                    font.pixelSize: 12
                    Layout.alignment: Qt.AlignHCenter
                }

                Button {
                    text: "UNLOCK"
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: 140
                    Layout.preferredHeight: 56
                    font.pixelSize: 12
                    font.bold: true
                    background: Rectangle {
                        color: root.accentGreen
                    }
                    contentItem: Text {
                        text: parent.text
                        color: root.bg
                        font: parent.font
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    onClicked: verifyPassword()
                }
            }
        }
    }

    function verifyPassword() {
        if (machineBridge.verifyMachinePassword(passwordInput.text)) {
            unlocked = true
            passwordOverlay.visible = false
            passwordError.text = ""
            loadData()
        } else {
            passwordError.text = "Incorrect password"
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 20

        // Header
        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 92

            Column {
                anchors.centerIn: parent
                spacing: 8

                Text {
                    text: "MACHINE INFO"
                    color: root.iconColor
                    font.pixelSize: 28
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    anchors.horizontalCenter: parent.horizontalCenter
                }

                Rectangle {
                    width: 180
                    height: 3
                    color: root.iconColor
                    anchors.horizontalCenter: parent.horizontalCenter
                }

                Text {
                    text: "Machine ID is this device's login. HMI password locks this page and matches the Monitor PLC web UI. Changes save to the database and sync both ways."
                    color: root.textDim
                    font.pixelSize: 14
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    width: 560
                }
            }

            Button {
                id: headerNamesBtn
                anchors.right: settingsBtn.left
                anchors.rightMargin: 10
                anchors.top: parent.top
                width: 52
                height: 52
                visible: page.unlocked || !machineBridge.hasMachinePasswordSet()
                ToolTip.visible: hovered
                ToolTip.text: "Side Arrow Names"
                background: Rectangle {
                    color: headerNamesBtn.pressed ? root.bgCardHover : root.btnBg
                    border.color: root.borderHover
                    border.width: 2
                    radius: 6
                }
                contentItem: Item {
                    NavIcon {
                        anchors.centerIn: parent
                        width: 24
                        height: 24
                        iconName: "edit"
                        strokeColor: root.iconColor
                    }
                }
                onClicked: appController.showPage("HeaderSettingsPage")
            }

            Button {
                id: settingsBtn
                anchors.right: parent.right
                anchors.top: parent.top
                width: 52
                height: 52
                visible: page.unlocked || !machineBridge.hasMachinePasswordSet()
                ToolTip.visible: hovered
                ToolTip.text: "Camera Settings"
                background: Rectangle {
                    color: settingsBtn.pressed ? root.bgCardHover : root.btnBg
                    border.color: root.borderHover
                    border.width: 2
                    radius: 6
                }
                contentItem: Item {
                    NavIcon {
                        anchors.centerIn: parent
                        width: 26
                        height: 26
                        iconName: "gear"
                        strokeColor: root.iconColor
                    }
                }
                onClicked: appController.showPage("CameraSettingsPage")
            }
        }

        // Main Panel
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: root.bgCard
            border.color: root.borderHover
            border.width: 1

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 24
                spacing: 20

                RowLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 40

                    // Column 1
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 14

                        // Machine ID Field
                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 80

                            ColumnLayout {
                                anchors.fill: parent
                                spacing: 6

                                Text {
                                    text: "Machine ID (login)"
                                    color: root.textDim
                                    font.pixelSize: 11
                                }

                                TextField {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 48
                                    text: page.machineId
                                    enabled: false
                                    color: root.text
                                    placeholderTextColor: root.textDim
                                    background: Rectangle {
                                        anchors.fill: parent
                                        color: root.bg
                                        border.color: root.border
                                        border.width: 1
                                    }
                                }
                            }
                        }

                        // Client Name Field
                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 80

                            ColumnLayout {
                                anchors.fill: parent
                                spacing: 6

                                Text {
                                    text: "Client Name"
                                    color: root.textDim
                                    font.pixelSize: 11
                                }

                                TextField {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 48
                                    text: page.clientName
                                    color: root.text
                                    placeholderTextColor: root.textDim
                                    background: Rectangle {
                                        anchors.fill: parent
                                        color: root.bg
                                        border.color: root.border
                                        border.width: 1
                                    }
                                    onTextChanged: page.clientName = text
                                }
                            }
                        }

                        // Password Field
                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 80

                            ColumnLayout {
                                anchors.fill: parent
                                spacing: 6

                                Text {
                                    text: "HMI password"
                                    color: root.textDim
                                    font.pixelSize: 11
                                }

                                TextField {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 48
                                    text: page.password
                                    echoMode: TextInput.Password
                                    color: root.text
                                    placeholderTextColor: root.textDim
                                    background: Rectangle {
                                        anchors.fill: parent
                                        color: root.bg
                                        border.color: root.border
                                        border.width: 1
                                    }
                                    onTextChanged: page.password = text
                                }
                            }
                        }
                    }

                    // Column 2
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 14

                        // Location Field
                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 80

                            ColumnLayout {
                                anchors.fill: parent
                                spacing: 6

                                Text {
                                    text: "Location"
                                    color: root.textDim
                                    font.pixelSize: 11
                                }

                                TextField {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 48
                                    text: page.location
                                    color: root.text
                                    placeholderTextColor: root.textDim
                                    background: Rectangle {
                                        anchors.fill: parent
                                        color: root.bg
                                        border.color: root.border
                                        border.width: 1
                                    }
                                    onTextChanged: page.location = text
                                }
                            }
                        }

                        // Vehicle Plate Field
                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 80

                            ColumnLayout {
                                anchors.fill: parent
                                spacing: 6

                                Text {
                                    text: "Vehicle Plate No."
                                    color: root.textDim
                                    font.pixelSize: 11
                                }

                                TextField {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 48
                                    text: page.vehiclePlateNo
                                    color: root.text
                                    placeholderTextColor: root.textDim
                                    background: Rectangle {
                                        anchors.fill: parent
                                        color: root.bg
                                        border.color: root.border
                                        border.width: 1
                                    }
                                    onTextChanged: page.vehiclePlateNo = text
                                }
                            }
                        }

                        // Confirm Password Field
                        Item {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 80

                            ColumnLayout {
                                anchors.fill: parent
                                spacing: 6

                                Text {
                                    text: "Confirm Password"
                                    color: root.textDim
                                    font.pixelSize: 11
                                }

                                TextField {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 48
                                    text: page.confirmPassword
                                    echoMode: TextInput.Password
                                    color: root.text
                                    placeholderTextColor: root.textDim
                                    background: Rectangle {
                                        anchors.fill: parent
                                        color: root.bg
                                        border.color: root.border
                                        border.width: 1
                                    }
                                    onTextChanged: page.confirmPassword = text
                                }
                            }
                        }
                    }
                }

                // Buttons Row
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Button {
                        text: "SAVE"
                        Layout.preferredWidth: 140
                        Layout.preferredHeight: 56
                        font.pixelSize: 13
                        font.bold: true
                        background: Rectangle {
                            color: root.accentGreen
                        }
                        contentItem: Text {
                            text: parent.text
                            color: root.bg
                            font: parent.font
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        onClicked: saveForm()
                    }

                    Button {
                        text: "SYNC"
                        Layout.preferredWidth: 120
                        Layout.preferredHeight: 56
                        font.pixelSize: 13
                        font.bold: true
                        background: Rectangle {
                            color: root.iconColor
                        }
                        contentItem: Text {
                            text: parent.text
                            color: root.bg
                            font: parent.font
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        onClicked: beginServerSync()
                    }

                    Text {
                        id: statusLabel
                        Layout.fillWidth: true
                        Layout.leftMargin: 16
                        text: page.status
                        color: page.statusColor
                        font.pixelSize: 11
                    }

                    Button {
                        text: appController.isFullscreen ? "LOG OUT" : "LOG IN"
                        Layout.preferredWidth: 140
                        Layout.preferredHeight: 56
                        font.pixelSize: 13
                        font.bold: true
                        background: Rectangle {
                            color: parent.hovered ? root.bgCardActive : root.btnBg
                            border.color: root.borderHover
                            border.width: 1
                        }
                        contentItem: Text {
                            text: parent.text
                            color: root.text
                            font: parent.font
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        onClicked: appController.isFullscreen ? appController.logout() : appController.loginFullscreen()
                    }
                }
            }
        }
    }

    function saveForm() {
        if (password !== confirmPassword) {
            status = "Password and Confirm Password do not match"
            statusColor = root.errorRed
            return
        }

        status = "Saving to server..."
        statusColor = root.textDim
        machineBridge.saveMachineInfoToApi(machineId, clientName, location, vehiclePlateNo, password)
    }

    function handleSaveResult(result) {
        if (result === "success") {
            status = "Saved to database (web UI will see this)"
            statusColor = root.accentGreenBright
            unlocked = true
            loadData()
        } else {
            status = "Save failed — check backend URL / network"
            statusColor = root.errorRed
        }
    }
}
