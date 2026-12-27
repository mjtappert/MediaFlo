import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

// AutomationFlo's schematic: how files move into, through, and out of MediaFlo, in five lanes, with an arrow for each
// way files go and a card for the tile chosen (see flow.py). `controller` opens what a card links to; `compact` is the
// Settings page's small view, with icons and names only.
Rectangle {
    id: board
    property var flow: ({ nodes: [], edges: [], lanes: [] })
    property bool compact: false
    property var controller: null
    property var labels: ({})
    property string openNode: ""
    // The tile under the pointer; it, or else the tile chosen, has its arrows drawn bolder, in a plugin's own color,
    // with the rest faded.
    property string hoverNode: ""
    readonly property string focusNode: hoverNode || openNode
    readonly property var focusTile: focusNode ? find(focusNode) : null
    // The tiles an arrow joins to the one in focus, the one in focus included.
    readonly property var focusLinked: {
        const linked = {}
        if (focusNode) {
            linked[focusNode] = true
            for (const edge of edges)
                if (edge.from === focusNode || edge.to === focusNode) {
                    linked[edge.from] = true
                    linked[edge.to] = true
                }
        }
        return linked
    }
    function inFocus(edge) { return !focusNode || edge.from === focusNode || edge.to === focusNode }
    signal tileChosen(string id)

    readonly property var nodes: flow.nodes || []
    readonly property var edges: flow.edges || []
    readonly property var lanes: flow.lanes || []
    readonly property real laneWidth: width / Math.max(1, lanes.length)
    readonly property real nodeWidth: Math.max(80, Math.min(compact ? 120 : 210, laneWidth - (compact ? 18 : 34)))
    readonly property real headroom: compact ? 30 : 46
    readonly property real tileHeight: compact ? 58 : 76
    readonly property real hubHeight: compact ? 118 : 150

    radius: 14 * theme.corner
    color: theme.panel
    border.color: theme.border
    clip: true
    objectName: "automationFlo"

    function find(id) { return nodes.find(node => node.id === id) || null }
    function tall(node) { return node && node.id === "mediaflo" ? hubHeight : tileHeight }
    function laneX(lane) { return lane * laneWidth + (laneWidth - nodeWidth) / 2 }
    function step(lane) {
        const count = nodes.filter(node => node.lane === lane).length
        return (height - headroom - 14) / Math.max(1, count)
    }
    function nodeY(node) {
        const each = step(node.lane)
        return headroom + node.laneIndex * each + Math.max(0, each - tall(node)) / 2
    }
    // The height nearest `wanted` at which a line from lane `first` to lane `last` passes no tile in any of them, or
    // the gap flow.py chose in the first when there is none.
    function clearY(first, last, k, wanted) {
        const clear = compact ? 8 : 14
        const blocked = nodes.filter(node => node.lane >= first && node.lane <= last)
            .map(node => [nodeY(node) - clear, nodeY(node) + tall(node) + clear]).sort((a, b) => a[0] - b[0])
        const free = []
        let from = headroom
        for (const [top, bottom] of blocked) {
            if (top > from)
                free.push([from, top])
            from = Math.max(from, bottom)
        }
        if (height - 14 > from)
            free.push([from, height - 14])
        let best = null
        for (const [top, bottom] of free) {
            const y = Math.max(top, Math.min(bottom, wanted))
            if (best === null || Math.abs(y - wanted) < Math.abs(best - wanted))
                best = y
        }
        return best === null ? gapY(first, k, wanted) : best
    }
    // Where an arrow crosses a lane in gap k, the space between tile k - 1 and tile k (or the lane's top or bottom):
    // as near the height it wants as that gap allows, keeping clear of the tiles on either side, so an arrow past a
    // lone tile hugs it rather than running out to the edge of the board.
    function gapY(lane, k, wanted) {
        const members = nodes.filter(node => node.lane === lane).sort((a, b) => a.laneIndex - b.laneIndex)
        const clear = compact ? 8 : 14
        const above = k > 0 && members[k - 1] ? nodeY(members[k - 1]) + tall(members[k - 1]) + clear : headroom
        const below = k < members.length && members[k] ? nodeY(members[k]) - clear : height - 14
        return above > below ? (above + below) / 2 : Math.max(above, Math.min(below, wanted))
    }
    // The points an arrow runs through: from the right of its tile to the left of the next, or straight across the
    // lanes it skips in the gap flow.py chose, or down from one tile to the next in the same lane.
    function route(edge) {
        const a = find(edge.from), b = find(edge.to)
        if (!a || !b)
            return null
        // Between tiles in the same lane with others in between, out past the lane's right edge and back, so the
        // arrow goes round the tiles rather than through them; farther apart, farther out.
        if (a.lane === b.lane && Math.abs(b.laneIndex - a.laneIndex) > 1) {
            const right = laneX(a.lane) + nodeWidth
            return { bracket: true, x1: right, y1: nodeY(a) + tall(a) / 2 - 8, x2: right, y2: nodeY(b) + tall(b) / 2 + 8,
                     xo: right + Math.min((laneWidth - nodeWidth) / 2 - 2, 8 + 5 * Math.abs(b.laneIndex - a.laneIndex)) }
        }
        if (a.lane === b.lane) {
            const x = laneX(a.lane) + nodeWidth / 2 + (edge.fromOffset || 0) / 4
            const down = b.laneIndex > a.laneIndex
            return { vertical: true, x1: x, y1: down ? nodeY(a) + tall(a) : nodeY(a), x2: x, y2: down ? nodeY(b) : nodeY(b) + tall(b), down: down }
        }
        // An arrow back to an earlier lane, such as a plugin saving into a watch folder, leaves its tile's left side
        // and points left.
        const s = b.lane < a.lane ? -1 : 1
        const x1 = laneX(a.lane) + (s > 0 ? nodeWidth : 0), y1 = nodeY(a) + tall(a) / 2 + (edge.fromOffset || 0)
        const x2 = laneX(b.lane) + (s > 0 ? 0 : nodeWidth), y2 = nodeY(b) + tall(b) / 2 + (edge.toOffset || 0)
        if (edge.via === undefined || s < 0)
            return { x1: x1, y1: y1, x2: x2, y2: y2, run: null, s: s }
        return { x1: x1, y1: y1, x2: x2, y2: y2, s: 1, run: { from: laneX(edge.viaLane) - 12, to: laneX(edge.viaEnd) + nodeWidth + 12,
                                                      y: clearY(edge.viaLane, edge.viaEnd, edge.via, (y1 + y2) / 2 + (edge.viaShift || 0)) } }
    }
    // The arrows that carry a label, and where each label goes: on its arrow, or moved up or down a step at a time
    // when it would cover a tile or a label already placed.
    readonly property var labelled: compact ? [] : edges.filter(edge => edge.label || edge.problem)
    readonly property var labelSpots: placeLabels(labelled, width, height)
    function labelWidth(edge) {
        return Math.min(measure.advanceWidth(edge.problem ? "⚠ " + edge.problem : edge.label) + 14, laneWidth * 1.3)
    }
    function placeLabels(list, w, h) {
        const tiles = nodes.map(node => ({ x: laneX(node.lane), y: nodeY(node), width: nodeWidth, height: tall(node) }))
        const taken = []
        const meets = (a, b) => a.x < b.x + b.width + 4 && b.x < a.x + a.width + 4 && a.y < b.y + b.height + 2 && b.y < a.y + a.height + 2
        const steps = [0, -22, 22, -44, 44, -66, 66, -88, 88, -110, 110, -132, 132]
        // The long straight stretches of arrows across lanes, which a label shouldn't sit on unless it is theirs.
        const runs = edges.map(edge => ({ edge: edge, r: route(edge) })).filter(item => item.r && item.r.run)
            .map(item => ({ edge: item.edge, x: item.r.run.from, y: item.r.run.y - 1, width: item.r.run.to - item.r.run.from, height: 2 }))
        return list.map(edge => {
            const r = route(edge)
            if (!r)
                return null
            const width = labelWidth(edge)
            const x = r.bracket ? r.xo + 4 : r.vertical ? r.x1 + 8 : r.run ? r.run.from + 6 : (r.x1 + r.x2) / 2 - width / 2
            const y = (r.vertical || r.bracket || !r.run ? (r.y1 + r.y2) / 2 : r.run.y) - 10
            // Spots on the arrow itself first: along a run, or along a curve; then up or down from its middle.
            const along = []
            if (r.run) {
                for (const f of [0, 0.5, 1])
                    along.push({ x: r.run.from + 6 + f * Math.max(0, r.run.to - r.run.from - width - 12), y: r.run.y - 10 })
            } else if (!r.vertical && !r.bracket) {
                const bend = r.s * Math.max(30, r.s * (r.x2 - r.x1) / 2), tip = r.x2 - 7 * r.s
                for (const t of [0.5, 0.35, 0.65, 0.22, 0.78]) {
                    const u = 1 - t
                    along.push({ x: u*u*u*r.x1 + 3*u*u*t*(r.x1 + bend) + 3*u*t*t*(r.x2 - bend) + t*t*t*tip - width / 2,
                                 y: u*u*u*r.y1 + 3*u*u*t*r.y1 + 3*u*t*t*r.y2 + t*t*t*r.y2 - 10 })
                }
            }
            // Clear of tiles and labels if it can be; a label wider than the gap between lanes may touch a tile, but
            // never another label.
            // On its own arrow, clear of tiles and other arrows; or near it, clear of them; or else over a tile's edge.
            const onArrow = along.map(spot => ({ x: spot.x, y: Math.max(headroom - 6, Math.min(h - 26, spot.y)), width: width, height: 20 }))
            const offArrow = steps.map(step => ({ x: x, y: Math.max(headroom - 6, Math.min(h - 26, y + step)), width: width, height: 20 }))
            const free = tried => !taken.some(other => meets(tried, other))
            const open = tried => free(tried) && !tiles.some(tile => meets(tried, tile))
                && !runs.some(run => run.edge !== edge && meets(tried, run))
            // A label that only grazes a tile's edge still reads as its arrow's, so it stays there.
            const grazing = tried => free(tried) && !runs.some(run => run.edge !== edge && meets(tried, run))
                && !tiles.some(tile => meets(tried, { x: tile.x + 10, y: tile.y, width: tile.width - 20, height: tile.height }))
            const spot = onArrow.find(open) || onArrow.find(grazing) || offArrow.find(open) || onArrow.find(free) || offArrow.find(free)
                || onArrow[0] || offArrow[0]
            taken.push(spot)
            return spot
        })
    }
    FontMetrics { id: measure; font.pixelSize: 11 }

    // Whether a plugin's color can stand for its arrows: not so near the orange of "needs a look" that it reads as a
    // problem, nor so gray that it reads as by hand or turned off.
    function ownColor(value) {
        if (!value)
            return false
        const mine = Qt.color(value), warning = Qt.color(theme.orange)
        const apart = Math.abs(mine.hslHue - warning.hslHue)
        return mine.hslSaturation >= 0.3 && Math.min(apart, 1 - apart) > 0.06
    }
    function tint(edge) {
        if (focusNode && inFocus(edge) && !edge.problem && focusTile && focusTile.kind === "plugin" && ownColor(focusTile.color))
            return focusTile.color
        return edge.problem ? theme.orange : edge.kind === "metadata" ? theme.rename : edge.manual ? theme.muted : theme.accent
    }

    // Lane headings and soft dividers.
    Repeater {
        model: board.lanes.length
        Item {
            required property int index
            x: index * board.laneWidth
            width: board.laneWidth
            height: board.height
            Rectangle { visible: index > 0; width: 1; height: parent.height - 24; y: 12; color: theme.border; opacity: 0.5 }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                y: board.compact ? 9 : 15
                text: String(board.lanes[index] || "").toUpperCase()
                color: theme.muted
                font.pixelSize: board.compact ? 9 : 11
                font.weight: Font.DemiBold
                font.letterSpacing: 1.2
            }
        }
    }

    // The arrows.
    Canvas {
        id: wires
        objectName: "automationFloWires"
        anchors.fill: parent
        property real phase: 0
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Connections { target: board; function onFlowChanged() { wires.requestPaint() } function onFocusNodeChanged() { wires.requestPaint() } }
        // Files on their way move along their arrow.
        NumberAnimation on phase {
            from: 0; to: 1; duration: 1600; loops: Animation.Infinite
            running: board.visible && board.edges.some(edge => edge.moving)
        }
        onPhaseChanged: requestPaint()
        onPaint: {
            const g = getContext("2d")
            g.clearRect(0, 0, width, height)
            // The arrows in focus last, over the rest.
            const ordered = board.edges.filter(edge => !board.inFocus(edge)).concat(board.edges.filter(edge => board.inFocus(edge)))
            for (const edge of ordered) {
                const r = board.route(edge)
                const focused = board.focusNode !== "" && board.inFocus(edge)
                if (!r)
                    continue
                const tint = board.tint(edge)
                g.strokeStyle = tint
                g.fillStyle = tint
                g.globalAlpha = (edge.off ? 0.3 : 0.95) * (board.inFocus(edge) ? 1 : 0.18)
                const dashed = edge.manual || edge.kind === "metadata" || edge.off
                g.lineWidth = (dashed || edge.secondary ? 1.6 : 2.2) + (focused ? 1.2 : 0)
                if (edge.secondary && !focused)
                    g.globalAlpha *= 0.55
                g.setLineDash(dashed ? [5, 4] : [])
                g.beginPath()
                g.moveTo(r.x1, r.y1)
                const points = []
                // Files on their way move along where the arrow runs straight: a lane-skipping run, or down a lane.
                const along = (xa, ya, xb, yb) => {
                    for (const t0 of [0, 0.33, 0.66]) {
                        const t = (t0 + wires.phase) % 1
                        points.push([xa + (xb - xa) * t, ya + (yb - ya) * t])
                    }
                }
                if (r.vertical) {
                    g.lineTo(r.x2, r.y2 + (r.down ? -7 : 7))
                    along(r.x1, r.y1, r.x2, r.y2)
                } else if (r.bracket) {
                    along(r.xo, r.y1, r.xo, r.y2)
                    const down = r.y2 > r.y1 ? 1 : -1, round = 6
                    g.lineTo(r.xo - round, r.y1)
                    g.quadraticCurveTo(r.xo, r.y1, r.xo, r.y1 + round * down)
                    g.lineTo(r.xo, r.y2 - round * down)
                    g.quadraticCurveTo(r.xo, r.y2, r.xo - round, r.y2)
                    g.lineTo(r.x2 + 7, r.y2)
                } else if (r.run) {
                    const b1 = Math.max(20, (r.run.from - r.x1) / 2), b2 = Math.max(20, (r.x2 - r.run.to) / 2)
                    g.bezierCurveTo(r.x1 + b1, r.y1, r.run.from - b1, r.run.y, r.run.from, r.run.y)
                    g.lineTo(r.run.to, r.run.y)
                    along(r.run.from, r.run.y, r.run.to, r.run.y)
                    g.bezierCurveTo(r.run.to + b2, r.run.y, r.x2 - b2, r.y2, r.x2 - 7, r.y2)
                } else {
                    const bend = r.s * Math.max(30, r.s * (r.x2 - r.x1) / 2), tip = r.x2 - 7 * r.s
                    g.bezierCurveTo(r.x1 + bend, r.y1, r.x2 - bend, r.y2, tip, r.y2)
                    for (const t0 of [0, 0.33, 0.66]) {
                        const t = (t0 + wires.phase) % 1, u = 1 - t
                        points.push([u*u*u*r.x1 + 3*u*u*t*(r.x1+bend) + 3*u*t*t*(r.x2-bend) + t*t*t*tip,
                                     u*u*u*r.y1 + 3*u*u*t*r.y1 + 3*u*t*t*r.y2 + t*t*t*r.y2])
                    }
                }
                g.stroke()
                g.setLineDash([])
                g.beginPath()
                if (r.bracket) {
                    g.moveTo(r.x2, r.y2); g.lineTo(r.x2 + 8, r.y2 - 5); g.lineTo(r.x2 + 8, r.y2 + 5)
                } else if (r.vertical) {
                    const s = r.down ? -1 : 1
                    g.moveTo(r.x2, r.y2); g.lineTo(r.x2 - 5, r.y2 + 8 * s); g.lineTo(r.x2 + 5, r.y2 + 8 * s)
                } else {
                    g.moveTo(r.x2, r.y2); g.lineTo(r.x2 - 8 * r.s, r.y2 - 5); g.lineTo(r.x2 - 8 * r.s, r.y2 + 5)
                }
                g.closePath()
                g.fill()
                if (edge.moving && !edge.off)
                    for (const p of points) { g.beginPath(); g.arc(p[0], p[1], 3.2, 0, Math.PI * 2); g.fill() }
                g.globalAlpha = 1
            }
        }
    }

    // What each arrow carries.
    Repeater {
        model: board.labelled
        Rectangle {
            id: tag
            required property var modelData
            required property int index
            readonly property var spot: board.labelSpots[index] || null
            objectName: "automationFloLabel"
            // Above the tiles, for a label wider than the gap it sits in.
            z: 2
            visible: spot !== null
            x: spot ? spot.x : 0
            y: spot ? spot.y : 0
            width: spot ? spot.width : 0
            height: 20
            radius: 10
            color: theme.window
            border.color: modelData.problem ? theme.orange : theme.border
            opacity: (modelData.off ? 0.6 : 1) * (board.inFocus(modelData) ? 1 : 0.3)
            Text {
                id: labelText
                anchors.centerIn: parent
                width: Math.min(implicitWidth, board.laneWidth * 1.3 - 14)
                text: modelData.problem ? "⚠ " + modelData.problem : modelData.label
                color: modelData.problem ? theme.orange : theme.muted
                font.pixelSize: 11
                elide: Text.ElideRight
            }
        }
    }

    // A plugin's icon on a soft wash of its brand color.
    component Glyph: Rectangle {
        property string icon: ""
        property string tint: ""
        property int size: 30
        readonly property color brand: tint !== "" ? tint : theme.accent
        implicitWidth: size
        implicitHeight: size
        radius: 8 * theme.corner
        color: Qt.rgba(brand.r, brand.g, brand.b, theme.dark ? 0.24 : 0.14)
        border.color: Qt.rgba(brand.r, brand.g, brand.b, theme.dark ? 0.5 : 0.35)
        ButtonIcon {
            anchors.centerIn: parent
            name: parent.icon !== "" ? parent.icon : "apps"
            color: theme.dark ? Qt.lighter(parent.brand, 1.35) : Qt.darker(parent.brand, 1.15)
        }
    }
    component Mark: Rectangle {
        property string icon: "folder"
        implicitWidth: 30
        implicitHeight: 30
        radius: 8 * theme.corner
        color: theme.sunken
        border.color: theme.border
        ButtonIcon { anchors.centerIn: parent; name: parent.icon; color: theme.text }
    }

    // The tiles.
    Repeater {
        model: board.nodes
        Rectangle {
            id: tile
            required property var modelData
            readonly property bool hub: modelData.kind === "mediaflo"
            readonly property bool chosen: board.openNode === modelData.id
            objectName: "automationFloTile_" + modelData.id
            x: board.laneX(modelData.lane)
            y: board.nodeY(modelData)
            width: board.nodeWidth
            height: board.tall(modelData)
            radius: 12 * theme.corner
            color: chosen ? theme.selected : tileMouse.containsMouse ? theme.raised : hub ? theme.raised : theme.window
            border.color: chosen ? theme.accent : modelData.problem ? theme.orange : theme.border
            border.width: chosen || hub ? 1.5 : 1
            opacity: (modelData.off ? 0.55 : 1) * (!board.focusNode || board.focusLinked[modelData.id] ? 1 : 0.45)
            Behavior on opacity { NumberAnimation { duration: 120 } }
            Accessible.role: Accessible.Button
            // The arrows and dots are drawn, so a screen reader is told them in words: its state, and where it sends files.
            Accessible.name: [modelData.title, modelData.detail, modelData.problem,
                              modelData.busy ? board.labels.working : "", modelData.off ? board.labels.off : ""].filter(Boolean).join(", ")
            Accessible.description: board.edges.filter(edge => edge.from === modelData.id).map(edge => {
                const to = board.find(edge.to)
                return [board.labels.sendsTo + " " + (to ? to.title : ""), edge.label, edge.manual ? board.labels.byHand : "",
                        edge.problem].filter(Boolean).join(", ")
            }).join(". ")
            Accessible.onPressAction: { board.openNode = modelData.id; board.tileChosen(modelData.id) }

            // Compact: the icon and the name under it.
            ColumnLayout {
                anchors.centerIn: parent
                width: parent.width - 8
                visible: !tile.hub && board.compact
                spacing: 4
                Glyph { Layout.alignment: Qt.AlignHCenter; visible: modelData.kind === "plugin"; icon: modelData.icon || ""; tint: modelData.color || ""; size: 26 }
                ButtonIcon { Layout.alignment: Qt.AlignHCenter; visible: modelData.kind !== "plugin"; name: modelData.icon || "folder"; color: theme.text }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: modelData.title
                    color: modelData.problem ? theme.orange : theme.text
                    font.pixelSize: 11
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
            }
            Rectangle {
                visible: board.compact && !tile.hub && (!!modelData.problem || modelData.busy === true)
                anchors { top: parent.top; right: parent.right; margins: 6 }
                width: 8; height: 8; radius: 4
                color: modelData.problem ? theme.orange : theme.accent
            }

            // Full: the icon, name, detail, note, and status.
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 10
                spacing: 4
                visible: !tile.hub && !board.compact
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Glyph { visible: modelData.kind === "plugin"; icon: modelData.icon || ""; tint: modelData.color || "" }
                    Mark { visible: modelData.kind !== "plugin"; icon: modelData.icon || "folder" }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        Text { Layout.fillWidth: true; text: modelData.title; color: theme.text; font.pixelSize: 13; font.weight: Font.DemiBold; elide: Text.ElideRight }
                        Text { Layout.fillWidth: true; visible: text !== ""; text: modelData.detail || ""; color: theme.muted; font.pixelSize: 11; elide: Text.ElideMiddle }
                    }
                    // Only when something is other than fine: needs a look, working now, or turned off.
                    StatusDot {
                        visible: !!modelData.problem || modelData.busy === true || modelData.off === true
                        level: modelData.problem ? "orange" : modelData.busy ? "accent" : "muted"
                        pulse: modelData.busy === true
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: modelData.problem || modelData.note || ""
                    color: modelData.problem ? theme.orange : theme.muted
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
            }

            // MediaFlo itself: the queue and Automation.
            ColumnLayout {
                anchors.centerIn: parent
                width: parent.width - 16
                visible: tile.hub
                spacing: 5
                Image {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: board.compact ? 30 : 42
                    Layout.preferredHeight: board.compact ? 30 : 42
                    source: board.labels.logo || ""
                    sourceSize: Qt.size(96, 96)
                }
                Text { Layout.alignment: Qt.AlignHCenter; text: "MediaFlo"; color: theme.text; font.pixelSize: board.compact ? 13 : 15; font.weight: Font.Bold }
                Text { Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter; text: modelData.detail; color: theme.muted; font.pixelSize: 11; elide: Text.ElideRight }
                Rectangle {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.maximumWidth: parent.width
                    visible: !board.compact && (modelData.note || "") !== ""
                    implicitWidth: hubNote.implicitWidth + 30
                    implicitHeight: 22
                    radius: 11
                    color: Qt.rgba(theme.ready.r, theme.ready.g, theme.ready.b, 0.16)
                    RowLayout {
                        anchors.centerIn: parent
                        width: Math.min(parent.width - 12, implicitWidth)
                        spacing: 6
                        StatusDot { level: modelData.level || "ready"; pulse: modelData.busy === true }
                        Text { id: hubNote; Layout.fillWidth: true; text: modelData.note || ""; color: theme.text; font.pixelSize: 11; elide: Text.ElideRight }
                    }
                }
            }
            // A plugin at work: how far along, or a sliding bar while it can't say.
            Rectangle {
                objectName: "automationFloProgress"
                visible: modelData.busy === true && modelData.kind === "plugin"
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 6 }
                height: 3
                radius: 1.5
                color: Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, 0.18)
                clip: true
                Rectangle {
                    id: bar
                    readonly property real known: modelData.progress === undefined ? -1 : modelData.progress
                    height: parent.height
                    radius: parent.radius
                    color: theme.accent
                    width: known >= 0 ? parent.width * known : parent.width * 0.3
                    onKnownChanged: if (known >= 0) x = 0
                    Behavior on width { enabled: bar.known >= 0; NumberAnimation { duration: 400; easing.type: Easing.OutCubic } }
                    NumberAnimation on x {
                        running: bar.parent.visible && bar.known < 0
                        loops: Animation.Infinite
                        from: -bar.parent.width * 0.3
                        to: bar.parent.width
                        duration: 1300
                        easing.type: Easing.InOutQuad
                    }
                }
            }
            MouseArea {
                id: tileMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onContainsMouseChanged: {
                    if (containsMouse)
                        board.hoverNode = modelData.id
                    else if (board.hoverNode === modelData.id)
                        board.hoverNode = ""
                }
                onClicked: {
                    board.openNode = board.openNode === modelData.id ? "" : modelData.id
                    board.tileChosen(modelData.id)
                }
            }
        }
    }

    // The card for the tile chosen: what it does, its folders, and where each is set up.
    Rectangle {
        id: card
        objectName: "automationFloCard"
        readonly property var node: board.openNode ? board.find(board.openNode) : null
        readonly property real cardWidth: Math.min(320, board.width - 28)
        // Over everything on the board, arrow labels included.
        z: 10
        visible: !!node
        x: node ? Math.max(14, Math.min(board.laneX(node.lane) + board.nodeWidth + 12, board.width - cardWidth - 14)) : 0
        y: node ? Math.max(14, Math.min(board.nodeY(node) - 6, board.height - height - 14)) : 0
        width: cardWidth
        height: Math.min(cardColumn.implicitHeight + 28, board.height - 28)
        radius: 14 * theme.corner
        color: theme.window
        border.color: theme.accent
        clip: true
        MouseArea { anchors.fill: parent }
        ColumnLayout {
            id: cardColumn
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 14 }
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text {
                    Layout.fillWidth: true
                    text: card.node ? card.node.title : ""
                    color: theme.text
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Rectangle {
                    objectName: "automationFloCardClose"
                    implicitWidth: 24
                    implicitHeight: 24
                    radius: 6 * theme.corner
                    color: closeMouse.containsMouse ? theme.raised : "transparent"
                    Text { anchors.centerIn: parent; text: "✕"; color: theme.muted; font.pixelSize: 12 }
                    MouseArea { id: closeMouse; anchors.fill: parent; hoverEnabled: true; onClicked: board.openNode = "" }
                    Accessible.role: Accessible.Button
                    Accessible.name: board.labels.close || ""
                }
            }
            Text {
                Layout.fillWidth: true
                visible: text !== ""
                text: card.node ? [card.node.card, card.node.problem ? "⚠ " + card.node.problem : ""].filter(Boolean).join("\n") : ""
                color: card.node && card.node.problem ? theme.orange : theme.muted
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
            Rectangle {
                Layout.fillWidth: true
                visible: card.node && (card.node.folders || []).length > 0
                implicitHeight: folderList.implicitHeight + 12
                radius: 10 * theme.corner
                color: theme.sunken
                border.color: theme.border
                ColumnLayout {
                    id: folderList
                    anchors { left: parent.left; right: parent.right; top: parent.top; margins: 6 }
                    spacing: 2
                    Repeater {
                        model: card.node ? card.node.folders || [] : []
                        Rectangle {
                            required property var modelData
                            objectName: "automationFloFolder"
                            Layout.fillWidth: true
                            implicitHeight: folderRow.implicitHeight + 10
                            radius: 6 * theme.corner
                            color: folderMouse.containsMouse ? theme.raised : "transparent"
                            RowLayout {
                                id: folderRow
                                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 6; rightMargin: 6 }
                                spacing: 8
                                ButtonIcon { name: "folder"; color: modelData.exists ? theme.muted : theme.orange }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0
                                    Text { Layout.fillWidth: true; text: modelData.shown || modelData.path; color: theme.text; font.pixelSize: 12; elide: Text.ElideMiddle }
                                    Text {
                                        Layout.fillWidth: true
                                        visible: text !== ""
                                        text: modelData.exists ? (modelData.note || "") : (board.labels.missing || "")
                                        color: modelData.exists ? theme.muted : theme.orange
                                        font.pixelSize: 11
                                        elide: Text.ElideRight
                                    }
                                }
                                Text { visible: modelData.exists; text: "↗"; color: theme.accent; font.pixelSize: 13 }
                            }
                            MouseArea {
                                id: folderMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                enabled: modelData.exists
                                cursorShape: Qt.PointingHandCursor
                                onClicked: board.controller && board.controller.openFlowFolder(modelData.path)
                            }
                        }
                    }
                }
            }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                visible: card.node && (card.node.actions || []).length > 0
                Repeater {
                    model: card.node ? card.node.actions || [] : []
                    DialogButton {
                        required property var modelData
                        objectName: "automationFloAction"
                        iconName: modelData.kind === "settings" ? "settings" : "apps"
                        text: modelData.label
                        onClicked: {
                            if (!board.controller)
                                return
                            if (modelData.kind === "settings")
                                board.controller.openFlowSettings(modelData.page)
                            else
                                board.controller.openFlowPlugin(modelData.plugin, modelData.configure || "")
                        }
                    }
                }
            }
        }
    }
}
