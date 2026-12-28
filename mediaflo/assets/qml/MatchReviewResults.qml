import QtQuick
import QtQuick.Controls

// The results for the selected file in the match review: "Leave unchanged" first, then each result as a card with its
// poster, title, source, overview, and how closely it matches. Python fills `results` (title, detail, overview, level,
// pill, flags, poster, leave); `flags` is a list of {label, level}, the weak points of the result and keeps currentIndex; picked(index) reports a click or arrow key, activated(index) a double-click.
FocusScope {
    id: root
    signal picked(int index)
    signal activated(int index)
    property alias currentIndex: list.currentIndex
    property alias count: list.count

    Rectangle {
        anchors.fill: parent
        radius: 12 * theme.corner
        color: theme.sunken
        border.color: list.activeFocus ? theme.accent : theme.border
    }

    ListView {
        id: list
        objectName: "matchResultsList"
        anchors.fill: parent
        anchors.margins: 6
        clip: true
        focus: true
        activeFocusOnTab: true
        spacing: 4
        model: results
        currentIndex: -1
        keyNavigationEnabled: false
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: MediaScrollBar { id: resultsBar }
        highlightMoveDuration: 180
        highlightResizeDuration: 180
        Keys.onUpPressed: if (currentIndex > 0) root.picked(currentIndex - 1)
        Keys.onDownPressed: if (currentIndex < count - 1) root.picked(currentIndex + 1)
        FastWheel { flickable: list }

        highlight: Rectangle {
            radius: 10 * theme.corner
            color: theme.selected
            border.width: 2
            border.color: theme.accent
        }

        delegate: Item {
            id: card
            objectName: "matchResult" + index
            required property int index
            required property string title
            required property string detail
            required property string overview
            required property string level
            required property string pill
            required property var flags
            required property string poster
            required property bool leave
            readonly property bool current: ListView.isCurrentItem
            width: list.width - (resultsBar.visible ? resultsBar.width + 4 : 0)
            height: leave ? 56 : 92

            Rectangle {
                anchors.fill: parent
                radius: 10 * theme.corner
                color: mouse.containsMouse && !card.current ? theme.raised : "transparent"
                Behavior on color { ColorAnimation { duration: 120 } }
            }

            Rectangle {
                id: frame
                anchors { left: parent.left; leftMargin: 10; verticalCenter: parent.verticalCenter }
                width: card.leave ? 36 : 52
                height: card.leave ? 36 : 78
                radius: 6 * theme.corner
                color: theme.raised
                clip: true
                Text {
                    anchors.centerIn: parent
                    text: card.leave ? "—" : card.title.charAt(0).toUpperCase()
                    color: theme.muted
                    font.pixelSize: card.leave ? 16 : 22
                    font.weight: Font.Bold
                    visible: posterImage.status !== Image.Ready
                }
                Image {
                    id: posterImage
                    anchors.fill: parent
                    source: card.poster
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    cache: false
                    smooth: true
                    mipmap: true
                    opacity: status === Image.Ready ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: 240 } }
                }
            }

            Column {
                anchors { left: frame.right; leftMargin: 12; right: pillBox.left; rightMargin: 10; verticalCenter: parent.verticalCenter }
                spacing: 3
                Text {
                    width: parent.width
                    text: card.title
                    textFormat: Text.PlainText
                    color: theme.text
                    font.pixelSize: 13
                    font.weight: card.leave ? Font.Normal : Font.DemiBold
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    text: card.detail
                    textFormat: Text.PlainText
                    color: theme.muted
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
                Row {
                    id: weakFlags
                    objectName: "matchResultFlags"
                    spacing: 6
                    visible: card.flags.length > 0
                    Repeater {
                        model: card.flags
                        delegate: MatchReviewPill {
                            required property var modelData
                            required property int index
                            height: 18
                            // The first fits whole or shortened; a later one shows only when it fits whole beside it.
                            visible: index === 0 || x + implicitWidth <= weakFlags.parent.width
                            width: index === 0 ? Math.min(implicitWidth, weakFlags.parent.width) : implicitWidth
                            label: modelData.label
                            level: modelData.level
                            Accessible.role: Accessible.StaticText
                            Accessible.name: modelData.label
                        }
                    }
                }
                Text {
                    width: parent.width
                    text: card.overview
                    textFormat: Text.PlainText
                    color: theme.muted
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                    maximumLineCount: card.flags.length > 0 ? 1 : 2
                    elide: Text.ElideRight
                    visible: text !== ""
                }
            }

            MatchReviewPill {
                id: pillBox
                anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
                visible: card.pill !== ""
                width: visible ? implicitWidth : 0
                label: card.pill
                level: card.level
            }

            MouseArea {
                id: mouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: { list.forceActiveFocus(); root.picked(card.index) }
                onDoubleClicked: if (!card.leave) root.activated(card.index)
            }
        }
    }
}
