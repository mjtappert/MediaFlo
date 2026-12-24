import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A drop-down as MediaFlo draws them. The model can be a list of strings or of objects, shown by `textRole`.
ComboBox {
    id: select
    Layout.preferredWidth: 300
    Layout.maximumWidth: 360
    textRole: "text"
    valueRole: "value"
    font.pixelSize: 12
    implicitHeight: 36
    leftPadding: 10
    rightPadding: 28
    opacity: enabled ? 1 : 0.48
    function optionText(entry) {
        return typeof entry === "object" && entry !== null ? String(entry[select.textRole] ?? "") : String(entry)
    }
    contentItem: Text {
        text: select.displayText
        color: theme.text
        font.pixelSize: select.font.pixelSize
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    indicator: Text {
        x: select.width - width - 10
        y: (select.height - height) / 2
        text: select.popup.visible ? "\u2303" : "\u2304"
        color: theme.muted
        font.pixelSize: 12
    }
    background: Rectangle {
        color: theme.window
        radius: 8 * theme.corner
        border.width: select.visualFocus || select.popup.visible ? 1 : 0
        border.color: theme.accent
    }
    delegate: ItemDelegate {
        id: option
        required property int index
        required property var modelData
        width: ListView.view ? ListView.view.width : select.width
        height: 32
        leftPadding: 8
        rightPadding: 8
        highlighted: select.highlightedIndex === index
        Accessible.name: select.optionText(modelData)
        contentItem: Text {
            text: select.optionText(option.modelData)
            color: theme.text
            font.pixelSize: select.font.pixelSize
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: 6 * theme.corner
            color: select.currentIndex === option.index || option.highlighted ? theme.selected
                   : option.hovered ? theme.panel : "transparent"
        }
    }
    popup: Popup {
        y: select.height + 2
        width: select.width
        implicitHeight: Math.min(select.count * 32 + 8, 32 * 10 + 8)
        padding: 4
        background: Rectangle {
            radius: 8 * theme.corner
            color: theme.raised
            border.color: theme.border
        }
        contentItem: ListView {
            clip: true
            interactive: contentHeight > height
            model: select.popup.visible ? select.delegateModel : null
            currentIndex: select.highlightedIndex
        }
    }
}
