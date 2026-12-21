import QtQuick
import QtQuick.Controls

// The file list. `files` holds a row per file (see queue_view.py); `queue` carries clicks, keys, drops, and column
// changes back to Python, and gives the columns in their order with their widths.
FocusScope {
    id: root
    focus: true

    readonly property var columns: queue.columns
    readonly property bool compact: list.width < 650
    readonly property int headerHeight: compact ? 6 : 40
    readonly property int rowHeight: compact ? 78 : 58
    readonly property int inset: 6
    readonly property var columnWidths: effectiveColumnWidths()
    readonly property int subtitlesColumn: columns.find(column => column.key === "subtitles")?.logical ?? -1
    property bool dropping: false
    property int dragRow: -1
    property int dropRow: -1

    function effectiveColumnWidths() {
        if (compact || !columns.length)
            return []
        var widths = columns.map(column => column.width)
        var minimums = columns.map(column => column.key === "name" ? 250 : 72)
        var name = columns.findIndex(column => column.key === "name")
        var total = 0, flexible = 0
        for (var i = 0; i < widths.length; ++i) {
            widths[i] = Math.max(widths[i], minimums[i])
            total += widths[i]
            flexible += widths[i] - minimums[i]
        }
        var spare = list.width - total
        if (spare < 0 && flexible > 0) {
            for (var j = 0; j < widths.length; ++j)
                widths[j] += spare * (widths[j] - minimums[j]) / flexible
        } else if (spare > 0) {
            var nameShare = name < 0 ? 0 : spare * 0.75
            if (name >= 0)
                widths[name] += nameShare
            widths[widths.length - 1] += spare - nameShare
        }
        return widths
    }

    // The row last scrolled to stays in view while the layout settles, until the list is scrolled by hand.
    property int keptRow: -1

    function showRow(row) {
        keptRow = row
        list.positionViewAtIndex(row, ListView.Contain)
    }

    function scene(item, x, y) {
        var point = item.mapToItem(null, x, y)
        return Qt.point(Math.round(point.x), Math.round(point.y))
    }

    component FileNames: Column {
        required property Item entry
        spacing: 3
        Text {
            objectName: "proposedName"
            width: parent.width
            text: parent.entry.name
            color: theme.text
            font.pixelSize: 14
            font.weight: parent.entry.nameBold ? Font.Bold : Font.DemiBold
            elide: Text.ElideMiddle
        }
        Text {
            objectName: "proposedDetail"
            width: parent.width
            visible: text !== ""
            text: parent.entry.detail
            color: theme.muted
            font.pixelSize: 12
            elide: Text.ElideMiddle
        }
    }

    component CellTip: HoverHandler {
        id: handler
        required property int rowIndex
        property int columnIndex: -1
        property string words
        onHoveredChanged: if (!hovered) queue.tip(-1, -1, 0, 0, "")
        property Timer tooltipTimer: Timer {
            interval: 700
            running: handler.hovered && handler.words !== "" && !root.dropping && root.dragRow < 0
            onTriggered: {
                var at = handler.point.position
                var p = root.scene(handler.parent, at.x, at.y)
                queue.tip(handler.rowIndex, handler.columnIndex, p.x, p.y + 16, handler.words)
            }
        }
    }

    Rectangle {
        anchors.fill: parent
        radius: 14 * theme.corner
        color: theme.sunken
        border.color: Qt.rgba(theme.text.r, theme.text.g, theme.text.b, 0.08)
        clip: true

        // Column headings: drag one to move its column, or its right edge to change the width.
        Item {
            id: header
            width: parent.width
            height: root.headerHeight
            visible: !root.compact
            z: 2
            Row {
                x: root.inset
                Repeater {
                    model: root.compact ? [] : root.columns
                    delegate: Item {
                        id: heading
                        required property var modelData
                        required property int index
                        width: root.columnWidths[index]
                        height: root.headerHeight
                        property real offset: 0
                        z: move.drag.active ? 3 : 1

                        Text {
                            x: 14 + heading.offset
                            width: Math.max(0, heading.width - 24)
                            anchors.verticalCenter: parent.verticalCenter
                            text: heading.modelData.title.toUpperCase()
                            elide: Text.ElideRight
                            color: move.containsMouse || move.pressed ? theme.text : theme.muted
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                            font.letterSpacing: 0.8
                            opacity: move.drag.active ? 0.75 : 1
                            Behavior on color { ColorAnimation { duration: 120 } }
                        }
                        MouseArea {
                            id: move
                            anchors.fill: parent
                            anchors.rightMargin: 6
                            hoverEnabled: true
                            property real startX: 0
                            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                            onPressed: mouse => startX = mouse.x
                            onPositionChanged: mouse => { if (pressed) heading.offset = mouse.x - startX }
                            onReleased: mouse => {
                                var centre = heading.x + heading.width / 2 + heading.offset
                                var left = 0
                                var position = root.columns.length - 1
                                for (var k = 0; k < root.columns.length; ++k) {
                                    var width = root.columnWidths[k]
                                    if (centre < left + width) { position = k; break }
                                    left += width
                                }
                                heading.offset = 0
                                if (Math.abs(mouse.x - startX) > 12)
                                    queue.moveColumn(heading.modelData.logical, position)
                            }
                            onCanceled: heading.offset = 0
                            Timer {
                                interval: 700
                                running: move.containsMouse && !move.pressed
                                onTriggered: {
                                    var p = root.scene(move, move.mouseX, move.height)
                                    queue.tip(-1, -1, p.x, p.y + 4, queue.headerTip)
                                }
                            }
                            onExited: queue.tip(-1, -1, 0, 0, "")
                        }
                        // The edge between two headings changes the width of the column on its left.
                        MouseArea {
                            id: resizeHandle
                            objectName: "resizeColumn_" + heading.modelData.logical
                            visible: heading.index < root.columns.length - 1
                            width: 10
                            height: parent.height
                            anchors.right: parent.right
                            anchors.rightMargin: -5
                            z: 4
                            hoverEnabled: true
                            cursorShape: Qt.SplitHCursor
                            property real startX: 0
                            property real startWidth: 0
                            property real offset: 0
                            onPressed: mouse => { startX = mapToItem(header, mouse.x, 0).x; startWidth = heading.modelData.width }
                            onPositionChanged: mouse => {
                                if (pressed)
                                    offset = mapToItem(header, mouse.x, 0).x - startX
                            }
                            onReleased: mouse => {
                                var delta = mapToItem(header, mouse.x, 0).x - startX
                                offset = 0
                                if (delta !== 0)
                                    queue.resizeColumn(heading.modelData.logical, Math.round(startWidth + delta))
                            }
                            onCanceled: offset = 0
                            Rectangle {
                                anchors.centerIn: parent
                                anchors.horizontalCenterOffset: resizeHandle.offset
                                width: 1
                                height: parent.height - 20
                                color: theme.border
                                opacity: parent.containsMouse || parent.pressed ? 1 : 0
                                Behavior on opacity { NumberAnimation { duration: 120 } }
                            }
                        }
                    }
                }
            }
        }

        ListView {
            id: list
            objectName: "files"
            anchors { fill: parent; topMargin: root.headerHeight; leftMargin: root.inset; rightMargin: root.inset + queueBar.implicitWidth; bottomMargin: root.inset }
            clip: true
            focus: true
            model: files
            boundsBehavior: Flickable.StopAtBounds
            reuseItems: true
            cacheBuffer: 400
            onHeightChanged: if (root.keptRow >= 0 && root.keptRow < count) positionViewAtIndex(root.keptRow, ListView.Contain)
            onMovementStarted: root.keptRow = -1
            ScrollBar.vertical: MediaScrollBar {
                id: queueBar
                objectName: "queueScrollbar"
                parent: list.parent
                x: list.x + list.width
                y: list.y
                height: list.height
            }

            Keys.onPressed: event => {
                event.accepted = queue.key(event.key, event.modifiers, Math.floor(list.height / root.rowHeight) - 1)
            }

            delegate: Item {
                id: row
                required property int index
                required property string status
                required property string statusLevel
                required property string statusTip
                required property string name
                required property string detail
                required property bool nameBold
                required property string nameTip
                required property string subtitles
                required property string subtitlesLevel
                required property string subtitlesTip
                required property bool hasSubtitleInfo
                required property bool concern
                required property string size
                required property string sizeTip
                required property color tint
                required property bool shown
                required property bool selected
                required property bool current

                width: list.width
                height: shown ? root.rowHeight : 0
                visible: shown

                // Each file is a rounded card: tinted by its state, lifted on hover, accent-edged when selected.
                Rectangle {
                    anchors { fill: parent; topMargin: 1; bottomMargin: 1 }
                    radius: 10 * theme.corner
                    color: row.tint
                    visible: row.tint.a > 0 && !row.selected
                }
                Rectangle {
                    id: card
                    anchors { fill: parent; topMargin: 1; bottomMargin: 1 }
                    radius: 10 * theme.corner
                    color: row.selected ? Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.16)
                                        : (rowHover.hovered ? Qt.rgba(theme.text.r, theme.text.g, theme.text.b, 0.045) : "transparent")
                    border.width: row.selected ? 1 : 0
                    border.color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, row.current ? 0.7 : 0.4)
                    Behavior on color { ColorAnimation { duration: 140 } }
                    Behavior on border.color { ColorAnimation { duration: 140 } }
                }
                // The file being reviewed has an accent edge.
                Rectangle {
                    width: 3
                    height: parent.height - 22
                    anchors.verticalCenter: parent.verticalCenter
                    x: 4
                    radius: 1.5
                    color: theme.accent
                    opacity: row.current ? 1 : 0
                    scale: row.current ? 1 : 0.4
                    Behavior on opacity { NumberAnimation { duration: 160 } }
                    Behavior on scale { NumberAnimation { duration: 200; easing.type: Easing.OutBack } }
                }

                Column {
                    visible: root.compact
                    anchors { left: parent.left; right: parent.right; leftMargin: 14; rightMargin: 14; verticalCenter: parent.verticalCenter }
                    spacing: 5

                    FileNames {
                        width: parent.width
                        entry: row
                        CellTip { rowIndex: row.index; words: row.nameTip }
                    }

                    Row {
                        width: parent.width
                        spacing: 8
                        StatusPill {
                            id: compactStatus
                            width: Math.min(implicitWidth, compactSubtitle.visible ? parent.width * 0.44 : parent.width)
                            label: row.status
                            level: row.statusLevel
                            CellTip { rowIndex: row.index; words: row.statusTip }
                        }
                        StatusPill {
                            id: compactSubtitle
                            objectName: "compactSubtitle"
                            visible: row.hasSubtitleInfo
                            width: Math.max(0, Math.min(implicitWidth, parent.width - compactStatus.width - parent.spacing))
                            label: row.subtitles
                            level: row.subtitlesLevel
                            CellTip {
                                rowIndex: row.index
                                columnIndex: root.subtitlesColumn
                                words: row.subtitlesTip
                                cursorShape: row.concern ? Qt.PointingHandCursor : Qt.ArrowCursor
                            }
                        }
                    }
                }

                Row {
                    height: parent.height
                    visible: !root.compact
                    Repeater {
                        model: root.compact ? [] : root.columns
                        delegate: Item {
                            id: cell
                            required property var modelData
                            required property int index
                            readonly property string key: modelData.key
                            width: root.columnWidths[index]
                            height: row.height
                            clip: true

                            StatusPill {
                                objectName: cell.key === "subtitles" ? "wideSubtitle" : ""
                                visible: cell.key === "status" || (cell.key === "subtitles" && row.hasSubtitleInfo)
                                x: 14
                                width: Math.max(0, Math.min(implicitWidth, cell.width - 24))
                                anchors.verticalCenter: parent.verticalCenter
                                label: cell.key === "status" ? row.status : row.subtitles
                                level: cell.key === "status" ? row.statusLevel : row.subtitlesLevel
                            }
                            Text {
                                visible: cell.key === "size"
                                anchors { left: parent.left; right: parent.right; leftMargin: 14; rightMargin: 10; verticalCenter: parent.verticalCenter }
                                text: row.size
                                elide: Text.ElideRight
                                color: theme.text
                                opacity: 0.8
                                font.pixelSize: 13
                                font.features: { "tnum": 1 }
                            }

                            FileNames {
                                visible: cell.key === "name"
                                anchors { left: parent.left; right: parent.right; leftMargin: 14; rightMargin: 10; verticalCenter: parent.verticalCenter }
                                entry: row
                            }

                            CellTip {
                                rowIndex: row.index
                                columnIndex: cell.modelData.logical
                                words: cell.key === "status" ? row.statusTip : cell.key === "name" ? row.nameTip
                                     : cell.key === "subtitles" ? row.subtitlesTip : row.sizeTip
                                cursorShape: cell.key === "subtitles" && row.concern ? Qt.PointingHandCursor : Qt.ArrowCursor
                            }
                        }
                    }
                }

                HoverHandler { id: rowHover }
                MouseArea {
                    id: hover
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    // Dragging a row moves it rather than scrolling the list; the wheel and scroll bar scroll.
                    preventStealing: true
                    property point pressedAt
                    onPressed: mouse => {
                        list.forceActiveFocus()
                        pressedAt = Qt.point(mouse.x, mouse.y)
                        if (mouse.button === Qt.RightButton) {
                            var p = root.scene(hover, mouse.x, mouse.y)
                            queue.contextMenu(row.index, p.x, p.y)
                        } else if (!(row.selected && mouse.modifiers === Qt.NoModifier)) {
                            queue.click(row.index, mouse.modifiers)
                        }
                    }
                    onPositionChanged: mouse => {
                        if (!pressed || mouse.buttons !== Qt.LeftButton)
                            return
                        if (root.dragRow < 0 && Math.abs(mouse.y - pressedAt.y) > 10 && mouse.modifiers === Qt.NoModifier)
                            root.dragRow = row.index
                        if (root.dragRow >= 0) {
                            var y = mapToItem(list.contentItem, mouse.x, mouse.y).y
                            var target = list.indexAt(10, y)
                            if (target < 0)
                                target = y < 0 ? 0 : list.count
                            else if (y > list.itemAtIndex(target).y + root.rowHeight / 2)
                                target += 1
                            root.dropRow = target
                        }
                    }
                    onReleased: mouse => {
                        if (root.dragRow >= 0) {
                            queue.moveRow(root.dragRow, root.dropRow)
                        } else if (mouse.button === Qt.LeftButton) {
                            // A click on an already selected file selects it alone once the button is let go, so a
                            // drag can move it first.
                            if (row.selected && mouse.modifiers === Qt.NoModifier)
                                queue.click(row.index, mouse.modifiers)
                            if (root.compact) {
                                var point = mapToItem(compactSubtitle, mouse.x, mouse.y)
                                if (compactSubtitle.visible && root.subtitlesColumn >= 0 && compactSubtitle.contains(point))
                                    queue.cellClicked(row.index, root.subtitlesColumn)
                            } else {
                                var x = mapToItem(row, mouse.x, 0).x, left = 0
                                for (var i = 0; i < root.columns.length; ++i) {
                                    var w = root.columnWidths[i]
                                    if (x < left + w) { queue.cellClicked(row.index, root.columns[i].logical); break }
                                    left += w
                                }
                            }
                        }
                        root.dragRow = -1
                        root.dropRow = -1
                    }
                    onCanceled: { root.dragRow = -1; root.dropRow = -1 }
                }
            }

            // Where a dragged row will go.
            Rectangle {
                visible: root.dragRow >= 0 && root.dropRow >= 0
                parent: list.contentItem
                z: 5
                x: 8
                width: list.width - 16
                height: 3
                radius: 1.5
                color: theme.accent
                y: {
                    if (root.dropRow < 0) return 0
                    var item = list.itemAtIndex(Math.min(root.dropRow, list.count - 1))
                    if (!item) return 0
                    return (root.dropRow >= list.count ? item.y + item.height : item.y) - 1
                }
            }
        }

        // The empty list: a dashed outline around how to start, which lights up while files are dragged over it.
        Item {
            id: empty
            anchors.fill: parent
            anchors.topMargin: root.headerHeight
            clip: true
            visible: list.count === 0
            opacity: visible ? 1 : 0
            Canvas {
                id: outline
                anchors.fill: parent
                anchors.margins: 18
                property color stroke: root.dropping ? theme.rename : theme.muted
                property real corner: 14 * theme.corner
                onStrokeChanged: requestPaint()
                onCornerChanged: requestPaint()
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                onPaint: {
                    var ctx = getContext("2d")
                    ctx.reset()
                    ctx.lineWidth = 2
                    ctx.setLineDash([5, 4])
                    ctx.strokeStyle = stroke
                    if (root.dropping)
                        ctx.fillStyle = Qt.rgba(stroke.r, stroke.g, stroke.b, 0.12)
                    var r = corner, w = width - 2, h = height - 2
                    ctx.beginPath()
                    ctx.roundedRect(1, 1, w, h, r, r)
                    if (root.dropping)
                        ctx.fill()
                    ctx.stroke()
                }
                Connections {
                    target: root
                    function onDroppingChanged() { outline.requestPaint() }
                }
            }
            // The whole welcome, measured to see whether it fits inside the outline.
            Text {
                id: fullWelcome
                visible: false
                width: parent.width - 60
                textFormat: Text.RichText
                wrapMode: Text.WordWrap
                text: queue.welcome
            }
            Text {
                anchors.centerIn: parent
                width: parent.width - 60
                horizontalAlignment: Text.AlignHCenter
                textFormat: Text.RichText
                wrapMode: Text.WordWrap
                text: fullWelcome.implicitHeight <= empty.height - 56 ? queue.welcome : queue.welcomeShort
                color: root.dropping ? theme.text : theme.muted
                scale: root.dropping ? 1.04 : 1
                Behavior on scale { NumberAnimation { duration: 180; easing.type: Easing.OutQuad } }
            }
        }

        DropArea {
            anchors.fill: parent
            onEntered: drag => {
                root.dropping = drag.hasUrls
                if (!drag.hasUrls) drag.accepted = false
            }
            onExited: root.dropping = false
            onDropped: drop => {
                root.dropping = false
                if (drop.hasUrls) {
                    queue.dropUrls(drop.urls)
                    drop.acceptProposedAction()
                }
            }
        }
    }
}
