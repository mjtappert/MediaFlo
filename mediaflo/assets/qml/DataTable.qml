import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A read-only table for QML dialogs. `columns` lists {title, role, width, pill, wrap}: a column with no width
// shares the room left over, `pill` draws the text as a coloured badge using the row's `level`, and `wrap` lets
// long text take more lines instead of being cut short. Rows come from a RowModel.
Rectangle {
    id: table
    property var columns: []
    property alias model: list.model
    property alias currentIndex: list.currentIndex
    property alias count: list.count
    property alias view: list
    property bool selectable: true
    property string emptyText: ""
    signal activated(int row)
    readonly property int cellSpacing: 12
    readonly property real fixedWidth: {
        var total = 0
        for (var i = 0; i < columns.length; ++i)
            total += columns[i].width || 0
        return total
    }
    readonly property int stretchCount: {
        var count = 0
        for (var i = 0; i < columns.length; ++i)
            if (!columns[i].width)
                ++count
        return count
    }
    function columnWidth(index, rowWidth) {
        var column = columns[index]
        if (column.width)
            return column.width
        var free = rowWidth - fixedWidth - cellSpacing * Math.max(0, columns.length - 1)
        return Math.max(80, free / Math.max(1, stretchCount))
    }

    color: theme.sunken
    radius: 10 * theme.corner
    border.color: theme.border
    implicitHeight: 200

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 1
        spacing: 0

        Row {
            id: header
            Layout.fillWidth: true
            Layout.leftMargin: 12
            Layout.rightMargin: 12 + listBar.implicitWidth
            Layout.topMargin: 9
            Layout.bottomMargin: 7
            spacing: table.cellSpacing
            Repeater {
                model: table.columns
                Text {
                    required property var modelData
                    required property int index
                    width: table.columnWidth(index, header.width)
                    text: modelData.title.toUpperCase()
                    color: theme.muted
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    font.letterSpacing: 0.6
                    elide: Text.ElideRight
                }
            }
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 1
            color: theme.border
        }
        ListView {
            id: list
            objectName: "dataTable"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            currentIndex: -1
            boundsBehavior: Flickable.StopAtBounds
            keyNavigationEnabled: table.selectable
            focus: true
            ScrollBar.vertical: MediaScrollBar { id: listBar }
            FastWheel { flickable: list }

            delegate: Rectangle {
                id: row
                required property var model
                required property int index
                readonly property bool current: table.selectable && ListView.isCurrentItem
                width: list.width - listBar.implicitWidth
                implicitHeight: Math.max(36, cells.implicitHeight + 16)
                color: current ? theme.selected : rowHover.hovered ? theme.panel : "transparent"
                border.width: current ? 1 : 0
                border.color: theme.accent
                radius: 6 * theme.corner
                HoverHandler { id: rowHover }
                TapHandler {
                    enabled: table.selectable
                    onTapped: { list.currentIndex = row.index; list.forceActiveFocus() }
                    onDoubleTapped: table.activated(row.index)
                }
                Row {
                    id: cells
                    x: 12
                    width: parent.width - 24
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: table.cellSpacing
                    Repeater {
                        model: table.columns
                        Item {
                            id: cell
                            required property var modelData
                            required property int index
                            readonly property string value: String(row.model[modelData.role] === undefined ? "" : row.model[modelData.role])
                            width: table.columnWidth(index, cells.width)
                            implicitHeight: modelData.pill ? pill.implicitHeight : label.implicitHeight
                            height: implicitHeight
                            anchors.verticalCenter: parent.verticalCenter
                            Rectangle {
                                id: pill
                                visible: cell.modelData.pill === true && cell.value !== ""
                                readonly property color tint: theme[row.model.level] || theme.muted
                                implicitWidth: Math.min(cell.width, pillText.implicitWidth + 18)
                                implicitHeight: pillText.implicitHeight + 6
                                width: implicitWidth
                                radius: theme.corner > 0 ? height / 2 : 2
                                color: Qt.rgba(tint.r, tint.g, tint.b, 0.18)
                                border.color: Qt.rgba(tint.r, tint.g, tint.b, 0.5)
                                Text {
                                    id: pillText
                                    anchors.centerIn: parent
                                    width: Math.min(implicitWidth, cell.width - 18)
                                    text: cell.value
                                    textFormat: Text.PlainText
                                    color: theme.text
                                    font.pixelSize: 12
                                    font.weight: Font.DemiBold
                                    elide: Text.ElideRight
                                }
                            }
                            Text {
                                id: label
                                visible: !cell.modelData.pill
                                width: cell.width
                                text: cell.value
                                textFormat: Text.PlainText
                                color: cell.index === 0 ? theme.text : theme.muted
                                font.pixelSize: 13
                                wrapMode: cell.modelData.wrap ? Text.Wrap : Text.NoWrap
                                elide: cell.modelData.wrap ? Text.ElideNone : Text.ElideMiddle
                                HoverHandler { id: cellHover }
                                ToolTip.visible: cellHover.hovered && label.truncated
                                ToolTip.text: cell.value
                                ToolTip.delay: 500
                            }
                        }
                    }
                }
            }
        }
    }
    Text {
        anchors.centerIn: parent
        width: parent.width - 40
        visible: list.count === 0 && table.emptyText !== ""
        text: table.emptyText
        color: theme.muted
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
    }
}
