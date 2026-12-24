import QtQuick

// Two items side by side, or one over the other, with a handle between them to drag, as between MediaFlo's file
// list and details. Give it `first` and `second`; it places and sizes them.
Item {
    id: pane

    property Item first: null
    property Item second: null
    // The first item's share of the space, from 0.05 to 0.95.
    property real fraction: 0.5
    // Narrower than this, the items stack, the first over the second. 0 never stacks.
    property real stackWidth: 0
    property bool stacked: stackWidth > 0 && width < stackWidth
    // Hidden, the first item takes all the space and there is no handle.
    property bool showSecond: true
    // The smallest the first or second item gets, while there is room for both.
    property real minimum: 160
    property int handleSize: 10
    property string handleName: "splitPaneHandle"
    // When set, dragging only reports dragged() and the owner sets `fraction`, such as from a saved setting.
    property bool externalFraction: false

    readonly property real total: (stacked ? height : width) - (showSecond ? handleSize : 0)
    readonly property real firstSize: showSecond
        ? Math.max(Math.min(minimum, total / 2), Math.min(total - Math.min(minimum, total / 2), Math.round(total * fraction)))
        : total
    readonly property bool dragging: handle.pressed

    // The handle was dragged so the first item would end at `position`, out of `total`.
    signal dragged(real position, real total)
    // The user moved the handle; `fraction` is the new share, to save.
    signal moved(real fraction)

    onFirstChanged: if (first) first.parent = pane
    onSecondChanged: if (second) second.parent = pane

    Binding { target: pane.first; when: pane.first !== null; property: "x"; value: 0 }
    Binding { target: pane.first; when: pane.first !== null; property: "y"; value: 0 }
    Binding { target: pane.first; when: pane.first !== null; property: "width"; value: pane.stacked ? pane.width : pane.firstSize }
    Binding { target: pane.first; when: pane.first !== null; property: "height"; value: pane.stacked ? pane.firstSize : pane.height }
    Binding { target: pane.second; when: pane.second !== null; property: "visible"; value: pane.showSecond }
    Binding { target: pane.second; when: pane.second !== null; property: "x"; value: pane.stacked ? 0 : pane.firstSize + pane.handleSize }
    Binding { target: pane.second; when: pane.second !== null; property: "y"; value: pane.stacked ? pane.firstSize + pane.handleSize : 0 }
    Binding {
        target: pane.second; when: pane.second !== null; property: "width"
        value: pane.stacked ? pane.width : Math.max(0, pane.width - pane.firstSize - pane.handleSize)
    }
    Binding {
        target: pane.second; when: pane.second !== null; property: "height"
        value: pane.stacked ? Math.max(0, pane.height - pane.firstSize - pane.handleSize) : pane.height
    }

    MouseArea {
        id: handle
        objectName: pane.handleName
        z: 1
        visible: pane.showSecond
        x: pane.stacked ? 0 : pane.firstSize
        y: pane.stacked ? pane.firstSize : 0
        width: pane.stacked ? pane.width : pane.handleSize
        height: pane.stacked ? pane.handleSize : pane.height
        hoverEnabled: true
        cursorShape: pane.stacked ? Qt.SplitVCursor : Qt.SplitHCursor
        property real grab: 0
        onPressed: mouse => grab = pane.stacked ? mouse.y : mouse.x
        onPositionChanged: mouse => {
            if (!pressed)
                return
            const point = mapToItem(pane, mouse.x, mouse.y)
            const position = (pane.stacked ? point.y : point.x) - grab
            pane.dragged(position, pane.total)
            if (!pane.externalFraction && pane.total > 0) {
                pane.fraction = Math.min(0.95, Math.max(0.05, position / pane.total))
                pane.moved(pane.fraction)
            }
        }
        Rectangle {
            anchors.centerIn: parent
            width: pane.stacked ? 36 : 3
            height: pane.stacked ? 3 : 36
            radius: 1.5
            color: handle.containsMouse || handle.pressed ? theme.accent : theme.border
            opacity: handle.containsMouse || handle.pressed ? 1 : 0.6
        }
    }
}
