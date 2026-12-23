import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The frame of every QML dialog: a title, an optional summary and status banner, the dialog's own content filling
// the middle, and a row of buttons at the bottom (`footer`, laid out right-aligned after `footerStart`).
Rectangle {
    id: page
    property string title: ""
    property string summary: ""
    property string bannerLevel: ""
    property string bannerHeadline: ""
    property string bannerDetails: ""
    property bool closeOnEscape: true
    default property alias contentData: body.data
    property alias footer: footerEnd.data
    property alias footerStart: footerStartRow.data
    // Buttons at the top right, beside the title, such as WindowSizeButton.
    property alias titleEnd: titleEnd.data
    color: theme.window

    Shortcut {
        sequences: [StandardKey.Cancel]
        enabled: page.closeOnEscape
        onActivated: dialog.close_dialog()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            visible: page.title !== "" || titleEnd.children.length > 0
            Text {
                Layout.fillWidth: true
                text: page.title
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 21
                font.weight: Font.Bold
                elide: Text.ElideRight
            }
            Row {
                id: titleEnd
                Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                spacing: 4
            }
        }
        Text {
            Layout.fillWidth: true
            visible: page.summary !== ""
            text: page.summary
            textFormat: Text.PlainText
            color: theme.muted
            font.pixelSize: 13
            wrapMode: Text.Wrap
        }
        InspectorBanner {
            Layout.fillWidth: true
            visible: page.bannerHeadline !== ""
            level: page.bannerLevel || "muted"
            headline: page.bannerHeadline
            details: page.bannerDetails
        }
        Item {
            id: body
            Layout.fillWidth: true
            Layout.fillHeight: true
            implicitHeight: childrenRect.height
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            visible: footerStartRow.children.length > 0 || footerEnd.children.length > 0
            Flow {
                id: footerStartRow
                Layout.fillWidth: true
                spacing: 8
            }
            Row {
                id: footerEnd
                Layout.alignment: Qt.AlignRight | Qt.AlignBottom
                spacing: 8
            }
        }
    }

    // The dialog's menus (menus.py), opened where Python asks, or at the pointer when it gives no place.
    Component {
        id: menuComponent
        AppMenu { }
    }
    Connections {
        target: typeof menus === "undefined" ? null : menus
        function onOpened(menuId, entries, x, y, atPointer) {
            var menu = menuComponent.createObject(page, { menuId: menuId, entries: entries })
            menu.closed.connect(() => Qt.callLater(menu.destroy))
            if (atPointer)
                menu.popup()
            else
                menu.popup(x, y)
        }
    }
}
