import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

// One file on the File list, before applying, as MediaFlo Remote on a phone shows it, laid out for a window: the
// poster, what the file is, and Apply on the left, and its parts as cards that fold to a line on the right.
Rectangle {
    id: filePage
    property var ui: ({})
    objectName: "remoteFilePage"
    readonly property var file: filePage.ui.file
    readonly property var d: file.details || ({})
    readonly property var sums: file.summaries || ({})
    readonly property bool editable: d.editable !== false
    readonly property bool wide: width >= 820
    property bool searchOpen: false
    property bool allFields: false
    property var open: ({ match: true, changes: true })
    property string kind: "movie"
    property int season: 0
    property int episode: 0
    // Which cards are open is remembered between files and sessions.
    function toggle(name) { var next = Object.assign({}, open); next[name] = !open[name]; open = next; remote.saveFileCards(JSON.stringify(next)) }
    function remembered() { try { return JSON.parse(remote.fileCards()) } catch (e) { return { match: true, changes: true } } }
    // In a wide window the file sits beside the list rather than over it, unless that is turned off.
    readonly property bool split: parent !== null && parent.width >= 1200 && filePage.ui.splitView !== false
    anchors.top: parent.top
    anchors.bottom: parent.bottom
    anchors.right: parent.right
    width: split ? Math.max(640, parent.width * 0.56) : parent.width
    Rectangle {
        visible: filePage.split
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: 1
        color: theme.border
        z: 5
    }
    visible: file.open
    color: theme.window
    onVisibleChanged: { searchOpen = false; allFields = false; open = remembered() }
    onDChanged: if (!searchOpen && d.kind !== undefined) {
        kind = d.kind === "tv" ? "tv" : "movie"
        season = d.season || 0
        episode = d.episode || 0
        queryField.text = d.query || ""
    }
    MouseArea { anchors.fill: parent; onClicked: {} }

    // A poster from its public address, at poster shape; a plain tile until it loads.
    component Poster: Rectangle {
        property string url: ""
        implicitWidth: 92
        implicitHeight: width * 1.5
        radius: 8 * theme.corner
        color: theme.sunken
        border.color: theme.border
        clip: true
        Image {
            id: posterImage
            anchors.fill: parent
            anchors.margins: 1
            source: parent.url
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
        }
        Glyph { anchors.centerIn: parent; visible: posterImage.status !== Image.Ready; iconName: "video"; ink: theme.muted }
        // A click shows it large.
        MouseArea {
            anchors.fill: parent
            enabled: posterImage.status === Image.Ready
            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: { posterView.url = parent.url; posterView.open() }
        }
    }

    Popup {
        id: posterView
        objectName: "remoteFilePosterView"
        property string url: ""
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        padding: 0
        width: Math.min(parent ? parent.width - 80 : 480, (parent ? parent.height - 80 : 720) / 1.5)
        height: width * 1.5
        background: Rectangle { radius: 10 * theme.corner; color: theme.sunken; border.color: theme.border }
        Image { anchors.fill: parent; anchors.margins: 1; source: posterView.url; fillMode: Image.PreserveAspectFit; asynchronous: true }
        MouseArea { anchors.fill: parent; onClicked: posterView.close() }
    }

    // A card that folds to its title and a one-line summary, and opens to its content when its title is clicked.
    component FoldCard: Rectangle {
        id: fold
        property string title: ""
        property string summary: ""
        property string dot: ""
        property bool open: false
        signal toggled()
        default property alias content: foldBody.data
        Layout.fillWidth: true
        implicitHeight: foldColumn.implicitHeight
        radius: 14 * theme.corner
        color: theme.panel
        border.color: theme.border
        ColumnLayout {
            id: foldColumn
            anchors { left: parent.left; right: parent.right; top: parent.top }
            spacing: 0
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: foldHead.implicitHeight + 26
                radius: fold.radius
                color: foldMouse.containsMouse ? theme.raised : "transparent"
                RowLayout {
                    id: foldHead
                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 15; rightMargin: 14 }
                    spacing: 10
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text { Layout.fillWidth: true; text: fold.title; color: theme.text; font.pixelSize: 15; font.weight: Font.DemiBold; Accessible.role: Accessible.Heading }
                        Text { Layout.fillWidth: true; visible: text !== ""; text: fold.summary; color: theme.muted; font.pixelSize: 12; elide: Text.ElideRight; textFormat: Text.PlainText }
                    }
                    StatusDot { visible: fold.dot !== ""; level: fold.dot || "muted" }
                    Text { text: fold.open ? "⌃" : "⌄"; color: theme.muted; font.pixelSize: 14 }
                }
                MouseArea {
                    id: foldMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: fold.toggled()
                }
                Accessible.role: Accessible.Button
                Accessible.name: fold.title + (fold.summary ? ", " + fold.summary : "")
            }
            ColumnLayout {
                id: foldBody
                Layout.fillWidth: true
                Layout.leftMargin: 15
                Layout.rightMargin: 15
                Layout.bottomMargin: 15
                visible: fold.open
                spacing: 10
            }
        }
    }

    // What the file is: its poster, title, status, and the name it is given.
    component FileSummary: ColumnLayout {
        spacing: 6
        Text {
            objectName: "remoteFileName"
            Layout.fillWidth: true
            text: (filePage.d.card || {}).title || filePage.d.newName || ""
            textFormat: Text.PlainText
            color: theme.text
            font.pixelSize: 17
            font.weight: Font.DemiBold
            wrapMode: Text.Wrap
        }
        Text { Layout.fillWidth: true; visible: text !== ""; text: (filePage.d.card || {}).meta || ""; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            StatusPill { label: filePage.d.status || ""; level: filePage.d.level || "muted"; visible: (filePage.d.status || "") !== "" }
            Text {
                visible: filePage.d.matched === true && (filePage.d.score || 0) > 0
                text: [filePage.d.source || "", words.score + " " + (filePage.d.score || 0)].filter(Boolean).join(" · ")
                color: theme.muted
                font.pixelSize: 12
                height: 22
                verticalAlignment: Text.AlignVCenter
            }
        }
        Text { Layout.fillWidth: true; Layout.topMargin: 4; text: filePage.d.newName || ""; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 12; wrapMode: Text.WrapAnywhere }
        // What applying does, in one line (MediaFlo 1.19.0 on the other computer).
        Text {
            objectName: "remoteFileDiff"
            Layout.fillWidth: true
            Layout.topMargin: 4
            visible: text !== ""
            text: filePage.sums.diff || ""
            textFormat: Text.PlainText
            color: theme.accent
            font.pixelSize: 12
            font.weight: Font.DemiBold
            wrapMode: Text.WordWrap
        }
        Text {
            Layout.fillWidth: true
            visible: (filePage.d.name || "") !== (filePage.d.newName || "")
            text: filePage.d.name || ""
            textFormat: Text.PlainText
            color: theme.muted
            font.pixelSize: 11
            wrapMode: Text.WrapAnywhere
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            DialogButton { objectName: "remoteFileBack"; iconName: "undo"; text: filePage.split ? words.close : words.back; onClicked: remote.closeFile() }
            Item { Layout.fillWidth: true }
            FormSwitch {
                objectName: "remoteFileSplit"
                visible: filePage.parent !== null && filePage.parent.width >= 1200
                text: words.sideBySide
                checked: filePage.ui.splitView !== false
                onToggled: remote.setSplitView(checked)
            }
            DialogButton {
                objectName: "remoteFileApply"
                visible: !filePage.wide
                primary: true
                iconName: "check"
                text: words.applyThis
                enabled: filePage.editable && !filePage.ui.busy && (filePage.d.problem || "") === "" && filePage.d.id !== undefined
                onClicked: remote.applyFile()
            }
        }
        InspectorBanner {
            Layout.fillWidth: true
            visible: filePage.ui.note !== ""
            level: filePage.ui.noteLevel
            headline: filePage.ui.note
        }
        EmptyState {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: filePage.d.id === undefined
            busy: filePage.file.loading
            iconName: "file"
            title: filePage.file.loading ? words.loading : filePage.file.problem
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: filePage.d.id !== undefined
            spacing: 18

            // On a wide window, what the file is stays in view beside its cards.
            ColumnLayout {
                Layout.preferredWidth: 230
                Layout.maximumWidth: 230
                Layout.alignment: Qt.AlignTop
                visible: filePage.wide
                spacing: 12
                Poster { objectName: "remoteFilePoster"; Layout.preferredWidth: 230; Layout.preferredHeight: 345; url: filePage.d.poster || ""; visible: !filePage.d.sidecar }
                FileSummary { Layout.fillWidth: true }
                DialogButton {
                    objectName: "remoteFileApplyWide"
                    Layout.fillWidth: true
                    primary: true
                    iconName: "check"
                    text: words.applyThis
                    enabled: filePage.editable && !filePage.ui.busy && (filePage.d.problem || "") === "" && filePage.d.id !== undefined
                    onClicked: remote.applyFile()
                }
            }

            Flickable {
                id: fileScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: fileColumn.implicitHeight + 8
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: MediaScrollBar { id: fileBar }
                FastWheel { flickable: fileScroll }

                ColumnLayout {
                    id: fileColumn
                    width: fileScroll.width - fileBar.implicitWidth - 6
                    spacing: 10

                    // On a narrow window, what the file is comes first, as on the phone.
                    RowLayout {
                        Layout.fillWidth: true
                        visible: !filePage.wide
                        spacing: 14
                        Poster { Layout.preferredWidth: 92; Layout.preferredHeight: 138; Layout.alignment: Qt.AlignTop; url: filePage.d.poster || ""; visible: !filePage.d.sidecar }
                        FileSummary { Layout.fillWidth: true; Layout.alignment: Qt.AlignTop }
                    }

                    // The match, and searching again.
                    FoldCard {
                        objectName: "remoteFileMatch"
                        visible: !filePage.d.sidecar
                        title: words.matchSection
                        summary: filePage.sums.match || ""
                        dot: (filePage.d.banner || {}).level || "muted"
                        open: filePage.open.match === true
                        onToggled: filePage.toggle("match")
                        Text { Layout.fillWidth: true; visible: text !== ""; text: (filePage.d.banner || {}).details || ""; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                        Text { Layout.fillWidth: true; visible: text !== ""; text: (filePage.d.card || {}).overview || ""; color: theme.text; font.pixelSize: 13; lineHeight: 1.3; wrapMode: Text.Wrap; textFormat: Text.PlainText }
                        Text { Layout.fillWidth: true; visible: text !== ""; text: filePage.d.episodeOrder ? qsTr("Episode order: %1").arg(filePage.d.episodeOrder) : ""; color: theme.muted; font.pixelSize: 12 }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            DialogButton {
                                objectName: "remoteFileSearchAgain"
                                Layout.fillWidth: true
                                iconName: "search"
                                text: words.searchAgain + (filePage.searchOpen ? "" : " ▾")
                                tip: words.searchTip
                                enabled: filePage.editable
                                onClicked: filePage.searchOpen = !filePage.searchOpen
                            }
                            DialogButton {
                                Layout.fillWidth: true
                                visible: (filePage.d.link || "") !== ""
                                iconName: "export"
                                text: qsTr("Open on %1").arg(filePage.d.source || "")
                                onClicked: Qt.openUrlExternally(filePage.d.link)
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: filePage.searchOpen
                            spacing: 8
                            Text { text: words.searchFor; color: theme.muted; font.pixelSize: 12; font.weight: Font.DemiBold }
                            InspectorTextField {
                                id: queryField
                                objectName: "remoteFileQuery"
                                Layout.fillWidth: true
                                accessibleName: words.searchFor
                                onSubmitted: value => remote.fileSearch(value, filePage.kind, filePage.season, filePage.episode)
                            }
                            RowLayout {
                                spacing: 8
                                DialogButton { chip: true; text: words.movie; checked: filePage.kind === "movie"; onClicked: filePage.kind = "movie" }
                                DialogButton { chip: true; text: words.tv; checked: filePage.kind === "tv"; onClicked: filePage.kind = "tv" }
                            }
                            RowLayout {
                                visible: filePage.kind === "tv"
                                spacing: 16
                                InspectorNumber { label: words.season; minimum: 0; maximum: 9999; value: filePage.season; onAccepted: value => filePage.season = value }
                                InspectorNumber { label: words.episode; minimum: 0; maximum: 9999; value: filePage.episode; onAccepted: value => filePage.episode = value }
                            }
                            DialogButton {
                                objectName: "remoteFileSearch"
                                Layout.fillWidth: true
                                primary: true
                                iconName: "search"
                                text: words.search
                                enabled: !((filePage.d.search || {}).running)
                                onClicked: remote.fileSearch(queryField.text, filePage.kind, filePage.season, filePage.episode)
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            readonly property var search: filePage.d.search || ({})
                            visible: search.running === true || (search.results || []).length > 0 || (search.error || "") !== ""
                            spacing: 6
                            Text { text: words.results; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold }
                            MediaProgressBar { Layout.fillWidth: true; visible: parent.search.running === true; indeterminate: true }
                            InspectorBanner {
                                Layout.fillWidth: true
                                visible: parent.search.running !== true && (parent.search.error || "") !== ""
                                level: "orange"
                                headline: parent.search.error || ""
                            }
                            ListPanel {
                                Layout.fillWidth: true
                                implicitHeight: resultsColumn.implicitHeight + 12
                                visible: (parent.search.results || []).length > 0
                                ColumnLayout {
                                    id: resultsColumn
                                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 6 }
                                    spacing: 2
                                    Repeater {
                                        model: (filePage.d.search || {}).results || []
                                        RowLayout {
                                            required property var modelData
                                            objectName: "remoteFileResult"
                                            Layout.fillWidth: true
                                            spacing: 10
                                            Poster { Layout.preferredWidth: 46; Layout.preferredHeight: 69; Layout.margins: 6; Layout.alignment: Qt.AlignTop; url: modelData.poster || "" }
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                Layout.topMargin: 6
                                                Layout.bottomMargin: 6
                                                Layout.alignment: Qt.AlignTop
                                                spacing: 2
                                                Text { Layout.fillWidth: true; text: [modelData.title, modelData.year].filter(Boolean).join(" · "); color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
                                                Text { Layout.fillWidth: true; text: [modelData.source, modelData.episode, modelData.score ? words.score + " " + modelData.score : ""].filter(Boolean).join(" · "); color: theme.muted; font.pixelSize: 12 }
                                                Text { Layout.fillWidth: true; visible: text !== ""; text: modelData.overview || ""; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight }
                                            }
                                            DialogButton { Layout.alignment: Qt.AlignTop; Layout.topMargin: 6; Layout.rightMargin: 6; text: words.use; enabled: filePage.editable && !filePage.ui.busy; onClicked: remote.fileChoose(modelData.index) }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // What applying will change.
                    FoldCard {
                        objectName: "remoteFileChanges"
                        title: words.changesSection
                        summary: filePage.sums.changes || ""
                        dot: (filePage.d.problem || "") !== "" ? "red" : ""
                        open: filePage.open.changes === true
                        onToggled: filePage.toggle("changes")
                        InspectorBanner { Layout.fillWidth: true; visible: (filePage.d.problem || "") !== ""; level: "red"; headline: filePage.d.problem || "" }
                        Repeater {
                            model: filePage.d.steps || []
                            RowLayout {
                                required property var modelData
                                Layout.fillWidth: true
                                spacing: 10
                                StatusDot { Layout.alignment: Qt.AlignTop; Layout.topMargin: 5; level: modelData.level || "info" }
                                Text { Layout.fillWidth: true; text: modelData.text; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; lineHeight: 1.25; wrapMode: Text.Wrap }
                            }
                        }
                    }

                    // The new name.
                    FoldCard {
                        objectName: "remoteFileNameCard"
                        title: words.nameSection
                        summary: filePage.sums.name || ""
                        open: filePage.open.name === true
                        onToggled: filePage.toggle("name")
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            InspectorTextField {
                                id: newNameField
                                objectName: "remoteFileNewName"
                                Layout.fillWidth: true
                                enabled: filePage.editable
                                text: filePage.d.newName || ""
                                accessibleName: words.nameSection
                                onSubmitted: value => { if (value.trim() !== filePage.d.newName) remote.fileRename(value.trim()) }
                            }
                            DialogButton {
                                iconName: "rename"
                                text: words.saveName
                                enabled: filePage.editable
                                onClicked: { if (newNameField.text.trim() !== filePage.d.newName) remote.fileRename(newNameField.text.trim()) }
                            }
                        }
                        Text { Layout.fillWidth: true; visible: text !== ""; text: filePage.d.target || ""; color: theme.muted; font.pixelSize: 11; wrapMode: Text.WrapAnywhere }
                    }

                    // Metadata, as a table of what changes, with what the file has now under a value it replaces.
                    FoldCard {
                        id: metadataCard
                        objectName: "remoteFileMetadata"
                        readonly property var fields: filePage.d.fields || []
                        readonly property var changed: fields.filter(field => field.changed)
                        visible: !filePage.d.sidecar && fields.length > 0
                        title: words.metadataSection
                        summary: filePage.sums.metadata || ""
                        open: filePage.open.metadata === true
                        onToggled: filePage.toggle("metadata")
                        Repeater {
                            model: filePage.allFields || metadataCard.changed.length === 0 ? metadataCard.fields : metadataCard.changed
                            ColumnLayout {
                                id: fieldRow
                                required property var modelData
                                required property int index
                                property bool expanded: false
                                objectName: "remoteFileField"
                                Layout.fillWidth: true
                                spacing: 0
                                Rectangle { Layout.fillWidth: true; visible: index > 0; implicitHeight: 1; color: theme.border; opacity: 0.6 }
                                RowLayout {
                                    Layout.fillWidth: true
                                    Layout.topMargin: 8
                                    Layout.bottomMargin: 8
                                    spacing: 10
                                    Text {
                                        Layout.preferredWidth: 130
                                        Layout.alignment: Qt.AlignTop
                                        text: modelData.label
                                        color: theme.muted
                                        font.pixelSize: 12
                                        font.weight: Font.DemiBold
                                        wrapMode: Text.Wrap
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 3
                                        Text {
                                            Layout.fillWidth: true
                                            text: modelData.value !== "" ? modelData.value : modelData.existing
                                            textFormat: Text.PlainText
                                            color: modelData.changed ? theme.text : theme.muted
                                            font.pixelSize: 13
                                            wrapMode: Text.Wrap
                                            maximumLineCount: fieldRow.expanded ? 1000 : 2
                                            elide: Text.ElideRight
                                        }
                                        Text {
                                            Layout.fillWidth: true
                                            visible: modelData.changed && (modelData.existing || "") !== "" && modelData.existing !== modelData.value
                                            text: words.replaces + ": " + (modelData.existing || "")
                                            textFormat: Text.PlainText
                                            color: theme.muted
                                            font.pixelSize: 11
                                            wrapMode: Text.Wrap
                                            maximumLineCount: fieldRow.expanded ? 1000 : 1
                                            elide: Text.ElideRight
                                        }
                                    }
                                    StatusDot { Layout.alignment: Qt.AlignTop; Layout.topMargin: 5; visible: modelData.changed === true; level: "accent" }
                                    Text { Layout.alignment: Qt.AlignTop; visible: modelData.locked === true; text: words.kept; color: theme.muted; font.pixelSize: 11 }
                                }
                                TapHandler { onTapped: fieldRow.expanded = !fieldRow.expanded }
                            }
                        }
                        DialogButton {
                            visible: metadataCard.changed.length > 0 && metadataCard.changed.length < metadataCard.fields.length
                            text: filePage.allFields ? words.showChanges : words.showAllFields + " (" + metadataCard.fields.length + ")"
                            onClicked: filePage.allFields = !filePage.allFields
                        }
                    }

                    // Artwork, at its own shape.
                    FoldCard {
                        id: artworkCard
                        objectName: "remoteFileArtwork"
                        readonly property var art: filePage.d.artwork || ({})
                        readonly property var found: filePage.d.artworkOptions || ({})
                        readonly property var frame: filePage.d.frame || ({})
                        readonly property string chosen: art.locked ? "keep" : (art.choice || "auto")
                        readonly property var options: found.options || []
                        readonly property real ratio: options.length > 0 && options[0].width > 0 && options[0].height > 0
                                                      ? options[0].width / options[0].height : (filePage.d.kind === "tv" ? 16 / 9 : 2 / 3)
                        visible: !filePage.d.sidecar
                        title: words.artworkSection
                        summary: filePage.sums.artwork || ""
                        open: filePage.open.artwork === true
                        onToggled: filePage.toggle("artwork")
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 16
                            Rectangle {
                                Layout.alignment: Qt.AlignTop
                                Layout.preferredWidth: artImage.status === Image.Ready ? artImage.paintedWidth + 2 : 140
                                Layout.preferredHeight: artImage.status === Image.Ready ? artImage.paintedHeight + 2 : 140
                                radius: 8 * theme.corner
                                color: theme.sunken
                                border.color: theme.border
                                clip: true
                                Image {
                                    id: artImage
                                    objectName: "remoteFileArtworkImage"
                                    anchors.centerIn: parent
                                    width: Math.min(360, implicitWidth * 220 / Math.max(1, implicitHeight))
                                    height: 220
                                    source: artworkCard.art.image || ""
                                    fillMode: Image.PreserveAspectFit
                                    asynchronous: true
                                }
                                Glyph { anchors.centerIn: parent; visible: !(artworkCard.art.image); iconName: "image"; ink: theme.muted }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.alignment: Qt.AlignTop
                                spacing: 6
                                Repeater {
                                    model: [
                                        { value: "auto", label: words.artworkMatch, shown: !!(artworkCard.art.hasNew) || artworkCard.art.choice === "auto" },
                                        { value: "custom", label: words.artworkChosen, shown: artworkCard.art.choice === "custom" },
                                        { value: "keep", label: words.artworkOwn, shown: !!(artworkCard.art.hasExisting) },
                                        { value: "remove", label: words.artworkNone, shown: true }
                                    ].filter(option => option.shown)
                                    DialogButton {
                                        required property var modelData
                                        chip: true
                                        text: modelData.label
                                        checked: modelData.value === artworkCard.chosen
                                        enabled: filePage.editable
                                        onClicked: remote.fileArtwork(modelData.value)
                                    }
                                }
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            DialogButton {
                                objectName: "remoteFileOtherArtwork"
                                iconName: "image"
                                text: words.otherArtwork
                                enabled: filePage.editable && filePage.d.matched === true && artworkCard.found.running !== true && !filePage.ui.busy
                                onClicked: remote.fileArtworkOptions()
                            }
                            DialogButton {
                                objectName: "remoteFileGrabFrame"
                                visible: artworkCard.frame.available === true
                                iconName: "camera"
                                text: words.grabFrame
                                tip: words.grabFrameTip
                                enabled: filePage.editable && artworkCard.frame.running !== true && !artworkCard.art.locked
                                onClicked: remote.openFrame()
                            }
                            Item { Layout.fillWidth: true }
                        }
                        Text { visible: artworkCard.frame.running === true; text: words.takingFrame; color: theme.muted; font.pixelSize: 12 }
                        MediaProgressBar { Layout.fillWidth: true; visible: artworkCard.found.running === true || artworkCard.frame.running === true; indeterminate: true }
                        InspectorBanner {
                            Layout.fillWidth: true
                            visible: (artworkCard.found.running !== true && (artworkCard.found.error || "") !== "") || (artworkCard.frame.error || "") !== ""
                            level: "orange"
                            headline: artworkCard.frame.error || artworkCard.found.error || ""
                        }
                        Flow {
                            Layout.fillWidth: true
                            visible: artworkCard.options.length > 0
                            spacing: 8
                            Repeater {
                                model: artworkCard.options
                                Rectangle {
                                    required property var modelData
                                    objectName: "remoteFileArtworkOption"
                                    width: artworkCard.ratio > 1 ? 176 : 104
                                    height: width / artworkCard.ratio
                                    radius: 8 * theme.corner
                                    color: theme.sunken
                                    border.color: optionMouse.containsMouse ? theme.accent : theme.border
                                    clip: true
                                    Image { anchors.fill: parent; anchors.margins: 1; source: modelData.thumbnail || ""; fillMode: Image.PreserveAspectCrop; asynchronous: true }
                                    Text {
                                        anchors.centerIn: parent
                                        visible: !modelData.thumbnail
                                        text: modelData.width + "×" + modelData.height
                                        color: theme.muted
                                        font.pixelSize: 11
                                    }
                                    MouseArea {
                                        id: optionMouse
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        enabled: filePage.editable && !filePage.ui.busy
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: remote.fileArtworkOption(modelData.index)
                                    }
                                    ToolTip.visible: optionMouse.containsMouse
                                    ToolTip.text: [modelData.source, modelData.width + " × " + modelData.height, modelData.language].filter(Boolean).join(" · ")
                                    ToolTip.delay: 500
                                }
                            }
                        }
                    }

                    // Media server artwork saved beside the files, as the Artwork tab's Save switches.
                    FoldCard {
                        objectName: "remoteFileServerArt"
                        visible: (filePage.d.serverArt || []).length > 0
                        title: words.serverArtSection
                        summary: filePage.sums.serverArt || ""
                        open: filePage.open.serverArt === true
                        onToggled: filePage.toggle("serverArt")
                        Text { Layout.fillWidth: true; text: words.serverArtHint; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                        Repeater {
                            model: filePage.d.serverArt || []
                            RowLayout {
                                required property var modelData
                                objectName: "remoteFileServerArtKind"
                                Layout.fillWidth: true
                                spacing: 12
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 1
                                    Text { Layout.fillWidth: true; text: modelData.name; color: theme.text; font.pixelSize: 13 }
                                    Text {
                                        Layout.fillWidth: true
                                        text: [modelData.where, modelData.servers].filter(Boolean).join(" · ")
                                        color: theme.muted
                                        font.pixelSize: 11
                                        elide: Text.ElideMiddle
                                    }
                                }
                                InspectorSwitch {
                                    checked: modelData.on === true
                                    enabled: filePage.editable && !filePage.ui.busy
                                    onToggled: checked => remote.fileServerArt(modelData.key, checked)
                                    HoverHandler { id: artHover }
                                    ToolTip.visible: artHover.hovered && modelData.purpose !== ""
                                    ToolTip.text: modelData.purpose || ""
                                    ToolTip.delay: 500
                                }
                            }
                        }
                    }

                    // Subtitles.
                    FoldCard {
                        objectName: "remoteFileSubtitles"
                        visible: !filePage.d.sidecar
                        title: words.subtitlesSection
                        summary: filePage.sums.subtitles || ""
                        open: filePage.open.subtitles === true
                        onToggled: filePage.toggle("subtitles")
                        Text { Layout.fillWidth: true; visible: (filePage.d.subtitles || []).length === 0; text: words.noSubtitles; color: theme.muted; font.pixelSize: 12 }
                        Repeater {
                            model: filePage.d.subtitles || []
                            ColumnLayout {
                                required property var modelData
                                objectName: "remoteFileSubtitle"
                                Layout.fillWidth: true
                                spacing: 6
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 9
                                    StatusDot { Layout.alignment: Qt.AlignTop; Layout.topMargin: 5; level: modelData.level || "muted" }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 2
                                        Text { Layout.fillWidth: true; text: modelData.newName || modelData.name; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
                                        Text { Layout.fillWidth: true; visible: (modelData.newName || "") !== "" && modelData.newName !== modelData.name; text: modelData.name; color: theme.muted; font.pixelSize: 11; wrapMode: Text.Wrap }
                                        Text { Layout.fillWidth: true; visible: text !== ""; text: modelData.message || ""; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                                        Repeater {
                                            model: modelData.issues || []
                                            Text { required property var modelData; text: "• " + modelData.text; color: theme.muted; font.pixelSize: 11 }
                                        }
                                    }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 14
                                    InspectorTextField {
                                        Layout.preferredWidth: 90
                                        text: modelData.language || ""
                                        placeholder: words.language
                                        accessibleName: words.language
                                        enabled: filePage.editable
                                        onAccepted: value => { if (value.trim().toLowerCase() !== (modelData.language || "")) remote.fileSubtitleLanguage(modelData.path, value.trim().toLowerCase()) }
                                    }
                                    InspectorSwitch { label: words.captions; checked: modelData.captions === true; enabled: filePage.editable; onToggled: checked => remote.fileSubtitleFlag(modelData.path, "captions", checked) }
                                    InspectorSwitch { label: words.forced; checked: modelData.forced === true; enabled: filePage.editable; onToggled: checked => remote.fileSubtitleFlag(modelData.path, "forced", checked) }
                                    Item { Layout.fillWidth: true }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // Grab frame, over the file page: a preview of the moment chosen, taken there at full resolution.
    Rectangle {
        id: frameOverlay
        objectName: "remoteFrame"
        readonly property var frame: filePage.file.frame || ({})
        property int position: 0
        readonly property int maximum: Math.max(0, Math.floor(frame.duration || 0) - 1)
        anchors.fill: parent
        visible: frame.open === true
        color: Qt.rgba(0, 0, 0, 0.45)
        onVisibleChanged: position = 0
        onFrameChanged: if (position === 0 && (frame.seconds || 0) > 0) position = Math.floor(frame.seconds)
        function seek(value) {
            position = Math.max(0, Math.min(maximum, value))
            seekTimer.restart()
        }
        function clock(value) {
            var total = Math.floor(value), hours = Math.floor(total / 3600), minutes = Math.floor(total % 3600 / 60), rest = total % 60
            function two(n) { return (n < 10 ? "0" : "") + n }
            return hours > 0 ? hours + ":" + two(minutes) + ":" + two(rest) : two(minutes) + ":" + two(rest)
        }
        Timer { id: seekTimer; interval: 250; onTriggered: remote.frameSeek(frameOverlay.position) }
        MouseArea { anchors.fill: parent; onClicked: {} }
        Rectangle {
            anchors.centerIn: parent
            width: Math.min(parent.width - 48, 620)
            height: frameColumn.implicitHeight + 36
            color: theme.window
            radius: 14 * theme.corner
            border.color: theme.border
            ColumnLayout {
                id: frameColumn
                anchors { left: parent.left; right: parent.right; top: parent.top; margins: 18 }
                spacing: 12
                Text { Layout.fillWidth: true; text: words.frameTitle; color: theme.text; font.pixelSize: 16; font.weight: Font.DemiBold }
                Text { Layout.fillWidth: true; text: words.frameSummary; color: theme.muted; font.pixelSize: 12; wrapMode: Text.Wrap }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: width * 9 / 16
                    radius: 10 * theme.corner
                    color: theme.sunken
                    border.color: theme.border
                    clip: true
                    Image {
                        id: framePreview
                        objectName: "remoteFramePreview"
                        anchors.fill: parent
                        anchors.margins: 6
                        source: frameOverlay.frame.preview || ""
                        fillMode: Image.PreserveAspectFit
                        cache: false
                    }
                    Text { anchors.centerIn: parent; visible: framePreview.status !== Image.Ready; text: words.frameLoading; color: theme.muted; font.pixelSize: 13 }
                    MediaProgressBar { anchors { left: parent.left; right: parent.right; bottom: parent.bottom } visible: frameOverlay.frame.running === true && framePreview.status === Image.Ready; indeterminate: true }
                }
                InspectorBanner { Layout.fillWidth: true; visible: (frameOverlay.frame.error || "") !== ""; level: "orange"; headline: frameOverlay.frame.error || "" }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    DialogButton { text: words.frameBack; enabled: frameOverlay.maximum > 0; onClicked: frameOverlay.seek(frameOverlay.position - 5) }
                    Slider {
                        id: frameSlider
                        objectName: "remoteFrameSlider"
                        Layout.fillWidth: true
                        from: 0
                        to: Math.max(1, frameOverlay.maximum)
                        enabled: frameOverlay.maximum > 0
                        stepSize: 1
                        value: frameOverlay.position
                        Accessible.name: words.position
                        onMoved: frameOverlay.seek(Math.round(value))
                        background: Rectangle {
                            x: frameSlider.leftPadding
                            y: frameSlider.topPadding + frameSlider.availableHeight / 2 - height / 2
                            implicitWidth: 200
                            implicitHeight: 4
                            width: frameSlider.availableWidth
                            height: implicitHeight
                            radius: 2
                            color: theme.border
                            Rectangle { width: frameSlider.visualPosition * parent.width; height: parent.height; radius: 2 * theme.corner; color: theme.accent }
                        }
                        handle: Rectangle {
                            x: frameSlider.leftPadding + frameSlider.visualPosition * (frameSlider.availableWidth - width)
                            y: frameSlider.topPadding + frameSlider.availableHeight / 2 - height / 2
                            implicitWidth: 18; implicitHeight: 18; radius: theme.corner > 0 ? 9 : 2
                            color: frameSlider.pressed ? theme.accent : theme.raised
                            border.color: frameSlider.activeFocus ? theme.accent : theme.border
                            border.width: frameSlider.activeFocus ? 2 : 1
                        }
                    }
                    DialogButton { text: words.frameForward; enabled: frameOverlay.maximum > 0; onClicked: frameOverlay.seek(frameOverlay.position + 5) }
                    Text {
                        text: (frameOverlay.frame.duration || 0) > 0
                              ? frameOverlay.clock(frameOverlay.position) + " / " + frameOverlay.clock(frameOverlay.frame.duration) : ""
                        color: theme.text
                        font.pixelSize: 13
                        font.features: {"tnum": 1}
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Item { Layout.fillWidth: true }
                    DialogButton { text: words.cancel; onClicked: remote.closeFrame() }
                    DialogButton {
                        objectName: "remoteFrameUse"
                        primary: true
                        iconName: "camera"
                        text: words.useFrame
                        enabled: (frameOverlay.frame.duration || 0) > 0
                        onClicked: remote.useFrame(frameOverlay.position)
                    }
                }
            }
        }
    }
}
