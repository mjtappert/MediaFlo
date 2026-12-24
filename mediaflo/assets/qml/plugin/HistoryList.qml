import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."

// A history list grouped by day, newest first, like MediaFlo's Automation history: each day is a heading that
// expands and collapses, and only the newest day starts open.
//
// `entries` is an array of objects, each with a time under `timeRole` (an ISO string, a Date, or milliseconds).
// Without a `delegate`, a row shows `title`, `details`, a status pill from `status` and `level` (good, warning, bad,
// info, remote or muted), and the time. A `delegate` Component draws rows itself: declare `property var entry`
// and `property int entryIndex` (the entry's place in `entries`), and use `timeText(entry)` for its time.
// `expandedDays` maps a day ("yyyy-MM-dd") to whether it is open; keep it in plugin settings to remember it.
Item {
    id: list
    property var entries: []
    property string timeRole: "time"
    property Component delegate: null
    property var expandedDays: ({})
    property string emptyTitle: ""
    property string emptyHint: ""
    property string emptyIcon: "history"
    readonly property alias view: rows
    readonly property int dayCount: grouped.days
    signal dayToggled(string day, bool expanded)

    readonly property var words: (typeof transcoder !== "undefined" && transcoder.state.hostWords) || ({})
    implicitWidth: 480
    implicitHeight: entries.length > 0 ? Math.min(rows.contentHeight, 440) : empty.implicitHeight

    function timeOf(entry) {
        const value = entry ? entry[timeRole] : undefined
        if (value === undefined || value === null || value === "")
            return null
        const when = value instanceof Date ? value : new Date(value)
        return isNaN(when.getTime()) ? null : when
    }
    function dayOf(when) {
        return when ? Qt.formatDate(when, "yyyy-MM-dd") : ""
    }
    function dayLabel(day) {
        if (!day)
            return words.undated || "Undated"
        const today = new Date()
        const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1)
        if (day === dayOf(today))
            return words.today || "Today"
        if (day === dayOf(yesterday))
            return words.yesterday || "Yesterday"
        const parts = day.split("-")
        const when = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]))
        return Qt.locale().toString(when, when.getFullYear() === today.getFullYear() ? "dddd, MMMM d" : "dddd, MMMM d, yyyy")
    }
    function timeText(entry) {
        const when = timeOf(entry)
        return when ? when.toLocaleTimeString(Qt.locale(), Locale.ShortFormat) : ""
    }
    function isExpanded(day, position) {
        return expandedDays && expandedDays[day] !== undefined ? !!expandedDays[day] : position === 0
    }
    function toggle(day, position) {
        const open = !isExpanded(day, position)
        const next = Object.assign({}, expandedDays || {})
        next[day] = open
        expandedDays = next
        dayToggled(day, open)
    }

    QtObject {
        id: grouped
        property int days: 0
        readonly property var rows: {
            const source = list.entries && typeof list.entries.length === "number" ? Array.from(list.entries) : []
            const sorted = source.map((entry, index) => ({ entry: entry, index: index, when: list.timeOf(entry) }))
            sorted.sort((a, b) => (b.when ? b.when.getTime() : -Infinity) - (a.when ? a.when.getTime() : -Infinity)
                || a.index - b.index)
            const result = []
            let heading = null
            let position = -1
            for (const item of sorted) {
                const day = list.dayOf(item.when)
                if (!heading || heading.day !== day) {
                    position += 1
                    heading = { heading: true, day: day, position: position, count: 0, worst: "",
                                expanded: list.isExpanded(day, position), entry: null, index: -1 }
                    result.push(heading)
                }
                heading.count += 1
                const level = item.entry ? item.entry.level : ""
                if (level === "bad" || (level === "warning" && heading.worst !== "bad"))
                    heading.worst = level
                if (heading.expanded)
                    result.push({ heading: false, day: day, entry: item.entry, index: item.index })
            }
            days = position + 1
            return result
        }
    }

    ListView {
        id: rows
        objectName: "historyListView"
        anchors.fill: parent
        visible: count > 0
        clip: true
        spacing: 4
        boundsBehavior: Flickable.StopAtBounds
        model: grouped.rows
        ScrollBar.vertical: MediaScrollBar { id: bar }
        FastWheel { flickable: rows }

        delegate: Loader {
            id: row
            required property var modelData
            width: rows.width - bar.implicitWidth - 4
            sourceComponent: modelData.heading ? headingRow : list.delegate ? list.delegate : entryRow
            onLoaded: {
                if (modelData.heading)
                    return
                if (item.entry !== undefined)
                    item.entry = modelData.entry
                if (item.entryIndex !== undefined)
                    item.entryIndex = modelData.index
            }

            Component {
                id: headingRow
                Button {
                    id: dayButton
                    objectName: "historyDay"
                    padding: 8
                    leftPadding: 12
                    rightPadding: 12
                    text: list.dayLabel(row.modelData.day)
                    Accessible.name: text + ", " + row.modelData.count
                    Accessible.description: row.modelData.expanded ? (list.words.collapse || "Collapse")
                                                                    : (list.words.expand || "Expand")
                    onClicked: list.toggle(row.modelData.day, row.modelData.position)
                    contentItem: RowLayout {
                        spacing: 8
                        Text {
                            Layout.fillWidth: true
                            text: (row.modelData.expanded ? "▾  " : "▸  ") + dayButton.text
                            color: theme.text
                            font.pixelSize: 13
                            font.weight: Font.DemiBold
                            elide: Text.ElideRight
                        }
                        StatusDot {
                            visible: row.modelData.worst !== ""
                            level: row.modelData.worst || "muted"
                        }
                        Text {
                            text: row.modelData.count
                            color: theme.muted
                            font.pixelSize: 12
                            font.weight: Font.DemiBold
                        }
                    }
                    background: Rectangle {
                        radius: 8 * theme.corner
                        color: dayButton.down || dayButton.hovered ? theme.raised : theme.panel
                        border.color: dayButton.activeFocus ? theme.accent : theme.border
                    }
                }
            }
            Component {
                id: entryRow
                Item {
                    implicitHeight: entryLayout.implicitHeight + 8
                    RowLayout {
                        id: entryLayout
                        anchors.fill: parent
                        anchors.topMargin: 4
                        anchors.bottomMargin: 4
                        spacing: 10
                        Item { Layout.preferredWidth: 12 }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 3
                            Text {
                                Layout.fillWidth: true
                                text: row.modelData.entry.title || ""
                                textFormat: Text.PlainText
                                color: theme.text
                                font.pixelSize: 13
                                elide: Text.ElideMiddle
                                HoverHandler { id: titleHover }
                                ToolTip.visible: titleHover.hovered && (row.modelData.entry.path || "") !== ""
                                ToolTip.text: row.modelData.entry.path || ""
                                ToolTip.delay: 500
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: text !== ""
                                text: row.modelData.entry.details || ""
                                textFormat: Text.PlainText
                                color: theme.muted
                                font.pixelSize: 12
                                wrapMode: Text.Wrap
                            }
                        }
                        StatusPill {
                            visible: (row.modelData.entry.status || "") !== ""
                            label: row.modelData.entry.status || ""
                            level: theme[row.modelData.entry.level] !== undefined ? row.modelData.entry.level : "muted"
                        }
                        Text {
                            text: list.timeText(row.modelData.entry)
                            color: theme.muted
                            font.pixelSize: 12
                        }
                        Item { Layout.preferredWidth: 6 }
                    }
                }
            }
        }
    }

    EmptyState {
        id: empty
        anchors.fill: parent
        visible: list.entries.length === 0
        iconName: list.emptyIcon
        title: list.emptyTitle
        hint: list.emptyHint
    }
}
