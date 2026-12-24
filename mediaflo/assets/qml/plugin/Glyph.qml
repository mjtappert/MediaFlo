import QtQuick

// One of MediaFlo's line icons, by name, drawn in `ink`.
Image {
    property string iconName: ""
    property color ink: theme.text
    readonly property string drawing: (typeof icons === "undefined" ? {} : icons)[iconName] || ""
    visible: drawing !== ""
    width: 16
    height: 16
    sourceSize: Qt.size(width, height)
    source: visible ? "data:image/svg+xml;utf8," + encodeURIComponent(drawing.replace("COLOR", String(ink))) : ""
    Accessible.ignored: true
}
