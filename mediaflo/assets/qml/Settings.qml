import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

Item {
    id: root
    objectName: "settingsRoot"
    property var ui: settings.state || ({ page: 0, pages: [] })
    property int currentPage: ui.page
    property var current: ui.pages.length ? ui.pages[currentPage] : ({})
    readonly property bool searching: search.text.trim() !== ""
    property int highlightedCard: -1
    property bool revealPending: false

    // The result can open a page before its cards have been positioned.
    function revealCard() {
        if (!revealPending)
            return
        const card = cards.itemAt(highlightedCard)
        if (!card || card.y <= 0 || pageScroll.contentHeight < card.y + card.height || pageScroll.height <= 0)
            return
        revealPending = false
        pageScroll.contentY = Math.max(0, Math.min(card.y - 12, pageScroll.contentHeight - pageScroll.height))
    }

    function openResult(index) {
        const result = results.model[index]
        if (!result)
            return
        settings.selectPage(result.page)
        // A result in a folded card opens it, so the setting found can be seen.
        const found = (ui.pages[result.page] || {}).cards || []
        if (found[result.card] && found[result.card].collapsed)
            settings.setCollapsed(result.page, result.card, false)
        search.clear()
        pageScroll.forceActiveFocus()
        highlightedCard = result.card
        revealPending = true
        Qt.callLater(root.revealCard)
    }

    function moveResult(step) {
        if (results.count > 0) {
            results.currentIndex = Math.max(0, Math.min(results.count - 1, results.currentIndex + step))
            results.positionViewAtIndex(results.currentIndex, ListView.Contain)
        }
    }

    // A page's quick action that shows something further down, such as the QR code, brings its card into view.
    function revealAfter(card) {
        if (card < 0)
            return
        const shown = root.current.cards || []
        if (shown[card] && shown[card].collapsed)
            settings.setCollapsed(currentPage, card, false)
        highlightedCard = card
        revealPending = true
        Qt.callLater(root.revealCard)
    }

    Connections {
        target: settings
        function onRevealRequested(page, card) {
            if (page === root.currentPage)
                root.revealAfter(card)
        }
    }

    // A "Settings → Page" link in help text goes to that page; other links open in the browser.
    function openLink(link) {
        search.clear()
        settings.openLink(link)
    }

    onCurrentPageChanged: {
        highlightedCard = -1
        revealPending = false
        if (pageScroll)
            pageScroll.contentY = 0
        if (navigation)
            navigation.positionViewAtIndex(currentPage, ListView.Contain)
    }

    Shortcut {
        sequences: [StandardKey.Find]
        onActivated: {
            search.forceActiveFocus()
            search.selectAll()
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            Layout.fillHeight: true
            Layout.preferredWidth: 190
            color: theme.panel
            border.color: theme.border
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 14
                spacing: 10
                Text {
                    Layout.leftMargin: 6
                    text: qsTr("Settings")
                    color: theme.text
                    font.pixelSize: 19
                    font.weight: Font.Bold
                }

                TextField {
                    id: search
                    objectName: "settingsSearch"
                    Layout.fillWidth: true
                    implicitHeight: 34
                    leftPadding: 10
                    rightPadding: 10
                    placeholderText: root.ui.search
                    placeholderTextColor: theme.muted
                    color: theme.text
                    selectionColor: theme.accent
                    selectedTextColor: theme.accentText
                    font.pixelSize: 12
                    selectByMouse: true
                    Accessible.name: root.ui.search
                    background: Rectangle {
                        radius: 7 * theme.corner
                        color: theme.sunken
                        border.color: search.activeFocus ? theme.accent : theme.border
                    }
                    onTextChanged: results.currentIndex = 0
                    onAccepted: root.openResult(results.currentIndex)
                    Keys.onUpPressed: root.moveResult(-1)
                    Keys.onDownPressed: root.moveResult(1)
                    Keys.onEscapePressed: event => {
                        event.accepted = root.searching
                        if (event.accepted)
                            search.clear()
                    }
                }
                Rectangle { Layout.fillWidth: true; height: 1; color: theme.border }
                ListView {
                    id: navigation
                    objectName: "settingsNavigation"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    model: root.ui.pages.length
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: MediaScrollBar { id: navigationBar }
                    FastWheel { flickable: navigation }
                    delegate: Column {
                        id: entry
                        required property int index
                        readonly property var modelData: root.ui.pages[index]
                        width: navigation.width - navigationBar.implicitWidth
                        spacing: 2
                        Text {
                            objectName: "settingsGroupHeading"
                            width: parent.width
                            leftPadding: 4
                            topPadding: entry.index === 0 ? 0 : 10
                            bottomPadding: 3
                            visible: entry.index === 0 || entry.modelData.group !== root.ui.pages[entry.index - 1].group
                            text: entry.modelData.group
                            color: theme.text
                            font.pixelSize: 13
                            font.weight: Font.Bold
                            wrapMode: Text.WordWrap
                        }
                        ItemDelegate {
                            id: destination
                            objectName: "settingsNavItem"
                            width: parent.width
                            implicitHeight: Math.max(31, contentItem.implicitHeight + 10)
                            leftPadding: 13
                            rightPadding: 6
                            text: entry.modelData.title
                            highlighted: entry.index === root.currentPage
                            onClicked: {
                                search.clear()
                                settings.selectPage(entry.index)
                            }
                            background: Rectangle {
                                radius: 8 * theme.corner
                                color: destination.highlighted ? theme.selected
                                    : (destination.hovered || destination.visualFocus ? theme.raised : "transparent")
                            }
                            contentItem: Text {
                                text: destination.text
                                color: destination.highlighted ? theme.accent : theme.text
                                font.pixelSize: 12
                                font.weight: destination.highlighted ? Font.DemiBold : Font.Normal
                                verticalAlignment: Text.AlignVCenter
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0
            ColumnLayout {
                visible: root.searching
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: 18
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        Layout.fillWidth: true
                        text: root.ui.results
                        color: theme.text
                        font.pixelSize: 21
                        font.weight: Font.Bold
                    }
                    InspectorButton {
                        objectName: "settingsClearSearch"
                        label: root.ui.clearSearch
                        onClicked: {
                            search.clear()
                            search.forceActiveFocus()
                        }
                    }
                }
                Text {
                    objectName: "settingsNoSearchResults"
                    visible: results.count === 0
                    text: root.ui.noResults
                    color: theme.muted
                    font.pixelSize: 12
                }
                ListView {
                    id: results
                    objectName: "settingsSearchResults"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 4
                    boundsBehavior: Flickable.StopAtBounds
                    model: root.searching ? settings.searchSettings(search.text) : []
                    currentIndex: count > 0 ? 0 : -1
                    ScrollBar.vertical: MediaScrollBar { id: resultsBar }
                    FastWheel { flickable: results }
                    delegate: ItemDelegate {
                        id: result
                        objectName: "settingsSearchResult"
                        required property var modelData
                        required property int index
                        width: results.width - resultsBar.implicitWidth
                        implicitHeight: 52
                        text: modelData.label
                        highlighted: ListView.isCurrentItem
                        Accessible.name: modelData.label + ", " + modelData.path
                        onClicked: root.openResult(index)
                        background: Rectangle {
                            radius: 8 * theme.corner
                            color: result.highlighted ? theme.selected : (result.hovered || result.visualFocus ? theme.raised : theme.panel)
                        }
                        contentItem: Column {
                            spacing: 2
                            Text {
                                width: parent.width
                                text: result.modelData.label
                                textFormat: Text.PlainText
                                color: result.highlighted ? theme.accent : theme.text
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                            }
                            Text {
                                width: parent.width
                                text: result.modelData.path
                                textFormat: Text.PlainText
                                color: theme.muted
                                font.pixelSize: 11
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
            Flickable {
                id: pageScroll
                objectName: "settingsScroll"
                visible: !root.searching
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: pageContent.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                onContentHeightChanged: if (root.revealPending) Qt.callLater(root.revealCard)
                onHeightChanged: if (root.revealPending) Qt.callLater(root.revealCard)
                ScrollBar.vertical: MediaScrollBar {
                    objectName: "settingsPageScrollbar"
                }
                WheelHandler {
                    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                    onWheel: event => {
                        var delta = event.pixelDelta.y
                        if (delta === 0)
                            delta = event.angleDelta.y / 120 * 240
                        else
                            delta *= 2
                        pageScroll.contentY = Math.max(0, Math.min(pageScroll.contentHeight - pageScroll.height, pageScroll.contentY - delta))
                        event.accepted = true
                    }
                }
                ColumnLayout {
                    id: pageContent
                    width: pageScroll.width
                    spacing: 14
                    Item { Layout.preferredHeight: 4 }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: 22
                        Layout.rightMargin: 22
                        spacing: 3
                        // The page's title, with its quick actions at the right, where they stay in reach however
                        // long the page is.
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Text {
                                Layout.fillWidth: true
                                text: root.current.title || ""
                                color: theme.text
                                font.pixelSize: 21
                                font.weight: Font.Bold
                                elide: Text.ElideRight
                            }
                            Repeater {
                                model: root.current.actions || []
                                delegate: SettingsField {
                                    required property var modelData
                                    objectName: "settingsPageAction_" + modelData.key
                                    field: modelData
                                    bridge: settings
                                    showLabel: false
                                    Layout.preferredWidth: implicitWidth
                                    Layout.alignment: Qt.AlignVCenter
                                }
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            visible: root.current.description !== ""
                            text: root.current.description || ""
                            color: theme.muted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                        }
                    }
                    Repeater {
                        id: cards
                        // Settings publishes snapshots. Index the fixed layout so value changes do not replace editors.
                        model: root.current.cards ? root.current.cards.length : 0
                        delegate: Rectangle {
                            id: card
                            required property int index
                            readonly property var modelData: root.current.cards[index]
                            Layout.fillWidth: true
                            Layout.leftMargin: 18
                            Layout.rightMargin: 18
                            implicitHeight: cardContent.implicitHeight + 30
                            radius: 14 * theme.corner
                            // The widest heading line with its actions labeled; narrower than that, every row's
                            // actions show only icons, so they stay lined up.
                            readonly property real headerNeed: {
                                let need = 0
                                for (let index = 0; index < cardRows.count; ++index) {
                                    const item = cardRows.itemAt(index)
                                    if (item)
                                        need = Math.max(need, item.headerNeed)
                                }
                                return need
                            }
                            color: theme.panel
                            border.color: index === root.highlightedCard ? theme.accent : theme.border
                            onYChanged: if (root.revealPending && index === root.highlightedCard) Qt.callLater(root.revealCard)

                            ColumnLayout {
                                id: cardContent
                                anchors { fill: parent; margins: 15 }
                                spacing: 11
                                // A collapsible card's title folds it or opens it, with a chevron saying which.
                                RowLayout {
                                    id: cardTitle
                                    objectName: "settingsCardTitle"
                                    Layout.fillWidth: true
                                    visible: modelData.title !== ""
                                    spacing: 8
                                    readonly property bool folds: modelData.collapsible === true
                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.title
                                        color: theme.text
                                        font.pixelSize: 15
                                        font.weight: Font.DemiBold
                                    }
                                    ButtonIcon {
                                        visible: cardTitle.folds
                                        name: modelData.collapsed ? "expand" : "collapse"
                                        color: theme.muted
                                    }
                                    Accessible.role: cardTitle.folds ? Accessible.Button : Accessible.StaticText
                                    Accessible.name: cardTitle.folds
                                        ? (modelData.collapsed ? root.ui.expandCard : root.ui.collapseCard).replace("{v0}", modelData.title)
                                        : modelData.title
                                    TapHandler {
                                        enabled: cardTitle.folds
                                        onTapped: settings.setCollapsed(root.currentPage, card.index, !modelData.collapsed)
                                    }
                                    HoverHandler {
                                        enabled: cardTitle.folds
                                        cursorShape: Qt.PointingHandCursor
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    visible: modelData.description !== ""
                                    text: modelData.descriptionLink || modelData.description
                                    textFormat: modelData.descriptionLink ? Text.RichText : Text.PlainText
                                    color: theme.muted
                                    linkColor: theme.accent
                                    font.pixelSize: 12
                                    wrapMode: Text.WordWrap
                                    onLinkActivated: link => root.openLink(link)
                                    HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
                                }
                                Repeater {
                                    id: cardRows
                                    model: card.modelData.rows.length
                                    delegate: Column {
                                        id: row
                                        required property int index
                                        readonly property var modelData: card.modelData.rows[index]
                                        readonly property real headerNeed: headerLine.actions.length > 0
                                            ? headerLine.leadingWidth + headerLine.fullActionsWidth : 0
                                        Layout.fillWidth: true
                                        // A folded card shows only its title and description.
                                        visible: !card.modelData.collapsed
                                        spacing: 0

                                        FontMetrics {
                                            id: actionFont
                                            font.pixelSize: 13
                                            font.weight: Font.DemiBold
                                        }
                                        RowLayout {
                                            id: headerLine
                                            width: parent.width
                                            height: visible ? implicitHeight + (modelData.labelHeading ? 8 : 6) : 0
                                            spacing: 8
                                            visible: modelData.label !== "" && !modelData.pair && !nameGrid.hasToggles
                                            readonly property var actions: modelData.labelActions || []
                                            // As InspectorButton sizes them, with their labels.
                                            readonly property real fullActionsWidth: actions.reduce((total, action) => total + spacing
                                                + (action.label ? Math.max(72, actionFont.advanceWidth(action.label) + (action.icon ? 22 : 0) + 26) : 22), 0)
                                            readonly property real leadingWidth: [rowImage, rowIcon, rowLabel, rowDetail, rowBadge]
                                                .reduce((total, item) => total + (item.visible ? (item === rowImage ? item.Layout.preferredWidth : item.implicitWidth) + spacing : 0), 0)
                                                + (modelData.labelLead || []).length * (44 + spacing)
                                            // Too narrow for the labels: the actions show only their icons, with their tips.
                                            readonly property bool compactActions: actions.length > 0 && width < card.headerNeed
                                            // Controls before the label, such as a plugin's on and off switch, so they line up
                                            // from row to row however many actions each row has.
                                            Repeater {
                                                model: modelData.labelLead || []
                                                delegate: SettingsField {
                                                    required property var modelData
                                                    objectName: modelData.key
                                                    field: Object.assign({}, modelData, { label: "" })
                                                    bridge: settings
                                                    showLabel: false
                                                    Layout.preferredWidth: implicitWidth
                                                }
                                            }
                                            Image {
                                                id: rowImage
                                                visible: modelData.labelImage !== ""
                                                source: modelData.labelImage || ""
                                                sourceSize.height: 48
                                                fillMode: Image.PreserveAspectFit
                                                smooth: true
                                                mipmap: true
                                                // As wide as the picture is at 24 pixels tall, up to 72, so a
                                                // square logo sits right beside the label.
                                                Layout.preferredWidth: visible && implicitHeight > 0 ? Math.min(72, implicitWidth * 24 / implicitHeight) : 0
                                                Layout.preferredHeight: visible ? 24 : 0
                                            }
                                            ButtonIcon {
                                                id: rowIcon
                                                objectName: "settingsRowIcon"
                                                name: modelData.labelImage ? "" : modelData.labelIcon || ""
                                                color: theme.text
                                                width: 20
                                                height: 20
                                                sourceSize: Qt.size(20, 20)
                                                Layout.preferredWidth: visible ? 20 : 0
                                                Layout.preferredHeight: visible ? 20 : 0
                                            }
                                            Text {
                                                id: rowLabel
                                                objectName: "settingsRowLabel"
                                                readonly property bool trailing: !!modelData.labelBadge || !!modelData.labelDetail
                                                    || (modelData.labelActions || []).length > 0
                                                Layout.fillWidth: !trailing
                                                Layout.maximumWidth: trailing ? implicitWidth : -1
                                                visible: modelData.label !== ""
                                                text: modelData.label
                                                color: modelData.labelHeading ? theme.text : theme.muted
                                                font.pixelSize: modelData.labelHeading ? 15 : 12
                                                font.weight: modelData.labelHeading ? Font.DemiBold : Font.Normal
                                                wrapMode: Text.WordWrap
                                            }
                                            Text {
                                                id: rowDetail
                                                objectName: "settingsRowDetail"
                                                visible: !!modelData.labelDetail
                                                text: modelData.labelDetail || ""
                                                color: theme.muted
                                                font.pixelSize: 13
                                                Layout.alignment: Qt.AlignBaseline
                                            }
                                            Rectangle {
                                                id: rowBadge
                                                objectName: "settingsRowBadge"
                                                visible: !!modelData.labelBadge
                                                Layout.alignment: Qt.AlignVCenter
                                                implicitWidth: rowBadgeText.implicitWidth + 12
                                                implicitHeight: 16
                                                radius: 4
                                                color: Qt.rgba(theme.orange.r, theme.orange.g, theme.orange.b, 0.16)
                                                border.width: 1
                                                border.color: Qt.rgba(theme.orange.r, theme.orange.g, theme.orange.b, 0.45)
                                                Accessible.name: modelData.labelBadge || ""
                                                Accessible.description: modelData.badgeTip || ""
                                                ToolTip.visible: rowBadgeMouse.containsMouse && !!modelData.badgeTip
                                                ToolTip.text: modelData.badgeTip || ""
                                                ToolTip.delay: 300
                                                Text {
                                                    id: rowBadgeText
                                                    anchors.centerIn: parent
                                                    text: modelData.labelBadge || ""
                                                    color: theme.orange
                                                    font.pixelSize: 9
                                                    font.weight: Font.Bold
                                                    font.letterSpacing: 0.6
                                                }
                                                MouseArea { id: rowBadgeMouse; anchors.fill: parent; hoverEnabled: true }
                                            }
                                            Item {
                                                Layout.fillWidth: true
                                                visible: !!modelData.labelBadge || !!modelData.labelDetail || (modelData.labelActions || []).length > 0
                                            }
                                            Repeater {
                                                model: modelData.labelActions || []
                                                delegate: SettingsField {
                                                    required property var modelData
                                                    objectName: modelData.key
                                                    field: headerLine.compactActions && modelData.icon
                                                        ? Object.assign({}, modelData, { label: "", tooltip: modelData.tooltip || modelData.label })
                                                        : modelData
                                                    bridge: settings
                                                    showLabel: false
                                                    Layout.preferredWidth: implicitWidth
                                                }
                                            }
                                        }

                                        // AutomationFlo, drawn small, and the way into its own window.
                                        Column {
                                            objectName: "settingsFlow"
                                            visible: modelData.flowDiagram === true
                                            width: parent.width
                                            height: visible ? implicitHeight : 0
                                            spacing: 10
                                            AutomationFlo {
                                                width: parent.width
                                                height: modelData.flowDiagram === true ? 380 : 0
                                                visible: modelData.flowDiagram === true
                                                compact: true
                                                flow: modelData.flow || ({ nodes: [], edges: [], lanes: [] })
                                                controller: settings
                                                labels: ({ logo: modelData.flowDiagram === true ? (modelData.flow.logo || "") : "",
                                                           missing: modelData.flowDiagram === true ? (modelData.flow.missing || "") : "",
                                                           working: modelData.flowDiagram === true ? (modelData.flow.working || "") : "",
                                                           off: modelData.flowDiagram === true ? (modelData.flow.offWord || "") : "",
                                                           sendsTo: modelData.flowDiagram === true ? (modelData.flow.sendsTo || "") : "",
                                                           byHand: modelData.flowDiagram === true ? (modelData.flow.byHand || "") : "",
                                                           close: "" })
                                            }
                                            RowLayout {
                                                width: parent.width
                                                spacing: 10
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: modelData.flowDiagram === true ? (modelData.flow.hint || "") : ""
                                                    color: theme.muted
                                                    font.pixelSize: 12
                                                    wrapMode: Text.Wrap
                                                }
                                                DialogButton {
                                                    objectName: "settingsOpenFlow"
                                                    primary: true
                                                    iconName: "expand"
                                                    text: modelData.flowDiagram === true ? (modelData.flow.openFull || "") : ""
                                                    onClicked: settings.openFlowWindow()
                                                }
                                            }
                                        }

                                        Repeater {
                                            model: modelData.legendRows || []
                                            delegate: RowLayout {
                                                objectName: "settingsLegendEntry"
                                                required property var modelData
                                                width: parent.width
                                                height: implicitHeight + 4
                                                spacing: 8
                                                Image {
                                                    objectName: "settingsLegendIcon"
                                                    Layout.preferredWidth: 20
                                                    Layout.preferredHeight: 20
                                                    source: modelData.image
                                                    fillMode: Image.PreserveAspectFit
                                                }
                                                Text {
                                                    objectName: "settingsLegendCaption"
                                                    Layout.fillWidth: true
                                                    text: modelData.text
                                                    color: theme.muted
                                                    font.pixelSize: 11
                                                    wrapMode: Text.WordWrap
                                                }
                                            }
                                        }

                                        Column {
                                            objectName: "settingsGridFields"
                                            readonly property var rows: modelData.gridRows
                                            readonly property bool hasToggles: rows.some(row => Boolean(row.toggle))
                                            readonly property real saveWidth: Math.max(38, saveMetrics.advanceWidth(root.ui.save))
                                            width: parent.width
                                            height: visible ? implicitHeight : 0
                                            visible: rows.length > 0
                                            spacing: 6
                                            id: nameGrid
                                            FontMetrics {
                                                id: saveMetrics
                                                font: saveHeading.font
                                            }
                                            RowLayout {
                                                width: parent.width
                                                visible: nameGrid.hasToggles
                                                spacing: 8
                                                Item { Layout.preferredWidth: 112 }
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: modelData.label
                                                    color: theme.muted
                                                    font.pixelSize: 11
                                                    font.weight: Font.DemiBold
                                                }
                                                Item { Layout.preferredWidth: 28 }
                                                Text {
                                                    id: saveHeading
                                                    Layout.preferredWidth: nameGrid.saveWidth
                                                    horizontalAlignment: Text.AlignHCenter
                                                    text: root.ui.save
                                                    color: theme.muted
                                                    font.pixelSize: 11
                                                    font.weight: Font.DemiBold
                                                }
                                            }
                                            Repeater {
                                                model: nameGrid.rows.length
                                                delegate: RowLayout {
                                                    required property int index
                                                    readonly property var modelData: nameGrid.rows[index]
                                                    width: parent.width
                                                    spacing: 8
                                                    Text {
                                                        Layout.preferredWidth: 112
                                                        text: modelData.label
                                                        color: nameGrid.hasToggles ? theme.text : theme.muted
                                                        font.pixelSize: 12
                                                        elide: Text.ElideRight
                                                    }
                                                    SettingsField {
                                                        objectName: modelData.field.key
                                                        Layout.fillWidth: true
                                                        field: modelData.field
                                                        bridge: settings
                                                    }
                                                    Text {
                                                        Layout.preferredWidth: 28
                                                        text: modelData.suffix
                                                        color: theme.muted
                                                        font.pixelSize: 11
                                                    }
                                                    SettingsToggle {
                                                        objectName: modelData.toggle ? modelData.toggle.key : ""
                                                        visible: nameGrid.hasToggles
                                                        enabled: Boolean(modelData.toggle && modelData.toggle.enabled)
                                                        Layout.preferredWidth: nameGrid.saveWidth
                                                        accessibleName: modelData.toggle ? modelData.toggle.label : ""
                                                        tip: modelData.toggle ? modelData.toggle.tooltip : ""
                                                        checked: Boolean(modelData.toggle && modelData.toggle.value)
                                                        onToggled: checked => settings.setChecked(modelData.toggle.key, checked)
                                                    }
                                                }
                                            }
                                        }

                                        RowLayout {
                                            width: parent.width
                                            height: visible ? implicitHeight : 0
                                            visible: modelData.pair
                                            objectName: "settingsShortcutPair"
                                            spacing: 12
                                            Rectangle {
                                                objectName: "settingsShortcutKeycap"
                                                Layout.preferredWidth: pairKey.implicitWidth + 18
                                                Layout.preferredHeight: 28
                                                radius: 7 * theme.corner
                                                color: theme.raised
                                                border.color: theme.border
                                                Text {
                                                    id: pairKey
                                                    objectName: "settingsShortcutKey"
                                                    anchors.centerIn: parent
                                                    text: modelData.label
                                                    color: theme.text
                                                    font.pixelSize: 11
                                                    font.weight: Font.DemiBold
                                                }
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                objectName: "settingsShortcutAction"
                                                text: modelData.static.length ? modelData.static[0].text : ""
                                                color: theme.muted
                                                font.pixelSize: 12
                                                wrapMode: Text.WordWrap
                                            }
                                        }

                                        RowLayout {
                                            width: parent.width
                                            height: visible ? implicitHeight + 6 : 0
                                            visible: Boolean(modelData.sourceCredit)
                                            objectName: "settingsSourceCredit"
                                            spacing: 12
                                            Image {
                                                objectName: "settingsSourceCreditLogo"
                                                Layout.preferredWidth: implicitWidth
                                                Layout.preferredHeight: 18
                                                source: modelData.labelImage
                                                sourceSize.height: 36
                                                fillMode: Image.PreserveAspectFit
                                                smooth: true
                                                mipmap: true
                                            }
                                            Text {
                                                objectName: "settingsSourceCreditText"
                                                Layout.fillWidth: true
                                                text: modelData.static.length ? modelData.static[0].text : ""
                                                textFormat: modelData.static.length && modelData.static[0].rich ? Text.RichText : Text.AutoText
                                                color: theme.muted
                                                font.pixelSize: 11
                                                wrapMode: Text.WordWrap
                                                onLinkActivated: link => Qt.openUrlExternally(link)
                                            }
                                        }

                                        RowLayout {
                                            objectName: "settingsAboutHeader"
                                            width: parent.width
                                            height: visible ? implicitHeight : 0
                                            visible: modelData.staticHeader
                                            spacing: 14
                                            Image {
                                                source: modelData.static.length ? modelData.static[0].image || "" : ""
                                                sourceSize.width: 72
                                                sourceSize.height: 72
                                                Layout.preferredWidth: 72
                                                Layout.preferredHeight: 72
                                                fillMode: Image.PreserveAspectFit
                                            }
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                spacing: 7
                                                Repeater {
                                                    model: modelData.static.slice(1)
                                                    delegate: Text {
                                                        required property var modelData
                                                        objectName: modelData.role === "cardTitle" ? "settingsAboutTitle" : ""
                                                        Layout.fillWidth: true
                                                        text: modelData.text || ""
                                                        textFormat: modelData.rich ? Text.RichText : Text.AutoText
                                                        color: modelData.role === "cardTitle" ? theme.text : theme.muted
                                                        font.pixelSize: modelData.role === "cardTitle" ? 15 : 11
                                                        font.weight: modelData.role === "cardTitle" ? Font.DemiBold : Font.Normal
                                                        wrapMode: Text.WordWrap
                                                        onLinkActivated: link => Qt.openUrlExternally(link)
                                                    }
                                                }
                                                Flow {
                                                    Layout.fillWidth: true
                                                    width: parent.width
                                                    spacing: 8
                                                    Repeater {
                                                        model: row.modelData.controls.length
                                                        delegate: SettingsField {
                                                            required property int index
                                                            readonly property var modelData: row.modelData.controls[index]
                                                            objectName: modelData.key
                                                            width: modelData.type === "switch" ? parent.width
                                                                : modelData.type === "button" || modelData.type === "menu"
                                                                    ? Math.min(parent.width, Math.max(108, implicitWidth))
                                                                    : Math.min(parent.width, 420)
                                                            field: modelData
                                                            bridge: settings
                                                            showLabel: false
                                                        }
                                                    }
                                                }
                                            }
                                        }

                                        Flow {
                                            width: parent.width
                                            height: visible ? implicitHeight + (modelData.note ? 6 : 0) : 0
                                            spacing: 12
                                            visible: modelData.staticFlow
                                            objectName: "settingsStaticFlow"
                                            Repeater {
                                                model: modelData.staticFlow ? modelData.static : []
                                                delegate: Image {
                                                    objectName: "settingsStaticFlowImage"
                                                    required property var modelData
                                                    width: Math.min(132, modelData.width || 80)
                                                    height: Math.min(42, modelData.height || 24)
                                                    source: modelData.image || ""
                                                    sourceSize.width: width
                                                    sourceSize.height: height
                                                    fillMode: Image.PreserveAspectFit
                                                }
                                            }
                                        }

                                        Repeater {
                                            model: !modelData.pair && !modelData.sourceCredit && !modelData.staticHeader && modelData.staticFirst && !modelData.staticFlow ? modelData.static : []
                                            delegate: ColumnLayout {
                                                required property var modelData
                                                width: parent.width
                                                spacing: 6
                                                Image {
                                                    visible: modelData.image !== ""
                                                    source: modelData.image || ""
                                                    // A QR code is drawn at its own size and with hard edges, so a phone can scan it.
                                                    readonly property bool qr: modelData.role === "qr"
                                                    smooth: !qr
                                                    sourceSize.width: qr ? modelData.width : Math.min(72, modelData.width || 64)
                                                    sourceSize.height: qr ? modelData.height : Math.min(64, modelData.height || 64)
                                                    fillMode: Image.PreserveAspectFit
                                                    Layout.preferredWidth: visible ? (qr ? modelData.width : Math.min(72, modelData.width || 64)) : 0
                                                    Layout.preferredHeight: visible ? (qr ? modelData.height : Math.min(64, modelData.height || 64)) : 0
                                                }
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: modelData.text || ""
                                                    textFormat: modelData.rich ? Text.RichText : Text.AutoText
                                                    color: theme.muted
                                                    font.pixelSize: modelData.role === "example" ? 12 : 11
                                                    wrapMode: Text.WordWrap
                                                    onLinkActivated: link => Qt.openUrlExternally(link)
                                                }
                                            }
                                        }
                                        Flow {
                                            id: fields
                                            width: parent.width
                                            height: visible ? implicitHeight + (modelData.note ? 6 : 0) : 0
                                            spacing: 8
                                            readonly property bool selectAndNumber: modelData.controls.length === 2
                                                && modelData.controls[0].type === "select" && modelData.controls[1].type === "number"
                                            readonly property bool selectAndButton: modelData.controls.length === 2
                                                && modelData.controls[0].type === "select" && modelData.controls[1].type === "button"
                                            readonly property bool fitPair: selectAndNumber && width >= 310
                                            readonly property bool showControlLabels: modelData.controls.length > 1 && !selectAndNumber && !selectAndButton
                                            // A text field followed only by buttons, such as a plugin's repository, shrinks so the
                                            // buttons stay on its line.
                                            readonly property bool textAndButtons: modelData.controls.length > 1 && modelData.controls[0].type === "text"
                                                && modelData.controls.slice(1).every(control => control.type === "button")
                                            readonly property real buttonsWidth: {
                                                let total = 0
                                                for (let index = 1; index < fieldRepeater.count; ++index) {
                                                    const item = fieldRepeater.itemAt(index)
                                                    if (item)
                                                        total += item.width + spacing
                                                }
                                                return total
                                            }
                                            visible: !modelData.staticHeader && modelData.controls.length > 0 && modelData.gridRows.length === 0
                                            Repeater {
                                                id: fieldRepeater
                                                model: row.modelData.controls.length
                                                delegate: SettingsField {
                                                    required property int index
                                                    readonly property var modelData: row.modelData.controls[index]
                                                    objectName: modelData.key
                                                    width: modelData.type === "textarea" || modelData.type === "switch"
                                                        ? parent.width
                                                        : modelData.type === "button" && !modelData.label && modelData.icon
                                                            ? implicitWidth
                                                        : modelData.type === "button" || modelData.type === "menu"
                                                            ? Math.min(parent.width, Math.max(108, implicitWidth))
                                                            : modelData.type === "select" ? Math.min(parent.width, fields.fitPair ? Math.min(240, fields.width - 144 - fields.spacing)
                                                                : fields.selectAndButton ? Math.min(360, Math.max(240, implicitWidth)) : 360)
                                                            : modelData.type === "number" ? Math.min(parent.width, fields.selectAndNumber ? 144 : 200)
                                                            : index === 0 && fields.textAndButtons
                                                                ? Math.max(150, fields.width - fields.buttonsWidth)
                                                            : row.modelData.labelHeading && modelData.type === "text"
                                                                ? parent.width
                                                            : Math.min(parent.width, 420)
                                                    field: modelData
                                                    bridge: settings
                                                    fill: fields.selectAndButton
                                                    showLabel: parent.showControlLabels
                                                        && modelData.type !== "switch"
                                                        && modelData.type !== "button"
                                                        && Boolean(modelData.label)
                                                }
                                            }
                                        }

                                        Repeater {
                                            model: modelData.pair || modelData.sourceCredit || modelData.staticFirst || modelData.staticFlow || modelData.staticHeader || modelData.gridRows.length > 0 ? [] : modelData.static
                                            delegate: ColumnLayout {
                                                required property var modelData
                                                width: parent.width
                                                spacing: 6
                                                Image {
                                                    visible: modelData.image !== ""
                                                    source: modelData.image || ""
                                                    sourceSize.width: 64
                                                    sourceSize.height: 64
                                                    fillMode: Image.PreserveAspectFit
                                                    Layout.preferredWidth: visible ? 64 : 0
                                                    Layout.preferredHeight: visible ? 64 : 0
                                                }
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: modelData.text || ""
                                                    textFormat: modelData.rich ? Text.RichText : Text.AutoText
                                                    color: theme.muted
                                                    font.pixelSize: modelData.role === "example" ? 12 : 11
                                                    wrapMode: Text.WordWrap
                                                    onLinkActivated: link => Qt.openUrlExternally(link)
                                                }
                                            }
                                        }
                                        Text {
                                            width: parent.width
                                            height: visible ? implicitHeight : 0
                                            visible: Boolean(modelData.note)
                                            text: modelData.noteLink || modelData.note || ""
                                            textFormat: modelData.noteLink ? Text.RichText : Text.PlainText
                                            color: theme.muted
                                            linkColor: theme.accent
                                            font.pixelSize: 11
                                            wrapMode: Text.WordWrap
                                            onLinkActivated: link => root.openLink(link)
                                            HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Item { Layout.preferredHeight: 6 }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                height: 58
                color: theme.window
                Rectangle { anchors.top: parent.top; width: parent.width; height: 1; color: theme.border }
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 22
                    anchors.rightMargin: 22
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Save to keep your changes.")
                        color: theme.muted
                        font.pixelSize: 11
                    }
                    InspectorButton {
                        objectName: "settingsCancel"
                        label: qsTr("Cancel")
                        onClicked: settings.reject()
                    }
                    InspectorButton {
                        objectName: "settingsSave"
                        label: qsTr("Save")
                        primary: true
                        onClicked: {
                            forceActiveFocus()
                            settings.accept()
                        }
                    }
                }
            }
        }
    }

}
