import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

Item {
    id: root
    property var state: review.state
    property int currentTab: state.tab || 0

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        Column {
            Layout.fillWidth: true
            Layout.leftMargin: 4
            Layout.rightMargin: 4
            spacing: 3
            Text {
                width: parent.width
                text: root.state.title || qsTr("Select a file")
                color: theme.text
                font.pixelSize: 14
                font.weight: Font.DemiBold
                elide: Text.ElideMiddle
            }
            Text {
                width: parent.width
                text: root.state.subtitle || ""
                color: theme.muted
                font.pixelSize: 12
                elide: Text.ElideRight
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
                                text: modelData
                                color: root.currentTab === index ? theme.accent : theme.muted
                                font.pixelSize: 13
                                font.weight: root.currentTab === index ? Font.DemiBold : Font.Normal
                            }
                            Rectangle {
                                readonly property int blocked: root.state.subtitles
                                    ? root.state.subtitles.rows.filter(row => row.blocking).length : 0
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
                            anchors.fill: parent
                            enabled: root.state.enabled
                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: review.setTab(index)
                        }
                    }
                }
            }
        }

        InspectorBanner {
            Layout.fillWidth: true
            visible: root.state.lock && root.state.lock.headline !== ""
            level: root.state.lock ? root.state.lock.level : "muted"
            headline: root.state.lock ? root.state.lock.headline : ""
            details: root.state.lock ? root.state.lock.details : ""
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
                    active: root.state.hasItem
                    visible: root.state.hasItem
                    sourceComponent: root.currentTab === 0 ? matchPage
                                     : root.currentTab === 1 ? metadataPage
                                     : root.currentTab === 2 ? artworkPage : subtitlesPage
                }
                Text {
                    visible: !root.state.hasItem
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
                level: root.state.match.banner.level
                headline: root.state.match.banner.headline
                details: root.state.match.banner.details
            }
            InspectorCard {
                width: parent.width
                title: qsTr("Match")
                visible: root.state.match.matched
                RowLayout {
                    width: parent.width
                    spacing: 12
                    Image {
                        objectName: "matchPosterImage"
                        Layout.preferredWidth: 92
                        Layout.preferredHeight: 138
                        fillMode: Image.PreserveAspectFit
                        source: root.state.match.poster
                        mipmap: true
                        Rectangle {
                            anchors.fill: parent
                            radius: 8
                            color: theme.sunken
                            visible: !root.state.match.poster
                            Text { anchors.centerIn: parent; text: qsTr("No image"); color: theme.muted; font.pixelSize: 12 }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 5
                        Text {
                            Layout.fillWidth: true
                            text: root.state.match.title
                            color: theme.text
                            font.pixelSize: 15
                            font.weight: Font.Bold
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            Layout.fillWidth: true
                            text: root.state.match.meta
                            color: theme.muted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            Layout.fillWidth: true
                            visible: root.state.match.overview !== ""
                            text: root.state.match.overview
                            color: theme.muted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                            maximumLineCount: 6
                            elide: Text.ElideRight
                        }
                        Text {
                            visible: root.state.match.episodeOrder !== ""
                            text: root.state.match.episodeOrder
                            color: theme.muted
                            font.pixelSize: 11
                            wrapMode: Text.WordWrap
                        }
                        Text {
                            visible: root.state.match.matchUrl !== ""
                            text: qsTr("Open on %1 ↗").arg(root.state.match.source)
                            color: theme.accent
                            font.pixelSize: 12
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: Qt.openUrlExternally(root.state.match.matchUrl)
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
                            text: root.state.match.query
                            placeholder: qsTr("Movie or series title")
                            enabled: root.state.enabled
                            onAccepted: review.setQuery(value)
                            onSubmitted: {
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
                            selected: root.state.match.kind
                            options: [{value: "movie", label: qsTr("Movie")}, {value: "tv", label: qsTr("TV episode")}]
                            enabled: root.state.enabled
                            onChosen: review.setKind(value)
                        }
                    }
                }
                RowLayout {
                    visible: root.state.match.episodeVisible
                    width: parent.width
                    spacing: 8
                    InspectorNumber {
                        objectName: "matchSearchSeason"
                        value: root.state.match.season
                        label: qsTr("Season")
                        maximum: 999
                        enabled: root.state.enabled
                        onAccepted: review.setSeason(value)
                    }
                    InspectorNumber {
                        objectName: "matchSearchEpisode"
                        value: root.state.match.episode
                        label: qsTr("Episode")
                        maximum: 9999
                        enabled: root.state.enabled
                        onAccepted: review.setEpisode(value)
                    }
                    Item { Layout.fillWidth: true }
                }
                Flow {
                    width: parent.width
                    spacing: 8
                    InspectorButton {
                        id: searchButton
                        objectName: "matchSearchButton"
                        label: qsTr("Search again…")
                        primary: true
                        enabled: root.state.enabled
                        onClicked: {
                            searchButton.forceActiveFocus()
                            review.searchAgain()
                        }
                    }
                    InspectorButton {
                        objectName: "matchSearchUnmatch"
                        label: qsTr("Unmatch")
                        enabled: root.state.enabled && root.state.match.matched
                        onClicked: review.unmatch()
                    }
                }
            }
            InspectorCard {
                width: parent.width
                title: qsTr("File")
                Text {
                    width: parent.width
                    text: root.state.match.fileSummary
                    color: theme.muted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
                Flow {
                    width: parent.width
                    spacing: 8
                    InspectorButton { label: qsTr("Media properties…"); enabled: root.state.enabled && root.state.match.propertiesEnabled; onClicked: review.showProperties() }
                    InspectorButton { label: qsTr("Audio languages…"); enabled: root.state.enabled && root.state.match.audioLanguagesEnabled; onClicked: review.audioLanguages() }
                    InspectorButton { label: qsTr("Tracks ▾"); enabled: root.state.enabled && root.state.match.tracksEnabled; onClicked: review.showTracks() }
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
                level: root.state.metadata.banner.level
                headline: root.state.metadata.banner.headline
                details: root.state.metadata.banner.details
            }
            InspectorCard {
                width: parent.width
                title: qsTr("Name")
                Text { text: qsTr("Proposed filename"); color: theme.muted; font.pixelSize: 12 }
                InspectorTextField {
                    width: parent.width
                    text: root.state.metadata.filename
                    placeholder: qsTr("Proposed filename")
                    enabled: root.state.enabled
                    onAccepted: review.setFilename(value)
                }
                Text {
                    visible: root.state.metadata.filenameNote !== ""
                    text: root.state.metadata.filenameNote
                    color: theme.muted
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                }
            }
            Repeater {
                model: ["details", "episode", "more"]
                delegate: InspectorCard {
                    required property string modelData
                    property string groupName: modelData
                    width: parent.width
                    visible: groupName !== "episode" || root.state.metadata.episodeVisible
                    title: groupName === "details" ? qsTr("Details") : groupName === "episode" ? qsTr("Episode") : qsTr("More")
                    Repeater {
                        model: root.state.metadata.fields.filter(field => field.group === groupName)
                        delegate: Column {
                            required property var modelData
                            width: parent.width
                            spacing: 4
                            Text { text: modelData.label; color: theme.muted; font.pixelSize: 12 }
                            RowLayout {
                                width: parent.width
                                Loader {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: modelData.multiline ? 88 : 36
                                    sourceComponent: modelData.multiline ? descriptionInput : textInput
                                    onLoaded: item.field = modelData
                                }
                                InspectorButton {
                                    label: "↺"
                                    enabled: root.state.enabled && modelData.reset
                                    onClicked: review.resetField(modelData.key)
                                }
                                InspectorSwitch {
                                    label: qsTr("Keep")
                                    checked: modelData.locked
                                    enabled: root.state.enabled && modelData.lockEnabled
                                    onToggled: review.setLocked(modelData.key, checked)
                                }
                            }
                            Text {
                                visible: modelData.note !== ""
                                width: parent.width
                                text: modelData.note
                                color: theme.muted
                                font.pixelSize: 11
                                wrapMode: Text.WordWrap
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
            text: field ? field.value : ""
            enabled: root.state.enabled && field && field.enabled
            onAccepted: review.setField(field.key, value)
        }
    }
    Component {
        id: descriptionInput
        Rectangle {
            id: descriptionBox
            objectName: "descriptionBox"
            property var field
            radius: 8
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
                    width: input.width - descriptionBar.implicitWidth
                    height: Math.max(input.height, contentHeight)
                    text: descriptionBox.field ? descriptionBox.field.value : ""
                    color: theme.text
                    font.pixelSize: 13
                    wrapMode: TextEdit.Wrap
                    selectByMouse: true
                    enabled: root.state.enabled && descriptionBox.field && descriptionBox.field.enabled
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
                level: root.state.artwork.banner.level
                headline: root.state.artwork.banner.headline
                details: root.state.artwork.banner.details
            }
            InspectorCard {
                width: parent.width
                title: qsTr("Cover art")
                RowLayout {
                    width: parent.width
                    spacing: 12
                    Image {
                        objectName: "coverArtworkImage"
                        Layout.preferredWidth: Math.min(170, parent.width * 0.45)
                        Layout.preferredHeight: Math.min(225, Layout.preferredWidth * 1.35)
                        source: root.state.artwork.preview
                        fillMode: Image.PreserveAspectFit
                        mipmap: true
                        Rectangle {
                            anchors.fill: parent
                            radius: 8
                            color: theme.sunken
                            visible: !root.state.artwork.preview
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
                            selected: root.state.artwork.mode
                            options: root.state.artwork.modeChoices.filter(option => option.value !== "custom" || root.state.artwork.customEnabled)
                            enabled: root.state.enabled && root.state.artwork.modeEnabled
                            onChosen: review.setArtworkMode(value)
                        }
                        InspectorSwitch {
                            label: qsTr("Keep existing artwork")
                            checked: root.state.artwork.lock
                            enabled: root.state.enabled && root.state.artwork.lockEnabled
                            onToggled: review.setArtworkLock(checked)
                        }
                        Flow {
                            objectName: "coverArtworkActions"
                            Layout.fillWidth: true
                            width: parent.width
                            spacing: 6
                            InspectorButton { label: qsTr("Browse matched art…"); enabled: root.state.enabled && root.state.artwork.browseEnabled; onClicked: review.browseMatchedArtwork() }
                            InspectorButton { label: qsTr("Choose file…"); enabled: root.state.enabled && root.state.artwork.localEnabled; onClicked: review.chooseLocalArtwork() }
                            InspectorButton { label: qsTr("Grab frame…"); enabled: root.state.enabled && root.state.artwork.frameEnabled; onClicked: review.grabArtworkFrame() }
                        }
                        SettingsToggle {
                            objectName: "coverSidecarToggle"
                            visible: root.state.artwork.sidecarVisible
                            Layout.fillWidth: true
                            label: qsTr("Save artwork as an image beside the video")
                            checked: root.state.artwork.sidecar
                            enabled: root.state.enabled && root.state.artwork.sidecarEnabled
                            onToggled: review.setSidecar(checked)
                        }
                    }
                }
                Text {
                    width: parent.width
                    text: root.state.artwork.info
                    color: theme.muted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
                Text {
                    width: parent.width
                    text: root.state.artwork.hint
                    color: theme.muted
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                }
                InspectorSwitch {
                    visible: root.state.artwork.allVisible
                    label: root.state.artwork.allText
                    checked: root.state.artwork.all
                    enabled: root.state.enabled
                    onToggled: review.setArtworkAll(checked)
                }
            }
            InspectorCard {
                width: parent.width
                title: qsTr("Artwork for media servers")
                description: qsTr("Images saved beside the files for Plex, Jellyfin, and Kodi. Choose a tile to replace its image.")
                visible: root.state.artwork.tilesVisible
                Grid {
                    id: artworkGrid
                    objectName: "artworkGrid"
                    width: parent.width
                    columns: width < 460 ? 2 : 3
                    spacing: 10
                    Repeater {
                    model: root.state.artwork.tiles.filter(tile => tile.visible)
                    delegate: Rectangle {
                        objectName: "artworkTile"
                        required property var modelData
                        width: (artworkGrid.width - artworkGrid.spacing * (artworkGrid.columns - 1)) / artworkGrid.columns
                        implicitHeight: tileColumn.implicitHeight + 18
                        radius: 10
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
                                    enabled: root.state.enabled && modelData.enabled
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
                                    enabled: root.state.enabled && modelData.enabled
                                    onToggled: review.setPosterSave(modelData.key, checked)
                                }
                                InspectorButton {
                                    objectName: "artworkMore"
                                    label: qsTr("More ▾")
                                    enabled: root.state.enabled && modelData.enabled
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
                visible: root.state.subtitles.renameVisible
                label: qsTr("Rename matching subtitles with the video")
                checked: root.state.subtitles.rename
                enabled: root.state.enabled
                onToggled: review.setRenameSubtitles(checked)
            }
            InspectorBanner {
                width: parent.width
                level: root.state.subtitles.banner.level
                headline: root.state.subtitles.banner.headline
                details: root.state.subtitles.banner.details
            }
            Text {
                visible: root.state.subtitles.hint !== ""
                width: parent.width
                text: root.state.subtitles.hint
                color: theme.muted
                font.pixelSize: 12
                wrapMode: Text.WordWrap
            }
            Repeater {
                model: root.state.subtitles.rows
                delegate: InspectorCard {
                    required property var modelData
                    width: parent.width
                    title: modelData.name
                    Text { width: parent.width; text: modelData.badge + "  ·  " + modelData.outcome; color: theme[modelData.level] || theme.muted; font.pixelSize: 12; wrapMode: Text.WordWrap }
                    Repeater {
                        model: modelData.notes
                        delegate: Text {
                            required property string modelData
                            width: parent.width
                            text: modelData
                            color: theme.muted
                            font.pixelSize: 11
                            wrapMode: Text.WordWrap
                        }
                    }
                    RowLayout {
                        width: parent.width
                        Text { text: qsTr("Language"); color: theme.muted; font.pixelSize: 11 }
                        InspectorTextField {
                            Layout.preferredWidth: 90
                            text: modelData.language
                            placeholder: modelData.detected || "—"
                            enabled: root.state.enabled
                            onAccepted: review.changeSubtitle(modelData.index, "language", value)
                        }
                        InspectorSwitch {
                            objectName: "subtitleCaptionsSwitch"
                            label: qsTr("CC/SDH")
                            checked: modelData.captions
                            enabled: root.state.enabled
                            onToggled: review.changeSubtitle(modelData.index, "captions", String(checked))
                        }
                        InspectorSwitch {
                            objectName: "subtitleForcedSwitch"
                            label: qsTr("Forced")
                            checked: modelData.forced
                            enabled: root.state.enabled
                            onToggled: review.changeSubtitle(modelData.index, "forced", String(checked))
                        }
                        InspectorButton {
                            visible: modelData.manual
                            label: qsTr("Use the name")
                            enabled: root.state.enabled
                            onClicked: review.changeSubtitle(modelData.index, "reset", "")
                        }
                    }
                }
            }
        }
    }
}
