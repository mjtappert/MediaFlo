import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The main window, all of it: the header, the key notice, the file list and the details with the edge between them,
// and the footer. Python (ui.MainWindow) keeps the state and the logic; `shell` is how this window reaches it.
ApplicationWindow {
    id: window
    objectName: "mainWindow"
    visible: false
    width: 1250
    height: 850
    minimumWidth: 480
    minimumHeight: 420
    color: theme.window
    property var s: shell.state
    readonly property bool busy: s.busy || false

    onClosing: (close) => close.accepted = shell.closeRequested()

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        anchors.topMargin: 12
        anchors.bottomMargin: 10
        spacing: 10

        GridLayout {
            Layout.fillWidth: true
            columns: width < header.compactWidth + headerActions.implicitWidth + columnSpacing ? 1 : 2
            columnSpacing: 8
            rowSpacing: 4
            AppHeader {
                id: header
                objectName: "appHeader"
                Layout.fillWidth: true
                Layout.preferredHeight: 44
                enabled: !window.busy
                Accessible.name: (s.words || {}).title || ""
            }
            RowLayout {
                id: headerActions
                Layout.alignment: Qt.AlignRight
                spacing: 8

                Repeater {
                    id: pluginButtons
                    // One button per plugin, or the first plugin and a menu of the rest; "Add plugins" with none. A
                    // count, so the buttons, and their activity animations, last while the state refreshes.
                    readonly property var buttons: window.s.pluginButtons || []
                    model: Math.max(1, buttons.length)
                    delegate: DialogButton {
                        id: pluginButton
                        required property int index
                        readonly property var modelData: pluginButtons.buttons.length ? pluginButtons.buttons[index] || ({})
                            : ({key: "", text: window.s.pluginSetupLabel || "", icon: "add", tip: window.s.pluginSetupTip || "",
                                primary: true, active: false, setup: true})
                        objectName: index === 0 ? "pluginButton" : "pluginButton" + index
                        readonly property bool pluginActive: !!modelData.active
                        primary: !!modelData.primary
                        tint: modelData.color || ""
                        enabled: !modelData.setup || !window.busy
                        text: modelData.text || ""
                        iconName: modelData.icon || ""
                        tip: modelData.tip || ""
                        Accessible.description: tip
                        readonly property string activityStyle: window.s.pluginIndicator || "ring"
                        Rectangle {
                            objectName: "pluginActivityDot"
                            anchors { top: parent.top; right: parent.right; margins: 4 }
                            width: 6
                            height: width
                            radius: width / 2
                            color: pluginButton.primary ? theme.accentText : theme.accent
                            visible: pluginButton.pluginActive && pluginButton.activityStyle === "dot"
                        }
                        Rectangle {
                            id: activityRing
                            objectName: "pluginActivityRing"
                            anchors { fill: parent; margins: -3 }
                            radius: 8 * theme.corner + 3
                            color: "transparent"
                            border.width: 2
                            border.color: theme.accent
                            visible: pluginButton.pluginActive && pluginButton.activityStyle === "ring"
                            SequentialAnimation on opacity {
                                running: activityRing.visible
                                loops: Animation.Infinite
                                NumberAnimation { from: 0.15; to: 0.75; duration: 1400; easing.type: Easing.InOutSine }
                                NumberAnimation { from: 0.75; to: 0.15; duration: 1400; easing.type: Easing.InOutSine }
                            }
                        }
                        Rectangle {
                            id: activityBar
                            objectName: "pluginActivityBar"
                            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 6 }
                            height: 2
                            radius: 1
                            color: pluginButton.primary ? theme.accentText : theme.accent
                            visible: pluginButton.pluginActive && pluginButton.activityStyle === "bar"
                            SequentialAnimation on opacity {
                                running: activityBar.visible
                                loops: Animation.Infinite
                                NumberAnimation { from: 0.25; to: 0.9; duration: 1400; easing.type: Easing.InOutSine }
                                NumberAnimation { from: 0.9; to: 0.25; duration: 1400; easing.type: Easing.InOutSine }
                            }
                        }
                        onClicked: {
                            const point = mapToItem(window.contentItem, 0, height + 2)
                            if (modelData.setup)
                                shell.openPlugin(point.x, point.y)
                            else
                                shell.openPluginButton(modelData.key, point.x, point.y)
                        }
                    }
                }
                DialogButton {
                    objectName: "undoButton"
                    enabled: !window.busy
                    text: (s.words || {}).undo || ""
                    iconName: "undo"
                    tip: (s.words || {}).undoTip || ""
                    onClicked: shell.undo()
                }
                DialogButton {
                    objectName: "settingsButton"
                    enabled: !window.busy
                    text: (s.words || {}).settings || ""
                    iconName: "settings"
                    tip: (s.words || {}).settingsTip || ""
                    onClicked: shell.settings()
                }
            }
        }

        Rectangle {
            id: banner
            objectName: "keyBanner"
            readonly property var b: s.banner || {}
            Layout.fillWidth: true
            visible: b.visible || false
            implicitHeight: Math.max(bannerText.implicitHeight, 32) + 12
            radius: 6 * theme.corner
            color: Qt.rgba(theme.rename.r, theme.rename.g, theme.rename.b, 0.14)
            Rectangle {
                width: 4
                height: parent.height
                radius: parent.radius
                color: theme.rename
            }
            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 16
                anchors.rightMargin: 8
                spacing: 8
                Text {
                    id: bannerText
                    objectName: "bannerText"
                    Layout.fillWidth: true
                    text: banner.b.html || ""
                    textFormat: Text.RichText
                    wrapMode: Text.Wrap
                    color: theme.text
                    linkColor: theme.accent
                    font.pixelSize: 13
                    onLinkActivated: (link) => shell.openLink(link)
                    HoverHandler { cursorShape: bannerText.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
                }
                DialogButton {
                    objectName: "bannerSettings"
                    text: banner.b.open || ""
                    onClicked: shell.openKeySettings()
                }
                DialogButton {
                    objectName: "bannerDismiss"
                    text: "✕"
                    flat: true
                    tip: banner.b.dismissTip || ""
                    Accessible.name: banner.b.dismissName || ""
                    onClicked: shell.dismissBanner()
                }
            }
        }

        // The file list and the details, side by side, or the details under the list in a narrow window; dragging
        // the edge between them moves it.
        Item {
            id: split
            objectName: "splitter"
            Layout.fillWidth: true
            Layout.fillHeight: true
            readonly property bool stacked: shell.stacked
            readonly property bool reviewShown: shell.reviewVisible
            readonly property int handleSize: 10
            readonly property real total: (stacked ? height : width) - (reviewShown ? handleSize : 0)
            readonly property real minimum: Math.min(260, total / 2)
            readonly property real first: reviewShown ? Math.max(minimum, Math.min(total - minimum, Math.round(total * shell.fraction))) : total
            onTotalChanged: shell.setSplitTotal(total)
            Component.onCompleted: shell.setSplitTotal(total)

            QueuePane {
                objectName: "queuePane"
                x: 0
                y: 0
                width: split.stacked ? split.width : split.first
                height: split.stacked ? split.first : split.height
                enabled: !window.busy
            }
            MouseArea {
                id: handle
                objectName: "splitterHandle"
                visible: split.reviewShown
                x: split.stacked ? 0 : split.first
                y: split.stacked ? split.first : 0
                width: split.stacked ? split.width : split.handleSize
                height: split.stacked ? split.handleSize : split.height
                hoverEnabled: true
                cursorShape: split.stacked ? Qt.SplitVCursor : Qt.SplitHCursor
                property real grab: 0
                onPressed: (mouse) => grab = split.stacked ? mouse.y : mouse.x
                onPositionChanged: (mouse) => {
                    if (!pressed) return
                    var p = mapToItem(split, mouse.x, mouse.y)
                    shell.moveSplit((split.stacked ? p.y : p.x) - grab, split.total)
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: split.stacked ? 36 : 3
                    height: split.stacked ? 3 : 36
                    radius: 1.5
                    color: handle.containsMouse || handle.pressed ? theme.accent : theme.border
                    opacity: handle.containsMouse || handle.pressed ? 1 : 0.6
                }
            }
            Inspector {
                objectName: "inspector"
                visible: split.reviewShown
                enabled: !window.busy
                x: split.stacked ? 0 : split.first + split.handleSize
                y: split.stacked ? split.first + split.handleSize : 0
                width: split.stacked ? split.width : split.width - x
                height: split.stacked ? split.height - y : split.height
                Accessible.name: (s.words || {}).review || ""
            }
        }

        AppFooter {
            objectName: "appFooter"
            Layout.fillWidth: true
        }
    }

    // The window's one tooltip for parts that place their own, such as a cell of the file list.
    Item {
        id: tipAnchor
        width: 1
        height: 1
        ToolTip {
            id: sharedTip
            objectName: "sharedTip"
            parent: tipAnchor
            x: 0
            y: -implicitHeight
            popupType: Popup.Item
        }
    }

    Connections {
        target: jobsFlyout
        function onShownChanged() {
            if (jobsFlyout.shown) flyout.open()
            else flyout.close()
        }
    }

    Connections {
        target: pluginFlyout
        function onShownChanged() {
            if (pluginFlyout.shown) pluginFlyoutPopup.open()
            else pluginFlyoutPopup.close()
        }
    }

    Connections {
        target: shell
        function onTipRequested(text, x, y) {
            tipAnchor.x = x
            tipAnchor.y = y
            sharedTip.text = text
            sharedTip.open()
        }
        function onTipHidden() { sharedTip.close() }
    }

    Popup {
        id: flyout
        objectName: "queueFlyout"
        x: Math.max(8, Math.min(jobsFlyout.anchorRight - width, window.width - width - 8))
        y: Math.max(8, jobsFlyout.anchorTop - height - 8)
        padding: 0
        closePolicy: Popup.CloseOnEscape
        background: null
        onClosed: jobsFlyout.closed()
        contentItem: QueueFlyout {
            HoverHandler { onHoveredChanged: jobsFlyout.hover(hovered) }
        }
    }

    Popup {
        id: pluginFlyoutPopup
        objectName: "pluginFlyout"
        x: Math.max(8, Math.min(pluginFlyout.anchorLeft, window.width - width - 8))
        y: Math.max(8, pluginFlyout.anchorTop - height - 8)
        padding: 0
        closePolicy: Popup.CloseOnEscape
        background: null
        onClosed: pluginFlyout.closed()
        contentItem: PluginFlyout {
            HoverHandler { onHoveredChanged: pluginFlyout.hover(hovered) }
        }
    }

    // The app's menus (menus.py): the top one opens where Python asks, at the pointer when it gives no place.
    Component {
        id: menuComponent
        AppMenu { }
    }
    Connections {
        target: menus
        function onOpened(menuId, entries, x, y, atPointer) {
            var menu = menuComponent.createObject(window.contentItem, { menuId: menuId, entries: entries })
            menu.closed.connect(() => Qt.callLater(menu.destroy))
            if (atPointer)
                menu.popup()
            else
                menu.popup(x, y)
        }
    }
}
