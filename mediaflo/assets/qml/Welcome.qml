import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// First-run welcome: the disclaimer, optional TMDB and TheTVDB keys, and the credits each metadata source asks for.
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
