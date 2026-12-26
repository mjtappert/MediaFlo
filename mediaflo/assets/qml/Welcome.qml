import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// First-run welcome: the disclaimer, the theme and button labels, optional TMDB and TheTVDB keys, MediaFlo Remote, and
// the credits each metadata source asks for.
DialogPage {
    id: page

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
            Text {
                Layout.fillWidth: true
                text: words.title
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 21
                font.weight: Font.Bold
                elide: Text.ElideRight
            }
        }

        Flickable {
            id: scroller
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: cards.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: MediaScrollBar { id: bar }
            FastWheel { flickable: scroller }

            Column {
                id: cards
                width: scroller.width - (bar.visible ? bar.implicitWidth + 6 : 0)
                spacing: 10

                InspectorCard {
                    width: cards.width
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
                    width: cards.width
                    title: words.appearance
                    description: words.appearanceHint
                    Repeater {
                        model: [{key: "theme", label: words.theme, options: appearance.themes, selected: appearance.theme},
                                {key: "buttonLabels", label: words.buttonLabels, options: appearance.labels, selected: appearance.buttonLabels}]
                        RowLayout {
                            required property var modelData
                            width: parent ? parent.width : 0
                            spacing: 12
                            Text {
                                Layout.preferredWidth: 110
                                text: modelData.label
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                                horizontalAlignment: Text.AlignRight
                                elide: Text.ElideRight
                            }
                            InspectorSelect {
                                objectName: "welcomeSelect_" + modelData.key
                                Layout.fillWidth: true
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
                        leftPadding: 122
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
                        leftPadding: 122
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
                                roomy: preview.labelledWidth <= preview.width - preview.leftPadding
                            }
                        }
                    }
                }

                InspectorCard {
                    width: cards.width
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
                                Layout.preferredWidth: 110
                                Layout.preferredHeight: 36
                                SourceMark {
                                    anchors { right: parent.right; verticalCenter: parent.verticalCenter }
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
                                    focus: index === 0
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
                                    onAccepted: dialog.accept_dialog()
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

                // MediaFlo Remote: what it is, how to let other devices in, and the app for phones.
                InspectorCard {
                    id: remoteCard
                    objectName: "welcomeRemote"
                    property var choice: remoteChoice
                    width: cards.width
                    title: words.remote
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
                    Flow {
                        width: parent.width
                        spacing: 8
                        DialogButton {
                            objectName: "welcomeRemotePair"
                            iconName: "camera"
                            text: words.remotePair
                            tip: words.remotePairTip
                            onClicked: dialog.pair_phone()
                        }
                        DialogButton {
                            objectName: "welcomeRemoteApp"
                            iconName: "export"
                            text: words.remoteApp
                            tip: words.remoteAppTip
                            onClicked: Qt.openUrlExternally(words.remoteAppTip)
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

                InspectorCard {
                    width: cards.width
                    title: words.sources
                    description: words.sourcesHint
                    Repeater {
                        model: credits
                        RowLayout {
                            required property var modelData
                            width: parent ? parent.width : 0
                            spacing: 12
                            Item {
                                Layout.preferredWidth: 110
                                Layout.preferredHeight: 18
                                Layout.alignment: Qt.AlignTop
                                SourceMark {
                                    anchors.right: parent.right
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
        }
    }
    footer: DialogButton {
        objectName: "welcomeStart"
        text: words.start
        primary: true
        onClicked: dialog.accept_dialog()
    }
}
