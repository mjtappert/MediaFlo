import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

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
                    // One button per plugin, or the first plugin and a menu of the rest; "Add plugins" with none,
                    // unless plugin suggestions are off. A count, so the buttons, and their activity animations, last
                    // while the state refreshes.
                    readonly property var buttons: window.s.pluginButtons || []
                    model: buttons.length || (window.s.pluginSuggest === false ? 0 : 1)
                    delegate: DialogButton {
                        id: pluginButton
                        required property int index
                        readonly property var modelData: pluginButtons.buttons.length ? pluginButtons.buttons[index] || ({})
                            : ({key: "", text: window.s.pluginSetupLabel || "", icon: "add", tip: window.s.pluginSetupTip || "",
                                emphasis: true, active: false, setup: true})
                        objectName: index === 0 ? "pluginButton" : "pluginButton" + index
                        readonly property bool pluginActive: !!modelData.active
                        primary: !!modelData.primary
                        emphasis: !!modelData.emphasis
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
        SplitPane {
            id: split
            objectName: "splitter"
            handleName: "splitterHandle"
            Layout.fillWidth: true
            Layout.fillHeight: true
            stacked: shell.stacked
            showSecond: shell.reviewVisible
            minimum: 260
            fraction: shell.fraction
            externalFraction: true
            onTotalChanged: shell.setSplitTotal(total)
            Component.onCompleted: shell.setSplitTotal(total)
            onDragged: (position, total) => shell.moveSplit(position, total)

            first: QueuePane {
                objectName: "queuePane"
                enabled: !window.busy
            }
            second: Inspector {
                objectName: "inspector"
                enabled: !window.busy
                Accessible.name: (s.words || {}).review || ""
            }
        }

        AppFooter {
            id: footer
            objectName: "appFooter"
            Layout.fillWidth: true
        }
    }

    // Notes on what just happened, such as files added or applied, float above the footer and fade away.
    Item {
        anchors.fill: parent
        readonly property int messageInset: footer.height + 6
        MessageToast {
            objectName: "appMessage"
            message: shell.toast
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
