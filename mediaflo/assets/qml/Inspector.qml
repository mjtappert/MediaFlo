import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

Item {
    id: root
    // The review bridge's state. It is held while the bridge goes away as the window closes.
    property var ui: review ? review.state : ({})
    property int currentTab: ui.tab || 0
    Binding on ui {
        when: review !== null
        value: review ? review.state : ({})
        restoreMode: Binding.RestoreNone
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 4
            Layout.rightMargin: 4
            spacing: 10
            Column {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    width: parent.width
                    text: root.ui.title || qsTr("Select a file")
                    color: theme.text
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                    elide: Text.ElideMiddle
                }
                Text {
                    width: parent.width
                    text: root.ui.subtitle || ""
                    color: theme.muted
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
            }
            InspectorButton {
                objectName: "nextIssue"
                Layout.alignment: Qt.AlignTop
                visible: (root.ui.issues || 0) > 0
                label: qsTr("Next issue (%1) ›").arg(root.ui.issues || 0)
                onClicked: review.nextIssue()
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 38
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: theme.border }
            Row {
                id: tabs
                anchors.fill: parent
                Repeater {
                    model: [qsTr("Match"), qsTr("Metadata"), qsTr("Artwork"), qsTr("Subtitles")]
                    delegate: Item {
                        required property string modelData
                        required property int index
                        width: parent.width / 4
                        height: parent.height
                        Row {
                            anchors.centerIn: parent
                            spacing: 5
                            Text {
                                objectName: "inspectorTabLabel" + index
                                text: modelData
                                color: root.currentTab === index ? theme.accent : theme.muted
                                font.pixelSize: 13
                                font.weight: root.currentTab === index ? Font.DemiBold : Font.Normal
                            }
                            Rectangle {
                                readonly property int blocked: root.ui.subtitles
                                    ? root.ui.subtitles.rows.filter(row => row.blocking).length : 0
                                visible: index === 3 && blocked > 0
                                width: 18; height: 18; radius: 9
                                anchors.verticalCenter: parent.verticalCenter
                                color: Qt.rgba(theme.red.r, theme.red.g, theme.red.b, 0.2)
                                Text { anchors.centerIn: parent; text: parent.blocked; color: theme.red; font.pixelSize: 10; font.weight: Font.Bold }
                            }
                        }
                        Rectangle {
                            anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter }
                            width: parent.width - 18
                            height: 3
                            radius: 2
                            color: theme.accent
                            visible: root.currentTab === index
                        }
                        MouseArea {
                            objectName: "inspectorTab" + index
                            anchors.fill: parent
                            // Tabs stay usable while the file is being written, so its pending changes can be viewed.
                            enabled: root.ui.hasItem === true
                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: review.setTab(index)
                        }
                    }
                }
            }
        }

        InspectorBanner {
            Layout.fillWidth: true
            visible: root.ui.lock && root.ui.lock.headline !== ""
            level: root.ui.lock ? root.ui.lock.level : "muted"
            headline: root.ui.lock ? root.ui.lock.headline : ""
            details: root.ui.lock ? root.ui.lock.details : ""
        }

        Flickable {
            id: scroll
            objectName: "inspectorScroll"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: content.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: MediaScrollBar {
                id: inspectorBar
                objectName: "inspectorPageScrollbar"
            }
            WheelHandler {
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                onWheel: event => {
                    var delta = event.pixelDelta.y
                    if (delta === 0)
                        delta = event.angleDelta.y / 120 * 240
                    else
                        delta *= 2
                    scroll.contentY = Math.max(0, Math.min(scroll.contentHeight - scroll.height, scroll.contentY - delta))
                    event.accepted = true
                }
            }
            Column {
                id: content
                width: scroll.width - inspectorBar.implicitWidth
                spacing: 10
                Loader {
                    width: parent.width
                    active: root.ui.hasItem
                    visible: root.ui.hasItem
                    sourceComponent: root.currentTab === 0 ? matchPage
                                     : root.currentTab === 1 ? metadataPage
                                     : root.currentTab === 2 ? artworkPage : subtitlesPage
                }
                Text {
                    visible: !root.ui.hasItem
                    width: parent.width
                    topPadding: 20
                    text: qsTr("Select a file to review its match, metadata, artwork, and subtitles.")
                    color: theme.muted
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                    horizontalAlignment: Text.AlignHCenter
                }
            }
        }
    }

    Component {
        id: matchPage
        Column {
            width: parent.width
            spacing: 10
            InspectorBanner {
                width: parent.width
                level: root.ui.match.banner.level
                headline: root.ui.match.banner.headline
                details: root.ui.match.banner.details
            }
            InspectorCard {
                width: parent.width
                title: qsTr("Match")
                visible: root.ui.match.matched
                RowLayout {
                    width: parent.width
                    spacing: 12
                    Image {
                        objectName: "matchPosterImage"
                        Layout.preferredWidth: 92
                        Layout.preferredHeight: 138
                        fillMode: Image.PreserveAspectFit
                        source: root.ui.match.poster
                        mipmap: true
                        Rectangle {
                            anchors.fill: parent
                            radius: 8 * theme.corner
                            color: theme.sunken
                            visible: !root.ui.match.poster
                            Text { anchors.centerIn: parent; text: qsTr("No image"); color: theme.muted; font.pixelSize: 12 }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 5
                        Text {
                            Layout.fillWidth: true
                            text: root.ui.match.title
                            color: theme.text
                            font.pixelSize: 15
                            font.weight: Font.Bold
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            Layout.fillWidth: true
                            text: root.ui.match.meta
                            color: theme.muted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            Layout.fillWidth: true
                            visible: root.ui.match.overview !== ""
                            text: root.ui.match.overview
                            color: theme.muted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                            maximumLineCount: 6
                            elide: Text.ElideRight
                        }
                        Text {
                            visible: root.ui.match.episodeOrder !== ""
                            text: root.ui.match.episodeOrder
                            color: theme.muted
                            font.pixelSize: 11
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            visible: root.ui.match.matchUrl !== ""
                            text: qsTr("Open on %1 ↗").arg(root.ui.match.source)
                            color: theme.accent
                            font.pixelSize: 12
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: Qt.openUrlExternally(root.ui.match.matchUrl)
                            }
                        }
                    }
                }
            }
            InspectorCard {
                width: parent.width
                title: qsTr("Search for a match")
                GridLayout {
                    id: searchFields
                    width: parent.width
                    columns: width >= 360 ? 2 : 1
                    columnSpacing: 8
                    rowSpacing: 8
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Text { text: qsTr("Title"); color: theme.muted; font.pixelSize: 12 }
                        InspectorTextField {
                            objectName: "matchSearchTitle"
                            Layout.fillWidth: true
                            text: root.ui.match.query
                            placeholder: qsTr("Movie or series title")
                            enabled: root.ui.enabled
                            onAccepted: value => review.setQuery(value)
                            onSubmitted: value => {
                                review.setQuery(value)
                                review.searchAgain()
                            }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: searchFields.columns === 1
                        spacing: 4
                        Text { text: qsTr("Type"); color: theme.muted; font.pixelSize: 12 }
                        InspectorSelect {
                            objectName: "matchSearchType"
                            Layout.fillWidth: true
                            preferredWidth: 140
                            selected: root.ui.match.kind
                            options: [{value: "movie", label: qsTr("Movie")}, {value: "tv", label: qsTr("TV episode")}]
                            enabled: root.ui.enabled
                            onChosen: value => review.setKind(value)
                        }
                    }
                }
                RowLayout {
                    visible: root.ui.match.episodeVisible
                    width: parent.width
                    spacing: 8
                    InspectorNumber {
                        objectName: "matchSearchSeason"
                        value: root.ui.match.season
                        label: qsTr("Season")
                        maximum: 999
                        enabled: root.ui.enabled
                        onAccepted: value => review.setSeason(value)
                    }
                    InspectorNumber {
                        objectName: "matchSearchEpisode"
                        value: root.ui.match.episode
                        label: qsTr("Episode")
                        maximum: 9999
                        enabled: root.ui.enabled
                        onAccepted: value => review.setEpisode(value)
                    }
                    Item { Layout.fillWidth: true }
                }
                Flow {
                    width: parent.width
                    spacing: 8
                    InspectorButton {
                        id: searchButton
                        objectName: "matchSearchButton"
                        label: qsTr("Search again")
                        iconName: "search"
                        primary: true
                        enabled: root.ui.enabled
                        onClicked: {
                            searchButton.forceActiveFocus()
                            review.searchAgain()
                        }
                    }
                    InspectorButton {
                        objectName: "matchSearchUnmatch"
                        label: qsTr("Unmatch")
                        iconName: "unlink"
                        enabled: root.ui.enabled && root.ui.match.matched
                        onClicked: review.unmatch()
                    }
                }
            }
            InspectorCard {
                width: parent.width
                title: qsTr("File")
                Text {
                    width: parent.width
                    visible: root.ui.match.fileFacts.length === 0
                    text: root.ui.match.fileSummary
                    textFormat: Text.PlainText
                    color: theme.muted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
                GridLayout {
                    id: fileGrid
                    width: parent.width
                    columns: width >= 440 ? 4 : width >= 210 ? 2 : 1
                    columnSpacing: 8
                    rowSpacing: 8
                    uniformCellWidths: !showLayout
                    readonly property var facts: root.ui.match.fileFacts
                    readonly property var layoutStatus: root.ui.match.fileLayout
                    readonly property bool showLayout: layoutStatus[1] !== ""
                    readonly property int badgeHeight: 18
                    visible: facts.length > 0 || showLayout
                    Repeater {
                        model: fileGrid.showLayout && fileGrid.facts[0]?.kind !== "video"
                               ? [{kind: "video", label: root.ui.match.videoLabel, value: ""}].concat(fileGrid.facts)
                               : fileGrid.facts
                        Rectangle {
                            required property var modelData
                            readonly property bool hasLayout: modelData.kind === "video" && fileGrid.showLayout
                            readonly property int badgeGap: 10
                            objectName: modelData.kind === "video" ? "videoFact" : ""
                            Layout.fillWidth: true
                            Layout.minimumWidth: hasLayout ? Math.min(fileGrid.width, fastStart.implicitWidth + 16) : 0
                            Layout.preferredWidth: hasLayout ? factLabel.implicitWidth + fastStart.implicitWidth + badgeGap + 16 : 100
                            Layout.fillHeight: true
                            implicitHeight: fact.implicitHeight + 16
                                + (hasLayout && !factHeading.inlineBadge ? 4 + fastStart.height : 0)
                            radius: 8 * theme.corner
                            color: theme.sunken
                            HoverHandler { id: factHover }
                            ToolTip.visible: factHover.hovered && !!modelData.tip
                            ToolTip.text: modelData.tip || ""
                            Column {
                                id: fact
                                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 8 }
                                spacing: fileGrid.showLayout ? 5 : 3
                                Item {
                                    id: factHeading
                                    width: parent.width
                                    readonly property bool inlineBadge: hasLayout
                                        && factLabel.implicitWidth + fastStart.implicitWidth + badgeGap <= width
                                    implicitHeight: Math.max(factLabel.height, fileGrid.showLayout ? fileGrid.badgeHeight : 0)
                                    Text {
                                        id: factLabel
                                        objectName: modelData.kind === "video" ? "videoFactLabel" : ""
                                        width: Math.min(implicitWidth, parent.width)
                                        anchors.verticalCenter: parent.verticalCenter
                                        text: modelData.label
                                        textFormat: Text.PlainText
                                        wrapMode: Text.Wrap
                                        color: theme.muted
                                        font.pixelSize: 12
                                    }
                                }
                                Text {
                                    objectName: "fileFactValue"
                                    visible: text !== ""
                                    width: parent.width
                                    text: modelData.value
                                    textFormat: Text.PlainText
                                    wrapMode: Text.Wrap
                                    color: theme.text
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    Accessible.role: Accessible.StaticText
                                    Accessible.name: text
                                    Accessible.description: modelData.tip || ""
                                }
                            }
                            StatusPill {
                                id: fastStart
                                objectName: modelData.kind === "video" ? "fileFastStart" : ""
                                visible: hasLayout
                                anchors { right: fact.right }
                                y: fact.y + (factHeading.inlineBadge ? (factHeading.height - height) / 2 : fact.height + 4)
                                width: Math.min(implicitWidth, fact.width)
                                height: fileGrid.badgeHeight
                                label: fileGrid.layoutStatus[1]
                                level: fileGrid.layoutStatus[0]
                                Accessible.name: fileGrid.layoutStatus[2]
                                HoverHandler { id: fastStartHover }
                                ToolTip.visible: visible && fastStartHover.hovered
                                ToolTip.text: fileGrid.layoutStatus[2]
                            }
                        }
                    }
                }
                Flow {
                    objectName: "fileActions"
                    width: parent.width
                    spacing: 8
                    InspectorButton { label: qsTr("Media properties"); iconName: "info"; enabled: root.ui.enabled && root.ui.match.propertiesEnabled; onClicked: review.showProperties() }
                    InspectorButton { label: qsTr("Audio languages"); iconName: "audio"; enabled: root.ui.enabled && root.ui.match.audioLanguagesEnabled; onClicked: review.audioLanguages() }
                    InspectorButton { label: qsTr("Tracks ▾"); enabled: root.ui.enabled && root.ui.match.tracksEnabled; onClicked: review.showTracks() }
                }
            }
        }
    }

    Component {
        id: metadataPage
        Column {
            width: parent.width
            spacing: 10
            InspectorBanner {
                width: parent.width
                level: root.ui.metadata.banner.level
                headline: root.ui.metadata.banner.headline
                details: root.ui.metadata.banner.details
            }
            RowLayout {
                objectName: "metadataActions"
                // Inset like a card's content, so Keep all sits above the Keep column.
                width: parent.width - 16
                spacing: 6
                visible: root.ui.metadata.canKeep || root.ui.metadata.anyReset
                Item { Layout.fillWidth: true }
                InspectorKeepChip {
                    objectName: "reset_all"
                    label: qsTr("↺ Reset all")
                    tip: qsTr("Put every edited field back to the proposed value")
                    visible: root.ui.metadata.anyReset
                    enabled: root.ui.enabled
                    Accessible.role: Accessible.Button
                    onToggled: review.resetAllFields()
                }
                InspectorKeepChip {
                    objectName: "keep_all"
                    label: qsTr("Keep all")
                    tip: qsTr("Keep the file's current value for every field")
                    checked: root.ui.metadata.allKept
                    enabled: root.ui.enabled && root.ui.metadata.canKeep
                    onToggled: checked => review.setAllLocked(checked)
                }
            }
            InspectorCard {
                width: parent.width
                title: qsTr("Name")
                Text { text: qsTr("Proposed filename"); color: theme.muted; font.pixelSize: 12 }
                InspectorTextField {
                    width: parent.width
                    text: root.ui.metadata.filename
                    placeholder: qsTr("Proposed filename")
                    enabled: root.ui.enabled
                    onAccepted: value => review.setFilename(value)
                }
                Text {
                    visible: root.ui.metadata.filenameNote !== ""
                    text: root.ui.metadata.filenameNote
                    color: theme.muted
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                }
            }
            Repeater {
                model: ["details", "episode", "credits", "more"]
                delegate: InspectorCard {
                    required property string modelData
                    property string groupName: modelData
                    width: parent.width
                    visible: groupName !== "episode" || root.ui.metadata.episodeVisible
                    title: groupName === "details" ? qsTr("Details") : groupName === "episode" ? qsTr("Episode")
                         : groupName === "credits" ? qsTr("Credits") : qsTr("More")
                    Text {
                        visible: groupName === "credits"
                        width: parent.width
                        text: qsTr("Separate multiple names with semicolons.")
                        color: theme.muted
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                    Repeater {
                        model: root.ui.metadata.fields.filter(field => field.group === groupName)
                        delegate: Column {
                            required property var modelData
                            width: parent.width
                            spacing: 4
                            Text { text: modelData.label; color: theme.muted; font.pixelSize: 12 }
                            RowLayout {
                                width: parent.width
                                spacing: 6
                                Item {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: modelData.multiline ? 88 : 36
                                    Loader {
                                        anchors.fill: parent
                                        sourceComponent: modelData.multiline ? descriptionInput : textInput
                                        onLoaded: item.field = modelData
                                    }
                                    // Reset sits inside the field's right edge and only appears once the value is edited.
                                    InspectorIconButton {
                                        objectName: "reset_" + modelData.key
                                        anchors.right: parent.right
                                        anchors.rightMargin: modelData.multiline ? 14 : 4
                                        anchors.top: modelData.multiline ? parent.top : undefined
                                        anchors.topMargin: 4
                                        anchors.verticalCenter: modelData.multiline ? undefined : parent.verticalCenter
                                        glyph: "↺"
                                        tip: qsTr("Reset to the proposed value")
                                        shown: root.ui.enabled && modelData.reset
                                        visible: shown
                                        onClicked: review.resetField(modelData.key)
                                    }
                                }
                                InspectorKeepChip {
                                    objectName: "keep_" + modelData.key
                                    Layout.alignment: modelData.multiline ? Qt.AlignTop : Qt.AlignVCenter
                                    Layout.topMargin: modelData.multiline ? 6 : 0
                                    label: qsTr("Keep")
                                    tip: qsTr("Keep the file's current value for this field, even if empty.")
                                    checked: modelData.locked
                                    enabled: root.ui.enabled && modelData.lockEnabled
                                    onToggled: checked => review.setLocked(modelData.key, checked)
                                }
                            }
                            Text {
                                visible: modelData.note !== ""
                                width: parent.width
                                text: modelData.noteLink || modelData.note
                                textFormat: modelData.noteLink ? Text.RichText : Text.PlainText
                                color: theme.muted
                                linkColor: theme.accent
                                font.pixelSize: 11
                                wrapMode: Text.WordWrap
                                onLinkActivated: link => review.openLink(link)
                                HoverHandler {
                                    cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    Component {
        id: textInput
        InspectorTextField {
            property var field
            objectName: field ? "field_" + field.key : ""
            text: field ? field.value : ""
            rightInset: field && field.reset ? 28 : 0
            enabled: root.ui.enabled && field && field.enabled
            onAccepted: value => review.setField(field.key, value)
        }
    }
    Component {
        id: descriptionInput
        Rectangle {
            id: descriptionBox
            objectName: "descriptionBox"
            property var field
            radius: 8 * theme.corner
            color: theme.window
            border.width: input.activeFocus ? 1 : 0
            border.color: theme.accent
            clip: true
            Flickable {
                id: input
                objectName: "descriptionScroll"
                anchors.fill: parent
                anchors.margins: 8
                clip: true
                contentWidth: width
                contentHeight: Math.max(height, editor.contentHeight)
                boundsBehavior: Flickable.StopAtBounds
                TextEdit {
                    id: editor
                    width: input.width - descriptionBar.implicitWidth - (descriptionBox.field && descriptionBox.field.reset ? 28 : 0)
                    height: Math.max(input.height, contentHeight)
                    text: descriptionBox.field ? descriptionBox.field.value : ""
                    color: theme.text
                    font.pixelSize: 13
                    wrapMode: TextEdit.Wrap
                    selectByMouse: true
                    enabled: root.ui.enabled && descriptionBox.field && descriptionBox.field.enabled
                    onEditingFinished: review.setField(descriptionBox.field.key, text)
                }
                ScrollBar.vertical: MediaScrollBar { id: descriptionBar }
            }
        }
    }

    Component {
        id: artworkPage
        Column {
            width: parent.width
            spacing: 10
            InspectorBanner {
                width: parent.width
                level: root.ui.artwork.banner.level
                headline: root.ui.artwork.banner.headline
                details: root.ui.artwork.banner.details
            }
            InspectorCard {
                width: parent.width
                title: qsTr("Cover art")
                RowLayout {
                    width: parent.width
                    spacing: 12
                    Image {
                        objectName: "coverArtworkImage"
                        Layout.preferredWidth: Math.min(128, parent.width * 0.45)
                        Layout.preferredHeight: Layout.preferredWidth * 1.35
                        Layout.alignment: Qt.AlignTop
                        source: root.ui.artwork.preview
                        fillMode: Image.PreserveAspectFit
                        mipmap: true
                        Rectangle {
                            anchors.fill: parent
                            radius: 8 * theme.corner
                            color: theme.sunken
                            visible: !root.ui.artwork.preview
                            Text { anchors.centerIn: parent; text: qsTr("No artwork"); color: theme.muted; font.pixelSize: 12 }
                        }
                    }
                    ColumnLayout {
                        objectName: "coverArtworkControls"
                        Layout.fillWidth: true
                        spacing: 7
                        InspectorSelect {
                            objectName: "coverArtworkMode"
                            Layout.fillWidth: true
                            selected: root.ui.artwork.mode
                            options: root.ui.artwork.modeChoices.filter(option => option.value !== "custom" || root.ui.artwork.customEnabled)
                            enabled: root.ui.enabled && root.ui.artwork.modeEnabled
                            onChosen: value => review.setArtworkMode(value)
                        }
                        InspectorSwitch {
                            label: qsTr("Keep existing artwork")
                            checked: root.ui.artwork.lock
                            enabled: root.ui.enabled && root.ui.artwork.lockEnabled
                            onToggled: checked => review.setArtworkLock(checked)
                        }
                        Flow {
                            objectName: "coverArtworkActions"
                            Layout.fillWidth: true
                            width: parent.width
                            spacing: 6
                            InspectorButton { label: qsTr("Browse matched art"); iconName: "image"; enabled: root.ui.enabled && root.ui.artwork.browseEnabled; onClicked: review.browseMatchedArtwork() }
                            InspectorButton { label: qsTr("Choose file"); iconName: "folder"; enabled: root.ui.enabled && root.ui.artwork.localEnabled; onClicked: review.chooseLocalArtwork() }
                            InspectorButton { label: qsTr("Grab frame"); iconName: "camera"; enabled: root.ui.enabled && root.ui.artwork.frameEnabled; onClicked: review.grabArtworkFrame() }
                        }
                        SettingsToggle {
                            objectName: "coverSidecarToggle"
                            visible: root.ui.artwork.sidecarVisible
                            Layout.fillWidth: true
                            label: qsTr("Save artwork as an image beside the video")
                            checked: root.ui.artwork.sidecar
                            enabled: root.ui.enabled && root.ui.artwork.sidecarEnabled
                            onToggled: checked => review.setSidecar(checked)
                        }
                    }
                }
                Text {
                    width: parent.width
                    text: root.ui.artwork.info
                    color: theme.muted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
                Text {
                    width: parent.width
                    text: root.ui.artwork.hint
                    color: theme.muted
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                }
                InspectorSwitch {
                    visible: root.ui.artwork.allVisible
                    label: root.ui.artwork.allText
                    checked: root.ui.artwork.all
                    enabled: root.ui.enabled
                    onToggled: checked => review.setArtworkAll(checked)
                }
            }
            InspectorCard {
                width: parent.width
                title: qsTr("Artwork for media servers")
                description: qsTr("Images saved beside the files for Plex, Jellyfin, and Kodi. Choose a tile to replace its image.")
                visible: root.ui.artwork.tilesVisible
                Flow {
                    objectName: "posterSetActions"
                    width: parent.width
                    spacing: 8
                    visible: root.ui.artwork.posterSetsShown
                    InspectorButton {
                        objectName: "importPosterSet"
                        label: qsTr("Import poster set")
                        iconName: "import"
                        enabled: root.ui.enabled && root.ui.artwork.importEnabled
                        onClicked: review.importPosterSet()
                    }
                    InspectorButton {
                        objectName: "openPosterDb"
                        label: qsTr("Open ThePosterDB ↗")
                        onClicked: review.openPosterDb()
                    }
                }
                Text {
                    width: parent.width
                    visible: root.ui.artwork.posterSetsShown
                    text: qsTr("Download posters or a ZIP from ThePosterDB in your browser, then import them here.")
                    color: theme.muted
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                }
                Row {
                    objectName: "queuedPosterSet"
                    width: parent.width
                    spacing: 8
                    visible: root.ui.artwork.queuedPosters > 0
                    Text {
                        width: parent.width - discardQueued.width - parent.spacing
                        anchors.verticalCenter: parent.verticalCenter
                        text: root.ui.artwork.queuedPosters === 1
                              ? qsTr("1 imported poster will be saved when you apply this file.")
                              : qsTr("%1 imported posters will be saved when you apply this file.").arg(root.ui.artwork.queuedPosters)
                        color: theme.text
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                    InspectorButton {
                        id: discardQueued
                        objectName: "discardQueuedPosters"
                        label: qsTr("Discard")
                        onClicked: review.discardQueuedPosters()
                    }
                }
                Grid {
                    id: artworkGrid
                    objectName: "artworkGrid"
                    width: parent.width
                    columns: width < 460 ? 2 : 3
                    spacing: 10
                    Repeater {
                    model: root.ui.artwork.tiles.filter(tile => tile.visible)
                    delegate: Rectangle {
                        objectName: "artworkTile"
                        required property var modelData
                        width: (artworkGrid.width - artworkGrid.spacing * (artworkGrid.columns - 1)) / artworkGrid.columns
                        implicitHeight: tileColumn.implicitHeight + 18
                        radius: 10 * theme.corner
                        color: theme.window
                        border.color: theme.border
                        opacity: modelData.checked ? 1 : 0.62
                        Column {
                            id: tileColumn
                            anchors { fill: parent; margins: 9 }
                            spacing: 5
                            Image {
                                width: parent.width
                                height: Math.min(92, width * 0.58)
                                source: modelData.image
                                fillMode: Image.PreserveAspectFit
                                clip: true
                                Rectangle {
                                    anchors.fill: parent
                                    color: theme.sunken
                                    visible: !modelData.image
                                    Text { anchors.centerIn: parent; text: qsTr("No preview"); color: theme.muted; font.pixelSize: 11 }
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    enabled: root.ui.enabled && modelData.enabled
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: modelData.square ? review.adjustArtwork(modelData.key) : review.browseArtwork(modelData.key)
                                }
                            }
                            Text {
                                width: parent.width
                                text: modelData.name
                                color: theme.text
                                font.pixelSize: 12
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                            }
                            Text {
                                width: parent.width
                                text: modelData.caption
                                color: theme.muted
                                font.pixelSize: 10
                                elide: Text.ElideRight
                            }
                            Text {
                                width: parent.width
                                text: modelData.status
                                color: theme.muted
                                font.pixelSize: 10
                                maximumLineCount: 2
                                wrapMode: Text.WordWrap
                                elide: Text.ElideRight
                            }
                            Flow {
                                objectName: "artworkTileActions"
                                width: parent.width
                                spacing: 6
                                InspectorSwitch {
                                    label: qsTr("Save")
                                    checked: modelData.checked
                                    enabled: root.ui.enabled && modelData.enabled
                                    onToggled: checked => review.setPosterSave(modelData.key, checked)
                                }
                                InspectorButton {
                                    objectName: "artworkMore"
                                    label: qsTr("More ▾")
                                    enabled: root.ui.enabled && modelData.enabled
                                    onClicked: review.showArtworkMenu(modelData.key)
                                }
                            }
                        }
                    }
                }
                }
            }
        }
    }

    Component {
        id: subtitlesPage
        Column {
            width: parent.width
            spacing: 10
            InspectorSwitch {
                visible: root.ui.subtitles.renameVisible
                label: qsTr("Rename matching subtitles with the video")
                checked: root.ui.subtitles.rename
                enabled: root.ui.enabled
                onToggled: checked => review.setRenameSubtitles(checked)
            }
            InspectorBanner {
                width: parent.width
                level: root.ui.subtitles.banner.level
                headline: root.ui.subtitles.banner.headline
                details: root.ui.subtitles.banner.details
            }
            Text {
                visible: root.ui.subtitles.hint !== ""
                width: parent.width
                text: root.ui.subtitles.hint
                color: theme.muted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            Repeater {
                model: root.ui.subtitles.rows
                delegate: InspectorCard {
                    required property var modelData
                    objectName: "linkedSubtitleCard"
                    width: parent.width
                    title: modelData.name
                    titleWrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    Text {
                        objectName: "subtitleRenameOutcome"
                        width: parent.width
                        text: modelData.badge + "  ·  " + modelData.outcome
                        color: theme[modelData.level] || theme.muted
                        font.pixelSize: 12
                        wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    }
                    Repeater {
                        model: modelData.notes
                        delegate: Text {
                            required property var modelData
                            width: parent.width
                            text: modelData.text
                            color: modelData.level ? theme[modelData.level] : theme.muted
                            font.pixelSize: 11
                            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                        }
                    }
                    Flow {
                        objectName: "subtitleEditors"
                        width: parent.width
                        spacing: 6
                        Row {
                            id: subtitleLanguage
                            spacing: 6
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                text: qsTr("Language")
                                color: theme.muted
                                font.pixelSize: 11
                            }
                            InspectorTextField {
                                width: 90
                                text: modelData.language
                                placeholder: modelData.detected || "—"
                                enabled: root.ui.enabled
                                onAccepted: value => review.changeSubtitle(modelData.index, "language", value)
                            }
                        }
                        InspectorSwitch {
                            objectName: "subtitleCaptionsSwitch"
                            height: subtitleLanguage.height
                            label: qsTr("CC/SDH")
                            checked: modelData.captions
                            enabled: root.ui.enabled
                            onToggled: checked => review.changeSubtitle(modelData.index, "captions", String(checked))
                        }
                        InspectorSwitch {
                            objectName: "subtitleForcedSwitch"
                            height: subtitleLanguage.height
                            label: qsTr("Forced")
                            checked: modelData.forced
                            enabled: root.ui.enabled
                            onToggled: checked => review.changeSubtitle(modelData.index, "forced", String(checked))
                        }
                        InspectorButton {
                            objectName: "subtitleResetName"
                            width: Math.min(implicitWidth, parent.width)
                            height: subtitleLanguage.height
                            visible: modelData.manual
                            label: qsTr("Use the name")
                            enabled: root.ui.enabled
                            onClicked: review.changeSubtitle(modelData.index, "reset", "")
                        }
                    }
                    Flow {
                        objectName: "subtitleProblemActions"
                        width: parent.width
                        spacing: 6
                        visible: modelData.problem
                        InspectorButton {
                            width: Math.min(implicitWidth, parent.width)
                            visible: modelData.canExclude
                            label: modelData.excludeLabel
                            enabled: root.ui.enabled
                            onClicked: review.excludeSubtitle(modelData.index)
                        }
                        InspectorButton {
                            width: Math.min(implicitWidth, parent.width)
                            label: modelData.trashLabel
                            enabled: root.ui.enabled
                            onClicked: review.trashSubtitle(modelData.index)
                        }
                    }
                }
            }
        }
    }
}
