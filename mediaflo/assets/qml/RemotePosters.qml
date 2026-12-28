import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

// A plugin's queue as a grid of poster tiles, for a plugin panel whose layout is "posters" (remote_view.py). The
// pictures are asked for as tiles are shown (remote.wantPicture) and arrive in remote.pictures by token.
ListPanel {
    id: posters
    property var ui: ({})
    property var model: null
    readonly property int columns: Math.max(2, Math.floor((grid.width - gridBar.implicitWidth) / 150))
    readonly property real cellWidth: Math.floor((grid.width - gridBar.implicitWidth - 2) / columns)
    objectName: "remotePosterGrid"

    // The colour of a percentage ring: red, orange, yellow, then green when whole.
    function percentColor(percent) {
        return percent >= 100 ? theme.good : percent >= 75 ? theme.yellow : percent >= 40 ? theme.warning : theme.bad
    }

    GridView {
        id: grid
        objectName: "remotePanelTiles"
        anchors.fill: parent
        anchors.margins: 6
        clip: true
        model: posters.model
        cellWidth: posters.cellWidth
        cellHeight: Math.round((cellWidth - 12) * 1.5) + 80
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: MediaScrollBar { id: gridBar }
        FastWheel { flickable: grid }
        delegate: Item {
            id: tile
            required property string itemId
            required property string title
            required property string detail
            required property string status
            required property string level
            required property bool chosen
            required property string image
            required property string badge
            required property int percent
            required property bool opens
            readonly property string picture: image !== "" ? (remote.pictures[image] || "") : ""
            width: grid.cellWidth
            height: grid.cellHeight
            Component.onCompleted: if (image !== "") remote.wantPicture(image, false)
            onImageChanged: if (image !== "") remote.wantPicture(image, false)

            Rectangle {
                anchors.fill: parent
                anchors.margins: 4
                radius: 10 * theme.corner
                color: tile.chosen ? theme.selected : tileHover.hovered ? theme.raised : "transparent"
                HoverHandler { id: tileHover }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: remote.tileClicked(tile.itemId)
                }
                ColumnLayout {
                    anchors { fill: parent; margins: 6 }
                    spacing: 5
                    Rectangle {
                        id: poster
                        Layout.fillWidth: true
                        Layout.preferredHeight: width * 1.5
                        radius: 8 * theme.corner
                        color: theme.sunken
                        border.color: tile.chosen ? theme.accent : theme.border
                        border.width: tile.chosen ? 2 : 1
                        clip: true
                        Image {
                            anchors.fill: parent
                            anchors.margins: 1
                            source: tile.picture
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            visible: status === Image.Ready
                        }
                        // Until the picture comes, or when there is none: the title's first letter.
                        Text {
                            anchors.centerIn: parent
                            visible: tile.picture === ""
                            text: tile.title.length > 0 ? tile.title.charAt(0).toUpperCase() : ""
                            textFormat: Text.PlainText
                            color: theme.muted
                            font.pixelSize: Math.max(24, poster.width * 0.34)
                            font.weight: Font.DemiBold
                        }
                        // Chosen for the actions that take items.
                        Rectangle {
                            objectName: "remoteTileCheck"
                            visible: posters.ui.panel.itemActions
                            x: 6; y: 6
                            width: 22; height: 22
                            radius: 6 * theme.corner
                            color: tile.chosen ? theme.accent : Qt.rgba(0, 0, 0, 0.5)
                            border.color: tile.chosen ? theme.accent : Qt.rgba(1, 1, 1, 0.7)
                            Glyph { anchors.centerIn: parent; visible: tile.chosen; iconName: "check"; ink: theme.accentText }
                            MouseArea {
                                anchors.fill: parent
                                anchors.margins: -4
                                cursorShape: Qt.PointingHandCursor
                                onClicked: remote.togglePanelItem(tile.itemId)
                            }
                        }
                        Rectangle {
                            objectName: "remoteTileBadge"
                            visible: tile.badge !== ""
                            anchors { top: parent.top; right: parent.right; margins: 6 }
                            width: Math.min(poster.width - 12 - (posters.ui.panel.itemActions ? 28 : 0), badgeText.implicitWidth + 12)
                            height: 20
                            radius: 10
                            color: Qt.rgba(0, 0, 0, 0.66)
                            Text {
                                id: badgeText
                                anchors { fill: parent; leftMargin: 6; rightMargin: 6 }
                                text: tile.badge
                                textFormat: Text.PlainText
                                color: "white"
                                font.pixelSize: 11
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                        }
                        // How whole it is, as a ring.
                        Rectangle {
                            objectName: "remoteTilePercent"
                            visible: tile.percent >= 0
                            anchors { right: parent.right; bottom: parent.bottom; margins: 6 }
                            width: 32; height: 32; radius: 16
                            color: Qt.rgba(0, 0, 0, 0.66)
                            Canvas {
                                id: ring
                                anchors.fill: parent
                                readonly property real fraction: Math.max(0, Math.min(100, tile.percent)) / 100
                                readonly property color tone: posters.percentColor(tile.percent)
                                onFractionChanged: requestPaint()
                                onToneChanged: requestPaint()
                                onPaint: {
                                    var c = getContext("2d")
                                    c.reset()
                                    c.lineWidth = 3
                                    c.strokeStyle = Qt.rgba(1, 1, 1, 0.22)
                                    c.beginPath(); c.arc(16, 16, 12, 0, Math.PI * 2); c.stroke()
                                    if (fraction > 0) {
                                        c.strokeStyle = tone
                                        c.beginPath(); c.arc(16, 16, 12, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * fraction); c.stroke()
                                    }
                                }
                            }
                            Text {
                                anchors.centerIn: parent
                                text: tile.percent >= 100 ? "✓" : String(tile.percent)
                                color: "white"
                                font.pixelSize: tile.percent >= 100 ? 12 : 10
                                font.weight: Font.DemiBold
                            }
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: tile.title
                        textFormat: Text.PlainText
                        color: theme.text
                        font.pixelSize: 12
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: tile.detail !== ""
                        text: tile.detail
                        textFormat: Text.PlainText
                        color: theme.muted
                        font.pixelSize: 11
                        elide: Text.ElideRight
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        visible: tile.status !== ""
                        spacing: 5
                        StatusDot { level: tile.level; Layout.alignment: Qt.AlignVCenter }
                        Text {
                            Layout.fillWidth: true
                            text: tile.status
                            textFormat: Text.PlainText
                            color: theme.text
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                    }
                    Item { Layout.fillHeight: true }
                }
            }
        }
    }
    EmptyState {
        anchors.fill: parent
        visible: grid.count === 0
        iconName: "video"
        title: words.noPluginFiles
        hint: words.noPluginFilesHint
    }
}
