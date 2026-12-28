import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

// The page of one item a plugin described, over the Plugins page (remote_view.py): a backdrop faded behind the top,
// the poster, title, badges and text, sections of facts and rows, and the plugin's actions for the item.
Rectangle {
    id: page
    property var ui: ({})
    objectName: "remoteDetailsPage"
    readonly property var d: page.ui.details
    readonly property string poster: d.image !== "" ? (remote.pictures[d.image] || "") : ""
    readonly property string backdrop: d.backdrop !== "" ? (remote.pictures["L" + d.backdrop] || "") : ""
    anchors.fill: parent
    visible: d.open
    color: theme.window
    onVisibleChanged: if (visible) { scroll.contentY = 0; ask() }
    function ask() {
        if (d.image !== "") remote.wantPicture(d.image, false)
        if (d.backdrop !== "") remote.wantPicture(d.backdrop, true)
    }
    Connections {
        target: page
        function onDChanged() { page.ask() }
    }
    MouseArea { anchors.fill: parent; onClicked: {} }

    // The backdrop, fading into the page.
    Item {
        id: top
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: Math.min(300, page.height * 0.45)
        clip: true
        visible: page.backdrop !== ""
        Image {
            objectName: "remoteDetailsBackdrop"
            anchors.fill: parent
            source: page.backdrop
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            opacity: 0.55
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.rgba(theme.window.r, theme.window.g, theme.window.b, 0.15) }
                GradientStop { position: 1.0; color: theme.window }
            }
        }
    }

    // A fact: its label, value, and a badge, on a sunken tile as the File card's facts are.
    component Fact: Rectangle {
        id: fact
        property var info: ({})
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.alignment: Qt.AlignTop
        implicitHeight: factColumn.implicitHeight + 16
        radius: 8 * theme.corner
        color: theme.sunken
        Column {
            id: factColumn
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 8 }
            spacing: 3
            Text { width: parent.width; text: fact.info.label || ""; textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 11; elide: Text.ElideRight }
            Text { width: parent.width; text: fact.info.value || ""; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; wrapMode: Text.Wrap }
            StatusPill { visible: (fact.info.badge || "") !== ""; label: fact.info.badge || ""; level: fact.info.level || "muted" }
        }
    }

    ColumnLayout {
        anchors { fill: parent; margins: 18 }
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            DialogButton { objectName: "remoteDetailsBack"; iconName: "undo"; text: words.detailsBack; onClicked: remote.closeDetails() }
            Item { Layout.fillWidth: true }
        }
        InspectorBanner {
            Layout.fillWidth: true
            visible: page.ui.note !== ""
            level: page.ui.noteLevel
            headline: page.ui.note
        }
        EmptyState {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: page.d.loading || page.d.problem !== ""
            busy: page.d.loading
            iconName: "video"
            title: page.d.loading ? words.loading : page.d.problem
        }
        Flickable {
            id: scroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !page.d.loading && page.d.problem === ""
            clip: true
            contentWidth: width
            contentHeight: body.implicitHeight + 8
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: MediaScrollBar { id: scrollBar }
            FastWheel { flickable: scroll }
            ColumnLayout {
                id: body
                width: scroll.width - scrollBar.implicitWidth - 6
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 18
                    Rectangle {
                        objectName: "remoteDetailsPoster"
                        Layout.preferredWidth: page.width >= 700 ? 170 : 110
                        Layout.preferredHeight: Layout.preferredWidth * 1.5
                        Layout.alignment: Qt.AlignTop
                        radius: 8 * theme.corner
                        color: theme.sunken
                        border.color: theme.border
                        clip: true
                        Image {
                            anchors.fill: parent
                            anchors.margins: 1
                            source: page.poster
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            visible: status === Image.Ready
                        }
                        Text {
                            anchors.centerIn: parent
                            visible: page.poster === ""
                            text: page.d.title.length > 0 ? page.d.title.charAt(0).toUpperCase() : ""
                            textFormat: Text.PlainText
                            color: theme.muted
                            font.pixelSize: 40
                            font.weight: Font.DemiBold
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignTop
                        spacing: 8
                        Text {
                            objectName: "remoteDetailsTitle"
                            Layout.fillWidth: true
                            text: page.d.title
                            textFormat: Text.PlainText
                            color: theme.text
                            font.pixelSize: 22
                            font.weight: Font.DemiBold
                            wrapMode: Text.Wrap
                            Accessible.role: Accessible.Heading
                        }
                        Text { Layout.fillWidth: true; visible: text !== ""; text: page.d.subtitle; textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 13; wrapMode: Text.Wrap }
                        Flow {
                            Layout.fillWidth: true
                            visible: page.d.badges.length > 0
                            spacing: 8
                            Repeater {
                                model: page.d.badges
                                StatusPill { required property var modelData; label: modelData.label; level: modelData.level }
                            }
                        }
                        Flow {
                            Layout.fillWidth: true
                            visible: page.d.actions.length > 0
                            spacing: 8
                            Repeater {
                                model: page.d.actions
                                DialogButton {
                                    required property var modelData
                                    objectName: "remoteDetailsAction"
                                    text: modelData.label
                                    tip: modelData.note || ""
                                    iconName: modelData.icon || ""
                                    primary: modelData.primary === true
                                    danger: modelData.danger === true
                                    enabled: modelData.enabled
                                    onClicked: remote.runDetailsAction(modelData.key)
                                }
                            }
                        }
                        Text {
                            objectName: "remoteDetailsText"
                            Layout.fillWidth: true
                            Layout.topMargin: 4
                            visible: text !== ""
                            text: page.d.text
                            textFormat: Text.PlainText
                            color: theme.text
                            font.pixelSize: 13
                            lineHeight: 1.3
                            wrapMode: Text.Wrap
                        }
                    }
                }

                Repeater {
                    model: page.d.sections
                    ColumnLayout {
                        id: section
                        required property var modelData
                        objectName: "remoteDetailsSection"
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            Layout.fillWidth: true
                            visible: text !== ""
                            text: section.modelData.heading
                            textFormat: Text.PlainText
                            color: theme.text
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                            Accessible.role: Accessible.Heading
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            visible: section.modelData.facts.length > 0
                            columns: width >= 640 ? 4 : width >= 330 ? 2 : 1
                            columnSpacing: 8
                            rowSpacing: 8
                            Repeater {
                                model: section.modelData.facts
                                Fact { required property var modelData; info: modelData }
                            }
                        }
                        Repeater {
                            model: section.modelData.rows
                            Rectangle {
                                id: row
                                required property var modelData
                                objectName: "remoteDetailsRow"
                                Layout.fillWidth: true
                                implicitHeight: Math.max(44, rowColumn.implicitHeight + 14)
                                radius: 8 * theme.corner
                                color: theme.panel
                                border.color: theme.border
                                RowLayout {
                                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 12; rightMargin: 12 }
                                    spacing: 10
                                    ColumnLayout {
                                        id: rowColumn
                                        Layout.fillWidth: true
                                        spacing: 2
                                        Text { Layout.fillWidth: true; text: row.modelData.title; textFormat: Text.PlainText; color: theme.text; font.pixelSize: 13; wrapMode: Text.Wrap }
                                        Text { Layout.fillWidth: true; visible: text !== ""; text: row.modelData.detail; textFormat: Text.PlainText; color: theme.muted; font.pixelSize: 11; elide: Text.ElideRight }
                                    }
                                    StatusPill { visible: row.modelData.status !== ""; label: row.modelData.status; level: row.modelData.level }
                                }
                            }
                        }
                    }
                }
                Item { Layout.preferredHeight: 6 }
            }
        }
    }
}
