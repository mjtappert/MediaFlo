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
            id: headerGrid
            Layout.fillWidth: true
            // In the adaptive label mode, the header's buttons keep their labels while they fit beside the step trail.
            readonly property bool roomy: width >= header.compactWidth + headerActions.labelledWidth + columnSpacing
            // Adaptive buttons change width as this layout is placed, so it goes by the widths they will have.
            columns: width < header.compactWidth + columnSpacing + (theme.buttonLabels !== "adaptive" ? headerActions.implicitWidth
                     : roomy ? headerActions.labelledWidth : headerActions.iconWidth) ? 1 : 2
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
                readonly property real labelledWidth: buttonsWidth("labelledWidth")
                readonly property real iconWidth: buttonsWidth("iconWidth")
                function buttonsWidth(kind) {
                    var total = flowButton[kind] + undoButton[kind] + settingsButton[kind] + 2 * spacing
                    for (var i = 0; i < pluginButtons.count; ++i) {
                        var button = pluginButtons.itemAt(i)
                        if (button)
                            total += button[kind] + spacing
                    }
                    return total
                }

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
                        roomy: headerGrid.roomy
                        alwaysIcon: !!window.s.pluginIcons && !modelData.setup
                        readonly property bool pluginActive: !!modelData.active
                        primary: !!modelData.primary
                        emphasis: !!modelData.emphasis
                        tint: modelData.color || ""
                        enabled: !modelData.setup || !window.busy
                        text: modelData.text || ""
                        iconName: modelData.icon || ""
                        tip: modelData.tip || ""
                        stack: modelData.stack || []
                        extra: modelData.extra || 0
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
                        // Dragged sideways to reorder the plugins, or onto More to move it into the menu.
                        opacity: pluginDrag.key !== "" && pluginDrag.key === modelData.key ? 0.4 : 1
                        DragHandler {
                            objectName: "pluginDragHandler"
                            target: null
                            enabled: pluginDrag.movable(pluginButton.modelData)
                            onActiveChanged: active ? pluginDrag.begin(pluginButton.modelData.key, pluginButton.name,
                                                                       pluginButton.iconName, null)
                                                    : pluginDrag.finish()
                            onCentroidChanged: if (active) pluginDrag.update(pluginButton, centroid.position.x, centroid.position.y)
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
                // Flow ▾: AutomationFlo and MediaFlo Remote, with a green dot while this MediaFlo is shared with other
                // computers and an orange one while AutomationFlo marks something that needs a look.
                DialogButton {
                    id: flowButton
                    objectName: "flowButton"
                    roomy: headerGrid.roomy
                    text: ((s.words || {}).flow || "") + " ▾"
                    iconName: "flow"
                    tip: (s.flow || {}).tip || ""
                    Accessible.role: Accessible.ButtonMenu
                    Accessible.description: tip
                    onClicked: {
                        const point = mapToItem(window.contentItem, 0, height + 2)
                        shell.flowMenu(point.x, point.y)
                    }
                    Row {
                        anchors { top: parent.top; right: parent.right; margins: 4 }
                        spacing: 2
                        Rectangle {
                            objectName: "flowProblemDot"
                            width: 6
                            height: width
                            radius: width / 2
                            color: theme.orange
                            visible: ((s.flow || {}).problems || 0) > 0
                        }
                        Rectangle {
                            objectName: "remoteSharedDot"
                            width: 6
                            height: width
                            radius: width / 2
                            color: theme.ready
                            visible: !!(s.flow || {}).shared
                        }
                    }
                }
                DialogButton {
                    id: undoButton
                    objectName: "undoButton"
                    roomy: headerGrid.roomy
                    enabled: !window.busy
                    text: (s.words || {}).undo || ""
                    iconName: "undo"
                    tip: (s.words || {}).undoTip || ""
                    onClicked: shell.undo()
                }
                DialogButton {
                    id: settingsButton
                    objectName: "settingsButton"
                    roomy: headerGrid.roomy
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

    // Dragging a plugin's header button, or its entry in the More plugins menu, to a new place in the plugin order.
    // Points are in window.contentItem. `target` is where it goes in the order without it, or -1 for nowhere.
    QtObject {
        id: pluginDrag
        objectName: "pluginDrag"
        property string key: ""
        property string text: ""
        property string icon: ""
        property var menu: null
        // The launcher's grid of tiles, while a tile is dragged from it.
        property var grid: null
        property point point: Qt.point(0, 0)
        property int target: -1
        property bool overMore: false
        // The line showing where it goes: upright between header buttons, flat between menu entries.
        property rect marker: Qt.rect(0, 0, 0, 0)

        function movable(button) {
            return !!button.key && !button.key.startsWith("*") && !button.setup && (window.s.pluginButtons || []).length > 1
        }
        function begin(dragKey, dragText, dragIcon, fromMenu, fromGrid) {
            key = dragKey
            text = dragText
            icon = dragIcon
            menu = fromMenu
            grid = fromGrid || null
            target = -1
        }
        function update(item, x, y) {
            point = item.mapToItem(window.contentItem, x, y)
            locate()
        }
        function finish() {
            if (key !== "" && target >= 0) {
                const moved = key, index = target
                Qt.callLater(() => shell.movePlugin(moved, index))
            }
            key = ""
            menu = null
            grid = null
            target = -1
            overMore = false
            marker = Qt.rect(0, 0, 0, 0)
        }
        function headerButtons() {
            const own = [], all = []
            let more = null
            for (let i = 0; i < pluginButtons.count; ++i) {
                const button = pluginButtons.itemAt(i)
                if (!button)
                    continue
                if (button.modelData.key === "*more")
                    more = button
                else if (movable(button.modelData) || button.modelData.key === key) {
                    all.push(button)
                    if (button.modelData.key !== key)
                        own.push(button)
                }
            }
            return { own: own, all: all, more: more }
        }
        function locate() {
            target = -1
            overMore = false
            marker = Qt.rect(0, 0, 0, 0)
            const header = headerButtons()
            // Within the launcher, between its tiles, in reading order: its place in the plugin order.
            if (grid && grid.visible) {
                const corner = grid.mapToItem(window.contentItem, 0, 0)
                if (point.x >= corner.x - 8 && point.x <= corner.x + grid.width + 8 && point.y >= corner.y - 8
                        && point.y <= corner.y + grid.height + 8) {
                    const tiles = []
                    for (let i = 0; i < grid.children.length; ++i) {
                        const tile = grid.children[i]
                        if (tile.modelData && tile.modelData.id && tile.visible)
                            tiles.push(tile)
                    }
                    let before = 0, next = null
                    for (const tile of tiles) {
                        if (tile.modelData.id === key)
                            continue
                        const place = tile.mapToItem(window.contentItem, 0, 0)
                        const earlierRow = place.y + tile.height < point.y
                        const sameRow = !earlierRow && place.y <= point.y
                        if (earlierRow || (sameRow && place.x + tile.width / 2 < point.x))
                            ++before
                        else if (!next)
                            next = tile
                    }
                    target = before
                    const anchor = next || tiles[tiles.length - 1]
                    if (anchor) {
                        const at = anchor.mapToItem(window.contentItem, 0, 0)
                        marker = Qt.rect(next ? at.x - 5 : at.x + anchor.width + 3, at.y + 4, 2, anchor.height - 8)
                    }
                    return
                }
            }
            // Within the open More menu, between its plugins.
            if (menu && menu.visible) {
                const entries = []
                for (let i = 0; i < menu.count; ++i) {
                    const item = menu.itemAt(i)
                    if (item && item.dragKey)
                        entries.push(item)
                }
                if (entries.length) {
                    const top = entries[0].mapToItem(window.contentItem, 0, 0)
                    const last = entries[entries.length - 1]
                    const bottom = last.mapToItem(window.contentItem, 0, last.height).y
                    if (point.x >= top.x && point.x <= top.x + last.width && point.y >= top.y - 8 && point.y <= bottom + 8) {
                        let above = 0, line = -1
                        for (const item of entries) {
                            if (item.dragKey === key)
                                continue
                            const place = item.mapToItem(window.contentItem, 0, 0)
                            if (place.y + item.height / 2 < point.y) {
                                ++above
                                line = place.y + item.height
                            } else if (line < 0) {
                                line = place.y
                            }
                        }
                        target = header.own.length + above
                        marker = Qt.rect(top.x + 8, (line < 0 ? bottom : line) - 1, last.width - 16, 2)
                        return
                    }
                }
            }
            // In the header, between plugin buttons or onto More.
            if (!header.all.length)
                return
            const first = header.all[0].mapToItem(window.contentItem, 0, 0)
            const end = header.more || header.all[header.all.length - 1]
            const right = end.mapToItem(window.contentItem, end.width, 0).x
            if (point.y < first.y - 16 || point.y > first.y + end.height + 16 || point.x < first.x - 24 || point.x > right + 24)
                return
            if (header.more && point.x >= header.more.mapToItem(window.contentItem, 0, 0).x - 4) {
                // Onto More: the first plugin in its menu.
                overMore = true
                target = header.all.length
                return
            }
            let before = 0
            for (const button of header.own) {
                if (button.mapToItem(window.contentItem, button.width / 2, 0).x < point.x)
                    ++before
            }
            // From the menu, the last button's place is the furthest it can go and still have a button.
            if (header.more && header.own.length === header.all.length)
                before = Math.min(before, header.all.length - 1)
            target = before
            // The line goes before the button it lands in front of, or after the last.
            const next = header.own[before]
            const last = header.own[header.own.length - 1]
            const x = next ? next.mapToItem(window.contentItem, 0, 0).x - 5
                : last ? last.mapToItem(window.contentItem, last.width, 0).x + 3 : first.x - 5
            marker = Qt.rect(x, first.y + 4, 2, end.height - 8)
        }
    }
    // The dragged plugin under the pointer and the drop line, over any open menu.
    Item {
        parent: Overlay.overlay
        anchors.fill: parent
        z: 10000
        visible: pluginDrag.key !== ""
        Rectangle {
            objectName: "pluginDropMarker"
            x: pluginDrag.marker.x
            y: pluginDrag.marker.y
            width: pluginDrag.marker.width
            height: pluginDrag.marker.height
            radius: 1
            color: theme.accent
            visible: width > 0
        }
        Rectangle {
            // Around More while dropping onto it.
            readonly property var more: pluginDrag.key !== "" && pluginDrag.overMore ? pluginDrag.headerButtons().more : null
            readonly property point place: more ? more.mapToItem(window.contentItem, 0, 0) : Qt.point(0, 0)
            x: place.x - 2
            y: place.y - 2
            width: more ? more.width + 4 : 0
            height: more ? more.height + 4 : 0
            radius: 8 * theme.corner + 2
            color: "transparent"
            border.width: 2
            border.color: theme.accent
            visible: !!more
        }
        Rectangle {
            x: pluginDrag.point.x + 12
            y: pluginDrag.point.y + 8
            width: ghost.implicitWidth + 20
            height: 28
            radius: 8 * theme.corner
            color: theme.raised
            border.width: 1
            border.color: theme.accent
            opacity: 0.92
            Row {
                id: ghost
                anchors.centerIn: parent
                spacing: 6
                ButtonIcon {
                    anchors.verticalCenter: parent.verticalCenter
                    name: pluginDrag.icon
                    color: theme.text
                    visible: pluginDrag.icon !== ""
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: pluginDrag.text
                    color: theme.text
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                }
            }
        }
    }

    // The plugin launcher, from the header's button of the plugins without one of their own: every plugin as a tile
    // with what it is doing and a pin for a header button, and the ways to Settings → Plugins and AutomationFlo.
    Popup {
        id: launcher
        objectName: "pluginLauncher"
        readonly property var l: s.launcher || ({ open: false })
        readonly property var w: l.words || ({})
        visible: l.open === true
        x: Math.max(8, Math.min((l.x || 0) - width + 40, window.width - width - 8))
        y: Math.max(8, Math.min(l.y || 0, window.height - height - 8))
        width: Math.min(460, window.width - 16)
        padding: 14
        modal: false
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onClosed: if (l.open) shell.closeLauncher()
        background: Rectangle {
            radius: 14 * theme.corner
            color: theme.window
            border.color: theme.border
        }
        contentItem: ColumnLayout {
            spacing: 12
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text { text: launcher.w.title || ""; color: theme.text; font.pixelSize: 15; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                Text { Layout.fillWidth: true; text: launcher.w.hint || ""; color: theme.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
                // Plugins turned off in Settings aren't here; say so, so they aren't thought gone.
                Text { objectName: "launcherOff"; Layout.fillWidth: true; visible: text !== ""; text: launcher.w.off || ""; color: theme.muted; font.pixelSize: 11; font.italic: true; wrapMode: Text.Wrap }
            }
            GridLayout {
                id: launcherGrid
                objectName: "launcherGrid"
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: launcher.l.tiles || []
                    Rectangle {
                        id: tile
                        required property var modelData
                        readonly property color brand: (modelData.color || "") !== "" ? modelData.color : theme.accent
                        objectName: "launcherTile_" + modelData.id
                        Layout.fillWidth: true
                        implicitHeight: 58
                        radius: 10 * theme.corner
                        color: tileMouse.containsMouse ? theme.raised : theme.panel
                        border.color: modelData.busy ? theme.accent : theme.border
                        Accessible.role: Accessible.Button
                        Accessible.name: modelData.name + ", " + modelData.status
                        MouseArea { id: tileMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: shell.launchPlugin(modelData.id) }
                        // Dragged to reorder the plugins, or out onto the header to give it a button there.
                        opacity: pluginDrag.key === modelData.id ? 0.4 : 1
                        DragHandler {
                            objectName: "launcherDragHandler"
                            target: null
                            onActiveChanged: active ? pluginDrag.begin(modelData.id, modelData.name, modelData.icon || "", null, launcherGrid)
                                                    : pluginDrag.finish()
                            onCentroidChanged: if (active) pluginDrag.update(tile, centroid.position.x, centroid.position.y)
                        }
                        RowLayout {
                            anchors { fill: parent; leftMargin: 10; rightMargin: 6 }
                            spacing: 10
                            Rectangle {
                                implicitWidth: 32
                                implicitHeight: 32
                                radius: 8 * theme.corner
                                color: Qt.rgba(tile.brand.r, tile.brand.g, tile.brand.b, theme.dark ? 0.24 : 0.14)
                                border.color: Qt.rgba(tile.brand.r, tile.brand.g, tile.brand.b, theme.dark ? 0.5 : 0.35)
                                ButtonIcon {
                                    anchors.centerIn: parent
                                    name: modelData.icon || "apps"
                                    color: theme.dark ? Qt.lighter(tile.brand, 1.35) : Qt.darker(tile.brand, 1.15)
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 1
                                Text { Layout.fillWidth: true; text: modelData.name; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; elide: Text.ElideRight }
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.pinned ? (launcher.w.pinned || "") + " · " + modelData.status : modelData.status
                                    color: modelData.busy ? theme.accent : theme.muted
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                }
                            }
                            // The pin: a header button of its own, or back into this launcher.
                            Rectangle {
                                objectName: "launcherPin_" + modelData.id
                                implicitWidth: 28
                                implicitHeight: 28
                                radius: 7 * theme.corner
                                color: pinMouse.containsMouse ? theme.selected : "transparent"
                                ButtonIcon {
                                    anchors.centerIn: parent
                                    name: "pin"
                                    color: modelData.pinned ? theme.accent : theme.muted
                                    opacity: modelData.pinned || pinMouse.containsMouse ? 1 : 0.55
                                }
                                MouseArea {
                                    id: pinMouse
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: shell.pinPlugin(modelData.id, !modelData.pinned)
                                }
                                ToolTip.visible: pinMouse.containsMouse
                                ToolTip.text: modelData.pinned ? launcher.w.unpin || "" : launcher.w.pin || ""
                                ToolTip.delay: 400
                                Accessible.role: Accessible.CheckBox
                                Accessible.checked: modelData.pinned === true
                                Accessible.name: launcher.w.pin || ""
                            }
                        }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                DialogButton { objectName: "launcherManage"; iconName: "settings"; text: launcher.w.manage || ""; onClicked: shell.launcherManage() }
                DialogButton { objectName: "launcherFlow"; iconName: "flow"; text: launcher.w.flow || ""; onClicked: shell.launcherFlow() }
                Item { Layout.fillWidth: true }
            }
        }
    }

    // The app's menus (menus.py): the top one opens where Python asks, at the pointer when it gives no place.
    Component {
        id: menuComponent
        AppMenu { dragHost: pluginDrag }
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
