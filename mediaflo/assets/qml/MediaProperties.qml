import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// What FFprobe found in a file: one card per section, each value selectable so it can be copied.
DialogPage {
    title: words.title

    component Selectable: TextEdit {
        readOnly: true
        selectByMouse: true
        selectByKeyboard: true
        activeFocusOnTab: true
        textFormat: TextEdit.PlainText
        wrapMode: TextEdit.Wrap
        color: theme.text
        selectionColor: theme.accent
        selectedTextColor: theme.accentText
        font.pixelSize: 13
        onActiveFocusChanged: if (!activeFocus) deselect()
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 12

        Selectable {
            objectName: "propertiesPath"
            Layout.fillWidth: true
            text: words.path
            color: theme.muted
            wrapMode: TextEdit.WrapAnywhere
        }
        Flickable {
            id: scroller
            objectName: "propertiesScroller"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            // Dragging selects text rather than scrolling; the wheel and the scroll bar scroll.
            interactive: false
            contentWidth: width
            contentHeight: cards.implicitHeight
            ScrollBar.vertical: MediaScrollBar { id: bar }
            FastWheel { flickable: scroller }

            Column {
                id: cards
                width: scroller.width - bar.implicitWidth - 6
                spacing: 10
                Repeater {
                    model: sections
                    InspectorCard {
                        required property var modelData
                        objectName: "propertiesSection"
                        width: cards.width
                        title: modelData.title
                        Repeater {
                            model: modelData.fields
                            RowLayout {
                                required property var modelData
                                width: parent ? parent.width : 0
                                spacing: 12
                                Text {
                                    Layout.preferredWidth: 130
                                    Layout.alignment: Qt.AlignTop
                                    text: modelData.name
                                    textFormat: Text.PlainText
                                    color: theme.muted
                                    font.pixelSize: 13
                                    horizontalAlignment: Text.AlignRight
                                    wrapMode: Text.Wrap
                                }
                                Selectable {
                                    objectName: "propertyValue"
                                    Layout.fillWidth: true
                                    text: modelData.value
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    footer: DialogButton {
        objectName: "propertiesClose"
        text: words.close
        primary: true
        focus: true
        onClicked: dialog.close_dialog()
    }
}
