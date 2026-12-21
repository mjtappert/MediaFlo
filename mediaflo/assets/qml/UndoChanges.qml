import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

DialogPage {
    id: page
    objectName: "undoPage"
    title: words.title
    summary: words.summary

    component PaneHeading: Text {
        color: theme.muted
        font.pixelSize: 11
        font.weight: Font.DemiBold
        font.letterSpacing: 0.6
        elide: Text.ElideRight
    }

    SplitView {
        anchors.fill: parent
        orientation: Qt.Horizontal
        handle: Item {
            implicitWidth: 12
            Rectangle {
                anchors.centerIn: parent
                width: 4
                height: 44
                radius: 2
                color: SplitHandle.hovered || SplitHandle.pressed ? theme.muted : theme.border
            }
        }

        Rectangle {
            SplitView.preferredWidth: 440
            SplitView.minimumWidth: 300
            color: theme.sunken
            radius: 10 * theme.corner
            border.color: theme.border

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 1
                spacing: 0
                TextField {
                    id: search
                    objectName: "undoSearch"
                    Layout.fillWidth: true
                    Layout.margins: 8
                    Layout.bottomMargin: 2
                    implicitHeight: 34
                    leftPadding: 10
                    rightPadding: clearSearch.visible ? clearSearch.width + 6 : 10
                    placeholderText: words.search
                    placeholderTextColor: theme.muted
                    color: theme.text
                    selectionColor: theme.accent
                    selectedTextColor: theme.accentText
                    font.pixelSize: 13
                    selectByMouse: true
                    Accessible.name: words.search
                    background: Rectangle {
                        radius: 7 * theme.corner
                        color: theme.panel
                        border.color: search.activeFocus ? theme.accent : theme.border
                    }
                    onTextChanged: dialog.search(text)
                    onAccepted: dialog.choose()
                    Keys.onDownPressed: changeList.forceActiveFocus()
                    Keys.onEscapePressed: event => {
                        event.accepted = search.text !== ""
                        if (event.accepted)
                            search.clear()
                    }
                    ToolButton {
                        id: clearSearch
                        objectName: "undoClearSearch"
                        visible: search.text !== ""
                        anchors.right: parent.right
                        anchors.rightMargin: 4
                        anchors.verticalCenter: parent.verticalCenter
                        width: 26
                        height: 26
                        focusPolicy: Qt.NoFocus
                        Accessible.name: words.clearSearch
                        ToolTip.visible: hovered
                        ToolTip.text: words.clearSearch
                        ToolTip.delay: 500
                        contentItem: Text {
                            text: "×"
                            color: clearSearch.hovered ? theme.text : theme.muted
                            font.pixelSize: 17
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        background: Item {}
                        onClicked: { search.clear(); search.forceActiveFocus() }
                    }
                }
                Shortcut {
                    sequences: [StandardKey.Find]
                    onActivated: { search.forceActiveFocus(); search.selectAll() }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Layout.leftMargin: 12
                    Layout.rightMargin: 12 + changeBar.implicitWidth
                    Layout.topMargin: 9
                    Layout.bottomMargin: 7
                    spacing: 12
                    PaneHeading { Layout.preferredWidth: changeList.timeWidth; text: words.time.toUpperCase() }
                    PaneHeading { Layout.fillWidth: true; text: words.change.toUpperCase() }
                    PaneHeading { Layout.preferredWidth: changeList.filesWidth; text: words.files.toUpperCase() }
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.border }
                ListView {
                    id: changeList
                    objectName: "undoChanges"
                    readonly property int timeWidth: 48
                    readonly property int filesWidth: 72
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    focus: true
                    model: changes
                    currentIndex: dialog.state.current === undefined ? -1 : dialog.state.current
                    boundsBehavior: Flickable.StopAtBounds
                    keyNavigationEnabled: false
                    highlightMoveDuration: 0
                    Keys.onUpPressed: dialog.step(-1)
                    Keys.onDownPressed: dialog.step(1)
                    Keys.onReturnPressed: dialog.choose()
                    Keys.onEnterPressed: dialog.choose()
                    Component.onCompleted: forceActiveFocus()
                    ScrollBar.vertical: MediaScrollBar { id: changeBar }
                    FastWheel { flickable: changeList }

                    Text {
                        objectName: "undoNoMatches"
                        visible: changeList.count === 0 && search.text.trim() !== ""
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 28
                        width: parent.width - 48
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        text: words.noMatches
                        color: theme.muted
                        font.pixelSize: 13
                    }

                    delegate: Item {
                        id: row
                        required property var model
                        required property int index
                        readonly property bool day: model.kind === "day"
                        readonly property bool current: ListView.isCurrentItem
                        width: changeList.width - changeBar.implicitWidth
                        implicitHeight: day ? 38 : 36

                        // Each day is a band of its own above its changes, so the days are easy to tell apart.
                        Rectangle {
                            visible: row.day
                            anchors.fill: parent
                            anchors.topMargin: row.index === 0 ? 0 : 4
                            color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.14)
                            Text {
                                x: 12
                                width: parent.width - 24
                                anchors.verticalCenter: parent.verticalCenter
                                text: row.model.time
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                                font.weight: Font.Bold
                                elide: Text.ElideRight
                            }
                        }
                        Rectangle {
                            visible: !row.day
                            anchors.fill: parent
                            color: row.current ? theme.selected : rowHover.hovered ? theme.panel : "transparent"
                            border.width: row.current ? 1 : 0
                            border.color: theme.accent
                            radius: 6 * theme.corner
                            HoverHandler { id: rowHover }
                            TapHandler {
                                onTapped: { dialog.select(row.index); changeList.forceActiveFocus() }
                                onDoubleTapped: dialog.choose()
                            }
                            RowLayout {
                                x: 12
                                width: parent.width - 24
                                anchors.verticalCenter: parent.verticalCenter
                                spacing: 12
                                Text {
                                    Layout.preferredWidth: changeList.timeWidth
                                    text: row.model.time
                                    textFormat: Text.PlainText
                                    color: theme.muted
                                    font.pixelSize: 13
                                    font.features: { "tnum": 1 }
                                }
                                Text {
                                    id: description
                                    Layout.fillWidth: true
                                    text: row.model.description
                                    textFormat: Text.PlainText
                                    color: theme.text
                                    font.pixelSize: 13
                                    elide: Text.ElideRight
                                    HoverHandler { id: descriptionHover }
                                    ToolTip.visible: descriptionHover.hovered && row.model.tip !== ""
                                    ToolTip.text: row.model.tip
                                    ToolTip.delay: 500
                                }
                                Text {
                                    Layout.preferredWidth: changeList.filesWidth
                                    text: row.model.files
                                    textFormat: Text.PlainText
                                    color: theme.muted
                                    font.pixelSize: 13
                                    elide: Text.ElideRight
                                }
                            }
                        }
                    }
                }
            }
        }

        ColumnLayout {
            SplitView.fillWidth: true
            SplitView.minimumWidth: 320
            spacing: 10
            InspectorBanner {
                objectName: "undoBanner"
                Layout.fillWidth: true
                visible: headline !== ""
                level: dialog.state.bannerLevel || "muted"
                headline: dialog.state.bannerHeadline || ""
                details: dialog.state.bannerDetails || ""
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: theme.panel
                radius: 10 * theme.corner
                border.color: theme.border

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 1
                    spacing: 0
                    PaneHeading {
                        Layout.fillWidth: true
                        Layout.leftMargin: 14
                        Layout.rightMargin: 14
                        Layout.topMargin: 9
                        Layout.bottomMargin: 7
                        text: words.details.toUpperCase()
                    }
                    Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.border }
                    ListView {
                        id: detailList
                        objectName: "undoDetails"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.bottomMargin: 4
                        clip: true
                        model: details
                        boundsBehavior: Flickable.StopAtBounds
                        ScrollBar.vertical: MediaScrollBar { id: detailBar }
                        FastWheel { flickable: detailList }
                        delegate: Text {
                            id: line
                            required property var model
                            required property int index
                            width: detailList.width - detailBar.implicitWidth
                            leftPadding: model.header ? 14 : 30
                            rightPadding: 14
                            topPadding: model.header ? (index === 0 ? 8 : 14) : 3
                            bottomPadding: model.header ? 4 : 3
                            text: model.text
                            textFormat: Text.PlainText
                            color: model.level ? theme[model.level] : theme.text
                            font.pixelSize: 13
                            font.weight: model.header ? Font.Bold : Font.Normal
                            wrapMode: Text.Wrap
                            HoverHandler { id: lineHover }
                            ToolTip.visible: lineHover.hovered && line.model.header
                            ToolTip.text: line.model.tip
                            ToolTip.delay: 500
                        }
                    }
                }
            }
        }
    }

    footer: [
        DialogButton {
            objectName: "undoCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "undoConfirm"
            text: words.undo
            primary: true
            enabled: dialog.state.canUndo === true
            onClicked: dialog.choose()
        }
    ]
}
