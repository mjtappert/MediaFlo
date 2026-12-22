import QtQuick
import QtQuick.Controls
import QtQuick.Templates as T

// The app's menus: a rounded card in the theme's colours, the same as its tooltips and flyouts.
T.Menu {
    id: control
    readonly property bool themed: typeof theme !== "undefined"

    implicitWidth: Math.max(implicitBackgroundWidth + leftInset + rightInset,
                            implicitContentWidth + leftPadding + rightPadding)
    implicitHeight: Math.max(implicitBackgroundHeight + topInset + bottomInset,
                             implicitContentHeight + topPadding + bottomPadding)
    margins: 0
    padding: 5
    overlap: 4
    popupType: T.Popup.Item
    // A submenu opens as the pointer rests on its entry, as in a desktop menu.
    cascade: true

    delegate: MenuItem { }

    // As wide as its widest entry, so no entry or shortcut is cut short.
    function widestEntry() {
        var widest = 0
        for (var i = 0; i < count; ++i) {
            var entry = itemAt(i)
            if (entry) widest = Math.max(widest, entry.implicitWidth)
        }
        return widest
    }

    contentItem: ListView {
        implicitHeight: contentHeight
        implicitWidth: { control.count; return control.widestEntry() }
        model: control.contentModel
        interactive: Window.window ? contentHeight + control.topPadding + control.bottomPadding > control.height : false
        clip: true
        currentIndex: control.currentIndex
        ScrollIndicator.vertical: ScrollIndicator {}
    }

    background: Rectangle {
        implicitWidth: 220
        implicitHeight: 24
        radius: 9 * (control.themed ? theme.corner : 1)
        color: control.themed ? theme.raised : control.palette.base
        border.width: 1
        border.color: control.themed ? theme.border : control.palette.mid
    }

    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 90 } }
}
