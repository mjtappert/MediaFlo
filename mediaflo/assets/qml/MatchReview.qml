import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Choose matches: the files on the left, the results for the selected one in the middle, and the chosen result's
// details on the right. Python keeps every choice; this page shows `dialog.state` and reports clicks.
DialogPage {
    id: page
    objectName: "matchReview"
    title: words.title
    summary: words.summary

    function accept() {
        if (dialog.state.okEnabled)
            dialog.accept_dialog()
    }
    function sync() {
        files.currentIndex = dialog.state.currentRow
        resultsList.currentIndex = dialog.state.currentResult
    }
    Keys.onReturnPressed: accept()
    Keys.onEnterPressed: accept()
    Component.onCompleted: sync()
    Connections {
        target: dialog
        function onChanged() { page.sync() }
    }

    component SectionTitle: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        color: theme.text
        font.pixelSize: 16
        font.weight: Font.DemiBold
        elide: Text.ElideRight
    }

    RowLayout {
        id: columns
        anchors.fill: parent
        spacing: 14
        readonly property real shared: width - 300 - 2 * spacing

        ColumnLayout {
            Layout.preferredWidth: Math.round(Math.max(260, columns.shared * 0.42))
            Layout.minimumWidth: Layout.preferredWidth
            Layout.maximumWidth: Layout.preferredWidth
            Layout.fillHeight: true
            spacing: 8
            SectionTitle { objectName: "matchFilesTitle"; text: dialog.state.filesTitle }
            FocusScope {
                focus: true
                Layout.fillWidth: true
                Layout.fillHeight: true
                Rectangle {
                    anchors.fill: parent
                    radius: 12 * theme.corner
                    color: theme.sunken
                    border.color: files.activeFocus ? theme.accent : theme.border
                }
                ListView {
                    id: files
                    objectName: "matchFiles"
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true
                    focus: true
                    activeFocusOnTab: true
                    spacing: 2
                    model: fileRows
                    currentIndex: -1
                    keyNavigationEnabled: false
                    boundsBehavior: Flickable.StopAtBounds
                    highlightMoveDuration: 160
                    ScrollBar.vertical: MediaScrollBar { id: filesBar }
                    Keys.onUpPressed: if (currentIndex > 0) dialog.select_file(currentIndex - 1)
                    Keys.onDownPressed: if (currentIndex < count - 1) dialog.select_file(currentIndex + 1)
                    FastWheel { flickable: files }
                    highlight: Rectangle {
                        radius: 10 * theme.corner
                        color: theme.selected
                        border.width: 2
                        border.color: theme.accent
                    }
                    delegate: Item {
                        id: fileRow
                        required property int index
                        required property string name
                        required property string detail
                        required property string level
                        required property string pill
                        required property string tip
                        readonly property bool current: ListView.isCurrentItem
                        width: files.width - (filesBar.visible ? filesBar.width + 4 : 0)
                        height: 58
                        Rectangle {
                            anchors.fill: parent
                            radius: 10 * theme.corner
                            color: fileMouse.containsMouse && !fileRow.current ? theme.raised : "transparent"
                        }
                        Column {
                            anchors { left: parent.left; leftMargin: 12; right: filePill.left; rightMargin: 10; verticalCenter: parent.verticalCenter }
                            spacing: 3
                            Text {
                                width: parent.width
                                text: fileRow.name
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                                font.weight: Font.DemiBold
                                elide: Text.ElideMiddle
                            }
                            Text {
                                width: parent.width
                                text: fileRow.detail
                                textFormat: Text.PlainText
                                color: theme.muted
                                font.pixelSize: 12
                                elide: Text.ElideRight
                            }
                        }
                        MatchReviewPill {
                            id: filePill
                            anchors { right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
                            label: fileRow.pill
                            level: fileRow.level
                        }
                        MouseArea {
                            id: fileMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: { files.forceActiveFocus(); dialog.select_file(fileRow.index) }
                        }
                        ToolTip.visible: fileMouse.containsMouse && fileRow.tip !== ""
                        ToolTip.text: fileRow.tip
                        ToolTip.delay: 600
                    }
                }
            }
        }

        ColumnLayout {
            Layout.preferredWidth: columns.shared - Math.round(Math.max(260, columns.shared * 0.42))
            Layout.minimumWidth: Layout.preferredWidth
            Layout.maximumWidth: Layout.preferredWidth
            Layout.fillHeight: true
            spacing: 8
            SectionTitle { objectName: "matchResultsTitle"; text: dialog.state.resultsTitle }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 34
                    radius: 8 * theme.corner
                    color: theme.window
                    border.color: searchInput.activeFocus ? theme.accent : theme.border
                    TextInput {
                        id: searchInput
                        objectName: "matchSearch"
                        anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                        color: theme.text
                        font.pixelSize: 13
                        verticalAlignment: TextInput.AlignVCenter
                        selectByMouse: true
                        clip: true
                        activeFocusOnTab: true
                        Accessible.name: words.searchPlaceholder
                        onAccepted: dialog.search_title(text)
                    }
                    Text {
                        anchors { left: parent.left; leftMargin: 10; right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
                        visible: searchInput.text === "" && !searchInput.activeFocus
                        text: words.searchPlaceholder
                        color: theme.muted
                        font.pixelSize: 13
                        elide: Text.ElideRight
                    }
                }
                DialogButton {
                    objectName: "matchSearchButton"
                    text: words.search
                    enabled: !dialog.state.searching
                    onClicked: dialog.search_title(searchInput.text)
                }
            }
            MatchReviewResults {
                id: resultsList
                objectName: "matchCandidates"
                Layout.fillWidth: true
                Layout.fillHeight: true
                onPicked: index => dialog.choose(index)
                onActivated: index => {
                    dialog.choose(index)
                    if (dialog.state.okEnabled)
                        dialog.accept_dialog()
                }
            }
        }

        ColumnLayout {
            Layout.preferredWidth: 300
            Layout.minimumWidth: 300
            Layout.maximumWidth: 300
            Layout.fillHeight: true
            spacing: 8
            SectionTitle { text: words.selected }
            InspectorBanner {
                objectName: "matchBanner"
                Layout.fillWidth: true
                visible: dialog.state.bannerHeadline !== ""
                level: dialog.state.bannerLevel || "muted"
                headline: dialog.state.bannerHeadline
                details: dialog.state.bannerDetails
            }
            DialogButton {
                objectName: "matchSameShow"
                Layout.fillWidth: true
                visible: (dialog.state.sameShowCount || 0) > 0
                text: dialog.state.sameShowText || ""
                tip: words.sameShowTip
                onClicked: dialog.use_for_same_show()
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 14 * theme.corner
                color: theme.panel
                border.color: theme.border

                ColumnLayout {
                    anchors { fill: parent; margins: 14 }
                    spacing: 10
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        Rectangle {
                            Layout.preferredWidth: 100
                            Layout.preferredHeight: 150
                            Layout.alignment: Qt.AlignTop
                            radius: 8 * theme.corner
                            color: theme.raised
                            clip: true
                            Text {
                                anchors { fill: parent; margins: 6 }
                                visible: detailPoster.status !== Image.Ready
                                text: dialog.state.posterText
                                color: theme.muted
                                font.pixelSize: 12
                                wrapMode: Text.WordWrap
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            Image {
                                id: detailPoster
                                objectName: "matchPoster"
                                anchors.fill: parent
                                source: dialog.state.poster
                                fillMode: Image.PreserveAspectCrop
                                asynchronous: true
                                cache: false
                                smooth: true
                                mipmap: true
                                visible: status === Image.Ready
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignTop
                            spacing: 6
                            Text {
                                objectName: "matchDetailTitle"
                                Layout.fillWidth: true
                                text: dialog.state.detailTitle
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 16
                                font.weight: Font.DemiBold
                                wrapMode: Text.WordWrap
                                maximumLineCount: 4
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: text !== ""
                                text: dialog.state.detailMeta
                                textFormat: Text.PlainText
                                color: theme.muted
                                font.pixelSize: 12
                                wrapMode: Text.WordWrap
                            }
                            Column {
                                Layout.fillWidth: true
                                visible: dialog.state.sourceName !== ""
                                spacing: 4
                                Text {
                                    text: words.dataFrom
                                    color: theme.muted
                                    font.pixelSize: 12
                                }
                                Item {
                                    id: logo
                                    readonly property string url: theme.dark ? dialog.state.logoDark : dialog.state.logoLight
                                    width: url !== "" ? logoImage.width : logoName.implicitWidth
                                    height: Math.max(16, logoName.implicitHeight)
                                    Image {
                                        id: logoImage
                                        anchors.verticalCenter: parent.verticalCenter
                                        visible: logo.url !== ""
                                        source: logo.url
                                        height: 14
                                        width: implicitHeight > 0 ? implicitWidth * height / implicitHeight : 0
                                        sourceSize.height: 28
                                        fillMode: Image.PreserveAspectFit
                                        smooth: true
                                        mipmap: true
                                    }
                                    Text {
                                        id: logoName
                                        anchors.verticalCenter: parent.verticalCenter
                                        visible: logo.url === ""
                                        text: dialog.state.sourceName
                                        color: theme.accent
                                        font.pixelSize: 12
                                        font.underline: true
                                    }
                                    MouseArea {
                                        id: logoMouse
                                        anchors.fill: parent
                                        hoverEnabled: true
                                        cursorShape: Qt.PointingHandCursor
                                        onClicked: if (dialog.state.sourceUrl !== "") Qt.openUrlExternally(dialog.state.sourceUrl)
                                    }
                                    Accessible.name: dialog.state.sourceName
                                    ToolTip.visible: logoMouse.containsMouse
                                    ToolTip.text: dialog.state.sourceTip
                                    ToolTip.delay: 500
                                }
                            }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: dialog.state.orderVisible
                        spacing: 4
                        Text {
                            text: words.episodeOrder
                            color: theme.muted
                            font.pixelSize: 12
                        }
                        InspectorSelect {
                            objectName: "matchOrder"
                            Layout.fillWidth: true
                            enabled: dialog.state.orderEnabled
                            opacity: enabled ? 1 : 0.6
                            options: dialog.state.orderOptions
                            selected: dialog.state.orderSelected
                            Accessible.name: words.episodeOrder
                            onChosen: value => dialog.order_picked(parseInt(value))
                        }
                    }
                    Text {
                        objectName: "matchOrderNote"
                        Layout.fillWidth: true
                        visible: dialog.state.orderVisible && text !== ""
                        text: dialog.state.orderNote
                        textFormat: Text.PlainText
                        color: theme.orange
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                    Flickable {
                        id: overview
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumHeight: 40
                        clip: true
                        contentWidth: width
                        contentHeight: overviewText.implicitHeight
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: MediaScrollBar { id: overviewBar }
                        FastWheel { flickable: overview }
                        Text {
                            id: overviewText
                            objectName: "matchOverview"
                            width: overview.width - (overviewBar.visible ? overviewBar.width + 4 : 0)
                            text: dialog.state.overview
                            textFormat: Text.PlainText
                            color: theme.muted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                        }
                    }
                }
            }
        }
    }

    footerStart: [
        DialogButton {
            objectName: "matchTop"
            text: words.top
            tip: words.topTip
            onClicked: dialog.use_top_suggestions()
        },
        DialogButton {
            objectName: "matchLeaveAll"
            text: words.leaveAll
            onClicked: dialog.leave_all_unchanged()
        },
        Row {
            spacing: 8
            height: 36
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: words.kind
                color: theme.muted
                font.pixelSize: 12
            }
            InspectorSelect {
                objectName: "matchKind"
                width: 190
                options: kinds
                selected: dialog.state.kind
                Accessible.name: words.kind
                onChosen: value => dialog.set_kind(value)
                // An outline, since the footer has the same colour as the box.
                Rectangle {
                    anchors.fill: parent
                    radius: 8 * theme.corner
                    color: "transparent"
                    border.color: theme.border
                }
                HoverHandler { id: kindHover }
                ToolTip.visible: kindHover.hovered
                ToolTip.text: words.kindTip
                ToolTip.delay: 600
            }
        }
    ]
    footer: [
        DialogButton {
            objectName: "matchCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "matchAccept"
            text: dialog.state.okText
            primary: true
            enabled: dialog.state.okEnabled
            onClicked: dialog.accept_dialog()
        }
    ]
}
