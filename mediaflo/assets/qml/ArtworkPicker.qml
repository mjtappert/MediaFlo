import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The artwork chooser: a language filter, a grid of thumbnails, and the selected image at full resolution beside
// it with its size below. Python fills `tiles` (path, size, language, thumb) and keeps the selection in dialog.state.
DialogPage {
    id: page
    title: words.title
    summary: words.summary

    ColumnLayout {
        anchors.fill: parent
        spacing: 12

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 52
            radius: 12 * theme.corner
            color: theme.panel
            border.color: theme.border
            RowLayout {
                anchors { fill: parent; leftMargin: 14; rightMargin: 14 }
                spacing: 10
                Text {
                    text: words.language
                    color: theme.text
                    font.pixelSize: 13
                }
                InspectorSelect {
                    objectName: "artworkPickerLanguage"
                    preferredWidth: 200
                    options: languages
                    selected: dialog.state.language
                    onChosen: value => dialog.choose_language(value)
                }
                Item { Layout.fillWidth: true }
                Text {
                    text: words.count
                    color: theme.muted
                    font.pixelSize: 12
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 16

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 12 * theme.corner
                color: theme.panel
                border.color: theme.border

                GridView {
                    id: grid
                    objectName: "artworkPickerGrid"
                    anchors.fill: parent
                    anchors.margins: 8
                    clip: true
                    focus: true
                    model: tiles
                    currentIndex: -1
                    keyNavigationEnabled: true
                    boundsBehavior: Flickable.StopAtBounds
                    highlightFollowsCurrentItem: false
                    ScrollBar.vertical: MediaScrollBar { id: gridBar }
                    readonly property real tileWidth: width - gridBar.implicitWidth - 4
                    cellWidth: Math.floor(tileWidth / Math.max(1, Math.floor(tileWidth / 150)))
                    cellHeight: 196
                    Component.onCompleted: currentIndex = dialog.state.currentIndex
                    onCurrentIndexChanged: if (currentIndex >= 0 && currentIndex !== dialog.state.currentIndex) dialog.preview_row(currentIndex)
                    FastWheel { flickable: grid }

                    delegate: Item {
                        id: cell
                        required property int index
                        required property string size
                        required property string language
                        required property string thumb
                        readonly property bool current: GridView.isCurrentItem
                        width: grid.cellWidth
                        height: grid.cellHeight

                        Rectangle {
                            anchors.fill: parent
                            anchors.margins: 5
                            radius: 10 * theme.corner
                            color: cell.current ? theme.selected : (mouse.containsMouse ? theme.raised : "transparent")
                            border.width: cell.current ? 2 : 0
                            border.color: theme.accent

                            Rectangle {
                                id: frame
                                anchors { top: parent.top; horizontalCenter: parent.horizontalCenter; topMargin: 8 }
                                width: parent.width - 16
                                height: 120
                                radius: 6 * theme.corner
                                color: theme.sunken
                                clip: true
                                Rectangle {
                                    anchors.fill: parent
                                    radius: 6 * theme.corner
                                    color: theme.border
                                    visible: thumbImage.status !== Image.Ready
                                    SequentialAnimation on opacity {
                                        running: thumbImage.status !== Image.Ready
                                        loops: Animation.Infinite
                                        NumberAnimation { from: 0.25; to: 0.6; duration: 700; easing.type: Easing.InOutSine }
                                        NumberAnimation { from: 0.6; to: 0.25; duration: 700; easing.type: Easing.InOutSine }
                                    }
                                }
                                Image {
                                    id: thumbImage
                                    anchors.fill: parent
                                    source: cell.thumb
                                    fillMode: Image.PreserveAspectFit
                                    asynchronous: true
                                    cache: false
                                    smooth: true
                                    mipmap: true
                                }
                            }
                            Text {
                                id: sizeText
                                anchors { top: frame.bottom; topMargin: 8; horizontalCenter: parent.horizontalCenter }
                                width: parent.width - 12
                                horizontalAlignment: Text.AlignHCenter
                                text: cell.size
                                color: theme.text
                                font.pixelSize: 12
                                font.weight: cell.current ? Font.DemiBold : Font.Normal
                                elide: Text.ElideRight
                            }
                            Rectangle {
                                anchors { top: sizeText.bottom; topMargin: 5; horizontalCenter: parent.horizontalCenter }
                                height: languageText.implicitHeight + 4
                                width: Math.min(parent.width - 12, languageText.implicitWidth + 14)
                                radius: theme.corner > 0 ? height / 2 : 2
                                color: cell.current ? theme.accent : theme.raised
                                Text {
                                    id: languageText
                                    anchors.centerIn: parent
                                    width: Math.min(implicitWidth, parent.width - 10)
                                    text: cell.language
                                    color: cell.current ? theme.accentText : theme.muted
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                }
                            }
                            MouseArea {
                                id: mouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: { grid.forceActiveFocus(); grid.currentIndex = cell.index }
                                onDoubleClicked: dialog.accept_double_click(cell.index)
                            }
                        }
                    }
                }
                Connections {
                    target: dialog
                    function onChanged() {
                        if (grid.currentIndex !== dialog.state.currentIndex)
                            grid.currentIndex = dialog.state.currentIndex
                    }
                }
            }

            ColumnLayout {
                Layout.preferredWidth: 280
                Layout.maximumWidth: 280
                Layout.fillHeight: true
                spacing: 8

                Rectangle {
                    objectName: "artworkPickerPreviewBox"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredHeight: 400
                    Layout.maximumHeight: 400
                    radius: 12 * theme.corner
                    color: theme.panel
                    border.color: theme.border

                    Image {
                        id: preview
                        objectName: "artworkPickerPreview"
                        anchors.fill: parent
                        anchors.margins: 12
                        source: dialog.state.previewSource || ""
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        cache: false
                        smooth: true
                        mipmap: true
                        readonly property bool shown: status === Image.Ready && source !== ""
                        opacity: shown ? 1 : 0
                        Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
                    }
                    Text {
                        anchors.centerIn: parent
                        width: parent.width - 32
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        text: dialog.state.previewText || ""
                        color: theme.muted
                        font.pixelSize: 12
                        visible: !preview.shown
                    }
                }
                Text {
                    objectName: "artworkPickerInfo"
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: dialog.state.info || ""
                    color: theme.muted
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
                Item { Layout.fillHeight: true; Layout.preferredHeight: 0 }
            }
        }
    }

    Shortcut {
        sequences: ["Return", "Enter"]
        enabled: !cancelButton.activeFocus
        onActivated: dialog.use_image()
    }
    footer: [
        DialogButton {
            id: cancelButton
            objectName: "artworkPickerCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "artworkPickerUse"
            text: words.use
            primary: true
            enabled: dialog.state.canUse
            onClicked: dialog.use_image()
        }
    ]
}
