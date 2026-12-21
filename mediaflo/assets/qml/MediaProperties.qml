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

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: header.implicitHeight + 24
            radius: 10 * theme.corner
            color: theme.sunken
            border.color: theme.border
            Column {
                id: header
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 }
                spacing: 5
                Text {
                    width: parent.width
                    text: words.name
                    textFormat: Text.PlainText
                    color: theme.text
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    elide: Text.ElideMiddle
                }
                Selectable {
                    objectName: "propertiesPath"
                    width: parent.width
                    text: words.path
                    color: theme.muted
                    wrapMode: TextEdit.WrapAnywhere
                    font.pixelSize: 12
                }
                StatusPill {
                    objectName: "propertiesFastStart"
                    visible: label !== ""
                    label: words.layout
                    level: words.layoutLevel
                }
            }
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
                        Column {
                            width: parent.width
                            spacing: 4
                            Repeater {
                                model: modelData.fields
                                RowLayout {
                                    id: field
                                    required property var modelData
                                    objectName: "propertyRow"
                                    width: parent ? parent.width : 0
                                    spacing: 12
                                    Text {
                                        Layout.preferredWidth: Math.min(136, field.width * 0.32)
                                        Layout.alignment: Qt.AlignTop
                                        text: field.modelData.name
                                        textFormat: Text.PlainText
                                        color: theme.muted
                                        font.pixelSize: 13
                                        wrapMode: Text.Wrap
                                    }
                                    Selectable {
                                        objectName: "propertyValue"
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        Layout.alignment: Qt.AlignTop
                                        Accessible.name: field.modelData.name
                                        text: field.modelData.value
                                    }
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
