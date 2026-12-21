import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

DialogPage {
    id: page
    title: words.title
    summary: words.summary
    readonly property int labelWidth: 96
    property string sortChoice: "original_asc"

    Component.onCompleted: pattern.forceActiveFocus()

    ColumnLayout {
        anchors.fill: parent
        spacing: 12

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: form.implicitHeight + 28
            radius: 14 * theme.corner
            color: theme.panel
            border.color: theme.border

            GridLayout {
                id: form
                anchors { fill: parent; margins: 14 }
                columns: 2
                columnSpacing: 14
                rowSpacing: 10

                FormLabel { text: words.pattern }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 36
                        radius: 8 * theme.corner
                        color: theme.window
                        border.width: pattern.activeFocus ? 1 : 0
                        border.color: theme.accent
                        TextInput {
                            id: pattern
                            objectName: "renamePattern"
                            anchors { fill: parent; leftMargin: 10; rightMargin: 10 }
                            text: dialog.state.pattern
                            color: theme.text
                            selectionColor: theme.accent
                            selectedTextColor: theme.accentText
                            font.pixelSize: 13
                            verticalAlignment: TextInput.AlignVCenter
                            selectByMouse: true
                            activeFocusOnTab: true
                            clip: true
                            Accessible.name: words.pattern
                            onTextEdited: dialog.set_pattern(text)
                            onAccepted: page.acceptIfReady()
                        }
                        Text {
                            anchors { left: parent.left; leftMargin: 10; right: parent.right; rightMargin: 10; verticalCenter: parent.verticalCenter }
                            visible: pattern.text === ""
                            text: words.example
                            color: theme.muted
                            font.pixelSize: 13
                            elide: Text.ElideRight
                        }
                    }
                    DialogButton {
                        objectName: "renameInsertCounter"
                        text: words.insertCounter
                        onClicked: page.insertInto(() => dialog.insert_counter(pattern.selectionStart, pattern.selectionEnd))
                    }
                    DialogButton {
                        objectName: "renameInsertOriginal"
                        text: words.insertOriginal
                        onClicked: page.insertInto(() => dialog.insert_original(pattern.selectionStart, pattern.selectionEnd))
                    }
                }

                FormLabel { text: words.counter }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    RowLayout {
                        spacing: 8
                        InlineLabel { text: words.start }
                        InspectorNumber {
                            objectName: "renameStart"
                            Layout.preferredWidth: 150
                            Layout.fillWidth: false
                            accessibleName: words.start
                            minimum: 0
                            maximum: 999999999
                            value: dialog.state.start
                            onAccepted: value => dialog.set_start(value)
                            Keys.onReturnPressed: page.acceptIfReady()
                            Keys.onEnterPressed: page.acceptIfReady()
                        }
                        InlineLabel { text: words.digits; Layout.leftMargin: 8 }
                        InspectorNumber {
                            objectName: "renameDigits"
                            Layout.preferredWidth: 104
                            Layout.fillWidth: false
                            accessibleName: words.digits
                            minimum: 1
                            maximum: 10
                            value: dialog.state.digits
                            onAccepted: value => dialog.set_digits(value)
                            Keys.onReturnPressed: page.acceptIfReady()
                            Keys.onEnterPressed: page.acceptIfReady()
                        }
                        InlineLabel { text: words.step; Layout.leftMargin: 8 }
                        InspectorNumber {
                            objectName: "renameStep"
                            Layout.preferredWidth: 130
                            Layout.fillWidth: false
                            accessibleName: words.step
                            minimum: 1
                            maximum: 999999999
                            value: dialog.state.step
                            onAccepted: value => dialog.set_step(value)
                            Keys.onReturnPressed: page.acceptIfReady()
                            Keys.onEnterPressed: page.acceptIfReady()
                        }
                        Item { Layout.fillWidth: true }
                    }
                    Hint { text: words.counterHint }
                }

                FormLabel { text: words.options; Layout.minimumHeight: 24 }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 9
                    SettingsToggle {
                        objectName: "renameShowFromNames"
                        Layout.fillWidth: true
                        label: words.showFromNames
                        checked: dialog.state.showFromNames
                        onToggled: checked => dialog.set_show_from_names(checked)
                        HoverHandler { id: showHover }
                        ToolTip.visible: showHover.hovered
                        ToolTip.text: words.showFromNamesTip
                        ToolTip.delay: 500
                    }
                    SettingsToggle {
                        objectName: "renameShareNumbers"
                        Layout.fillWidth: true
                        label: words.shareNumbers
                        checked: dialog.state.shareNumbers
                        onToggled: checked => dialog.set_share_numbers(checked)
                        HoverHandler { id: shareHover }
                        ToolTip.visible: shareHover.hovered
                        ToolTip.text: words.shareNumbersTip
                        ToolTip.delay: 500
                    }
                    Hint { text: words.subtitleNote }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: orderRow.implicitHeight + 16
            radius: 12 * theme.corner
            color: theme.panel
            border.color: theme.border

            RowLayout {
                id: orderRow
                anchors { fill: parent; leftMargin: 14; rightMargin: 8; topMargin: 8; bottomMargin: 8 }
                spacing: 8
                InlineLabel { text: words.sort }
                InspectorSelect {
                    objectName: "renameSortOrder"
                    preferredWidth: 220
                    options: sortOptions
                    selected: page.sortChoice
                    onChosen: value => page.sortChoice = value
                }
                DialogButton {
                    objectName: "renameSort"
                    text: words.sortFiles
                    onClicked: dialog.sort_files(page.sortChoice)
                }
                Item { Layout.fillWidth: true }
                DialogButton {
                    objectName: "renameMoveUp"
                    text: words.moveUp
                    enabled: dialog.state.current > 0
                    onClicked: dialog.move_selected(-1)
                }
                DialogButton {
                    objectName: "renameMoveDown"
                    text: words.moveDown
                    enabled: dialog.state.current >= 0 && dialog.state.current < files.count - 1
                    onClicked: dialog.move_selected(1)
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 120
            color: theme.sunken
            radius: 10 * theme.corner
            border.color: theme.border

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 1
                spacing: 0

                Row {
                    id: header
                    Layout.fillWidth: true
                    Layout.leftMargin: 12
                    Layout.rightMargin: 12 + filesBar.implicitWidth
                    Layout.topMargin: 9
                    Layout.bottomMargin: 7
                    spacing: 12
                    HeaderText { width: page.numberWidth; text: "#" }
                    HeaderText { width: page.columnWidth(header.width); text: words.original }
                    HeaderText { width: page.columnWidth(header.width); text: words.new }
                    HeaderText { width: page.columnWidth(header.width); text: words.subtitles }
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.border }

                ListView {
                    id: files
                    objectName: "renameFiles"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: renameRows
                    currentIndex: dialog.state.current
                    boundsBehavior: Flickable.StopAtBounds
                    activeFocusOnTab: true
                    keyNavigationEnabled: false
                    property int dragFrom: -1
                    property int dropAt: -1
                    ScrollBar.vertical: MediaScrollBar { id: filesBar }
                    FastWheel { flickable: files }
                    Keys.onUpPressed: event => {
                        if (event.modifiers & Qt.AltModifier) dialog.move_selected(-1)
                        else dialog.select_row(Math.max(0, files.currentIndex - 1))
                    }
                    Keys.onDownPressed: event => {
                        if (event.modifiers & Qt.AltModifier) dialog.move_selected(1)
                        else dialog.select_row(Math.min(files.count - 1, files.currentIndex + 1))
                    }
                    onCurrentIndexChanged: if (currentIndex >= 0 && height > 0) positionViewAtIndex(currentIndex, ListView.Contain)

                    delegate: Rectangle {
                        id: row
                        required property int index
                        required property string number
                        required property string original
                        required property string target
                        required property string subtitles
                        readonly property bool current: ListView.isCurrentItem
                        width: files.width - filesBar.implicitWidth
                        implicitHeight: 36
                        radius: 6 * theme.corner
                        color: current ? theme.selected : rowMouse.containsMouse ? theme.panel : "transparent"
                        border.width: current ? 1 : 0
                        border.color: theme.accent
                        opacity: files.dragFrom === index ? 0.5 : 1

                        Row {
                            x: 12
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 12
                            Cell { width: page.numberWidth; text: row.number; color: theme.muted }
                            Item {
                                width: page.columnWidth(header.width)
                                height: originalText.implicitHeight
                                Text {
                                    id: grip
                                    text: "≡"
                                    color: theme.muted
                                    font.pixelSize: 14
                                    anchors.verticalCenter: parent.verticalCenter
                                    HoverHandler { id: gripHover }
                                    ToolTip.visible: gripHover.hovered && files.dragFrom < 0
                                    ToolTip.text: words.dragTip
                                    ToolTip.delay: 500
                                }
                                Cell {
                                    id: originalText
                                    anchors { left: grip.right; leftMargin: 8; right: parent.right }
                                    text: row.original
                                    color: theme.text
                                }
                            }
                            Cell { width: page.columnWidth(header.width); text: row.target; color: theme.text }
                            Cell { width: page.columnWidth(header.width); text: row.subtitles; color: theme.muted }
                        }
                        MouseArea {
                            id: rowMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: files.dragFrom >= 0 ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                            property real pressY: 0
                            onPressed: mouse => { pressY = mouse.y; files.forceActiveFocus() }
                            onPositionChanged: mouse => {
                                if (!pressed)
                                    return
                                if (files.dragFrom < 0 && Math.abs(mouse.y - pressY) > 6)
                                    files.dragFrom = row.index
                                if (files.dragFrom >= 0) {
                                    const point = mapToItem(files.contentItem, mouse.x, mouse.y)
                                    files.dropAt = page.dropIndex(point.y)
                                }
                            }
                            onReleased: {
                                if (files.dragFrom >= 0) {
                                    const from = files.dragFrom, to = files.dropAt
                                    files.dragFrom = -1
                                    files.dropAt = -1
                                    if (to >= 0 && to !== from && to !== from + 1)
                                        dialog.move_row(from, to)
                                } else {
                                    dialog.select_row(row.index)
                                }
                            }
                            onCanceled: { files.dragFrom = -1; files.dropAt = -1 }
                        }
                    }

                    Rectangle {
                        objectName: "renameDropMarker"
                        visible: files.dropAt >= 0
                        parent: files.contentItem
                        x: 4
                        width: files.width - filesBar.implicitWidth - 8
                        height: 2
                        radius: 1
                        color: theme.accent
                        y: files.dropAt < 0 ? 0 : files.dropAt < files.count ? files.itemAtIndex(files.dropAt).y - 1
                           : files.contentHeight - 1
                    }
                }
            }
        }
    }

    footerStart: Text {
        objectName: "renameMessage"
        width: parent ? parent.width : 0
        text: dialog.state.message
        color: theme.muted
        font.pixelSize: 12
        wrapMode: Text.Wrap
        topPadding: 8
    }
    footer: [
        DialogButton {
            objectName: "renameCancel"
            text: words.cancel
            onClicked: dialog.close_dialog()
        },
        DialogButton {
            objectName: "renameAccept"
            primary: true
            text: words.rename
            enabled: dialog.state.ready
            onClicked: dialog.accept_dialog()
        }
    ]

    readonly property int numberWidth: 28
    function columnWidth(rowWidth) {
        return Math.max(80, (rowWidth - numberWidth - 12 * 3) / 3)
    }
    // The row a dragged file goes before, from a point in the list's content: the end of the list below the last row.
    function dropIndex(y) {
        const index = files.indexAt(8, y)
        if (index < 0)
            return y < 0 ? 0 : files.count
        const item = files.itemAtIndex(index)
        return y > item.y + item.height / 2 ? index + 1 : index
    }
    function acceptIfReady() {
        if (dialog.state.ready)
            dialog.accept_dialog()
    }
    function insertInto(insert) {
        insert()
        pattern.forceActiveFocus()
        pattern.cursorPosition = dialog.state.cursor
    }

    component FormLabel: Text {
        Layout.preferredWidth: page.labelWidth
        Layout.minimumHeight: 36
        Layout.alignment: Qt.AlignTop
        verticalAlignment: Text.AlignVCenter
        color: theme.muted
        font.pixelSize: 13
        elide: Text.ElideRight
    }
    component InlineLabel: Text {
        color: theme.muted
        font.pixelSize: 13
    }
    component Hint: Text {
        Layout.fillWidth: true
        color: theme.muted
        font.pixelSize: 12
        wrapMode: Text.Wrap
    }
    component HeaderText: Text {
        color: theme.muted
        font.pixelSize: 11
        font.weight: Font.DemiBold
        font.letterSpacing: 0.6
        font.capitalization: Font.AllUppercase
        elide: Text.ElideRight
    }
    component Cell: Text {
        id: cell
        textFormat: Text.PlainText
        font.pixelSize: 13
        elide: Text.ElideMiddle
        HoverHandler { id: cellHover }
        ToolTip.visible: cellHover.hovered && cell.truncated
        ToolTip.text: cell.text
        ToolTip.delay: 500
    }
}
