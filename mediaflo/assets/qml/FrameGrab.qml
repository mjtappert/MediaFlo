import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A preview of the frame at the chosen moment, a slider and ±5 s buttons to move, and where to take the frame from.
DialogPage {
    title: words.title
    summary: words.summary

    ColumnLayout {
        anchors.fill: parent
        spacing: 12

        Rectangle {
            objectName: "frameGrabPreviewBox"
            Layout.alignment: Qt.AlignHCenter
            Layout.fillWidth: true
            Layout.maximumWidth: 480
            Layout.preferredHeight: width * 9 / 16
            radius: 10 * theme.corner
            color: theme.sunken
            border.color: theme.border
            clip: true
            Image {
                id: preview
                objectName: "frameGrabPreview"
                anchors.fill: parent
                anchors.margins: 6
                source: dialog.state.preview || ""
                fillMode: Image.PreserveAspectFit
                cache: false
                smooth: true
                mipmap: true
                Accessible.name: words.position
            }
            Text {
                anchors.centerIn: parent
                visible: preview.status !== Image.Ready
                text: words.loading
                color: theme.muted
                font.pixelSize: 13
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            DialogButton {
                id: backButton
                objectName: "frameGrabBack"
                text: words.back
                onClicked: dialog.step(-5)
            }
            Slider {
                id: slider
                objectName: "frameGrabSlider"
                Layout.fillWidth: true
                from: 0
                to: Math.max(1, dialog.state.maximum)
                enabled: dialog.state.maximum > 0
                stepSize: 1
                focus: true
                value: dialog.state.position
                Accessible.name: words.position
                onMoved: dialog.set_position(Math.round(value))
                background: Rectangle {
                    x: slider.leftPadding
                    y: slider.topPadding + slider.availableHeight / 2 - height / 2
                    implicitWidth: 200
                    implicitHeight: 4
                    width: slider.availableWidth
                    height: implicitHeight
                    radius: 2
                    color: theme.border
                    Rectangle { width: slider.visualPosition * parent.width; height: parent.height; radius: 2 * theme.corner; color: theme.accent }
                }
                handle: Rectangle {
                    x: slider.leftPadding + slider.visualPosition * (slider.availableWidth - width)
                    y: slider.topPadding + slider.availableHeight / 2 - height / 2
                    implicitWidth: 18; implicitHeight: 18; radius: theme.corner > 0 ? 9 : 2
                    color: slider.pressed ? theme.accent : theme.raised
                    border.color: slider.activeFocus ? theme.accent : theme.border
                    border.width: slider.activeFocus ? 2 : 1
                }
            }
            DialogButton {
                id: forwardButton
                objectName: "frameGrabForward"
                text: words.forward
                onClicked: dialog.step(5)
            }
            Text {
                objectName: "frameGrabTime"
                text: dialog.state.time || ""
                color: theme.text
                font.pixelSize: 13
                font.features: {"tnum": 1}
            }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 52
            radius: 12 * theme.corner
            color: theme.panel
            border.color: theme.border
            visible: scopes.length > 1
            RowLayout {
                anchors { fill: parent; leftMargin: 14; rightMargin: 14 }
                spacing: 10
                Text {
                    text: words.scope
                    color: theme.text
                    font.pixelSize: 13
                }
                InspectorSelect {
                    objectName: "frameGrabScope"
                    preferredWidth: 260
                    options: scopes
                    selected: dialog.state.scope
                    onChosen: value => dialog.choose_scope(value)
                    HoverHandler { id: scopeHover }
                    ToolTip.visible: scopeHover.hovered
                    ToolTip.text: words.scopeTip
                    ToolTip.delay: 500
                }
                Item { Layout.fillWidth: true }
            }
        }

        Text {
            objectName: "frameGrabInfo"
            Layout.fillWidth: true
            visible: text !== ""
            text: dialog.state.info || ""
            color: theme.muted
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
        Item { Layout.fillHeight: true }
    }

    Shortcut {
        sequences: ["Return", "Enter"]
        enabled: !cancelButton.activeFocus && !backButton.activeFocus && !forwardButton.activeFocus
        onActivated: dialog.use_frame()
    }
    footer: [
        DialogButton {
            id: cancelButton
            objectName: "frameGrabCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "frameGrabUse"
            text: words.use
            primary: true
            enabled: dialog.state.canUse
            onClicked: dialog.use_frame()
        }
    ]
}
