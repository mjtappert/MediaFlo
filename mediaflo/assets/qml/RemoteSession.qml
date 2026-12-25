import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: root
    readonly property var ui: remote.state
    property int page: 0

    component RemoteButton: Button {
        id: button
        property string tip: ""
        property bool primary: false
        property bool heading: false
        property bool chosen: false
        padding: 8
        leftPadding: 12
        rightPadding: 12
        opacity: enabled ? 1 : 0.48
        ToolTip.visible: hovered && tip !== ""
        ToolTip.text: tip
        ToolTip.delay: 500
        contentItem: Text {
            text: button.text
            color: button.primary ? theme.accentText : theme.text
            font.pixelSize: 13
            font.weight: Font.DemiBold
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: button.heading ? Text.AlignLeft : Text.AlignHCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: 8 * theme.corner
            color: button.primary ? theme.accent : button.chosen ? theme.raised : button.down || button.hovered ? theme.raised
                : button.heading ? theme.panel : "transparent"
            border.color: button.activeFocus || button.chosen ? theme.accent : theme.border
        }
    }

    component FormField: ColumnLayout {
        property alias value: input.text
        property string label: ""
        property string placeholder: ""
        spacing: 4
        Text { text: parent.label; color: theme.text; font.pixelSize: 12; font.weight: Font.DemiBold }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 36
            radius: 8 * theme.corner
            color: theme.window
            border.width: 1
            border.color: input.activeFocus ? theme.accent : theme.border
            TextInput {
                id: input
                anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                color: theme.text
                font.pixelSize: 13
                verticalAlignment: TextInput.AlignVCenter
                selectByMouse: true
                clip: true
                Accessible.name: parent.parent.label
            }
            Text {
                anchors { left: parent.left; leftMargin: 10; verticalCenter: parent.verticalCenter }
                visible: input.text === "" && !input.activeFocus
                text: parent.parent.placeholder
                color: theme.muted
                font.pixelSize: 13
            }
        }
    }

    component EmptyNote: Text {
        anchors.fill: parent
        anchors.margins: 16
        color: theme.muted
        wrapMode: Text.WordWrap
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12

        Text {
            Layout.fillWidth: true
            text: words.title
            color: theme.text
            font.pixelSize: 21
            font.weight: Font.Bold
        }
        Text {
            Layout.fillWidth: true
            text: words.intro
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }

        Flow {
            Layout.fillWidth: true
            spacing: 8
            Repeater {
                model: root.ui.sessions
                RemoteButton {
                    objectName: "remoteComputer"
                    required property int index
                    required property string modelData
                    text: modelData
                    chosen: index === root.ui.current && !root.ui.adding
                    onClicked: remote.chooseSession(index)
                }
            }
            RemoteButton { objectName: "remoteAdd"; text: "+ " + words.add; onClicked: remote.addSession() }
            RemoteButton { text: words.edit; visible: root.ui.current >= 0 && !root.ui.editing; onClicked: remote.editSession() }
            RemoteButton { text: words.delete; visible: root.ui.current >= 0 && !root.ui.editing; onClicked: remote.deleteSession() }
            RemoteButton { text: words.refresh; visible: root.ui.current >= 0 && !root.ui.editing; onClicked: remote.refreshNow() }
        }

        InspectorBanner {
            Layout.fillWidth: true
            visible: root.ui.note !== ""
            level: root.ui.noteLevel
            headline: root.ui.note
        }

        // Adding or changing a computer.
        Rectangle {
            Layout.fillWidth: true
            visible: root.ui.editing
            implicitHeight: form.implicitHeight + 32
            color: theme.panel
            radius: 10 * theme.corner
            border.color: theme.border
            ColumnLayout {
                id: form
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 16 }
                spacing: 10
                FormField { id: nameField; objectName: "remoteName"; Layout.fillWidth: true; label: words.name; placeholder: words.namePlaceholder; value: root.ui.form.name }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    FormField { id: addressField; objectName: "remoteAddress"; Layout.fillWidth: true; label: words.address; placeholder: words.addressPlaceholder; value: root.ui.form.address }
                    FormField { id: portField; objectName: "remotePort"; Layout.preferredWidth: 110; label: words.port; value: String(root.ui.form.port) }
                }
                FormField { id: codeField; objectName: "remoteCode"; Layout.fillWidth: true; label: words.code; placeholder: words.codePlaceholder; value: root.ui.form.code }
                RowLayout {
                    spacing: 8
                    RemoteButton {
                        objectName: "remoteSave"
                        primary: true
                        text: words.save
                        onClicked: remote.saveSession(nameField.value, addressField.value, portField.value, codeField.value)
                    }
                    RemoteButton { text: words.cancel; visible: root.ui.sessions.length > 0; onClicked: remote.cancelEdit() }
                }
            }
        }

        Item { Layout.fillHeight: true; visible: root.ui.editing || root.ui.current < 0 }

        // The other computer.
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !root.ui.editing && root.ui.current >= 0
            spacing: 10

            Text {
                objectName: "remoteTitle"
                Layout.fillWidth: true
                text: root.ui.title
                color: theme.text
                font.pixelSize: 16
                font.weight: Font.DemiBold
                elide: Text.ElideRight
            }
            InspectorBanner {
                objectName: "remoteProblem"
                Layout.fillWidth: true
                visible: root.ui.problem !== ""
                level: "red"
                headline: root.ui.problem
            }
            Text {
                Layout.fillWidth: true
                visible: root.ui.connected && root.ui.message !== ""
                text: root.ui.message
                color: theme.muted
                font.pixelSize: 12
                elide: Text.ElideRight
            }
            RowLayout {
                visible: root.ui.connected
                spacing: 8
                Repeater {
                    model: [words.automation, words.files, words.plugins]
                    RemoteButton {
                        required property int index
                        required property string modelData
                        objectName: "remoteTab"
                        text: modelData
                        chosen: root.page === index
                        onClicked: root.page = index
                    }
                }
            }

            // Until it answers, this takes the spare height, so the rows above stay together at the top.
            Item { Layout.fillHeight: true; visible: !root.ui.connected }

            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: root.ui.connected
                currentIndex: root.page

                // Automation.
                ColumnLayout {
                    spacing: 10
                    InspectorBanner {
                        Layout.fillWidth: true
                        level: root.ui.automation.level
                        headline: root.ui.automation.headline
                        details: root.ui.automation.details
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        color: theme.sunken
                        radius: 10 * theme.corner
                        border.color: theme.border
                        ListView {
                            id: looks
                            objectName: "remoteLooks"
                            anchors.fill: parent
                            anchors.margins: 8
                            clip: true
                            model: lookRows
                            spacing: 4
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: MediaScrollBar { id: looksBar }
                            delegate: Loader {
                                id: lookRow
                                required property bool heading
                                required property string key
                                required property string label
                                required property bool expanded
                                required property string level
                                required property string status
                                required property string details
                                required property string path
                                required property bool canTryNow
                                width: looks.width - looksBar.implicitWidth - 4
                                sourceComponent: heading ? lookHeading : lookFile
                                Component {
                                    id: lookHeading
                                    RemoteButton {
                                        heading: true
                                        text: (lookRow.expanded ? "▾  " : "▸  ") + lookRow.label
                                        tip: lookRow.label
                                        onClicked: remote.toggleLook(lookRow.key)
                                    }
                                }
                                Component {
                                    id: lookFile
                                    RowLayout {
                                        spacing: 8
                                        Item { Layout.preferredWidth: 12 }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 3
                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 10
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: lookRow.label
                                                    textFormat: Text.PlainText
                                                    color: theme.text
                                                    font.pixelSize: 13
                                                    elide: Text.ElideMiddle
                                                }
                                                StatusPill { label: lookRow.status; level: lookRow.level; visible: lookRow.status !== "" }
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                visible: text !== ""
                                                text: lookRow.details
                                                textFormat: Text.PlainText
                                                color: theme.muted
                                                font.pixelSize: 12
                                                wrapMode: Text.Wrap
                                            }
                                        }
                                        RemoteButton {
                                            visible: lookRow.canTryNow
                                            enabled: root.ui.automation.canRun
                                            text: words.tryNow
                                            tip: words.tryNowTip
                                            onClicked: remote.tryNow(lookRow.path)
                                        }
                                        Item { Layout.preferredWidth: 6 }
                                    }
                                }
                            }
                        }
                        EmptyNote { visible: looks.count === 0; text: words.noLooks }
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        RemoteButton {
                            objectName: "remoteRun"
                            primary: true
                            text: words.run
                            tip: words.runTip
                            enabled: root.ui.automation.canRun
                            onClicked: remote.runNow()
                        }
                        RemoteButton { text: root.ui.automation.pause; enabled: root.ui.automation.canPause; onClicked: remote.togglePause() }
                        RemoteButton { text: words.retry; tip: words.retryTip; enabled: root.ui.automation.canRun; onClicked: remote.lookAgain() }
                        RemoteButton { text: words.clear; tip: words.clearTip; enabled: root.ui.canClear; onClicked: remote.clearActivity() }
                    }
                }

                // The file list.
                ColumnLayout {
                    spacing: 10
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        InspectorCheck {
                            objectName: "remoteSelectAll"
                            height: 36
                            label: words.selectAll + "  ·  " + root.ui.fileCount
                            checked: root.ui.allChosen
                            enabled: files.count > 0
                            onToggled: checked => remote.chooseAll(checked)
                        }
                        RemoteButton {
                            objectName: "remoteMatch"
                            text: words.match
                            tip: words.matchTip
                            enabled: root.ui.chosenCount > 0 && !root.ui.busy
                            onClicked: remote.matchChosen()
                        }
                        RemoteButton {
                            objectName: "remoteApply"
                            primary: true
                            text: words.apply
                            tip: words.applyTip
                            enabled: root.ui.chosenCount > 0 && !root.ui.busy
                            onClicked: remote.applyChosen()
                        }
                        RemoteButton {
                            objectName: "remoteRemove"
                            text: words.remove
                            tip: words.removeTip
                            enabled: root.ui.chosenCount > 0 && !root.ui.busy
                            onClicked: remote.removeChosen()
                        }
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        color: theme.sunken
                        radius: 10 * theme.corner
                        border.color: theme.border
                        ListView {
                            id: files
                            objectName: "remoteFiles"
                            anchors.fill: parent
                            anchors.margins: 8
                            clip: true
                            model: itemRows
                            spacing: 2
                            boundsBehavior: Flickable.StopAtBounds
                            ScrollBar.vertical: MediaScrollBar { id: filesBar }
                            delegate: Rectangle {
                                id: fileRow
                                required property string itemId
                                required property string name
                                required property string newName
                                required property string level
                                required property string state
                                required property string status
                                required property string score
                                required property bool locked
                                required property bool chosen
                                width: files.width - filesBar.implicitWidth - 4
                                implicitHeight: fileColumns.implicitHeight + 12
                                radius: 8 * theme.corner
                                color: chosen ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14) : fileHover.hovered ? theme.raised : "transparent"
                                HoverHandler { id: fileHover }
                                ToolTip.visible: fileHover.hovered && status !== ""
                                ToolTip.text: fileRow.itemId + "\n" + fileRow.status
                                ToolTip.delay: 600
                                MouseArea {
                                    anchors.fill: parent
                                    enabled: !fileRow.locked
                                    cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                    onClicked: remote.toggleItem(fileRow.itemId)
                                }
                                RowLayout {
                                    id: fileColumns
                                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 8; rightMargin: 8 }
                                    spacing: 10
                                    InspectorCheck {
                                        checked: fileRow.chosen
                                        enabled: !fileRow.locked
                                        onToggled: remote.toggleItem(fileRow.itemId)
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 2
                                        Text {
                                            Layout.fillWidth: true
                                            text: fileRow.newName
                                            textFormat: Text.PlainText
                                            color: theme.text
                                            font.pixelSize: 13
                                            font.weight: fileRow.newName !== fileRow.name ? Font.DemiBold : Font.Normal
                                            elide: Text.ElideMiddle
                                        }
                                        Text {
                                            Layout.fillWidth: true
                                            visible: fileRow.newName !== fileRow.name
                                            text: fileRow.name
                                            textFormat: Text.PlainText
                                            color: theme.muted
                                            font.pixelSize: 11
                                            elide: Text.ElideMiddle
                                        }
                                    }
                                    Text {
                                        visible: fileRow.score !== ""
                                        text: words.score + " " + fileRow.score
                                        color: theme.muted
                                        font.pixelSize: 12
                                    }
                                    StatusPill { objectName: "remoteFileStatus"; label: fileRow.state; level: fileRow.level }
                                }
                            }
                        }
                        EmptyNote { visible: files.count === 0; text: words.noFiles }
                    }
                }

                // Plugins.
                RowLayout {
                    spacing: 10

                    // The plugins there.
                    Rectangle {
                        Layout.preferredWidth: 210
                        Layout.fillHeight: true
                        visible: root.ui.panels.length > 0
                        color: theme.sunken
                        radius: 10 * theme.corner
                        border.color: theme.border
                        ListView {
                            id: panelList
                            objectName: "remotePanels"
                            anchors.fill: parent
                            anchors.margins: 8
                            clip: true
                            spacing: 4
                            model: root.ui.panels
                            boundsBehavior: Flickable.StopAtBounds
                            delegate: Rectangle {
                                id: panelEntry
                                required property var modelData
                                readonly property bool current: modelData.id === root.ui.panel.id
                                width: panelList.width
                                implicitHeight: panelEntryText.implicitHeight + 16
                                radius: 8 * theme.corner
                                color: current ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14) : panelHover.hovered ? theme.raised : "transparent"
                                border.color: current ? theme.accent : "transparent"
                                HoverHandler { id: panelHover }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: remote.choosePanel(panelEntry.modelData.id)
                                }
                                ColumnLayout {
                                    id: panelEntryText
                                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 10 }
                                    spacing: 2
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 6
                                        Text {
                                            Layout.fillWidth: true
                                            text: panelEntry.modelData.name
                                            color: theme.text
                                            font.pixelSize: 13
                                            font.weight: Font.DemiBold
                                            elide: Text.ElideRight
                                        }
                                        Rectangle {
                                            visible: panelEntry.modelData.busy
                                            implicitWidth: 8
                                            implicitHeight: 8
                                            radius: 4
                                            color: theme.accent
                                        }
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        visible: text !== ""
                                        text: panelEntry.modelData.summary
                                        textFormat: Text.PlainText
                                        color: theme.muted
                                        font.pixelSize: 11
                                        elide: Text.ElideRight
                                    }
                                }
                            }
                        }
                    }

                    // The chosen plugin.
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 10

                        RowLayout {
                            Layout.fillWidth: true
                            visible: root.ui.panel.id !== ""
                            spacing: 10
                            Text {
                                objectName: "remotePanelName"
                                text: root.ui.panel.name
                                color: theme.text
                                font.pixelSize: 15
                                font.weight: Font.DemiBold
                            }
                            Text {
                                Layout.fillWidth: true
                                text: root.ui.panel.summary
                                textFormat: Text.PlainText
                                color: theme.muted
                                font.pixelSize: 12
                                elide: Text.ElideRight
                            }
                        }

                        // What it is doing, with pause and stop.
                        Repeater {
                            id: activityRows
                            model: pluginRows
                            delegate: Rectangle {
                                id: pluginRow
                                objectName: "remotePluginActivity"
                                required property string key
                                required property string title
                                required property string detail
                                required property bool busy
                                required property real value
                                required property bool paused
                                required property bool canPause
                                required property bool canResume
                                required property bool canStop
                                Layout.fillWidth: true
                                implicitHeight: pluginColumns.implicitHeight + 20
                                radius: 8 * theme.corner
                                color: theme.panel
                                border.color: theme.border
                                RowLayout {
                                    id: pluginColumns
                                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 10 }
                                    spacing: 10
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 6
                                        Text { text: pluginRow.title; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                                        Text {
                                            Layout.fillWidth: true
                                            text: pluginRow.detail
                                            textFormat: Text.PlainText
                                            color: theme.muted
                                            font.pixelSize: 12
                                            wrapMode: Text.Wrap
                                        }
                                        MediaProgressBar {
                                            Layout.fillWidth: true
                                            indeterminate: pluginRow.busy
                                            value: pluginRow.value
                                        }
                                    }
                                    RemoteButton { visible: pluginRow.canPause; text: words.pause; onClicked: remote.pausePlugin(pluginRow.key) }
                                    RemoteButton { visible: pluginRow.canResume; text: words.resume; onClicked: remote.resumePlugin(pluginRow.key) }
                                    RemoteButton { visible: pluginRow.canStop; text: words.stop; onClicked: remote.stopPlugin(pluginRow.key) }
                                }
                            }
                        }

                        InspectorBanner {
                            objectName: "remotePanelClosed"
                            Layout.fillWidth: true
                            visible: root.ui.panel.id !== "" && !root.ui.panel.open
                            level: "muted"
                            headline: words.notOpen
                        }
                        RemoteButton {
                            objectName: "remoteStartPlugin"
                            visible: root.ui.panel.id !== "" && !root.ui.panel.open
                            primary: true
                            text: words.startPlugin
                            tip: words.startPluginTip
                            enabled: !root.ui.busy
                            onClicked: remote.startPlugin()
                        }
                        InspectorBanner {
                            objectName: "remotePanelUnsupported"
                            Layout.fillWidth: true
                            visible: root.ui.panel.open && !root.ui.panel.remote
                            level: "orange"
                            headline: words.noRemote
                            details: words.noRemoteDetails
                        }

                        // What it offers.
                        Flow {
                            Layout.fillWidth: true
                            visible: root.ui.panel.remote && root.ui.panel.actions.length > 0
                            spacing: 8
                            Repeater {
                                model: root.ui.panel.actions
                                RemoteButton {
                                    required property var modelData
                                    objectName: "remotePluginAction"
                                    text: modelData.label
                                    tip: modelData.note
                                    primary: modelData.primary
                                    enabled: modelData.enabled && !modelData.needsItems
                                    onClicked: remote.runPluginAction(modelData.key)
                                }
                            }
                        }

                        Text {
                            visible: root.ui.panel.remote && root.ui.panel.settings.length > 0
                            text: words.pluginSettings
                            color: theme.text
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            visible: root.ui.panel.remote && root.ui.panel.settings.length > 0
                            columns: width > 640 ? 2 : 1
                            columnSpacing: 16
                            rowSpacing: 8
                            Repeater {
                                model: root.ui.panel.settings
                                ColumnLayout {
                                    id: setting
                                    required property var modelData
                                    objectName: "remotePluginSetting"
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    spacing: 4
                                    enabled: modelData.enabled
                                    opacity: enabled ? 1 : 0.48
                                    InspectorSwitch {
                                        Layout.fillWidth: true
                                        visible: setting.modelData.type === "switch"
                                        label: setting.modelData.label
                                        checked: setting.modelData.type === "switch" && setting.modelData.value === true
                                        onToggled: checked => remote.changeSetting(setting.modelData.key, checked)
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        visible: setting.modelData.type === "choice"
                                        spacing: 10
                                        Text {
                                            Layout.fillWidth: true
                                            text: setting.modelData.label
                                            color: theme.text
                                            font.pixelSize: 13
                                            elide: Text.ElideRight
                                        }
                                        InspectorSelect {
                                            Layout.preferredWidth: 200
                                            options: setting.modelData.options || []
                                            selected: setting.modelData.type === "choice" ? String(setting.modelData.value) : ""
                                            onChosen: value => remote.changeSetting(setting.modelData.key, value)
                                        }
                                    }
                                    InspectorNumber {
                                        Layout.fillWidth: true
                                        visible: setting.modelData.type === "number"
                                        label: setting.modelData.label
                                        minimum: setting.modelData.minimum !== undefined ? setting.modelData.minimum : 0
                                        maximum: setting.modelData.maximum !== undefined ? setting.modelData.maximum : 999999
                                        suffix: setting.modelData.suffix || ""
                                        value: setting.modelData.type === "number" ? setting.modelData.value : 0
                                        onAccepted: value => remote.changeSetting(setting.modelData.key, value)
                                    }
                                    Text {
                                        visible: setting.modelData.type === "text"
                                        text: setting.modelData.label
                                        color: theme.text
                                        font.pixelSize: 13
                                    }
                                    InspectorTextField {
                                        Layout.fillWidth: true
                                        visible: setting.modelData.type === "text"
                                        text: setting.modelData.type === "text" ? String(setting.modelData.value) : ""
                                        placeholder: setting.modelData.placeholder || ""
                                        accessibleName: setting.modelData.label
                                        onAccepted: value => {
                                            if (value !== String(setting.modelData.value))
                                                remote.changeSetting(setting.modelData.key, value)
                                        }
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        visible: text !== ""
                                        text: setting.modelData.note || ""
                                        color: theme.muted
                                        font.pixelSize: 11
                                        wrapMode: Text.WordWrap
                                    }
                                }
                            }
                        }

                        // Its queue.
                        RowLayout {
                            Layout.fillWidth: true
                            visible: root.ui.panel.remote
                            spacing: 8
                            Text {
                                Layout.fillWidth: true
                                visible: !root.ui.panel.itemActions
                                text: words.pluginFiles
                                color: theme.text
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                            }
                            InspectorCheck {
                                Layout.fillWidth: true
                                visible: root.ui.panel.itemActions
                                label: words.selectAll
                                checked: root.ui.panel.allChosen
                                enabled: root.ui.panel.itemCount > 0
                                onToggled: checked => remote.choosePanelAll(checked)
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.minimumHeight: 120
                            visible: root.ui.panel.remote
                            color: theme.sunken
                            radius: 10 * theme.corner
                            border.color: theme.border
                            ListView {
                                id: panelItems
                                objectName: "remotePanelItems"
                                anchors.fill: parent
                                anchors.margins: 8
                                clip: true
                                model: panelRows
                                spacing: 2
                                boundsBehavior: Flickable.StopAtBounds
                                ScrollBar.vertical: MediaScrollBar { id: panelItemsBar }
                                delegate: Rectangle {
                                    id: panelItem
                                    required property string itemId
                                    required property string title
                                    required property string detail
                                    required property string status
                                    required property string level
                                    required property real progress
                                    required property bool chosen
                                    width: panelItems.width - panelItemsBar.implicitWidth - 4
                                    implicitHeight: panelItemColumns.implicitHeight + 12
                                    radius: 8 * theme.corner
                                    color: chosen ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14) : panelItemHover.hovered ? theme.raised : "transparent"
                                    HoverHandler { id: panelItemHover }
                                    MouseArea {
                                        anchors.fill: parent
                                        enabled: root.ui.panel.itemActions
                                        cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                        onClicked: remote.togglePanelItem(panelItem.itemId)
                                    }
                                    RowLayout {
                                        id: panelItemColumns
                                        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 8; rightMargin: 8 }
                                        spacing: 10
                                        InspectorCheck {
                                            visible: root.ui.panel.itemActions
                                            checked: panelItem.chosen
                                            onToggled: remote.togglePanelItem(panelItem.itemId)
                                        }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 3
                                            Text {
                                                Layout.fillWidth: true
                                                text: panelItem.title
                                                textFormat: Text.PlainText
                                                color: theme.text
                                                font.pixelSize: 13
                                                elide: Text.ElideMiddle
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                visible: panelItem.detail !== ""
                                                text: panelItem.detail
                                                textFormat: Text.PlainText
                                                color: theme.muted
                                                font.pixelSize: 11
                                                elide: Text.ElideMiddle
                                            }
                                            MediaProgressBar {
                                                Layout.fillWidth: true
                                                visible: panelItem.progress >= 0
                                                value: Math.max(0, panelItem.progress)
                                            }
                                        }
                                        StatusPill { visible: panelItem.status !== ""; label: panelItem.status; level: panelItem.level }
                                    }
                                }
                            }
                            EmptyNote { visible: panelItems.count === 0; text: words.noPluginFiles }
                        }

                        Item {
                            Layout.fillHeight: true
                            visible: !root.ui.panel.remote
                            EmptyNote {
                                visible: root.ui.panels.length === 0 && activityRows.count === 0
                                text: words.noPanels
                            }
                        }
                    }
                }
            }
        }
        Item { Layout.fillHeight: true; visible: root.ui.editing || root.ui.current < 0 }
    }

    // Choosing files or a folder on the other computer for a plugin.
    Rectangle {
        objectName: "remotePicker"
        anchors.fill: parent
        visible: root.ui.picker.open
        color: Qt.rgba(0, 0, 0, 0.45)
        MouseArea { anchors.fill: parent; onClicked: {} }
        Rectangle {
            anchors.centerIn: parent
            width: Math.min(parent.width - 48, 760)
            height: Math.min(parent.height - 48, 620)
            color: theme.window
            radius: 12 * theme.corner
            border.color: theme.border
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 10
                Text {
                    Layout.fillWidth: true
                    text: root.ui.picker.title + (root.ui.picker.action ? "  ·  " + root.ui.picker.action : "")
                    color: theme.text
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    Repeater {
                        model: root.ui.picker.places
                        RemoteButton {
                            required property var modelData
                            text: modelData.name
                            tip: modelData.path
                            chosen: modelData.path === root.ui.picker.path
                            onClicked: remote.browseTo(modelData.path)
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    RemoteButton {
                        objectName: "remotePickerUp"
                        text: "↑ " + words.up
                        enabled: root.ui.picker.parent !== "" && !root.ui.picker.loading
                        onClicked: remote.browseTo(root.ui.picker.parent)
                    }
                    InspectorTextField {
                        id: pickerPath
                        objectName: "remotePickerPath"
                        Layout.fillWidth: true
                        text: root.ui.picker.path
                        accessibleName: root.ui.picker.title
                        onSubmitted: value => remote.browseTo(value)
                    }
                }
                InspectorBanner {
                    Layout.fillWidth: true
                    visible: root.ui.picker.problem !== ""
                    level: "orange"
                    headline: root.ui.picker.problem
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    color: theme.sunken
                    radius: 10 * theme.corner
                    border.color: theme.border
                    ListView {
                        id: pickerList
                        objectName: "remotePickerList"
                        anchors.fill: parent
                        anchors.margins: 8
                        clip: true
                        model: pickerRows
                        spacing: 2
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: MediaScrollBar { id: pickerBar }
                        delegate: Rectangle {
                            id: pickRow
                            required property string path
                            required property string name
                            required property bool folder
                            required property string size
                            required property bool chosen
                            // Folders open when clicked; choosing a folder ticks it with its box.
                            readonly property bool choosable: folder === root.ui.picker.folder
                            width: pickerList.width - pickerBar.implicitWidth - 4
                            implicitHeight: 34
                            radius: 8 * theme.corner
                            color: chosen ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14) : pickHover.hovered ? theme.raised : "transparent"
                            HoverHandler { id: pickHover }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: pickRow.folder ? remote.browseTo(pickRow.path) : remote.togglePick(pickRow.path)
                            }
                            RowLayout {
                                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 8; rightMargin: 8 }
                                spacing: 10
                                InspectorCheck {
                                    visible: pickRow.choosable
                                    checked: pickRow.chosen
                                    onToggled: remote.togglePick(pickRow.path)
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: (pickRow.folder ? "📁  " : "") + pickRow.name
                                    textFormat: Text.PlainText
                                    color: theme.text
                                    font.pixelSize: 13
                                    elide: Text.ElideMiddle
                                }
                                Text { text: pickRow.size; color: theme.muted; font.pixelSize: 12 }
                            }
                        }
                    }
                    EmptyNote {
                        visible: pickerList.count === 0
                        text: root.ui.picker.loading ? words.loading : words.emptyFolder
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Text {
                        Layout.fillWidth: true
                        visible: root.ui.picker.more
                        text: words.moreFiles
                        color: theme.muted
                        font.pixelSize: 12
                    }
                    Item { Layout.fillWidth: true; visible: !root.ui.picker.more }
                    RemoteButton { text: words.cancel; onClicked: remote.closePicker() }
                    RemoteButton {
                        objectName: "remotePickerUse"
                        primary: true
                        text: root.ui.picker.folder && root.ui.picker.chosenCount === 0 ? words.useFolder : words.useChosen
                        enabled: !root.ui.picker.loading && (root.ui.picker.chosenCount > 0 || (root.ui.picker.folder && root.ui.picker.path !== ""))
                        onClicked: remote.usePicked()
                    }
                }
            }
        }
    }
}
