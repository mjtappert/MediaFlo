import QtQuick

// The file list. `files` holds a row per file (see queue_view.py); `queue` carries clicks, keys, drops, and column
// changes back to Python, and gives the columns in their order with their widths. `bolts` maps a level to the
// lightning bolt picture for fast start.
FocusScope {
    id: root
    focus: true

    readonly property var columns: queue.columns
    readonly property int headerHeight: 40
    readonly property int rowHeight: 58
    readonly property int inset: 6
    property bool dropping: false
    property int dragRow: -1
    property int dropRow: -1

    // The name column gives up width when the list is too narrow for every column, down to a point, so the narrow
    // columns after it stay in view; the last column takes up any width left over.
    function columnWidth(i) {
        var others = 0, name = -1
        for (var j = 0; j < columns.length; ++j) {
            if (columns[j].key === "name") name = j
            else others += columns[j].width
        }
        var nameWidth = name < 0 ? 0 : Math.max(Math.min(columns[name].width, 150), Math.min(columns[name].width, list.width - others))
        if (i === name && i < columns.length - 1)
            return nameWidth
        if (i < columns.length - 1)
            return columns[i].width
        var used = 0
        for (var k = 0; k < columns.length - 1; ++k)
            used += k === name ? nameWidth : columns[k].width
        return Math.max(i === name ? nameWidth : columns[i].width, list.width - used)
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

    component Pill: Rectangle {
        property string label
        property string level: "muted"
        readonly property color tone: theme[level] !== undefined ? theme[level] : theme.muted
        height: 24
        width: pillText.implicitWidth + 33
        radius: height / 2
        color: Qt.rgba(tone.r, tone.g, tone.b, 0.16)
        border.width: 1
        border.color: Qt.rgba(tone.r, tone.g, tone.b, 0.32)
        Behavior on color { ColorAnimation { duration: 180 } }
        Rectangle {
            x: 10; anchors.verticalCenter: parent.verticalCenter
            width: 7; height: 7; radius: 3.5
            color: parent.tone
        }
        Text {
            id: pillText
            x: 23; anchors.verticalCenter: parent.verticalCenter
            text: parent.label
            color: theme.text
            font.pixelSize: 12
            font.weight: Font.DemiBold
        }
    }

    Rectangle {
        anchors.fill: parent
        radius: 14
        color: theme.sunken
        border.color: Qt.rgba(theme.text.r, theme.text.g, theme.text.b, 0.08)
        clip: true

        // Column headings: drag one to move its column, or its right edge to change the width.
        Item {
            id: header
            width: parent.width
            height: root.headerHeight
            z: 2
            Row {
                x: root.inset
                Repeater {
                    model: root.columns
                    delegate: Item {
                        id: heading
                        required property var modelData
                        required property int index
                        width: root.columnWidth(index)
                        height: root.headerHeight
                        property real offset: 0
                        z: move.drag.active ? 3 : 1

                        Text {
                            x: 14 + heading.offset
                            anchors.verticalCenter: parent.verticalCenter
                            text: heading.modelData.title.toUpperCase()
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
                                    var width = root.columnWidth(k)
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
                            visible: heading.index < root.columns.length - 1
                            width: 10
                            height: parent.height
                            anchors.right: parent.right
                            anchors.rightMargin: -5
                            z: 4
                            hoverEnabled: true
                            cursorShape: Qt.SplitHCursor
                            property real startX: 0
                            property int startWidth: 0
                            onPressed: mouse => { startX = mapToItem(header, mouse.x, 0).x; startWidth = heading.modelData.width }
                            onPositionChanged: mouse => {
                                if (pressed)
                                    queue.resizeColumn(heading.modelData.logical, startWidth + mapToItem(header, mouse.x, 0).x - startX)
                            }
                            Rectangle {
                                anchors.centerIn: parent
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
            anchors { fill: parent; topMargin: root.headerHeight; leftMargin: root.inset; rightMargin: root.inset; bottomMargin: root.inset }
            clip: true
            focus: true
            model: files
            boundsBehavior: Flickable.StopAtBounds
            reuseItems: true
            cacheBuffer: 400
            onHeightChanged: if (root.keptRow >= 0 && root.keptRow < count) positionViewAtIndex(root.keptRow, ListView.Contain)
            onMovementStarted: root.keptRow = -1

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
                required property bool nameMuted
                required property bool nameBold
                required property string nameTip
                required property string bolt
                required property string images
                required property string imagesLevel
                required property string subtitles
                required property string subtitlesLevel
                required property string subtitlesTip
                required property bool concern
                required property color concernTint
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
                    radius: 10
                    color: row.tint
                    visible: row.tint.a > 0 && !row.selected
                }
                Rectangle {
                    id: card
                    anchors { fill: parent; topMargin: 1; bottomMargin: 1 }
                    radius: 10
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

                Row {
                    height: parent.height
                    Repeater {
                        model: root.columns
                        delegate: Item {
                            id: cell
                            required property var modelData
                            required property int index
                            readonly property string key: modelData.key
                            width: root.columnWidth(index)
                            height: row.height
                            clip: true

                            Rectangle {
                                anchors { fill: parent; topMargin: 6; bottomMargin: 6; rightMargin: 6 }
                                radius: 8
                                visible: cell.key === "subtitles" && row.concern
                                color: row.concernTint
                            }

                            Pill {
                                visible: cell.key === "status"
                                x: 14
                                anchors.verticalCenter: parent.verticalCenter
                                label: row.status
                                level: row.statusLevel
                            }
                            Pill {
                                visible: cell.key === "subtitles"
                                x: 14
                                anchors.verticalCenter: parent.verticalCenter
                                label: row.subtitles
                                level: row.subtitlesLevel
                                scale: subtitleHover.hovered && row.concern ? 1.05 : 1
                                Behavior on scale { NumberAnimation { duration: 120 } }
                            }
                            Text {
                                visible: cell.key === "size"
                                anchors { left: parent.left; leftMargin: 14; verticalCenter: parent.verticalCenter }
                                text: row.size
                                color: theme.text
                                opacity: 0.8
                                font.pixelSize: 13
                                font.features: { "tnum": 1 }
                            }

                            Item {
                                visible: cell.key === "name"
                                anchors { fill: parent; leftMargin: 14; rightMargin: 10 }
                                // Fast start always has its own slot at the right edge, so the bolts line up from row to row
                                // whether or not a file has new images.
                                Item {
                                    id: boltSlot
                                    width: 22; height: 22
                                    anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                                    Image {
                                        anchors.fill: parent
                                        visible: row.bolt !== ""
                                        source: row.bolt !== "" ? bolts[row.bolt] : ""
                                        sourceSize: Qt.size(44, 44)
                                    }
                                }
                                Pill {
                                    id: imagesPill
                                    visible: row.images !== ""
                                    anchors { right: boltSlot.left; rightMargin: 10; verticalCenter: parent.verticalCenter }
                                    label: row.images
                                    level: row.imagesLevel
                                }
                                Column {
                                    anchors { left: parent.left; right: imagesPill.visible ? imagesPill.left : boltSlot.left
                                              rightMargin: 8; verticalCenter: parent.verticalCenter }
                                    spacing: 3
                                    Text {
                                        width: parent.width
                                        text: row.name
                                        color: row.nameMuted ? theme.muted : theme.text
                                        font.pixelSize: 14
                                        font.weight: row.nameBold ? Font.Bold : (row.nameMuted ? Font.Normal : Font.DemiBold)
                                        elide: Text.ElideMiddle
                                    }
                                    Text {
                                        width: parent.width
                                        visible: text !== ""
                                        text: row.detail
                                        color: theme.muted
                                        font.pixelSize: 12
                                        elide: Text.ElideMiddle
                                    }
                                }
                            }

                            HoverHandler {
                                id: subtitleHover
                                cursorShape: cell.key === "subtitles" && row.concern ? Qt.PointingHandCursor : Qt.ArrowCursor
                                readonly property string tipText: cell.key === "status" ? row.statusTip : cell.key === "name" ? row.nameTip
                                                                 : cell.key === "subtitles" ? row.subtitlesTip : row.sizeTip
                                onHoveredChanged: if (!hovered) queue.tip(-1, -1, 0, 0, "")
                            }
                            Timer {
                                interval: 700
                                running: subtitleHover.hovered && !root.dropping && root.dragRow < 0
                                onTriggered: {
                                    var at = subtitleHover.point.position
                                    var p = root.scene(cell, at.x, at.y)
                                    queue.tip(row.index, cell.modelData.logical, p.x, p.y + 16, subtitleHover.tipText)
                                }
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
                            var x = mapToItem(row, mouse.x, 0).x, left = 0
                            for (var i = 0; i < root.columns.length; ++i) {
                                var w = root.columnWidth(i)
                                if (x < left + w) { queue.cellClicked(row.index, root.columns[i].logical); break }
                                left += w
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

        // A thin scroll bar that shows while the list moves.
        Rectangle {
            anchors.right: parent.right
            anchors.rightMargin: 2
            width: 4
            radius: 2.5
            color: theme.muted
            visible: list.visibleArea.heightRatio < 1
            opacity: list.moving || scrollHover.containsMouse ? 0.75 : 0.35
            y: root.headerHeight + 4 + list.visibleArea.yPosition * (list.height - 8)
            height: Math.max(24, list.visibleArea.heightRatio * (list.height - 8))
            Behavior on opacity { NumberAnimation { duration: 200 } }
            MouseArea {
                id: scrollHover
                anchors.fill: parent
                anchors.margins: -4
                hoverEnabled: true
                property real startY: 0
                property real startContent: 0
                onPressed: mouse => { startY = mapToItem(root, 0, mouse.y).y; startContent = list.contentY }
                onPositionChanged: mouse => {
                    if (pressed) {
                        var moved = mapToItem(root, 0, mouse.y).y - startY
                        list.contentY = Math.max(0, Math.min(list.contentHeight - list.height,
                                                             startContent + moved / list.visibleArea.heightRatio))
                    }
                }
            }
        }

        // The empty list: a dashed outline around how to start, which lights up while files are dragged over it.
        Item {
            anchors.fill: parent
            anchors.topMargin: root.headerHeight
            visible: list.count === 0
            opacity: visible ? 1 : 0
            Canvas {
                id: outline
                anchors.fill: parent
                anchors.margins: 18
                property color stroke: root.dropping ? theme.rename : theme.muted
                onStrokeChanged: requestPaint()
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
                    var r = 14, w = width - 2, h = height - 2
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
            Text {
                anchors.centerIn: parent
                width: parent.width - 60
                horizontalAlignment: Text.AlignHCenter
                textFormat: Text.RichText
                wrapMode: Text.WordWrap
                text: queue.welcome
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
