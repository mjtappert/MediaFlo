import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

// MediaFlo Remote (remote_view.py): the computers you connect to along the top, then the chosen one's automation, file
// list, and plugins. `remote` is the window; `ui` its state.
Item {
    id: root
    objectName: "remoteSession"
    readonly property var ui: remote.state
    property int page: 0

    // A plugin's icon on a soft wash of its brand color, as on its button in the main window.
    component PluginGlyph: Rectangle {
        property string icon: ""
        property string tint: ""
        property int size: 26
        readonly property color brand: tint !== "" ? tint : theme.accent
        implicitWidth: size
        implicitHeight: size
        radius: 7 * theme.corner
        color: Qt.rgba(brand.r, brand.g, brand.b, theme.dark ? 0.24 : 0.14)
        border.width: 1
        border.color: Qt.rgba(brand.r, brand.g, brand.b, theme.dark ? 0.5 : 0.35)
        ButtonIcon {
            anchors.centerIn: parent
            name: parent.icon !== "" ? parent.icon : "apps"
            color: theme.dark ? Qt.lighter(parent.brand, 1.35) : Qt.darker(parent.brand, 1.15)
        }
    }

    // A labelled text field for the computer form.
    component FormField: ColumnLayout {
        property alias value: input.text
        property alias field: input
        property string label: ""
        property string placeholder: ""
        signal submitted()
        spacing: 5
        Text { text: parent.label; color: theme.text; font.pixelSize: 12; font.weight: Font.DemiBold }
        FormTextField {
            id: input
            placeholderText: parent.placeholder
            Accessible.name: parent.label
            onAccepted: parent.submitted()
        }
    }

    // A list on a sunken panel, as the main window's lists are drawn.
    component ListPanel: Rectangle {
        color: theme.sunken
        radius: 12 * theme.corner
        border.color: theme.border
        clip: true
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12

        // Title, with the window size menu plugin windows have.
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Image {
                objectName: "remoteLogo"
                source: words.logo
                sourceSize: Qt.size(26, 26)
                Layout.preferredWidth: 26
                Layout.preferredHeight: 26
                Accessible.ignored: true
            }
            Text {
                Layout.fillWidth: true
                text: words.title
                color: theme.text
                font.pixelSize: 20
                font.weight: Font.Bold
                elide: Text.ElideRight
                Accessible.role: Accessible.Heading
                Accessible.name: text
            }
            WindowSizeButton { tip: words.windowSize }
        }

        // The computers.
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            visible: root.ui.sessions.length > 0
            Flow {
                Layout.fillWidth: true
                spacing: 6
                Repeater {
                    model: root.ui.sessions
                    DialogButton {
                        required property int index
                        required property string modelData
                        objectName: "remoteComputer"
                        chip: true
                        checked: index === root.ui.current && !root.ui.adding
                        text: modelData
                        onClicked: remote.chooseSession(index)
                    }
                }
            }
            DialogButton {
                objectName: "remoteAdd"
                text: words.add
                iconName: "add"
                visible: !root.ui.adding
                onClicked: remote.addSession()
            }
        }

        InspectorBanner {
            objectName: "remoteNote"
            Layout.fillWidth: true
            visible: root.ui.note !== ""
            level: root.ui.noteLevel
            headline: root.ui.note
        }

        // Adding or changing a computer.
        Flickable {
            objectName: "remoteForm"
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.ui.editing
            contentHeight: formCard.implicitHeight + 8
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: MediaScrollBar {}

            Card {
                id: formCard
                anchors.horizontalCenter: parent.horizontalCenter
                y: 4
                width: Math.min(parent.width - 4, 580)
                title: root.ui.adding ? words.addTitle : words.editTitle
                description: words.addHint

                function save() {
                    remote.saveSession(nameField.value, addressField.value, portField.value, codeField.value)
                }

                FormField {
                    id: nameField
                    objectName: "remoteName"
                    Layout.fillWidth: true
                    label: words.name
                    placeholder: words.namePlaceholder
                    value: root.ui.form.name
                    onSubmitted: formCard.save()
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    FormField {
                        id: addressField
                        objectName: "remoteAddress"
                        Layout.fillWidth: true
                        label: words.address
                        placeholder: words.addressPlaceholder
                        value: root.ui.form.address
                        onSubmitted: formCard.save()
                    }
                    FormField {
                        id: portField
                        objectName: "remotePort"
                        Layout.preferredWidth: 110
                        label: words.port
                        value: String(root.ui.form.port)
                        onSubmitted: formCard.save()
                    }
                }
                FormField {
                    id: codeField
                    objectName: "remoteCode"
                    Layout.fillWidth: true
                    label: words.code
                    placeholder: words.codePlaceholder
                    value: root.ui.form.code
                    onSubmitted: formCard.save()
                }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    spacing: 8
                    Item { Layout.fillWidth: true }
                    DialogButton { text: words.cancel; visible: root.ui.sessions.length > 0; onClicked: remote.cancelEdit() }
                    DialogButton {
                        objectName: "remoteSave"
                        primary: true
                        text: words.save
                        onClicked: formCard.save()
                    }
                }
            }
        }

        // The chosen computer: who it is, and whether it answers.
        Rectangle {
            objectName: "remoteHeader"
            Layout.fillWidth: true
            visible: !root.ui.editing && root.ui.current >= 0
            implicitHeight: headerRow.implicitHeight + 20
            radius: 12 * theme.corner
            color: theme.panel
            border.color: theme.border
            RowLayout {
                id: headerRow
                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 14; rightMargin: 10 }
                spacing: 12
                StatusDot {
                    objectName: "remoteConnection"
                    implicitWidth: 10
                    implicitHeight: 10
                    level: root.ui.connectionLevel
                    pulse: root.ui.connecting
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Text {
                        objectName: "remoteTitle"
                        Layout.fillWidth: true
                        text: root.ui.title
                        color: theme.text
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: text !== ""
                        text: root.ui.connected && root.ui.message !== "" ? root.ui.message : root.ui.where
                        textFormat: Text.PlainText
                        color: theme.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                }
                DialogButton { objectName: "remoteRefresh"; text: words.refresh; iconName: "search"; tip: words.refreshTip; onClicked: remote.refreshNow() }
                DialogButton {
                    id: sessionMenuButton
                    objectName: "remoteSessionMenu"
                    alwaysIcon: true
                    iconName: "settings"
                    text: words.computerMenu + " ▾"
                    tip: words.computerMenu
                    onClicked: sessionMenu.popup(sessionMenuButton, sessionMenuButton.width - sessionMenu.width, sessionMenuButton.height + 4)
                    Menu {
                        id: sessionMenu
                        MenuItem { text: words.edit; onTriggered: remote.editSession() }
                        MenuItem { text: words.delete; onTriggered: remote.deleteSession() }
                    }
                }
            }
        }

        // Until it answers: connecting, or why it cannot.
        EmptyState {
            objectName: "remoteProblem"
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !root.ui.editing && root.ui.current >= 0 && !root.ui.connected
            busy: root.ui.problem === ""
            iconName: "warning"
            title: root.ui.problem !== "" ? words.notConnected : words.connecting
            hint: root.ui.problem !== "" ? root.ui.problem : root.ui.where
            DialogButton {
                visible: root.ui.problem !== ""
                primary: true
                text: words.tryAgain
                onClicked: remote.refreshNow()
            }
            DialogButton {
                visible: root.ui.problem !== ""
                text: words.edit
                iconName: "edit"
                onClicked: remote.editSession()
            }
        }

        TabStrip {
            objectName: "remoteTabs"
            Layout.fillWidth: true
            visible: !root.ui.editing && root.ui.connected
            fill: false
            model: [{ text: words.automation },
                    { text: words.files, count: root.ui.itemCount > 0 ? root.ui.itemCount : "" },
                    { text: words.plugins, count: root.ui.panels.length > 0 ? root.ui.panels.length : "" }]
            currentIndex: root.page
            onActivated: index => root.page = index
        }

        // The pages take only the height left, whatever their contents would like, so nothing is pushed off the
        // bottom of the window: lists scroll instead.
        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 0
            Layout.preferredHeight: 0
            visible: !root.ui.editing && root.ui.connected
            currentIndex: root.page

            // Automation.
            ColumnLayout {
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    InspectorBanner {
                        Layout.fillWidth: true
                        level: root.ui.automation.level
                        headline: root.ui.automation.headline
                        details: root.ui.automation.details
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    DialogButton {
                        objectName: "remoteRun"
                        primary: true
                        iconName: "play"
                        text: words.run
                        tip: words.runTip
                        enabled: root.ui.automation.canRun
                        onClicked: remote.runNow()
                    }
                    DialogButton {
                        iconName: root.ui.automation.paused ? "play" : "pause"
                        text: root.ui.automation.pause
                        enabled: root.ui.automation.canPause
                        onClicked: remote.togglePause()
                    }
                    DialogButton { iconName: "search"; text: words.retry; tip: words.retryTip; enabled: root.ui.automation.canRun; onClicked: remote.lookAgain() }
                    DialogButton { iconName: "clear"; text: words.clear; tip: words.clearTip; enabled: root.ui.canClear; onClicked: remote.clearActivity() }
                }
                ListPanel {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 0
                    ListView {
                        id: looks
                        objectName: "remoteLooks"
                        anchors.fill: parent
                        anchors.margins: 6
                        clip: true
                        model: lookRows
                        spacing: 2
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
                            width: looks.width - looksBar.implicitWidth - 2
                            sourceComponent: heading ? lookHeading : lookFile
                            Component {
                                id: lookHeading
                                Rectangle {
                                    implicitHeight: 36
                                    radius: 8 * theme.corner
                                    color: headingMouse.containsMouse ? theme.raised : "transparent"
                                    Accessible.role: Accessible.Button
                                    Accessible.name: lookRow.label
                                    Accessible.onPressAction: remote.toggleLook(lookRow.key)
                                    RowLayout {
                                        anchors { fill: parent; leftMargin: 8; rightMargin: 10 }
                                        spacing: 8
                                        Text {
                                            Layout.preferredWidth: 14
                                            horizontalAlignment: Text.AlignHCenter
                                            text: "›"
                                            color: theme.muted
                                            font.pixelSize: 18
                                            rotation: lookRow.expanded ? 90 : 0
                                            Behavior on rotation { NumberAnimation { duration: 120 } }
                                        }
                                        StatusDot { level: lookRow.level }
                                        Text {
                                            Layout.fillWidth: true
                                            text: lookRow.label
                                            textFormat: Text.PlainText
                                            color: theme.text
                                            font.pixelSize: 13
                                            font.weight: Font.DemiBold
                                            elide: Text.ElideRight
                                        }
                                    }
                                    MouseArea {
                                        id: headingMouse
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: remote.toggleLook(lookRow.key)
                                    }
                                }
                            }
                            Component {
                                id: lookFile
                                Item {
                                    implicitHeight: fileLine.implicitHeight + 10
                                    RowLayout {
                                        id: fileLine
                                        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 38; rightMargin: 10 }
                                        spacing: 10
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2
                                            Text {
                                                Layout.fillWidth: true
                                                text: lookRow.label
                                                textFormat: Text.PlainText
                                                color: theme.text
                                                font.pixelSize: 13
                                                elide: Text.ElideMiddle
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
                                        DialogButton {
                                            visible: lookRow.canTryNow
                                            enabled: root.ui.automation.canRun
                                            text: words.tryNow
                                            tip: words.tryNowTip
                                            onClicked: remote.tryNow(lookRow.path)
                                        }
                                        StatusPill { label: lookRow.status; level: lookRow.level; visible: lookRow.status !== "" }
                                    }
                                }
                            }
                        }
                    }
                    EmptyState {
                        anchors.fill: parent
                        visible: looks.count === 0
                        iconName: "history"
                        title: words.noLooksTitle
                        hint: words.noLooks
                    }
                }
            }

            // The file list.
            ColumnLayout {
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    visible: files.count > 0
                    spacing: 8
                    InspectorCheck {
                        objectName: "remoteSelectAll"
                        label: words.selectAll
                        checked: root.ui.allChosen
                        onToggled: checked => remote.chooseAll(checked)
                    }
                    Text {
                        Layout.fillWidth: true
                        text: root.ui.chosenCount > 0 ? root.ui.chosenText : root.ui.fileCount
                        color: theme.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    DialogButton {
                        objectName: "remoteMatch"
                        iconName: "wand"
                        text: words.match
                        tip: words.matchTip
                        enabled: root.ui.chosenCount > 0 && !root.ui.busy
                        onClicked: remote.matchChosen()
                    }
                    DialogButton {
                        objectName: "remoteRemove"
                        iconName: "remove"
                        text: words.remove
                        tip: words.removeTip
                        enabled: root.ui.chosenCount > 0 && !root.ui.busy
                        onClicked: remote.removeChosen()
                    }
                    DialogButton {
                        objectName: "remoteApply"
                        primary: true
                        iconName: "check"
                        text: words.apply
                        tip: words.applyTip
                        enabled: root.ui.chosenCount > 0 && !root.ui.busy
                        onClicked: remote.applyChosen()
                    }
                }
                ListPanel {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 0
                    ListView {
                        id: files
                        objectName: "remoteFiles"
                        anchors.fill: parent
                        anchors.margins: 6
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
                            width: files.width - filesBar.implicitWidth - 2
                            implicitHeight: Math.max(44, fileColumns.implicitHeight + 14)
                            radius: 8 * theme.corner
                            color: chosen ? theme.selected : fileHover.hovered ? theme.raised : "transparent"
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
                                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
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
                    EmptyState {
                        objectName: "remoteFilesEmpty"
                        anchors.fill: parent
                        visible: files.count === 0
                        iconName: "file"
                        title: words.noFilesTitle
                        hint: words.noFiles
                    }
                }
            }

            // Plugins.
            Item {
                EmptyState {
                    objectName: "remotePanelsEmpty"
                    anchors.fill: parent
                    visible: root.ui.panels.length === 0 && activityRows.count === 0
                    iconName: "apps"
                    title: words.noPanelsTitle
                    hint: words.noPanels
                }

                RowLayout {
                    id: pluginsPage
                    // Too narrow for a list beside the plugin: the plugins become chips above it.
                    readonly property bool narrow: width < 760
                    anchors.fill: parent
                    visible: !(root.ui.panels.length === 0 && activityRows.count === 0)
                    spacing: 12

                    // The plugins there.
                    ListPanel {
                        Layout.preferredWidth: 220
                        Layout.fillHeight: true
                        visible: root.ui.panels.length > 0 && !pluginsPage.narrow
                        ListView {
                            id: panelList
                            objectName: "remotePanels"
                            anchors.fill: parent
                            anchors.margins: 6
                            clip: true
                            spacing: 2
                            model: root.ui.panels
                            boundsBehavior: Flickable.StopAtBounds
                            delegate: Rectangle {
                                id: panelEntry
                                required property var modelData
                                readonly property bool current: modelData.id === root.ui.panel.id
                                width: panelList.width
                                implicitHeight: panelEntryText.implicitHeight + 18
                                radius: 8 * theme.corner
                                color: current ? theme.selected : panelHover.hovered ? theme.raised : "transparent"
                                HoverHandler { id: panelHover }
                                Rectangle {
                                    visible: panelEntry.current
                                    width: 3
                                    radius: 2
                                    anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 7 }
                                    color: theme.accent
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: remote.choosePanel(panelEntry.modelData.id)
                                }
                                ColumnLayout {
                                    id: panelEntryText
                                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 16; rightMargin: 10 }
                                    spacing: 2
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        PluginGlyph {
                                            objectName: "remotePanelGlyph"
                                            Layout.alignment: Qt.AlignTop
                                            size: 22
                                            icon: panelEntry.modelData.icon || ""
                                            tint: panelEntry.modelData.color || ""
                                        }
                                        Text {
                                            Layout.fillWidth: true
                                            Layout.alignment: Qt.AlignVCenter
                                            text: panelEntry.modelData.name
                                            color: theme.text
                                            font.pixelSize: 13
                                            font.weight: Font.DemiBold
                                            wrapMode: Text.Wrap
                                            maximumLineCount: 2
                                            elide: Text.ElideRight
                                        }
                                        StatusDot { visible: panelEntry.modelData.busy; level: "accent"; pulse: true }
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 30
                                        visible: text !== ""
                                        text: panelEntry.modelData.summary
                                        textFormat: Text.PlainText
                                        color: theme.muted
                                        font.pixelSize: 11
                                        wrapMode: Text.Wrap
                                        maximumLineCount: 3
                                        elide: Text.ElideRight
                                    }
                                }
                            }
                        }
                    }

                    // The chosen plugin. It scrolls when its settings and queue do not fit; when they do, the queue
                    // takes the height left.
                    Flickable {
                        id: panelScroll
                        objectName: "remotePanel"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        contentWidth: width
                        contentHeight: panelColumn.height
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: MediaScrollBar { id: panelBar }

                        ColumnLayout {
                            id: panelColumn
                            width: panelScroll.width - (panelBar.visible ? panelBar.implicitWidth + 4 : 0)
                            height: Math.max(panelScroll.height, implicitHeight)
                            spacing: 10

                            Flow {
                                objectName: "remotePanelChips"
                                Layout.fillWidth: true
                                visible: pluginsPage.narrow && root.ui.panels.length > 1
                                spacing: 6
                                Repeater {
                                    model: pluginsPage.narrow ? root.ui.panels : []
                                    DialogButton {
                                        required property var modelData
                                        chip: true
                                        checked: modelData.id === root.ui.panel.id
                                        iconName: modelData.icon || ""
                                        text: modelData.name
                                        tip: modelData.summary || ""
                                        onClicked: remote.choosePanel(modelData.id)
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                visible: root.ui.panel.id !== ""
                                spacing: 10
                                PluginGlyph {
                                    objectName: "remotePanelHeadingGlyph"
                                    Layout.alignment: Qt.AlignTop
                                    size: 34
                                    icon: root.ui.panel.icon || ""
                                    tint: root.ui.panel.color || ""
                                }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text {
                                    objectName: "remotePanelName"
                                    Layout.fillWidth: true
                                    text: root.ui.panel.name
                                    color: theme.text
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                    wrapMode: Text.Wrap
                                }
                                Text {
                                    objectName: "remotePanelSummary"
                                    Layout.fillWidth: true
                                    visible: text !== ""
                                    text: root.ui.panel.summary
                                    textFormat: Text.PlainText
                                    color: theme.muted
                                    font.pixelSize: 12
                                    wrapMode: Text.Wrap
                                }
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
                                    implicitHeight: pluginColumns.implicitHeight + 24
                                    radius: 12 * theme.corner
                                    color: theme.panel
                                    border.color: theme.border
                                    RowLayout {
                                        id: pluginColumns
                                        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 12 }
                                        spacing: 10
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 6
                                            Text {
                                                Layout.fillWidth: true
                                                text: pluginRow.title
                                                color: theme.text
                                                font.pixelSize: 13
                                                font.weight: Font.DemiBold
                                                wrapMode: Text.Wrap
                                            }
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
                                        DialogButton { visible: pluginRow.canPause; alwaysIcon: pluginRow.width < 560; iconName: "pause"; text: words.pause; tip: words.pause; onClicked: remote.pausePlugin(pluginRow.key) }
                                        DialogButton { visible: pluginRow.canResume; alwaysIcon: pluginRow.width < 560; iconName: "play"; text: words.resume; tip: words.resume; onClicked: remote.resumePlugin(pluginRow.key) }
                                        DialogButton { visible: pluginRow.canStop; alwaysIcon: pluginRow.width < 560; iconName: "stop"; text: words.stop; tip: words.stop; onClicked: remote.stopPlugin(pluginRow.key) }
                                    }
                                }
                            }

                            // Not running there, or too old to be controlled.
                            EmptyState {
                                objectName: "remotePanelClosed"
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                visible: root.ui.panel.id !== "" && !root.ui.panel.open
                                iconName: "power"
                                title: words.notOpen
                                hint: words.startPluginTip
                                DialogButton {
                                    objectName: "remoteStartPlugin"
                                    primary: true
                                    iconName: "play"
                                    text: words.startPlugin
                                    enabled: !root.ui.busy
                                    onClicked: remote.startPlugin()
                                }
                            }
                            EmptyState {
                                objectName: "remotePanelUnsupported"
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                visible: root.ui.panel.open && !root.ui.panel.remote
                                iconName: "warning"
                                title: words.noRemote
                                hint: words.noRemoteDetails
                            }

                            // What it offers: its main actions as buttons, related ones and the rest in menus.
                            Flow {
                                Layout.fillWidth: true
                                visible: root.ui.panel.remote && root.ui.panel.actionBar.length > 0
                                spacing: 8
                                Repeater {
                                    model: root.ui.panel.remote ? root.ui.panel.actionBar : []
                                    DialogButton {
                                        id: actionEntry
                                        required property var modelData
                                        readonly property var first: modelData.actions[0]
                                        objectName: modelData.menu ? "remotePluginActionMenu" : "remotePluginAction"
                                        text: modelData.menu ? modelData.label + " ▾" : modelData.label
                                        tip: modelData.more ? words.moreActionsTip : modelData.menu ? "" : first.note || ""
                                        iconName: modelData.menu ? "" : first.pick === "folder" ? "folder" : first.pick ? "add" : ""
                                        primary: !modelData.menu && first.primary === true
                                        danger: !modelData.menu && first.danger === true
                                        enabled: modelData.enabled
                                        onClicked: modelData.menu ? actionMenu.popup(actionEntry, 0, actionEntry.height + 4)
                                                                  : remote.runPluginAction(first.key)
                                        Menu {
                                            id: actionMenu
                                            objectName: "remotePluginActionItems"
                                            Repeater {
                                                model: actionEntry.modelData.menu ? actionEntry.modelData.actions : []
                                                MenuItem {
                                                    required property var modelData
                                                    text: modelData.label
                                                    enabled: modelData.enabled && !modelData.needsItems
                                                    ToolTip.visible: hovered && (modelData.note || "") !== ""
                                                    ToolTip.text: modelData.note || ""
                                                    ToolTip.delay: 500
                                                    onTriggered: remote.runPluginAction(modelData.key)
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                            // Why a button cannot be used now, which a tooltip on a disabled button would hide.
                            Repeater {
                                model: root.ui.panel.remote ? root.ui.panel.actionNotes : []
                                RowLayout {
                                    required property string modelData
                                    objectName: "remotePluginActionNote"
                                    Layout.fillWidth: true
                                    spacing: 6
                                    Glyph { iconName: "info"; ink: theme.muted; Layout.alignment: Qt.AlignTop; Layout.topMargin: 1 }
                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData
                                        textFormat: Text.PlainText
                                        color: theme.muted
                                        font.pixelSize: 12
                                        wrapMode: Text.Wrap
                                    }
                                }
                            }

                            Card {
                                objectName: "remotePluginSettings"
                                visible: root.ui.panel.remote && root.ui.panel.settings.length > 0
                                title: words.pluginSettings
                                GridLayout {
                                    Layout.fillWidth: true
                                    columns: width > 640 ? 2 : 1
                                    columnSpacing: 20
                                    rowSpacing: 10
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
                                                    wrapMode: Text.Wrap
                                                }
                                                InspectorSelect {
                                                    Layout.preferredWidth: Math.min(220, setting.width * 0.6)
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
                                                maximum: setting.modelData.maximum !== undefined ? setting.modelData.maximum : 999
                                                value: setting.modelData.type === "number" ? setting.modelData.value : 0
                                                onAccepted: value => remote.changeSetting(setting.modelData.key, value)
                                            }
                                            // A folder the plugin can see, such as on its server, typed or chosen with Browse….
                                            Text {
                                                Layout.fillWidth: true
                                                visible: setting.modelData.type === "folder"
                                                text: setting.modelData.label
                                                color: theme.text
                                                font.pixelSize: 13
                                                wrapMode: Text.Wrap
                                            }
                                            RowLayout {
                                                Layout.fillWidth: true
                                                visible: setting.modelData.type === "folder"
                                                spacing: 8
                                                InspectorTextField {
                                                    objectName: "remotePluginFolder"
                                                    Layout.fillWidth: true
                                                    text: setting.modelData.type === "folder" ? String(setting.modelData.value) : ""
                                                    placeholder: setting.modelData.placeholder || ""
                                                    accessibleName: setting.modelData.label
                                                    onAccepted: value => {
                                                        if (value !== String(setting.modelData.value))
                                                            remote.changeSetting(setting.modelData.key, value)
                                                    }
                                                }
                                                DialogButton {
                                                    objectName: "remotePluginBrowse"
                                                    visible: setting.modelData.browse === true
                                                    iconName: "folder"
                                                    text: words.browse
                                                    tip: words.browseTip
                                                    onClicked: remote.browseSetting(setting.modelData.key)
                                                }
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                visible: setting.modelData.type === "text"
                                                text: setting.modelData.label
                                                color: theme.text
                                                font.pixelSize: 13
                                                wrapMode: Text.Wrap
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
                                                wrapMode: Text.Wrap
                                            }
                                        }
                                    }
                                }
                            }

                            // Its queue.
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.topMargin: 4
                                visible: root.ui.panel.remote
                                spacing: 8
                                Text {
                                    visible: !root.ui.panel.itemActions || root.ui.panel.itemCount === 0
                                    text: words.pluginFiles
                                    color: theme.text
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                }
                                InspectorCheck {
                                    visible: root.ui.panel.itemActions && root.ui.panel.itemCount > 0
                                    label: words.selectAll
                                    checked: root.ui.panel.allChosen
                                    onToggled: checked => remote.choosePanelAll(checked)
                                }
                                Text {
                                    Layout.fillWidth: true
                                    visible: root.ui.panel.itemCount > 0
                                    text: root.ui.panel.countText
                                    color: theme.muted
                                    font.pixelSize: 12
                                    elide: Text.ElideRight
                                }
                            }
                            ListPanel {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                Layout.minimumHeight: panelItems.count > 0 ? 220 : 150
                                visible: root.ui.panel.remote
                                ListView {
                                    id: panelItems
                                    objectName: "remotePanelItems"
                                    anchors.fill: parent
                                    anchors.margins: 6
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
                                        width: panelItems.width - panelItemsBar.implicitWidth - 2
                                        implicitHeight: Math.max(44, panelItemColumns.implicitHeight + 14)
                                        radius: 8 * theme.corner
                                        color: chosen ? theme.selected : panelItemHover.hovered ? theme.raised : "transparent"
                                        HoverHandler { id: panelItemHover }
                                        MouseArea {
                                            anchors.fill: parent
                                            enabled: root.ui.panel.itemActions
                                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                            onClicked: remote.togglePanelItem(panelItem.itemId)
                                        }
                                        RowLayout {
                                            id: panelItemColumns
                                            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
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
                                                    wrapMode: Text.Wrap
                                                    maximumLineCount: 2
                                                    elide: Text.ElideRight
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
                                EmptyState {
                                    anchors.fill: parent
                                    visible: panelItems.count === 0
                                    iconName: "video"
                                    title: words.noPluginFiles
                                    hint: words.noPluginFilesHint
                                }
                            }
                            Item { Layout.fillHeight: true; visible: !root.ui.panel.remote && root.ui.panel.open }
                        }
                    }
                }
            }
        }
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
            width: Math.min(parent.width - 48, 780)
            height: Math.min(parent.height - 48, 640)
            color: theme.window
            radius: 14 * theme.corner
            border.color: theme.border
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 18
                spacing: 12
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Glyph { iconName: root.ui.picker.folder ? "folder" : "file"; ink: theme.accent; width: 20; height: 20 }
                    Text {
                        Layout.fillWidth: true
                        text: root.ui.picker.title + (root.ui.picker.action ? "  ·  " + root.ui.picker.action : "")
                        color: theme.text
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    visible: root.ui.picker.places.length > 0
                    spacing: 6
                    Repeater {
                        model: root.ui.picker.places
                        DialogButton {
                            required property var modelData
                            chip: true
                            text: modelData.name
                            tip: modelData.path
                            checked: modelData.path === root.ui.picker.path
                            onClicked: remote.browseTo(modelData.path)
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    DialogButton {
                        objectName: "remotePickerUp"
                        iconName: "up"
                        text: words.up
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
                ListPanel {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    ListView {
                        id: pickerList
                        objectName: "remotePickerList"
                        anchors.fill: parent
                        anchors.margins: 6
                        clip: true
                        model: pickerRows
                        spacing: 1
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
                            width: pickerList.width - pickerBar.implicitWidth - 2
                            implicitHeight: 36
                            radius: 8 * theme.corner
                            color: chosen ? theme.selected : pickHover.hovered ? theme.raised : "transparent"
                            HoverHandler { id: pickHover }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: pickRow.folder ? remote.browseTo(pickRow.path) : remote.togglePick(pickRow.path)
                            }
                            RowLayout {
                                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
                                spacing: 10
                                InspectorCheck {
                                    visible: pickRow.choosable
                                    checked: pickRow.chosen
                                    onToggled: remote.togglePick(pickRow.path)
                                }
                                Glyph { iconName: pickRow.folder ? "folder" : "video"; ink: pickRow.folder ? theme.accent : theme.muted }
                                Text {
                                    Layout.fillWidth: true
                                    text: pickRow.name
                                    textFormat: Text.PlainText
                                    color: theme.text
                                    font.pixelSize: 13
                                    elide: Text.ElideMiddle
                                }
                                Text { text: pickRow.size; color: theme.muted; font.pixelSize: 12 }
                            }
                        }
                    }
                    EmptyState {
                        anchors.fill: parent
                        visible: pickerList.count === 0
                        busy: root.ui.picker.loading
                        iconName: "folder"
                        title: root.ui.picker.loading ? words.loading : words.emptyFolder
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Text {
                        Layout.fillWidth: true
                        text: root.ui.picker.more ? words.moreFiles : root.ui.picker.chosenCount > 0 ? root.ui.picker.chosenText : ""
                        color: theme.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    DialogButton { text: words.cancel; onClicked: remote.closePicker() }
                    DialogButton {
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
