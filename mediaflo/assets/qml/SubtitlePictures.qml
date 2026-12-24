import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The pictures a subtitle was read from, kept by a plugin that reads picture subtitles: as the video shows them, or as
// they were prepared for reading, dark letters on white. A subtitle shown in two places has a picture for each.
ColumnLayout {
    id: viewer
    property var pictures: []
    property string mode: "source"
    property string caption: ""
    property string placeholder: ""
    property real surfaceHeight: 150
    property int pictureIndex: 0
    signal modeChosen(string mode)

    readonly property bool asRead: mode === "read"
    onPicturesChanged: pictureIndex = 0
    spacing: 6

    function step(offset) {
        const next = pictureIndex + offset
        if (next >= 0 && next < pictures.length)
            pictureIndex = next
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 6

        Text {
            objectName: "pictureCaption"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: viewer.caption
            color: theme.muted
            font.pixelSize: 12
            elide: Text.ElideMiddle
        }
        Text {
            visible: viewer.pictures.length > 1
            text: words.pictureOf.replace("{v0}", viewer.pictureIndex + 1).replace("{v1}", viewer.pictures.length)
            color: theme.muted
            font.pixelSize: 12
        }
        PictureButton {
            visible: viewer.pictures.length > 1
            text: "‹"
            tip: words.previousPicture
            enabled: viewer.pictureIndex > 0
            onClicked: viewer.step(-1)
        }
        PictureButton {
            visible: viewer.pictures.length > 1
            text: "›"
            tip: words.nextPicture
            enabled: viewer.pictureIndex + 1 < viewer.pictures.length
            onClicked: viewer.step(1)
        }
        Rectangle {
            objectName: "pictureMode"
            implicitWidth: modes.implicitWidth + 4
            implicitHeight: 26
            radius: 13 * theme.corner
            color: theme.sunken
            border.color: theme.border
            Row {
                id: modes
                anchors.centerIn: parent
                spacing: 2
                PictureButton {
                    objectName: "pictureOnScreen"
                    text: words.onScreen
                    tip: words.onScreenTip
                    selected: !viewer.asRead
                    onClicked: viewer.modeChosen("source")
                }
                PictureButton {
                    objectName: "pictureAsRead"
                    text: words.asRead
                    tip: words.asReadTip
                    selected: viewer.asRead
                    onClicked: viewer.modeChosen("read")
                }
            }
        }
    }

    Rectangle {
        objectName: "pictureSurface"
        Layout.fillWidth: true
        Layout.preferredHeight: viewer.surfaceHeight
        radius: 8 * theme.corner
        // On screen, the subtitle over a dark frame, as over a film; as read, on the white Tesseract saw.
        color: viewer.asRead ? "#ffffff" : "#16181c"
        border.color: theme.border
        clip: true

        Image {
            id: picture
            objectName: "subtitlePicture"
            anchors.centerIn: parent
            readonly property var shown: viewer.pictures[viewer.pictureIndex] || null
            readonly property real room: Math.min((parent.width - 24) / Math.max(1, implicitWidth),
                                                  (parent.height - 20) / Math.max(1, implicitHeight))
            // Small pictures are enlarged up to three times, so DVD subtitles can be read too.
            width: implicitWidth * Math.min(3, room)
            height: implicitHeight * Math.min(3, room)
            visible: !!shown
            source: shown ? (viewer.asRead ? shown.read : shown.source) : ""
            fillMode: Image.PreserveAspectFit
            smooth: true
            mipmap: true
            cache: false
            asynchronous: true
        }
        Text {
            anchors.centerIn: parent
            width: parent.width - 32
            visible: !picture.visible
            text: viewer.placeholder
            color: viewer.asRead ? "#5f6670" : "#9aa1ab"
            font.pixelSize: 13
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
        }
    }

    component PictureButton: AbstractButton {
        id: button
        property string tip: ""
        property bool selected: false
        implicitHeight: 22
        implicitWidth: Math.max(26, label.implicitWidth + 18)
        opacity: enabled ? 1 : 0.4
        hoverEnabled: true
        Accessible.name: tip || text
        ToolTip.visible: hovered && tip !== ""
        ToolTip.text: tip
        ToolTip.delay: 600
        background: Rectangle {
            radius: 11 * theme.corner
            color: button.selected ? theme.accent : button.hovered ? theme.panel : "transparent"
        }
        contentItem: Text {
            id: label
            text: button.text
            color: button.selected ? theme.accentText : theme.text
            font.pixelSize: 12
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
    }
}
