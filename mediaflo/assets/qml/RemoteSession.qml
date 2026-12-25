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
                Rectangle {
                    color: theme.sunken
                    radius: 10 * theme.corner
                    border.color: theme.border
                    ListView {
                        id: plugins
                        objectName: "remotePlugins"
                        anchors.fill: parent
                        anchors.margins: 8
                        clip: true
                        model: pluginRows
                        spacing: 6
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: MediaScrollBar { id: pluginsBar }
                        delegate: Rectangle {
                            id: pluginRow
                            required property string key
                            required property string title
                            required property string detail
                            required property bool busy
                            required property real value
                            required property bool paused
                            required property bool canPause
                            required property bool canResume
                            required property bool canStop
                            width: plugins.width - pluginsBar.implicitWidth - 4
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
                    EmptyNote { visible: plugins.count === 0; text: words.noPlugins }
                }
            }
        }
        Item { Layout.fillHeight: true; visible: root.ui.editing || root.ui.current < 0 }
    }
}
