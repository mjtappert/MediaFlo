import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The welcome and setup, in four steps: the welcome with the disclaimer and appearance (or, for an upgrade, what the
// setup covers), metadata keys and how files are saved, MediaFlo Remote, and plugins and automation. Next walks
// through them; Skip setup closes, keeping what was chosen so far.
DialogPage {
    id: page
    // "welcome" on the first run, or from Settings; "setup" once after an upgrade, where the disclaimer was accepted.
    readonly property bool upgrade: mode === "setup"
    property int step: 0
    readonly property int steps: 4
    readonly property var stepTitles: [upgrade ? words.setupTitle : words.title, words.metadataTitle, words.remote, words.moreTitle]

    function next() {
        if (step < steps - 1)
            step += 1
        else
            dialog.accept_dialog()
    }

    // A metadata source's logo, linking to its website; kept smaller than MediaFlo's own logo, as TMDB's terms require.
    component SourceMark: Item {
        id: mark
        property var source: ({})
        readonly property string file: theme.dark ? (source.dark || "") : (source.light || "")
        implicitHeight: 18
        implicitWidth: file !== "" ? (logo.implicitHeight > 0 ? logo.implicitWidth * 18 / logo.implicitHeight : 0) : fallback.implicitWidth
        Accessible.role: Accessible.Link
        Accessible.name: source.name || ""
        Image {
            id: logo
            visible: mark.file !== ""
            anchors.fill: parent
            source: mark.file
            sourceSize.height: 36
            fillMode: Image.PreserveAspectFit
            smooth: true
            mipmap: true
        }
        Text {
            id: fallback
            visible: mark.file === ""
            anchors.verticalCenter: parent.verticalCenter
            text: mark.source.name || ""
            color: theme.accent
            font.pixelSize: 13
        }
        MouseArea {
            id: markMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: if (mark.source.site) Qt.openUrlExternally(mark.source.site)
        }
        ToolTip.visible: markMouse.containsMouse
        ToolTip.text: (source.tip || "") + (source.site ? "\n" + source.site : "")
        ToolTip.delay: 500
    }

    // One step's cards, scrolling when the window is too short for them.
    component StepPage: Flickable {
        id: scroller
        default property alias cards: column.data
        clip: true
        contentWidth: width
        contentHeight: column.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: MediaScrollBar { id: bar }
        FastWheel { flickable: scroller }
        Column {
            id: column
            width: scroller.width - (bar.visible ? bar.implicitWidth + 6 : 0)
            spacing: 10
        }
    }

    // A feature on the last step: an icon, what it does, and a button that opens it after this window closes.
    component FeatureCard: InspectorCard {
        id: feature
        property string icon: ""
        property string text: ""
        property string button: ""
        property string buttonName: ""
        property string target: ""
        RowLayout {
            width: parent ? parent.width : 0
            spacing: 14
            Rectangle {
                Layout.alignment: Qt.AlignTop
                implicitWidth: 40
                implicitHeight: 40
                radius: 10 * theme.corner
                color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14)
                ButtonIcon { anchors.centerIn: parent; name: feature.icon; color: theme.accent; width: 20; height: 20; sourceSize: Qt.size(20, 20) }
            }
            Column {
                Layout.fillWidth: true
                spacing: 10
                Text {
                    width: parent.width
                    text: feature.text
                    textFormat: Text.PlainText
                    color: theme.text
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                }
                DialogButton {
                    objectName: feature.buttonName
                    text: feature.button
                    onClicked: dialog.open_after(feature.target)
                }
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            Image {
                objectName: "welcomeLogo"
                Layout.preferredWidth: 48
                Layout.preferredHeight: 48
                source: words.logo
                sourceSize: Qt.size(96, 96)
                fillMode: Image.PreserveAspectFit
                Accessible.role: Accessible.Graphic
                Accessible.name: words.logoName
            }
            Column {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    objectName: "welcomeTitle"
                    width: parent.width
                    text: page.stepTitles[page.step]
                    textFormat: Text.PlainText
                    color: theme.text
                    font.pixelSize: 21
                    font.weight: Font.Bold
                    elide: Text.ElideRight
                }
                Text {
                    objectName: "welcomeStep"
                    text: words.stepOf.replace("%1", page.step + 1).replace("%2", page.steps)
                    textFormat: Text.PlainText
                    color: theme.muted
                    font.pixelSize: 12
                }
            }
            // Where in the setup this is: a dot for each step, the current one wider.
            Row {
                Layout.alignment: Qt.AlignVCenter
                spacing: 6
                Accessible.ignored: true
                Repeater {
                    model: page.steps
                    Rectangle {
                        required property int index
                        width: index === page.step ? 20 : 8
                        height: 8
                        radius: 4
                        color: index <= page.step ? theme.accent : theme.border
                        Behavior on width { NumberAnimation { duration: 140 } }
                    }
                }
            }
        }

        StackLayout {
            objectName: "welcomeSteps"
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: page.step

            // 1. The welcome and disclaimer, or for an upgrade, what the setup is for.
            StepPage {
                InspectorBanner {
                    objectName: "welcomeOnce"
                    visible: page.upgrade
                    width: parent.width
                    level: "info"
                    headline: words.setupOnce
                    details: words.setupOnceHint
                }
                InspectorCard {
                    visible: !page.upgrade
                    width: parent.width
                    title: words.before
                    Text {
                        objectName: "welcomeDisclaimer"
                        width: parent.width
                        text: words.disclaimer
                        textFormat: Text.PlainText
                        color: theme.text
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                    }
                }
                InspectorCard {
                    objectName: "welcomeAppearance"
                    width: parent.width
                    title: words.appearance
                    description: words.appearanceHint
                    Repeater {
                        model: [{key: "theme", label: words.theme, options: appearance.themes, selected: appearance.theme},
                                {key: "buttonLabels", label: words.buttonLabels, options: appearance.labels, selected: appearance.buttonLabels}]
                        Column {
                            required property var modelData
                            width: parent ? parent.width : 0
                            spacing: 6
                            Text {
                                text: modelData.label
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                            }
                            InspectorSelect {
                                objectName: "welcomeSelect_" + modelData.key
                                width: parent.width
                                options: modelData.options
                                selected: modelData.selected
                                Accessible.role: Accessible.ComboBox
                                Accessible.name: modelData.label
                                onChosen: value => {
                                    selected = value
                                    if (modelData.key === "theme")
                                        dialog.set_theme(value)
                                    else
                                        dialog.set_button_labels(value)
                                }
                            }
                        }
                    }
                    Text {
                        width: parent.width
                        text: words.labelsHint
                        textFormat: Text.PlainText
                        color: theme.muted
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                    // A few of the main window's buttons, drawn as the choices above draw them.
                    Flow {
                        id: preview
                        objectName: "welcomeButtonPreview"
                        width: parent.width
                        spacing: 8
                        readonly property real labelledWidth: {
                            var total = 0
                            for (var i = 0; i < previewButtons.count; ++i)
                                total += previewButtons.itemAt(i) ? previewButtons.itemAt(i).labelledWidth + (i > 0 ? spacing : 0) : 0
                            return total
                        }
                        Repeater {
                            id: previewButtons
                            model: appearance.preview
                            DialogButton {
                                required property var modelData
                                text: modelData.text
                                iconName: modelData.icon
                                focusPolicy: Qt.NoFocus
                                roomy: preview.labelledWidth <= preview.width
                            }
                        }
                    }
                }
                InspectorCard {
                    width: parent.width
                    title: words.setupCovers
                    description: words.setupCoversHint
                    Repeater {
                        model: [{icon: "tag", text: words.coversMetadata}, {icon: "remote", text: words.coversRemote},
                                {icon: "apps", text: words.coversMore}]
                        RowLayout {
                            required property var modelData
                            width: parent ? parent.width : 0
                            spacing: 10
                            ButtonIcon { Layout.alignment: Qt.AlignTop; name: modelData.icon; color: theme.accent }
                            Text {
                                Layout.fillWidth: true
                                text: modelData.text
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
            }

            // 2. Metadata: the keys, what applying writes, and the credits each source asks for.
            StepPage {
                InspectorCard {
                    width: parent.width
                    title: words.keys
                    description: words.keysHint
                    Repeater {
                        model: keyFields
                        RowLayout {
                            required property var modelData
                            required property int index
                            width: parent ? parent.width : 0
                            spacing: 12
                            Item {
                                Layout.preferredWidth: 48
                                Layout.preferredHeight: 36
                                SourceMark {
                                    anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                                    width: Math.min(implicitWidth, parent.width)
                                    source: modelData
                                }
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                implicitHeight: 36
                                radius: 8 * theme.corner
                                color: theme.window
                                border.width: 1
                                border.color: keyInput.activeFocus ? theme.accent : theme.border
                                TextInput {
                                    id: keyInput
                                    objectName: "welcomeKey_" + modelData.source
                                    anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                                    text: modelData.text
                                    focus: index === 0 && page.step === 1
                                    activeFocusOnTab: true
                                    echoMode: TextInput.Password
                                    color: theme.text
                                    selectionColor: theme.accent
                                    selectedTextColor: theme.accentText
                                    font.pixelSize: 13
                                    verticalAlignment: TextInput.AlignVCenter
                                    selectByMouse: true
                                    clip: true
                                    Accessible.role: Accessible.EditableText
                                    Accessible.name: modelData.name
                                    onTextChanged: dialog.set_key(modelData.source, text)
                                    onAccepted: page.next()
                                }
                                Text {
                                    anchors { left: parent.left; leftMargin: 10; right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
                                    visible: keyInput.text === ""
                                    text: modelData.placeholder
                                    color: theme.muted
                                    font.pixelSize: 13
                                    elide: Text.ElideRight
                                }
                            }
                        }
                    }
                }

                // How metadata is saved: the choice of Settings → Saving files, as a list to pick from.
                InspectorCard {
                    id: writing
                    objectName: "welcomeWriting"
                    property string chosen: writeModes.selected
                    width: parent.width
                    title: words.writing
                    description: words.writingHint
                    Repeater {
                        model: writeModes.options
                        Rectangle {
                            id: option
                            required property var modelData
                            readonly property bool picked: writing.chosen === modelData.value
                            objectName: "welcomeWrite_" + modelData.value
                            width: parent ? parent.width : 0
                            implicitHeight: optionText.implicitHeight + 20
                            radius: 10 * theme.corner
                            color: picked ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.12) : (optionMouse.containsMouse ? theme.window : "transparent")
                            border.width: 1
                            border.color: picked ? theme.accent : theme.border
                            Accessible.role: Accessible.RadioButton
                            Accessible.name: modelData.label
                            Accessible.checked: picked
                            Rectangle {
                                id: dot
                                anchors { left: parent.left; leftMargin: 12; verticalCenter: parent.verticalCenter }
                                width: 16
                                height: 16
                                radius: 8
                                color: "transparent"
                                border.width: option.picked ? 5 : 1.5
                                border.color: option.picked ? theme.accent : theme.muted
                            }
                            Text {
                                id: optionText
                                anchors { left: dot.right; leftMargin: 10; right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
                                text: option.modelData.label
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                                wrapMode: Text.Wrap
                            }
                            MouseArea {
                                id: optionMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    writing.chosen = option.modelData.value
                                    dialog.set_write_mode(option.modelData.value)
                                }
                            }
                        }
                    }
                    Text {
                        width: parent.width
                        text: words.writingNote
                        textFormat: Text.PlainText
                        color: theme.muted
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                }

                InspectorCard {
                    width: parent.width
                    title: words.sources
                    description: words.sourcesHint
                    Repeater {
                        model: credits
                        RowLayout {
                            required property var modelData
                            width: parent ? parent.width : 0
                            spacing: 12
                            Item {
                                Layout.preferredWidth: 48
                                Layout.preferredHeight: 18
                                Layout.alignment: Qt.AlignTop
                                SourceMark {
                                    anchors.left: parent.left
                                    width: Math.min(implicitWidth, parent.width)
                                    source: modelData
                                }
                            }
                            Text {
                                objectName: "welcomeCredit"
                                Layout.fillWidth: true
                                text: modelData.text
                                textFormat: Text.RichText
                                color: theme.text
                                linkColor: theme.accent
                                font.pixelSize: 13
                                wrapMode: Text.Wrap
                                onLinkActivated: link => Qt.openUrlExternally(link)
                                HoverHandler { cursorShape: parent.hoveredLink !== "" ? Qt.PointingHandCursor : Qt.ArrowCursor }
                            }
                        }
                    }
                    Text {
                        width: parent.width
                        text: words.sourcesNote
                        textFormat: Text.PlainText
                        color: theme.muted
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                }
            }

            // 3. MediaFlo Remote: what it is, how to let other devices in, and the app for phones.
            StepPage {
                InspectorCard {
                    id: remoteCard
                    objectName: "welcomeRemote"
                    property var choice: remoteChoice
                    width: parent.width
                    title: words.remoteShare
                    description: words.remoteHint
                    Repeater {
                        model: [{key: "tailscale", label: words.remoteTailscale, hint: words.remoteTailscaleHint},
                                {key: "lan", label: words.remoteLan, hint: words.remoteLanHint}]
                        RowLayout {
                            required property var modelData
                            width: parent ? parent.width : 0
                            spacing: 12
                            Column {
                                Layout.fillWidth: true
                                spacing: 2
                                Text { width: parent.width; text: modelData.label; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13 }
                                Text { width: parent.width; text: modelData.hint; textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                            }
                            InspectorSwitch {
                                objectName: "welcomeRemote_" + modelData.key
                                Layout.alignment: Qt.AlignTop
                                checked: remoteCard.choice[modelData.key] === true
                                Accessible.name: modelData.label
                                onToggled: on => {
                                    var next = Object.assign({}, remoteCard.choice)
                                    next[modelData.key] = on
                                    remoteCard.choice = next
                                    dialog.set_remote(modelData.key, on)
                                }
                            }
                        }
                    }
                    Text {
                        width: parent.width
                        text: words.remoteLater
                        textFormat: Text.PlainText
                        color: theme.muted
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                }
                // What lets other devices past this computer's firewall.
                InspectorCard {
                    objectName: "welcomeFirewall"
                    visible: firewall.kind !== ""
                    width: parent.width
                    title: words.firewall
                    description: firewall.kind === "windows" ? words.firewallWindows : words.firewallLinux
                    Rectangle {
                        visible: firewall.kind === "linux"
                        width: parent.width
                        implicitHeight: commandText.implicitHeight + 18
                        radius: 8 * theme.corner
                        color: theme.window
                        border.width: 1
                        border.color: theme.border
                        Text {
                            id: commandText
                            objectName: "welcomeFirewallCommand"
                            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 10; rightMargin: 10 }
                            text: firewall.command
                            textFormat: Text.PlainText
                            color: theme.text
                            font.family: "monospace"
                            font.pixelSize: 12
                            wrapMode: Text.WrapAnywhere
                        }
                    }
                    DialogButton {
                        id: firewallButton
                        objectName: "welcomeFirewallButton"
                        property bool copied: false
                        iconName: firewall.kind === "windows" ? "server" : "file"
                        text: firewall.kind === "windows" ? words.firewallAllow : (copied ? words.firewallCopied : words.firewallCopy)
                        tip: firewall.kind === "linux" ? words.firewallCopyTip : ""
                        onClicked: {
                            if (firewall.kind === "windows") {
                                dialog.allow_firewall()
                            } else {
                                dialog.copy_firewall()
                                copied = true
                            }
                        }
                    }
                }
                InspectorCard {
                    objectName: "welcomeRemotePhone"
                    width: parent.width
                    title: words.remotePhone
                    description: words.remotePhoneHint
                    Flow {
                        width: parent.width
                        spacing: 8
                        DialogButton {
                            objectName: "welcomeRemoteApp"
                            iconName: "export"
                            text: words.remoteApp
                            tip: words.remoteAppTip
                            onClicked: Qt.openUrlExternally(words.remoteAppTip)
                        }
                        DialogButton {
                            objectName: "welcomeRemotePair"
                            iconName: "camera"
                            text: words.remotePair
                            tip: words.remotePairTip
                            onClicked: dialog.pair_phone()
                        }
                    }
                }
            }

            // 4. Plugins, automation, and AutomationFlo.
            StepPage {
                Text {
                    width: parent.width
                    text: words.moreHint
                    textFormat: Text.PlainText
                    color: theme.muted
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                }
                // Plugins, with a tile for each of the plugins available on GitHub; a tile fills in its repository to install.
                InspectorCard {
                    id: pluginsCard
                    objectName: "welcomePlugins"
                    width: parent.width
                    title: words.plugins
                    description: words.pluginsHint
                    Grid {
                        id: showcaseGrid
                        width: parent.width
                        columns: 2
                        spacing: 8
                        readonly property real tileWidth: (width - spacing) / 2
                        Repeater {
                            model: showcase
                            Rectangle {
                                id: tile
                                required property var modelData
                                objectName: "welcomeShowcase_" + modelData.id
                                width: showcaseGrid.tileWidth
                                implicitHeight: Math.max(tileLogo.height, tileText.implicitHeight) + 20
                                height: Math.max(implicitHeight, showcaseGrid.tallest)
                                radius: 12 * theme.corner
                                color: tileMouse.containsMouse ? Qt.rgba(tint.r, tint.g, tint.b, 0.16) : Qt.rgba(tint.r, tint.g, tint.b, 0.08)
                                border.width: 1
                                border.color: Qt.rgba(tint.r, tint.g, tint.b, tileMouse.containsMouse ? 0.6 : 0.3)
                                readonly property color tint: modelData.color
                                Accessible.role: Accessible.Button
                                Accessible.name: modelData.name + ": " + modelData.text
                                Image {
                                    id: tileLogo
                                    anchors { left: parent.left; leftMargin: 10; top: parent.top; topMargin: 10 }
                                    width: 36
                                    height: 36
                                    source: tile.modelData.logo
                                    sourceSize: Qt.size(72, 72)
                                    smooth: true
                                }
                                Column {
                                    id: tileText
                                    anchors { left: tileLogo.right; leftMargin: 10; right: parent.right; rightMargin: 10; top: parent.top; topMargin: 10 }
                                    spacing: 2
                                    Text {
                                        width: parent.width
                                        text: tile.modelData.name
                                        textFormat: Text.PlainText
                                        color: theme.text
                                        font.pixelSize: 14
                                        font.weight: Font.Bold
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        width: parent.width
                                        text: tile.modelData.text
                                        textFormat: Text.PlainText
                                        color: theme.muted
                                        font.pixelSize: 12
                                        wrapMode: Text.Wrap
                                    }
                                }
                                MouseArea {
                                    id: tileMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: dialog.install_after(tile.modelData.repository)
                                }
                                ToolTip.visible: tileMouse.containsMouse
                                ToolTip.text: words.pluginsInstall.replace("%1", tile.modelData.repository)
                                ToolTip.delay: 500
                            }
                        }
                        // Every tile as tall as the tallest, so the rows line up.
                        property real tallest: 0
                        onChildrenChanged: Qt.callLater(measure)
                        onWidthChanged: Qt.callLater(measure)
                        function measure() {
                            var most = 0
                            for (var i = 0; i < children.length; ++i)
                                if (children[i].implicitHeight !== undefined && children[i].objectName.indexOf("welcomeShowcase_") === 0)
                                    most = Math.max(most, children[i].implicitHeight)
                            tallest = most
                        }
                    }
                    DialogButton {
                        objectName: "welcomeOpen_plugins"
                        text: words.pluginsOpen
                        onClicked: dialog.open_after("plugins")
                    }
                }
                FeatureCard {
                    objectName: "welcomeAutomation"
                    width: parent.width
                    title: words.automation
                    icon: "bolt"
                    text: words.automationHint
                    button: words.automationOpen
                    buttonName: "welcomeOpen_automation"
                    target: "automation"
                }
                FeatureCard {
                    objectName: "welcomeFlow"
                    width: parent.width
                    title: "AutomationFlo"
                    icon: "flow"
                    text: words.flowHint
                    button: words.flowOpen
                    buttonName: "welcomeOpen_flow"
                    target: "flow"
                }
            }
        }
    }
    footerStart: [
        DialogButton {
            objectName: "welcomeBack"
            visible: page.step > 0
            text: words.back
            onClicked: page.step -= 1
        }
    ]
    footer: [
        DialogButton {
            objectName: "welcomeSkip"
            visible: page.step < page.steps - 1
            text: words.skip
            tip: words.skipTip
            onClicked: dialog.accept_dialog()
        },
        DialogButton {
            objectName: "welcomeNext"
            text: page.step === 0 ? words.setUp : page.step === page.steps - 1 ? words.start : words.next
            primary: true
            onClicked: page.next()
        }
    ]
}
