import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import MediaFlo.PluginControls 1.0

// A starting point: a header with the shared buttons, a card, and a button that runs work in worker.py.
// `theme`, `icons`, and `transcoder` are supplied by MediaFlo. See docs/plugins.md.
Rectangle {
    id: root
    objectName: "templateRoot"
    implicitWidth: 560
    implicitHeight: 360
    color: theme.window
    // Keeps MediaFlo's short notes (transcoder.showMessage) above a footer bar, if the window gets one.
    property int messageInset: 0

    readonly property var host: typeof transcoder === "undefined" ? null : transcoder // qmllint disable unqualified
    readonly property var job: host ? host.state : ({})
    readonly property var result: job.uploadAction || ({})
    readonly property bool canRun: !!host && typeof host.runAction === "function" && job.canRunActions === true

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Text {
                Layout.fillWidth: true
                text: qsTr("My Plugin")
                color: theme.text
                font.pixelSize: 18
                font.weight: Font.DemiBold
            }

            // The (i) button: the About popup shows the plugin's name and version, what you place inside, the license,
            // and the repository named by "updates" in plugin.json.
            AboutButton {
                objectName: "templateAbout"
                license: "MIT"
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: theme.muted
                    font.pixelSize: 12
                    text: qsTr("This is a starting point for a plugin. Replace this text with what your plugin does and any disclaimer it needs.")
                }
            }
        }

        Card {
            Layout.fillWidth: true
            title: qsTr("Say hello")
            description: qsTr("Runs the action in worker.py and shows what it answers.")

            ColumnLayout {
                width: parent ? parent.width : 0
                spacing: 8

                RowLayout {
                    spacing: 8
                    ActionButton {
                        objectName: "templateRun"
                        primary: true
                        text: qsTr("Say hello")
                        iconName: "check"
                        enabled: root.canRun && !root.result.running
                        onClicked: root.host.runAction("hello", ({ "name": "MediaFlo" }))
                    }
                    StatusPill {
                        visible: root.result.running === true
                        level: "info"
                        label: qsTr("Working")
                    }
                }

                Hint {
                    objectName: "templateResult"
                    Layout.fillWidth: true
                    text: root.canRun ? (root.result.text || qsTr("Nothing yet.")) : qsTr("This MediaFlo can't run plugin actions.")
                }
            }
        }

        Item { Layout.fillHeight: true }
    }
}
