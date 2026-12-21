import QtQuick

Rectangle {
    id: banner
    property string level: "muted"
    property string headline: ""
    property string details: ""
    // The details as rich text with links, such as a `settings:<key>` link; used instead of `details` when set.
    property string detailsLink: ""
    signal linkActivated(string link)
    readonly property color tint: theme[level] || theme.muted
    implicitHeight: body.implicitHeight + 18
    radius: 9 * theme.corner
    color: Qt.rgba(tint.r, tint.g, tint.b, 0.14)
    border.color: Qt.rgba(tint.r, tint.g, tint.b, 0.34)
    Rectangle { width: 4; height: parent.height; radius: 2; color: parent.tint }
    Column {
        id: body
        x: 16
        width: parent.width - 26
        anchors.verticalCenter: parent.verticalCenter
        spacing: 3
        Text {
            width: parent.width
            text: headline
            color: theme.text
            font.pixelSize: 13
            font.weight: Font.DemiBold
            wrapMode: Text.WordWrap
        }
        Text {
            visible: details !== ""
            width: parent.width
            text: detailsLink || details
            textFormat: detailsLink ? Text.RichText : Text.PlainText
            color: theme.muted
            linkColor: theme.accent
            font.pixelSize: 12
            wrapMode: Text.WordWrap
            onLinkActivated: link => banner.linkActivated(link)
            HoverHandler {
                cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor
            }
        }
    }
}
