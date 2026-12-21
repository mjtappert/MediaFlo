import QtQuick

// One of MediaFlo's line icons (mediaflo/icons.py), drawn in `color`.
Image {
    property string name: ""
    property color color: theme.text
    visible: name !== ""
    width: 16
    height: 16
    sourceSize: Qt.size(16, 16)
    source: name !== "" && icons[name] ? "data:image/svg+xml;utf8," + encodeURIComponent(icons[name].replace("COLOR", String(color))) : ""
}
