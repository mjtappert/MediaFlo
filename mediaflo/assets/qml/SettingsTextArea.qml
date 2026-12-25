import QtQuick
import QtQuick.Controls

Rectangle {
    id: root
    property string text: ""
    property string placeholder: ""
    property int preferredHeight: 80
    signal edited(string value)
    implicitHeight: preferredHeight
    radius: 8 * theme.corner
    color: theme.window
    border.width: input.activeFocus ? 1 : 0
    border.color: theme.accent
    opacity: enabled ? 1 : 0.48

    ScrollView {
        id: areaScroll
        anchors.fill: parent
        anchors.margins: 4
        clip: true
        rightPadding: areaBar.implicitWidth
        ScrollBar.vertical: MediaScrollBar {
            id: areaBar
            parent: areaScroll
            x: areaScroll.mirrored ? 0 : areaScroll.width - width
            y: areaScroll.topPadding
            height: areaScroll.availableHeight
        }
        TextArea {
            id: input
            objectName: "settingsTextAreaInput"
            width: areaScroll.availableWidth
            text: root.text
            placeholderText: root.placeholder
            color: theme.text
            font.pixelSize: 12
            wrapMode: TextEdit.Wrap
            selectByMouse: true
            enabled: root.enabled
            background: null
            onTextChanged: if (text !== root.text) root.edited(text)
        }
    }
}
