import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The (i) button every plugin puts in its header. Its popup is titled with the plugin's name and version, shows what
// is placed inside it, such as a disclaimer, then the licence and repository, and says when an update is available.
ActionButton {
    id: about
    property string pluginName: transcoder.state.pluginName || ""
    property string version: transcoder.state.pluginVersion || ""
    property string license: ""
    property string repository: transcoder.state.pluginRepository || ""
    readonly property var update: transcoder.state.pluginUpdate || ({})
    readonly property var words: transcoder.state.hostWords || ({})
    readonly property alias popup: aboutPopup
    default property alias content: extra.data
    iconName: "info"
    tip: (words.about || "About %1").arg(pluginName)
    ToolTip.visible: hovered && !aboutPopup.visible
    onClicked: aboutPopup.visible ? aboutPopup.close() : aboutPopup.open()

    Popup {
        id: aboutPopup
        objectName: "pluginAboutPopup"
        y: about.height + 4
        x: about.width - width
        width: 340
        padding: 14
        focus: true
        background: Rectangle {
            radius: 10 * theme.corner
            color: theme.panel
            border.color: theme.border
        }
        contentItem: ColumnLayout {
            spacing: 8
            Text {
                objectName: "pluginAboutTitle"
                Layout.fillWidth: true
                text: about.version ? (about.words.aboutVersion || "About %1 %2").arg(about.pluginName).arg(about.version)
                                     : (about.words.about || "About %1").arg(about.pluginName)
                color: theme.text
                font.pixelSize: 14
                font.weight: Font.Bold
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
            }
            ColumnLayout {
                id: extra
                Layout.fillWidth: true
                visible: children.length > 0
                spacing: 8
            }
            Text {
                Layout.fillWidth: true
                visible: text !== ""
                text: [about.license, about.repository
                       ? "<a href=\"" + about.repository + "\">" + about.repository.replace(/^https?:\/\//, "") + "</a>" : ""]
                      .filter(Boolean).join(" ")
                textFormat: Text.StyledText
                linkColor: theme.accent
                color: theme.muted
                font.pixelSize: 11
                wrapMode: Text.WordWrap
                onLinkActivated: link => Qt.openUrlExternally(link)
                HoverHandler { cursorShape: parent.hoveredLink !== "" ? Qt.PointingHandCursor : Qt.ArrowCursor }
            }
            RowLayout {
                objectName: "pluginAboutUpdate"
                Layout.fillWidth: true
                visible: !!about.update.version
                spacing: 8
                StatusDot { level: "info" }
                Text {
                    Layout.fillWidth: true
                    text: (about.words.updateAvailable || "Version %1 is available.").arg(about.update.version || "")
                    color: theme.text
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                    textFormat: Text.PlainText
                }
                ActionButton {
                    text: about.words.update || "Update…"
                    implicitHeight: 28
                    onClicked: {
                        aboutPopup.close()
                        transcoder.offerPluginUpdate()
                    }
                }
            }
        }
    }
}
