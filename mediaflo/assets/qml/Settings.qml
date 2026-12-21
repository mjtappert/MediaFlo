import QtQuick
import QtQuick.Layouts
import QtQuick.Controls

Item {
    id: root
    objectName: "settingsRoot"
    property var ui: settings.state
    property int currentPage: ui.page
    property var current: ui.pages.length ? ui.pages[currentPage] : ({})

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            Layout.fillHeight: true
            Layout.preferredWidth: 190
            color: theme.panel
            border.color: theme.border
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 14
                spacing: 10
                Text {
                    Layout.leftMargin: 6
                    text: qsTr("Settings")
                    color: theme.text
                    font.pixelSize: 19
                    font.weight: Font.Bold
                }

                Rectangle { Layout.fillWidth: true; height: 1; color: theme.border }
                Column {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 3
                    Repeater {
                        model: root.ui.pages
                        delegate: Rectangle {
                            objectName: "settingsNavItem"
                            required property var modelData
                            required property int index
                            width: parent.width
                            height: 36
                            radius: 8 * theme.corner
                            color: index === root.currentPage ? theme.selected : (hover.containsMouse ? theme.raised : "transparent")
                            Text {
                                anchors { fill: parent; leftMargin: 11; rightMargin: 8 }
                                verticalAlignment: Text.AlignVCenter
                                text: modelData.title
                                color: index === root.currentPage ? theme.accent : theme.text
                                font.pixelSize: 12
                                font.weight: index === root.currentPage ? Font.DemiBold : Font.Normal
                                elide: Text.ElideRight
                            }
                            MouseArea {
                                id: hover
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: settings.selectPage(index)
                            }
                        }
                    }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0
            Flickable {
                id: pageScroll
                objectName: "settingsScroll"
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                contentWidth: width
                contentHeight: pageContent.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: MediaScrollBar {
                    objectName: "settingsPageScrollbar"
                }
                WheelHandler {
                    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                    onWheel: event => {
                        var delta = event.pixelDelta.y
                        if (delta === 0)
                            delta = event.angleDelta.y / 120 * 240
                        else
                            delta *= 2
                        pageScroll.contentY = Math.max(0, Math.min(pageScroll.contentHeight - pageScroll.height, pageScroll.contentY - delta))
                        event.accepted = true
                    }
                }
                ColumnLayout {
                    id: pageContent
                    width: pageScroll.width
                    spacing: 14
                    Item { Layout.preferredHeight: 4 }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: 22
                        Layout.rightMargin: 22
                        spacing: 3
                        Text {
                            text: root.current.title || ""
                            color: theme.text
                            font.pixelSize: 21
                            font.weight: Font.Bold
                        }
                        Text {
                            Layout.fillWidth: true
                            visible: root.current.description !== ""
                            text: root.current.description || ""
                            color: theme.muted
                            font.pixelSize: 12
                            wrapMode: Text.WordWrap
                        }
                    }
                    Repeater {
                        model: root.current.cards || []
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.leftMargin: 18
                            Layout.rightMargin: 18
                            implicitHeight: cardContent.implicitHeight + 30
                            radius: 14 * theme.corner
                            color: theme.panel
                            border.color: theme.border

                            ColumnLayout {
                                id: cardContent
                                anchors { fill: parent; margins: 15 }
                                spacing: 11
                                Text {
                                    Layout.fillWidth: true
                                    visible: modelData.title !== ""
                                    text: modelData.title
                                    color: theme.text
                                    font.pixelSize: 15
                                    font.weight: Font.DemiBold
                                }
                                Text {
                                    Layout.fillWidth: true
                                    visible: modelData.description !== ""
                                    text: modelData.description
                                    color: theme.muted
                                    font.pixelSize: 12
                                    wrapMode: Text.WordWrap
                                }
                                Repeater {
                                    model: modelData.rows
                                    delegate: Column {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        spacing: 0

                                        RowLayout {
                                            width: parent.width
                                            height: visible ? implicitHeight + 6 : 0
                                            spacing: 8
                                            visible: modelData.label !== "" && !modelData.pair
                                            Image {
                                                visible: modelData.labelImage !== ""
                                                source: modelData.labelImage || ""
                                                sourceSize.width: 72
                                                sourceSize.height: 24
                                                fillMode: Image.PreserveAspectFit
                                                Layout.preferredWidth: visible ? 72 : 0
                                                Layout.preferredHeight: visible ? 24 : 0
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                visible: modelData.label !== ""
                                                text: modelData.label
                                                color: theme.muted
                                                font.pixelSize: 12
                                                wrapMode: Text.WordWrap
                                            }
                                        }

                                        Repeater {
                                            model: modelData.legendRows || []
                                            delegate: RowLayout {
                                                objectName: "settingsLegendEntry"
                                                required property var modelData
                                                width: parent.width
                                                height: implicitHeight + 4
                                                spacing: 8
                                                Image {
                                                    objectName: "settingsLegendIcon"
                                                    Layout.preferredWidth: 20
                                                    Layout.preferredHeight: 20
                                                    source: modelData.image
                                                    fillMode: Image.PreserveAspectFit
                                                }
                                                Text {
                                                    objectName: "settingsLegendCaption"
                                                    Layout.fillWidth: true
                                                    text: modelData.text
                                                    color: theme.muted
                                                    font.pixelSize: 11
                                                    wrapMode: Text.WordWrap
                                                }
                                            }
                                        }

                                        Column {
                                            objectName: "settingsGridFields"
                                            width: parent.width
                                            height: visible ? implicitHeight : 0
                                            visible: modelData.gridRows.length > 0
                                            spacing: 6
                                            Repeater {
                                                model: modelData.gridRows
                                                delegate: RowLayout {
                                                    required property var modelData
                                                    width: parent.width
                                                    spacing: 8
                                                    Text {
                                                        Layout.preferredWidth: 112
                                                        text: modelData.label
                                                        color: theme.muted
                                                        font.pixelSize: 11
                                                        elide: Text.ElideRight
                                                    }
                                                    SettingsField {
                                                        objectName: modelData.field.key
                                                        Layout.fillWidth: true
                                                        field: modelData.field
                                                        bridge: settings
                                                    }
                                                    Text {
                                                        Layout.preferredWidth: 36
                                                        text: modelData.suffix
                                                        color: theme.muted
                                                        font.pixelSize: 11
                                                    }
                                                }
                                            }
                                        }

                                        RowLayout {
                                            width: parent.width
                                            height: visible ? implicitHeight : 0
                                            visible: modelData.pair
                                            objectName: "settingsShortcutPair"
                                            spacing: 12
                                            Rectangle {
                                                objectName: "settingsShortcutKeycap"
                                                Layout.preferredWidth: pairKey.implicitWidth + 18
                                                Layout.preferredHeight: 28
                                                radius: 7 * theme.corner
                                                color: theme.raised
                                                border.color: theme.border
                                                Text {
                                                    id: pairKey
                                                    objectName: "settingsShortcutKey"
                                                    anchors.centerIn: parent
                                                    text: modelData.label
                                                    color: theme.text
                                                    font.pixelSize: 11
                                                    font.weight: Font.DemiBold
                                                }
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                objectName: "settingsShortcutAction"
                                                text: modelData.static.length ? modelData.static[0].text : ""
                                                color: theme.muted
                                                font.pixelSize: 12
                                                wrapMode: Text.WordWrap
                                            }
                                        }

                                        RowLayout {
                                            objectName: "settingsAboutHeader"
                                            width: parent.width
                                            height: visible ? implicitHeight : 0
                                            visible: modelData.staticHeader
                                            spacing: 14
                                            Image {
                                                source: modelData.static.length ? modelData.static[0].image || "" : ""
                                                sourceSize.width: 72
                                                sourceSize.height: 72
                                                Layout.preferredWidth: 72
                                                Layout.preferredHeight: 72
                                                fillMode: Image.PreserveAspectFit
                                            }
                                            ColumnLayout {
                                                Layout.fillWidth: true
                                                spacing: 7
                                                Repeater {
                                                    model: modelData.static.slice(1)
                                                    delegate: Text {
                                                        required property var modelData
                                                        objectName: modelData.role === "cardTitle" ? "settingsAboutTitle" : ""
                                                        Layout.fillWidth: true
                                                        text: modelData.text || ""
                                                        textFormat: modelData.rich ? Text.RichText : Text.AutoText
                                                        color: modelData.role === "cardTitle" ? theme.text : theme.muted
                                                        font.pixelSize: modelData.role === "cardTitle" ? 15 : 11
                                                        font.weight: modelData.role === "cardTitle" ? Font.DemiBold : Font.Normal
                                                        wrapMode: Text.WordWrap
                                                        onLinkActivated: link => Qt.openUrlExternally(link)
                                                    }
                                                }
                                                Flow {
                                                    Layout.fillWidth: true
                                                    width: parent.width
                                                    spacing: 8
                                                    Repeater {
                                                        model: modelData.controls
                                                        delegate: SettingsField {
                                                            required property var modelData
                                                            objectName: modelData.key
                                                            width: modelData.type === "switch" ? parent.width
                                                                : modelData.type === "button" || modelData.type === "menu"
                                                                    ? Math.min(parent.width, Math.max(108, (modelData.label || "").length * 7 + 34))
                                                                    : Math.min(parent.width, 420)
                                                            field: modelData
                                                            bridge: settings
                                                            showLabel: false
                                                        }
                                                    }
                                                }
                                            }
                                        }

                                        Flow {
                                            width: parent.width
                                            height: visible ? implicitHeight + (modelData.note ? 6 : 0) : 0
                                            spacing: 12
                                            visible: modelData.staticFlow
                                            objectName: "settingsStaticFlow"
                                            Repeater {
                                                model: modelData.staticFlow ? modelData.static : []
                                                delegate: Image {
                                                    objectName: "settingsStaticFlowImage"
                                                    required property var modelData
                                                    width: Math.min(132, modelData.width || 80)
                                                    height: Math.min(42, modelData.height || 24)
                                                    source: modelData.image || ""
                                                    sourceSize.width: width
                                                    sourceSize.height: height
                                                    fillMode: Image.PreserveAspectFit
                                                }
                                            }
                                        }

                                        Repeater {
                                            model: !modelData.pair && !modelData.staticHeader && modelData.staticFirst && !modelData.staticFlow ? modelData.static : []
                                            delegate: ColumnLayout {
                                                required property var modelData
                                                width: parent.width
                                                spacing: 6
                                                Image {
                                                    visible: modelData.image !== ""
                                                    source: modelData.image || ""
                                                    sourceSize.width: Math.min(72, modelData.width || 64)
                                                    sourceSize.height: Math.min(64, modelData.height || 64)
                                                    fillMode: Image.PreserveAspectFit
                                                    Layout.preferredWidth: visible ? Math.min(72, modelData.width || 64) : 0
                                                    Layout.preferredHeight: visible ? Math.min(64, modelData.height || 64) : 0
                                                }
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: modelData.text || ""
                                                    textFormat: modelData.rich ? Text.RichText : Text.AutoText
                                                    color: theme.muted
                                                    font.pixelSize: modelData.role === "example" ? 12 : 11
                                                    wrapMode: Text.WordWrap
                                                    onLinkActivated: link => Qt.openUrlExternally(link)
                                                }
                                            }
                                        }
                                        Flow {
                                            id: fields
                                            width: parent.width
                                            height: visible ? implicitHeight + (modelData.note ? 6 : 0) : 0
                                            spacing: 8
                                            readonly property bool selectAndNumber: modelData.controls.length === 2
                                                && modelData.controls[0].type === "select" && modelData.controls[1].type === "number"
                                            readonly property bool fitPair: selectAndNumber && width >= 310
                                            readonly property bool showControlLabels: modelData.controls.length > 1 && !selectAndNumber
                                            visible: !modelData.staticHeader && modelData.controls.length > 0 && modelData.gridRows.length === 0
                                            Repeater {
                                                model: modelData.controls
                                                delegate: SettingsField {
                                                    required property var modelData
                                                    objectName: modelData.key
                                                    width: modelData.type === "textarea" || modelData.type === "switch"
                                                        ? parent.width
                                                        : modelData.type === "button" || modelData.type === "menu"
                                                            ? Math.min(parent.width, Math.max(108, (modelData.label || "").length * 7 + 34))
                                                            : modelData.type === "select" ? Math.min(parent.width, fields.fitPair ? Math.min(240, fields.width - 144 - fields.spacing) : 360)
                                                            : modelData.type === "number" ? Math.min(parent.width, fields.selectAndNumber ? 144 : 200)
                                                            : Math.min(parent.width, 420)
                                                    field: modelData
                                                    bridge: settings
                                                    showLabel: parent.showControlLabels
                                                        && modelData.type !== "switch"
                                                        && modelData.type !== "button"
                                                        && Boolean(modelData.label)
                                                }
                                            }
                                        }

                                        Repeater {
                                            model: modelData.pair || modelData.staticFirst || modelData.staticFlow || modelData.staticHeader || modelData.gridRows.length > 0 ? [] : modelData.static
                                            delegate: ColumnLayout {
                                                required property var modelData
                                                width: parent.width
                                                spacing: 6
                                                Image {
                                                    visible: modelData.image !== ""
                                                    source: modelData.image || ""
                                                    sourceSize.width: 64
                                                    sourceSize.height: 64
                                                    fillMode: Image.PreserveAspectFit
                                                    Layout.preferredWidth: visible ? 64 : 0
                                                    Layout.preferredHeight: visible ? 64 : 0
                                                }
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: modelData.text || ""
                                                    textFormat: modelData.rich ? Text.RichText : Text.AutoText
                                                    color: theme.muted
                                                    font.pixelSize: modelData.role === "example" ? 12 : 11
                                                    wrapMode: Text.WordWrap
                                                    onLinkActivated: link => Qt.openUrlExternally(link)
                                                }
                                            }
                                        }
                                        Text {
                                            width: parent.width
                                            height: visible ? implicitHeight : 0
                                            visible: Boolean(modelData.note)
                                            text: modelData.note || ""
                                            color: theme.muted
                                            font.pixelSize: 11
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Item { Layout.preferredHeight: 6 }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                height: 58
                color: theme.window
                Rectangle { anchors.top: parent.top; width: parent.width; height: 1; color: theme.border }
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 22
                    anchors.rightMargin: 22
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Changes apply when you save.")
                        color: theme.muted
                        font.pixelSize: 11
                    }
                    InspectorButton {
                        objectName: "settingsCancel"
                        label: qsTr("Cancel")
                        onClicked: settings.reject()
                    }
                    InspectorButton {
                        objectName: "settingsSave"
                        label: qsTr("Save")
                        primary: true
                        onClicked: settings.accept()
                    }
                }
            }
        }
    }

}
