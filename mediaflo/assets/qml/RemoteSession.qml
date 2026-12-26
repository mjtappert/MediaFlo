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
            id: formScroll
            objectName: "remoteForm"
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.ui.editing
            contentHeight: formCard.implicitHeight + 8
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: MediaScrollBar {}
            FastWheel { flickable: formScroll }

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
                DialogButton { objectName: "remoteRefresh"; text: words.refresh; iconName: "refresh"; tip: words.refreshTip; onClicked: remote.refreshNow() }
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
                        FastWheel { flickable: looks }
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
                        id: matchButton
                        objectName: "remoteMatch"
                        iconName: "wand"
                        text: words.matchMenu + " ▾"
                        tip: words.reviewMatchesTip
                        enabled: root.ui.chosenCount > 0 && !root.ui.busy
                        onClicked: matchMenu.popup(matchButton, 0, matchButton.height + 4)
                        Menu {
                            id: matchMenu
                            MenuItem {
                                objectName: "remoteReviewMatches"
                                text: words.reviewMatches
                                ToolTip.visible: hovered
                                ToolTip.text: words.reviewMatchesTip
                                ToolTip.delay: 500
                                onTriggered: remote.reviewMatches()
                            }
                            MenuItem {
                                objectName: "remoteMatchTop"
                                text: words.matchTop
                                ToolTip.visible: hovered
                                ToolTip.text: words.matchTopTip
                                ToolTip.delay: 500
                                onTriggered: remote.matchChosen()
                            }
                        }
                    }
                    DialogButton {
                        objectName: "remoteBatchRename"
                        iconName: "rename"
                        text: words.batchRename
                        tip: words.batchRenameTip
                        enabled: root.ui.chosenCount > 0 && !root.ui.busy
                        onClicked: remote.batchRename()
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
                        FastWheel { flickable: files }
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
                            // A click opens the file's details; its box chooses it for Match, Remove, and Apply.
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: remote.openFile(fileRow.itemId)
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
                                    text: fileRow.score
                                    color: theme.muted
                                    font.pixelSize: 12
                                }
                                StatusPill { objectName: "remoteFileStatus"; label: fileRow.state; level: fileRow.level }
                                Text { text: "›"; color: theme.muted; font.pixelSize: 18; Accessible.ignored: true }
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
                            FastWheel { flickable: panelList }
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
                        FastWheel { flickable: panelScroll }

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
                                    FastWheel { flickable: panelItems }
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

    // One file on the File list, before applying, as MediaFlo Remote on a phone shows it, laid out for a window: the
    // poster, what the file is, and Apply on the left, and its parts as cards that fold to a line on the right.
    Rectangle {
        id: filePage
        objectName: "remoteFilePage"
        readonly property var file: root.ui.file
        readonly property var d: file.details || ({})
        readonly property var sums: file.summaries || ({})
        readonly property bool editable: d.editable !== false
        readonly property bool wide: width >= 820
        property bool searchOpen: false
        property bool allFields: false
        property var open: ({ match: true, changes: true })
        property string kind: "movie"
        property int season: 0
        property int episode: 0
        function toggle(name) { var next = Object.assign({}, open); next[name] = !open[name]; open = next }
        anchors.fill: parent
        visible: file.open
        color: theme.window
        onVisibleChanged: { searchOpen = false; allFields = false; open = { match: true, changes: true } }
        onDChanged: if (!searchOpen && d.kind !== undefined) {
            kind = d.kind === "tv" ? "tv" : "movie"
            season = d.season || 0
            episode = d.episode || 0
            queryField.text = d.query || ""
        }
        MouseArea { anchors.fill: parent; onClicked: {} }

        // A poster from its public address, at poster shape; a plain tile until it loads.
        component Poster: Rectangle {
            property string url: ""
            implicitWidth: 92
            implicitHeight: width * 1.5
            radius: 8 * theme.corner
            color: theme.sunken
            border.color: theme.border
            clip: true
            Image {
                id: posterImage
                anchors.fill: parent
                anchors.margins: 1
                source: parent.url
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
            }
            Glyph { anchors.centerIn: parent; visible: posterImage.status !== Image.Ready; iconName: "video"; ink: theme.muted }
        }

        // A card that folds to its title and a one-line summary, and opens to its content when its title is clicked.
        component FoldCard: Rectangle {
            id: fold
            property string title: ""
            property string summary: ""
            property string dot: ""
            property bool open: false
            signal toggled()
            default property alias content: foldBody.data
            Layout.fillWidth: true
            implicitHeight: foldColumn.implicitHeight
            radius: 14 * theme.corner
            color: theme.panel
            border.color: theme.border
            ColumnLayout {
                id: foldColumn
                anchors { left: parent.left; right: parent.right; top: parent.top }
                spacing: 0
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: foldHead.implicitHeight + 26
                    radius: fold.radius
                    color: foldMouse.containsMouse ? theme.raised : "transparent"
                    RowLayout {
                        id: foldHead
                        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 15; rightMargin: 14 }
                        spacing: 10
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text { Layout.fillWidth: true; text: fold.title; color: theme.text; font.pixelSize: 15; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                            Text { Layout.fillWidth: true; visible: text !== ""; text: fold.summary; color: theme.muted; font.pixelSize: 12; elide: Text.ElideRight; textFormat: Text.PlainText }
                        }
                        StatusDot { visible: fold.dot !== ""; level: fold.dot || "muted" }
                        Text { text: fold.open ? "⌃" : "⌄"; color: theme.muted; font.pixelSize: 14 }
                    }
                    MouseArea {
                        id: foldMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: fold.toggled()
                    }
                    Accessible.role: Accessible.Button
                    Accessible.name: fold.title + (fold.summary ? ", " + fold.summary : "")
                }
                ColumnLayout {
                    id: foldBody
                    Layout.fillWidth: true
                    Layout.leftMargin: 15
                    Layout.rightMargin: 15
                    Layout.bottomMargin: 15
                    visible: fold.open
                    spacing: 10
                }
            }
        }

        // What the file is: its poster, title, status, and the name it is given.
        component FileSummary: ColumnLayout {
            spacing: 6
            Text {
                objectName: "remoteFileName"
                Layout.fillWidth: true
                text: (filePage.d.card || {}).title || filePage.d.newName || ""
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 17
                font.weight: Font.DemiBold
                wrapMode: Text.Wrap
            }
            Text { Layout.fillWidth: true; visible: text !== ""; text: (filePage.d.card || {}).meta || ""; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                StatusPill { label: filePage.d.status || ""; level: filePage.d.level || "muted"; visible: (filePage.d.status || "") !== "" }
                Text {
                    visible: filePage.d.matched === true && (filePage.d.score || 0) > 0
                    text: [filePage.d.source || "", words.score + " " + (filePage.d.score || 0)].filter(Boolean).join(" · ")
                    color: theme.muted
                    font.pixelSize: 12
                    height: 22
                    verticalAlignment: Text.AlignVCenter
                }
            }
            Text { Layout.fillWidth: true; Layout.topMargin: 4; text: filePage.d.newName || ""; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 12; wrapMode: Text.WrapAnywhere }
            Text {
                Layout.fillWidth: true
                visible: (filePage.d.name || "") !== (filePage.d.newName || "")
                text: filePage.d.name || ""
                textFormat: Text.PlainText
                color: theme.muted
                font.pixelSize: 11
                wrapMode: Text.WrapAnywhere
            }
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 18
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                DialogButton { objectName: "remoteFileBack"; iconName: "undo"; text: words.back; onClicked: remote.closeFile() }
                Item { Layout.fillWidth: true }
                DialogButton {
                    objectName: "remoteFileApply"
                    visible: !filePage.wide
                    primary: true
                    iconName: "check"
                    text: words.applyThis
                    enabled: filePage.editable && !root.ui.busy && (filePage.d.problem || "") === "" && filePage.d.id !== undefined
                    onClicked: remote.applyFile()
                }
            }
            InspectorBanner {
                Layout.fillWidth: true
                visible: root.ui.note !== ""
                level: root.ui.noteLevel
                headline: root.ui.note
            }
            EmptyState {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: filePage.d.id === undefined
                busy: filePage.file.loading
                iconName: "file"
                title: filePage.file.loading ? words.loading : filePage.file.problem
            }
            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: filePage.d.id !== undefined
                spacing: 18

                // On a wide window, what the file is stays in view beside its cards.
                ColumnLayout {
                    Layout.preferredWidth: 230
                    Layout.maximumWidth: 230
                    Layout.alignment: Qt.AlignTop
                    visible: filePage.wide
                    spacing: 12
                    Poster { objectName: "remoteFilePoster"; Layout.preferredWidth: 230; Layout.preferredHeight: 345; url: filePage.d.poster || ""; visible: !filePage.d.sidecar }
                    FileSummary { Layout.fillWidth: true }
                    DialogButton {
                        objectName: "remoteFileApplyWide"
                        Layout.fillWidth: true
                        primary: true
                        iconName: "check"
                        text: words.applyThis
                        enabled: filePage.editable && !root.ui.busy && (filePage.d.problem || "") === "" && filePage.d.id !== undefined
                        onClicked: remote.applyFile()
                    }
                }

                Flickable {
                    id: fileScroll
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentWidth: width
                    contentHeight: fileColumn.implicitHeight + 8
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: MediaScrollBar { id: fileBar }
                    FastWheel { flickable: fileScroll }

                    ColumnLayout {
                        id: fileColumn
                        width: fileScroll.width - fileBar.implicitWidth - 6
                        spacing: 10

                        // On a narrow window, what the file is comes first, as on the phone.
                        RowLayout {
                            Layout.fillWidth: true
                            visible: !filePage.wide
                            spacing: 14
                            Poster { Layout.preferredWidth: 92; Layout.preferredHeight: 138; Layout.alignment: Qt.AlignTop; url: filePage.d.poster || ""; visible: !filePage.d.sidecar }
                            FileSummary { Layout.fillWidth: true; Layout.alignment: Qt.AlignTop }
                        }

                        // The match, and searching again.
                        FoldCard {
                            objectName: "remoteFileMatch"
                            visible: !filePage.d.sidecar
                            title: words.matchSection
                            summary: filePage.sums.match || ""
                            dot: (filePage.d.banner || {}).level || "muted"
                            open: filePage.open.match === true
                            onToggled: filePage.toggle("match")
                            Text { Layout.fillWidth: true; visible: text !== ""; text: (filePage.d.banner || {}).details || ""; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                            Text { Layout.fillWidth: true; visible: text !== ""; text: (filePage.d.card || {}).overview || ""; color: theme.text; font.pixelSize: 13; lineHeight: 1.3; wrapMode: Text.Wrap; textFormat: Text.PlainText }
                            Text { Layout.fillWidth: true; visible: text !== ""; text: filePage.d.episodeOrder ? qsTr("Episode order: %1").arg(filePage.d.episodeOrder) : ""; color: theme.muted; font.pixelSize: 12 }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                DialogButton {
                                    objectName: "remoteFileSearchAgain"
                                    Layout.fillWidth: true
                                    iconName: "search"
                                    text: words.searchAgain + (filePage.searchOpen ? "" : " ▾")
                                    tip: words.searchTip
                                    enabled: filePage.editable
                                    onClicked: filePage.searchOpen = !filePage.searchOpen
                                }
                                DialogButton {
                                    Layout.fillWidth: true
                                    visible: (filePage.d.link || "") !== ""
                                    iconName: "export"
                                    text: qsTr("Open on %1").arg(filePage.d.source || "")
                                    onClicked: Qt.openUrlExternally(filePage.d.link)
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                visible: filePage.searchOpen
                                spacing: 8
                                Text { text: words.searchFor; color: theme.muted; font.pixelSize: 12; font.weight: Font.DemiBold }
                                InspectorTextField {
                                    id: queryField
                                    objectName: "remoteFileQuery"
                                    Layout.fillWidth: true
                                    accessibleName: words.searchFor
                                    onSubmitted: value => remote.fileSearch(value, filePage.kind, filePage.season, filePage.episode)
                                }
                                RowLayout {
                                    spacing: 8
                                    DialogButton { chip: true; text: words.movie; checked: filePage.kind === "movie"; onClicked: filePage.kind = "movie" }
                                    DialogButton { chip: true; text: words.tv; checked: filePage.kind === "tv"; onClicked: filePage.kind = "tv" }
                                }
                                RowLayout {
                                    visible: filePage.kind === "tv"
                                    spacing: 16
                                    InspectorNumber { label: words.season; minimum: 0; maximum: 9999; value: filePage.season; onAccepted: value => filePage.season = value }
                                    InspectorNumber { label: words.episode; minimum: 0; maximum: 9999; value: filePage.episode; onAccepted: value => filePage.episode = value }
                                }
                                DialogButton {
                                    objectName: "remoteFileSearch"
                                    Layout.fillWidth: true
                                    primary: true
                                    iconName: "search"
                                    text: words.search
                                    enabled: !((filePage.d.search || {}).running)
                                    onClicked: remote.fileSearch(queryField.text, filePage.kind, filePage.season, filePage.episode)
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                readonly property var search: filePage.d.search || ({})
                                visible: search.running === true || (search.results || []).length > 0 || (search.error || "") !== ""
                                spacing: 6
                                Text { text: words.results; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                                MediaProgressBar { Layout.fillWidth: true; visible: parent.search.running === true; indeterminate: true }
                                InspectorBanner {
                                    Layout.fillWidth: true
                                    visible: parent.search.running !== true && (parent.search.error || "") !== ""
                                    level: "orange"
                                    headline: parent.search.error || ""
                                }
                                ListPanel {
                                    Layout.fillWidth: true
                                    implicitHeight: resultsColumn.implicitHeight + 12
                                    visible: (parent.search.results || []).length > 0
                                    ColumnLayout {
                                        id: resultsColumn
                                        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 6 }
                                        spacing: 2
                                        Repeater {
                                            model: (filePage.d.search || {}).results || []
                                            RowLayout {
                                                required property var modelData
                                                objectName: "remoteFileResult"
                                                Layout.fillWidth: true
                                                spacing: 10
                                                Poster { Layout.preferredWidth: 46; Layout.preferredHeight: 69; Layout.margins: 6; Layout.alignment: Qt.AlignTop; url: modelData.poster || "" }
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    Layout.topMargin: 6
                                                    Layout.bottomMargin: 6
                                                    Layout.alignment: Qt.AlignTop
                                                    spacing: 2
                                                    Text { Layout.fillWidth: true; text: [modelData.title, modelData.year].filter(Boolean).join(" · "); color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
                                                    Text { Layout.fillWidth: true; text: [modelData.source, modelData.episode, modelData.score ? words.score + " " + modelData.score : ""].filter(Boolean).join(" · "); color: theme.muted; font.pixelSize: 12 }
                                                    Text { Layout.fillWidth: true; visible: text !== ""; text: modelData.overview || ""; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                                                }
                                                DialogButton { Layout.alignment: Qt.AlignTop; Layout.topMargin: 6; Layout.rightMargin: 6; text: words.use; enabled: filePage.editable && !root.ui.busy; onClicked: remote.fileChoose(modelData.index) }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        // What applying will change.
                        FoldCard {
                            objectName: "remoteFileChanges"
                            title: words.changesSection
                            summary: filePage.sums.changes || ""
                            dot: (filePage.d.problem || "") !== "" ? "red" : ""
                            open: filePage.open.changes === true
                            onToggled: filePage.toggle("changes")
                            InspectorBanner { Layout.fillWidth: true; visible: (filePage.d.problem || "") !== ""; level: "red"; headline: filePage.d.problem || "" }
                            Repeater {
                                model: filePage.d.steps || []
                                RowLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    spacing: 10
                                    StatusDot { Layout.alignment: Qt.AlignTop; Layout.topMargin: 5; level: modelData.level || "info" }
                                    Text { Layout.fillWidth: true; text: modelData.text; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; lineHeight: 1.25; wrapMode: Text.Wrap }
                                }
                            }
                        }

                        // The new name.
                        FoldCard {
                            objectName: "remoteFileNameCard"
                            title: words.nameSection
                            summary: filePage.sums.name || ""
                            open: filePage.open.name === true
                            onToggled: filePage.toggle("name")
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                InspectorTextField {
                                    id: newNameField
                                    objectName: "remoteFileNewName"
                                    Layout.fillWidth: true
                                    enabled: filePage.editable
                                    text: filePage.d.newName || ""
                                    accessibleName: words.nameSection
                                    onSubmitted: value => { if (value.trim() !== filePage.d.newName) remote.fileRename(value.trim()) }
                                }
                                DialogButton {
                                    iconName: "rename"
                                    text: words.saveName
                                    enabled: filePage.editable
                                    onClicked: { if (newNameField.text.trim() !== filePage.d.newName) remote.fileRename(newNameField.text.trim()) }
                                }
                            }
                            Text { Layout.fillWidth: true; visible: text !== ""; text: filePage.d.target || ""; color: theme.muted; font.pixelSize: 11; wrapMode: Text.WrapAnywhere }
                        }

                        // Metadata, as a table of what changes, with what the file has now under a value it replaces.
                        FoldCard {
                            id: metadataCard
                            objectName: "remoteFileMetadata"
                            readonly property var fields: filePage.d.fields || []
                            readonly property var changed: fields.filter(field => field.changed)
                            visible: !filePage.d.sidecar && fields.length > 0
                            title: words.metadataSection
                            summary: filePage.sums.metadata || ""
                            open: filePage.open.metadata === true
                            onToggled: filePage.toggle("metadata")
                            Repeater {
                                model: filePage.allFields || metadataCard.changed.length === 0 ? metadataCard.fields : metadataCard.changed
                                ColumnLayout {
                                    id: fieldRow
                                    required property var modelData
                                    required property int index
                                    property bool expanded: false
                                    objectName: "remoteFileField"
                                    Layout.fillWidth: true
                                    spacing: 0
                                    Rectangle { Layout.fillWidth: true; visible: index > 0; implicitHeight: 1; color: theme.border; opacity: 0.6 }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Layout.topMargin: 8
                                        Layout.bottomMargin: 8
                                        spacing: 10
                                        Text {
                                            Layout.preferredWidth: 130
                                            Layout.alignment: Qt.AlignTop
                                            text: modelData.label
                                            color: theme.muted
                                            font.pixelSize: 12
                                            font.weight: Font.DemiBold
                                            wrapMode: Text.Wrap
                                        }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 3
                                            Text {
                                                Layout.fillWidth: true
                                                text: modelData.value !== "" ? modelData.value : modelData.existing
                                                textFormat: Text.PlainText
                                                color: modelData.changed ? theme.text : theme.muted
                                                font.pixelSize: 13
                                                wrapMode: Text.Wrap
                                                maximumLineCount: fieldRow.expanded ? 1000 : 2
                                                elide: Text.ElideRight
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                visible: modelData.changed && (modelData.existing || "") !== "" && modelData.existing !== modelData.value
                                                text: words.replaces + ": " + (modelData.existing || "")
                                                textFormat: Text.PlainText
                                                color: theme.muted
                                                font.pixelSize: 11
                                                wrapMode: Text.Wrap
                                                maximumLineCount: fieldRow.expanded ? 1000 : 1
                                                elide: Text.ElideRight
                                            }
                                        }
                                        StatusDot { Layout.alignment: Qt.AlignTop; Layout.topMargin: 5; visible: modelData.changed === true; level: "accent" }
                                        Text { Layout.alignment: Qt.AlignTop; visible: modelData.locked === true; text: words.kept; color: theme.muted; font.pixelSize: 11 }
                                    }
                                    TapHandler { onTapped: fieldRow.expanded = !fieldRow.expanded }
                                }
                            }
                            DialogButton {
                                visible: metadataCard.changed.length > 0 && metadataCard.changed.length < metadataCard.fields.length
                                text: filePage.allFields ? words.showChanges : words.showAllFields + " (" + metadataCard.fields.length + ")"
                                onClicked: filePage.allFields = !filePage.allFields
                            }
                        }

                        // Artwork, at its own shape.
                        FoldCard {
                            id: artworkCard
                            objectName: "remoteFileArtwork"
                            readonly property var art: filePage.d.artwork || ({})
                            readonly property var found: filePage.d.artworkOptions || ({})
                            readonly property var frame: filePage.d.frame || ({})
                            readonly property string chosen: art.locked ? "keep" : (art.choice || "auto")
                            readonly property var options: found.options || []
                            readonly property real ratio: options.length > 0 && options[0].width > 0 && options[0].height > 0
                                                          ? options[0].width / options[0].height : (filePage.d.kind === "tv" ? 16 / 9 : 2 / 3)
                            visible: !filePage.d.sidecar
                            title: words.artworkSection
                            summary: filePage.sums.artwork || ""
                            open: filePage.open.artwork === true
                            onToggled: filePage.toggle("artwork")
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 16
                                Rectangle {
                                    Layout.alignment: Qt.AlignTop
                                    Layout.preferredWidth: artImage.status === Image.Ready ? artImage.paintedWidth + 2 : 140
                                    Layout.preferredHeight: artImage.status === Image.Ready ? artImage.paintedHeight + 2 : 140
                                    radius: 8 * theme.corner
                                    color: theme.sunken
                                    border.color: theme.border
                                    clip: true
                                    Image {
                                        id: artImage
                                        objectName: "remoteFileArtworkImage"
                                        anchors.centerIn: parent
                                        width: Math.min(360, implicitWidth * 220 / Math.max(1, implicitHeight))
                                        height: 220
                                        source: artworkCard.art.image || ""
                                        fillMode: Image.PreserveAspectFit
                                        asynchronous: true
                                    }
                                    Glyph { anchors.centerIn: parent; visible: !(artworkCard.art.image); iconName: "image"; ink: theme.muted }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    Layout.alignment: Qt.AlignTop
                                    spacing: 6
                                    Repeater {
                                        model: [
                                            { value: "auto", label: words.artworkMatch, shown: !!(artworkCard.art.hasNew) || artworkCard.art.choice === "auto" },
                                            { value: "custom", label: words.artworkChosen, shown: artworkCard.art.choice === "custom" },
                                            { value: "keep", label: words.artworkOwn, shown: !!(artworkCard.art.hasExisting) },
                                            { value: "remove", label: words.artworkNone, shown: true }
                                        ].filter(option => option.shown)
                                        DialogButton {
                                            required property var modelData
                                            chip: true
                                            text: modelData.label
                                            checked: modelData.value === artworkCard.chosen
                                            enabled: filePage.editable
                                            onClicked: remote.fileArtwork(modelData.value)
                                        }
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                DialogButton {
                                    objectName: "remoteFileOtherArtwork"
                                    iconName: "image"
                                    text: words.otherArtwork
                                    enabled: filePage.editable && filePage.d.matched === true && artworkCard.found.running !== true && !root.ui.busy
                                    onClicked: remote.fileArtworkOptions()
                                }
                                DialogButton {
                                    objectName: "remoteFileGrabFrame"
                                    visible: artworkCard.frame.available === true
                                    iconName: "camera"
                                    text: words.grabFrame
                                    tip: words.grabFrameTip
                                    enabled: filePage.editable && artworkCard.frame.running !== true && !artworkCard.art.locked
                                    onClicked: remote.openFrame()
                                }
                                Item { Layout.fillWidth: true }
                            }
                            Text { visible: artworkCard.frame.running === true; text: words.takingFrame; color: theme.muted; font.pixelSize: 12 }
                            MediaProgressBar { Layout.fillWidth: true; visible: artworkCard.found.running === true || artworkCard.frame.running === true; indeterminate: true }
                            InspectorBanner {
                                Layout.fillWidth: true
                                visible: (artworkCard.found.running !== true && (artworkCard.found.error || "") !== "") || (artworkCard.frame.error || "") !== ""
                                level: "orange"
                                headline: artworkCard.frame.error || artworkCard.found.error || ""
                            }
                            Flow {
                                Layout.fillWidth: true
                                visible: artworkCard.options.length > 0
                                spacing: 8
                                Repeater {
                                    model: artworkCard.options
                                    Rectangle {
                                        required property var modelData
                                        objectName: "remoteFileArtworkOption"
                                        width: artworkCard.ratio > 1 ? 176 : 104
                                        height: width / artworkCard.ratio
                                        radius: 8 * theme.corner
                                        color: theme.sunken
                                        border.color: optionMouse.containsMouse ? theme.accent : theme.border
                                        clip: true
                                        Image { anchors.fill: parent; anchors.margins: 1; source: modelData.thumbnail || ""; fillMode: Image.PreserveAspectCrop; asynchronous: true }
                                        Text {
                                            anchors.centerIn: parent
                                            visible: !modelData.thumbnail
                                            text: modelData.width + "×" + modelData.height
                                            color: theme.muted
                                            font.pixelSize: 11
                                        }
                                        MouseArea {
                                            id: optionMouse
                                            anchors.fill: parent
                                            hoverEnabled: true
                                            enabled: filePage.editable && !root.ui.busy
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: remote.fileArtworkOption(modelData.index)
                                        }
                                        ToolTip.visible: optionMouse.containsMouse
                                        ToolTip.text: [modelData.source, modelData.width + " × " + modelData.height, modelData.language].filter(Boolean).join(" · ")
                                        ToolTip.delay: 500
                                    }
                                }
                            }
                        }

                        // Media server artwork saved beside the files, as the Artwork tab's Save switches.
                        FoldCard {
                            objectName: "remoteFileServerArt"
                            visible: (filePage.d.serverArt || []).length > 0
                            title: words.serverArtSection
                            summary: filePage.sums.serverArt || ""
                            open: filePage.open.serverArt === true
                            onToggled: filePage.toggle("serverArt")
                            Text { Layout.fillWidth: true; text: words.serverArtHint; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                            Repeater {
                                model: filePage.d.serverArt || []
                                RowLayout {
                                    required property var modelData
                                    objectName: "remoteFileServerArtKind"
                                    Layout.fillWidth: true
                                    spacing: 12
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 1
                                        Text { Layout.fillWidth: true; text: modelData.name; color: theme.text; font.pixelSize: 13 }
                                        Text {
                                            Layout.fillWidth: true
                                            text: [modelData.where, modelData.servers].filter(Boolean).join(" · ")
                                            color: theme.muted
                                            font.pixelSize: 11
                                            elide: Text.ElideMiddle
                                        }
                                    }
                                    InspectorSwitch {
                                        checked: modelData.on === true
                                        enabled: filePage.editable && !root.ui.busy
                                        onToggled: checked => remote.fileServerArt(modelData.key, checked)
                                        HoverHandler { id: artHover }
                                        ToolTip.visible: artHover.hovered && modelData.purpose !== ""
                                        ToolTip.text: modelData.purpose || ""
                                        ToolTip.delay: 500
                                    }
                                }
                            }
                        }

                        // Subtitles.
                        FoldCard {
                            objectName: "remoteFileSubtitles"
                            visible: !filePage.d.sidecar
                            title: words.subtitlesSection
                            summary: filePage.sums.subtitles || ""
                            open: filePage.open.subtitles === true
                            onToggled: filePage.toggle("subtitles")
                            Text { Layout.fillWidth: true; visible: (filePage.d.subtitles || []).length === 0; text: words.noSubtitles; color: theme.muted; font.pixelSize: 12 }
                            Repeater {
                                model: filePage.d.subtitles || []
                                ColumnLayout {
                                    required property var modelData
                                    objectName: "remoteFileSubtitle"
                                    Layout.fillWidth: true
                                    spacing: 6
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 9
                                        StatusDot { Layout.alignment: Qt.AlignTop; Layout.topMargin: 5; level: modelData.level || "muted" }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2
                                            Text { Layout.fillWidth: true; text: modelData.newName || modelData.name; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
                                            Text { Layout.fillWidth: true; visible: (modelData.newName || "") !== "" && modelData.newName !== modelData.name; text: modelData.name; color: theme.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
                                            Text { Layout.fillWidth: true; visible: text !== ""; text: modelData.message || ""; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                                            Repeater {
                                                model: modelData.issues || []
                                                Text { required property var modelData; text: "• " + modelData.text; color: theme.muted; font.pixelSize: 11 }
                                            }
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 14
                                        InspectorTextField {
                                            Layout.preferredWidth: 90
                                            text: modelData.language || ""
                                            placeholder: words.language
                                            accessibleName: words.language
                                            enabled: filePage.editable
                                            onAccepted: value => { if (value.trim().toLowerCase() !== (modelData.language || "")) remote.fileSubtitleLanguage(modelData.path, value.trim().toLowerCase()) }
                                        }
                                        InspectorSwitch { label: words.captions; checked: modelData.captions === true; enabled: filePage.editable; onToggled: checked => remote.fileSubtitleFlag(modelData.path, "captions", checked) }
                                        InspectorSwitch { label: words.forced; checked: modelData.forced === true; enabled: filePage.editable; onToggled: checked => remote.fileSubtitleFlag(modelData.path, "forced", checked) }
                                        Item { Layout.fillWidth: true }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // Grab frame, over the file page: a preview of the moment chosen, taken there at full resolution.
        Rectangle {
            id: frameOverlay
            objectName: "remoteFrame"
            readonly property var frame: filePage.file.frame || ({})
            property int position: 0
            readonly property int maximum: Math.max(0, Math.floor(frame.duration || 0) - 1)
            anchors.fill: parent
            visible: frame.open === true
            color: Qt.rgba(0, 0, 0, 0.45)
            onVisibleChanged: position = 0
            onFrameChanged: if (position === 0 && (frame.seconds || 0) > 0) position = Math.floor(frame.seconds)
            function seek(value) {
                position = Math.max(0, Math.min(maximum, value))
                seekTimer.restart()
            }
            function clock(value) {
                var total = Math.floor(value), hours = Math.floor(total / 3600), minutes = Math.floor(total % 3600 / 60), rest = total % 60
                function two(n) { return (n < 10 ? "0" : "") + n }
                return hours > 0 ? hours + ":" + two(minutes) + ":" + two(rest) : two(minutes) + ":" + two(rest)
            }
            Timer { id: seekTimer; interval: 250; onTriggered: remote.frameSeek(frameOverlay.position) }
            MouseArea { anchors.fill: parent; onClicked: {} }
            Rectangle {
                anchors.centerIn: parent
                width: Math.min(parent.width - 48, 620)
                height: frameColumn.implicitHeight + 36
                color: theme.window
                radius: 14 * theme.corner
                border.color: theme.border
                ColumnLayout {
                    id: frameColumn
                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 18 }
                    spacing: 12
                    Text { Layout.fillWidth: true; text: words.frameTitle; color: theme.text; font.pixelSize: 16; font.weight: Font.DemiBold }
                    Text { Layout.fillWidth: true; text: words.frameSummary; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: width * 9 / 16
                        radius: 10 * theme.corner
                        color: theme.sunken
                        border.color: theme.border
                        clip: true
                        Image {
                            id: framePreview
                            objectName: "remoteFramePreview"
                            anchors.fill: parent
                            anchors.margins: 6
                            source: frameOverlay.frame.preview || ""
                            fillMode: Image.PreserveAspectFit
                            cache: false
                        }
                        Text { anchors.centerIn: parent; visible: framePreview.status !== Image.Ready; text: words.frameLoading; color: theme.muted; font.pixelSize: 13 }
                        MediaProgressBar { anchors { left: parent.left; right: parent.right; bottom: parent.bottom } visible: frameOverlay.frame.running === true && framePreview.status === Image.Ready; indeterminate: true }
                    }
                    InspectorBanner { Layout.fillWidth: true; visible: (frameOverlay.frame.error || "") !== ""; level: "orange"; headline: frameOverlay.frame.error || "" }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        DialogButton { text: words.frameBack; enabled: frameOverlay.maximum > 0; onClicked: frameOverlay.seek(frameOverlay.position - 5) }
                        Slider {
                            id: frameSlider
                            objectName: "remoteFrameSlider"
                            Layout.fillWidth: true
                            from: 0
                            to: Math.max(1, frameOverlay.maximum)
                            enabled: frameOverlay.maximum > 0
                            stepSize: 1
                            value: frameOverlay.position
                            Accessible.name: words.position
                            onMoved: frameOverlay.seek(Math.round(value))
                            background: Rectangle {
                                x: frameSlider.leftPadding
                                y: frameSlider.topPadding + frameSlider.availableHeight / 2 - height / 2
                                implicitWidth: 200
                                implicitHeight: 4
                                width: frameSlider.availableWidth
                                height: implicitHeight
                                radius: 2
                                color: theme.border
                                Rectangle { width: frameSlider.visualPosition * parent.width; height: parent.height; radius: 2 * theme.corner; color: theme.accent }
                            }
                            handle: Rectangle {
                                x: frameSlider.leftPadding + frameSlider.visualPosition * (frameSlider.availableWidth - width)
                                y: frameSlider.topPadding + frameSlider.availableHeight / 2 - height / 2
                                implicitWidth: 18; implicitHeight: 18; radius: theme.corner > 0 ? 9 : 2
                                color: frameSlider.pressed ? theme.accent : theme.raised
                                border.color: frameSlider.activeFocus ? theme.accent : theme.border
                                border.width: frameSlider.activeFocus ? 2 : 1
                            }
                        }
                        DialogButton { text: words.frameForward; enabled: frameOverlay.maximum > 0; onClicked: frameOverlay.seek(frameOverlay.position + 5) }
                        Text {
                            text: (frameOverlay.frame.duration || 0) > 0
                                  ? frameOverlay.clock(frameOverlay.position) + " / " + frameOverlay.clock(frameOverlay.frame.duration) : ""
                            color: theme.text
                            font.pixelSize: 13
                            font.features: {"tnum": 1}
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Item { Layout.fillWidth: true }
                        DialogButton { text: words.cancel; onClicked: remote.closeFrame() }
                        DialogButton {
                            objectName: "remoteFrameUse"
                            primary: true
                            iconName: "camera"
                            text: words.useFrame
                            enabled: (frameOverlay.frame.duration || 0) > 0
                            onClicked: remote.useFrame(frameOverlay.position)
                        }
                    }
                }
            }
        }
    }

    // Reviewing matches for the selected files before using them, as Match selected does.
    Rectangle {
        objectName: "remoteReview"
        readonly property var review: root.ui.review
        anchors.fill: parent
        visible: review.open
        color: Qt.rgba(0, 0, 0, 0.45)
        MouseArea { anchors.fill: parent; onClicked: {} }
        Rectangle {
            anchors.centerIn: parent
            width: Math.min(parent.width - 48, 860)
            height: Math.min(parent.height - 48, 660)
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
                    Glyph { iconName: "wand"; ink: theme.accent; width: 20; height: 20 }
                    Text { Layout.fillWidth: true; text: words.reviewTitle; color: theme.text; font.pixelSize: 16; font.weight: Font.DemiBold }
                }
                Text { Layout.fillWidth: true; text: words.reviewHint; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                MediaProgressBar {
                    Layout.fillWidth: true
                    visible: root.ui.review.running
                    from: 0
                    to: Math.max(1, root.ui.review.total)
                    value: root.ui.review.done
                }
                ListPanel {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    ListView {
                        id: reviewList
                        objectName: "remoteReviewList"
                        anchors.fill: parent
                        anchors.margins: 6
                        clip: true
                        spacing: 2
                        model: root.ui.review.items
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: MediaScrollBar { id: reviewBar }
                        FastWheel { flickable: reviewList }
                        delegate: Item {
                            required property var modelData
                            width: reviewList.width - reviewBar.implicitWidth - 2
                            implicitHeight: reviewRow.implicitHeight + 16
                            RowLayout {
                                id: reviewRow
                                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
                                spacing: 12
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text { Layout.fillWidth: true; text: modelData.name; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; elide: Text.ElideMiddle }
                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.running ? words.searching : modelData.error || (modelData.matched ? [modelData.source, words.score + " " + modelData.score].filter(Boolean).join(" · ") : "")
                                        color: theme.muted
                                        font.pixelSize: 12
                                        elide: Text.ElideRight
                                    }
                                }
                                InspectorSelect {
                                    objectName: "remoteReviewChoice"
                                    Layout.preferredWidth: Math.min(380, reviewRow.width * 0.55)
                                    enabled: !modelData.running && modelData.options.length > 1
                                    options: modelData.options
                                    selected: modelData.chosen
                                    onChosen: value => remote.chooseReview(modelData.id, value)
                                }
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Item { Layout.fillWidth: true }
                    DialogButton { text: words.cancel; onClicked: remote.closeReview() }
                    DialogButton {
                        objectName: "remoteReviewUse"
                        primary: true
                        text: words.useThese
                        enabled: !root.ui.review.running && root.ui.review.count > 0 && !root.ui.busy
                        onClicked: remote.useReview()
                    }
                }
            }
        }
    }

    // Batch rename on the other computer, as its More ▾ → Batch rename… does.
    Rectangle {
        id: renameSheet
        objectName: "remoteRename"
        readonly property var rename: root.ui.rename
        anchors.fill: parent
        visible: rename.open
        color: Qt.rgba(0, 0, 0, 0.45)
        MouseArea { anchors.fill: parent; onClicked: {} }
        Rectangle {
            anchors.centerIn: parent
            width: Math.min(parent.width - 48, 900)
            height: Math.min(parent.height - 48, 700)
            color: theme.window
            radius: 14 * theme.corner
            border.color: theme.border
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 18
                spacing: 10
                RowLayout {
                    spacing: 10
                    Glyph { iconName: "rename"; ink: theme.accent; width: 20; height: 20 }
                    Text { Layout.fillWidth: true; text: words.renameTitle; color: theme.text; font.pixelSize: 16; font.weight: Font.DemiBold }
                }
                Text { Layout.fillWidth: true; text: words.renameSummary; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                Text { text: words.pattern; color: theme.muted; font.pixelSize: 12; font.weight: Font.DemiBold }
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 36
                    radius: 8 * theme.corner
                    color: theme.panel
                    border.color: renamePattern.activeFocus ? theme.accent : theme.border
                    TextInput {
                        id: renamePattern
                        objectName: "remoteRenamePattern"
                        anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                        text: renameSheet.rename.pattern
                        color: theme.text
                        selectionColor: theme.accent
                        selectedTextColor: theme.accentText
                        font.pixelSize: 13
                        verticalAlignment: TextInput.AlignVCenter
                        selectByMouse: true
                        clip: true
                        Accessible.name: words.pattern
                        onTextEdited: remote.setRenamePattern(text)
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    DialogButton {
                        iconName: "add"
                        text: words.insertCounter
                        onClicked: remote.insertRenameCounter(renamePattern.selectionStart, renamePattern.selectionEnd)
                    }
                    DialogButton {
                        iconName: "file"
                        text: words.insertOriginal
                        onClicked: remote.insertRenameOriginal(renamePattern.selectionStart, renamePattern.selectionEnd)
                    }
                    InspectorNumber { label: words.start; minimum: 0; maximum: 99999; value: renameSheet.rename.start; onAccepted: value => remote.setRenameNumber("start", value) }
                    InspectorNumber { label: words.digits; minimum: 1; maximum: 6; value: renameSheet.rename.digits; onAccepted: value => remote.setRenameNumber("digits", value) }
                    InspectorNumber { label: words.step; minimum: 1; maximum: 1000; value: renameSheet.rename.step; onAccepted: value => remote.setRenameNumber("step", value) }
                }
                InspectorSwitch {
                    Layout.fillWidth: true
                    label: words.shareNumbers
                    checked: renameSheet.rename.share
                    onToggled: checked => remote.setRenameShare(checked)
                }
                InspectorBanner {
                    Layout.fillWidth: true
                    visible: renameSheet.rename.problem !== ""
                    level: "orange"
                    headline: renameSheet.rename.problem
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    InspectorSelect {
                        Layout.preferredWidth: 240
                        options: renameSheet.rename.sorts
                        selected: ""
                        onChosen: value => remote.sortRename(value)
                        Accessible.name: words.sortFiles
                    }
                    DialogButton { iconName: "up"; text: words.moveUp; enabled: renameSheet.rename.current > 0; onClicked: remote.moveRename(-1) }
                    DialogButton {
                        iconName: "down"
                        text: words.moveDown
                        enabled: renameSheet.rename.current >= 0 && renameSheet.rename.current < renameSheet.rename.rows.length - 1
                        onClicked: remote.moveRename(1)
                    }
                    Item { Layout.fillWidth: true }
                }
                ListPanel {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    ListView {
                        id: renameList
                        objectName: "remoteRenameList"
                        anchors.fill: parent
                        anchors.margins: 6
                        clip: true
                        spacing: 2
                        model: root.ui.rename.rows
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: MediaScrollBar { id: renameBar }
                        FastWheel { flickable: renameList }
                        delegate: Rectangle {
                            id: renameRow
                            required property var modelData
                            required property int index
                            width: renameList.width - renameBar.implicitWidth - 2
                            implicitHeight: renameColumns.implicitHeight + 14
                            radius: 8 * theme.corner
                            color: index === renameSheet.rename.current ? theme.selected : renameHover.hovered ? theme.raised : "transparent"
                            HoverHandler { id: renameHover }
                            MouseArea { anchors.fill: parent; onClicked: remote.selectRename(renameRow.index) }
                            RowLayout {
                                id: renameColumns
                                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
                                spacing: 10
                                Text { text: renameRow.modelData.number; color: theme.muted; font.pixelSize: 12; Layout.preferredWidth: 24 }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text { Layout.fillWidth: true; text: renameRow.modelData.target || "—"; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; elide: Text.ElideMiddle }
                                    Text { Layout.fillWidth: true; text: renameRow.modelData.original; textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 11; elide: Text.ElideMiddle }
                                    Text { Layout.fillWidth: true; visible: text !== ""; text: renameRow.modelData.subtitles; textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
                                }
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Item { Layout.fillWidth: true }
                    DialogButton { text: words.cancel; onClicked: remote.closeRename() }
                    DialogButton {
                        objectName: "remoteRenameFiles"
                        primary: true
                        iconName: "rename"
                        text: words.renameFiles
                        enabled: renameSheet.rename.ready && !root.ui.busy
                        onClicked: remote.renameFiles()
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
                        FastWheel { flickable: pickerList }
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
