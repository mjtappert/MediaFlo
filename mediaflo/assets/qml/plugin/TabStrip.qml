import QtQuick

// Tabs as MediaFlo's inspector draws them: names along a rule, the current one in the accent and underlined, spread
// evenly across the strip unless `fill` is off. `model` holds names, or objects with `text` and optionally `count`
// (drawn in a small pill after the name), `level` (good, warning, bad, or info, to colour that pill), and
// `enabled`. The strip does not change tabs itself: it emits `activated` on a click, or on the arrow keys, Home, and
// End while it has focus, and the plugin sets `currentIndex`. Tabs are text only, so Button labels leaves them be.
Item {
    id: strip
    property var model: []
    property int currentIndex: 0
    property bool fill: true
    property bool rule: true
    signal activated(int index)
    readonly property int count: model ? model.length : 0
    implicitHeight: 38
    implicitWidth: tabs.implicitWidth
    activeFocusOnTab: true
    Accessible.role: Accessible.PageTabList

    function entry(index) {
        const item = model ? model[index] : undefined
        return item !== null && typeof item === "object" ? item : { text: item === undefined ? "" : String(item) }
    }
    function usable(index) { return strip.entry(index).enabled !== false }
    // The next usable tab from the current one, `step` at a time, wrapping round.
    function nextFrom(start, step) {
        for (let tried = 0, index = start; tried < count; ++tried) {
            index = (index + step + count) % count
            if (usable(index))
                return index
        }
        return -1
    }
    function choose(index) {
        if (index >= 0 && index < count && index !== currentIndex && usable(index))
            activated(index)
    }

    Keys.onLeftPressed: choose(nextFrom(currentIndex, -1))
    Keys.onRightPressed: choose(nextFrom(currentIndex, 1))
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Home) {
            choose(nextFrom(-1, 1))
            event.accepted = true
        } else if (event.key === Qt.Key_End) {
            choose(nextFrom(count, -1))
            event.accepted = true
        }
    }

    Rectangle {
        visible: strip.rule
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: theme.border
    }

    Row {
        id: tabs
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        Repeater {
            model: strip.count
            delegate: Item {
                id: tab
                required property int index
                readonly property var info: strip.entry(index)
                readonly property bool current: index === strip.currentIndex
                readonly property bool usable: info.enabled !== false
                readonly property bool counted: info.count !== undefined && info.count !== null && String(info.count) !== ""
                readonly property color tone: info.level && theme[info.level] !== undefined ? theme[info.level]
                                              : current ? theme.accent : theme.muted
                objectName: (strip.objectName || "tabStrip") + "Tab" + index
                implicitWidth: caption.implicitWidth + (counted ? pill.width + 5 : 0) + 28
                width: strip.fill ? strip.width / Math.max(1, strip.count) : implicitWidth
                height: tabs.height
                opacity: usable ? 1 : 0.48
                Accessible.role: Accessible.PageTab
                Accessible.name: counted ? qsTr("%1, %2").arg(info.text).arg(info.count) : info.text
                Accessible.selectable: true
                Accessible.selected: current
                Accessible.onPressAction: strip.choose(index)

                Row {
                    anchors.centerIn: parent
                    spacing: 5
                    Text {
                        id: caption
                        anchors.verticalCenter: parent.verticalCenter
                        // Elided when evenly spread tabs are narrower than their names.
                        width: Math.min(implicitWidth, Math.max(0, tab.width - 12 - (tab.counted ? pill.width + 5 : 0)))
                        elide: Text.ElideRight
                        text: tab.info.text || ""
                        color: tab.current ? theme.accent : hover.containsMouse && tab.usable ? theme.text : theme.muted
                        font.pixelSize: 13
                        font.weight: tab.current ? Font.DemiBold : Font.Normal
                    }
                    Rectangle {
                        id: pill
                        visible: tab.counted
                        anchors.verticalCenter: parent.verticalCenter
                        width: Math.max(18, number.implicitWidth + 10)
                        height: 18
                        radius: 9
                        color: Qt.rgba(tab.tone.r, tab.tone.g, tab.tone.b, 0.18)
                        Text {
                            id: number
                            anchors.centerIn: parent
                            text: tab.counted ? String(tab.info.count) : ""
                            color: tab.tone
                            font.pixelSize: 10
                            font.weight: Font.Bold
                        }
                    }
                }
                Rectangle {
                    anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter }
                    width: Math.max(0, parent.width - 18)
                    height: 3
                    radius: 2
                    color: theme.accent
                    visible: tab.current
                }
                Rectangle {
                    objectName: "tabFocus"
                    anchors.fill: parent
                    anchors.margins: 3
                    anchors.bottomMargin: 6
                    radius: 6 * theme.corner
                    color: "transparent"
                    border.width: 1
                    border.color: theme.accent
                    visible: strip.activeFocus && tab.current
                }
                MouseArea {
                    id: hover
                    anchors.fill: parent
                    hoverEnabled: true
                    enabled: tab.usable
                    cursorShape: tab.usable ? Qt.PointingHandCursor : Qt.ArrowCursor
                    onClicked: strip.choose(tab.index)
                }
            }
        }
    }
}
