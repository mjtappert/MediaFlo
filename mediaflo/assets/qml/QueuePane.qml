import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The file list's side of the window: the toolbar, the filter chips with the name filter and the sort menu, and the
// list. The buttons and chips wrap in a narrow window rather than squeezing. Python keeps their state (shell.state)
// and opens their menus.
Item {
    id: pane
    property var s: shell.state
    readonly property var toolbar: s.toolbar || []
    readonly property var filters: s.filters || []
    // In the adaptive label mode, the toolbar's buttons keep their labels while they all fit on one line with them.
    readonly property real labelledToolbarWidth: {
        var total = 0, shown = 0
        for (var i = 0; i < toolbarButtons.count; ++i) {
            var button = toolbarButtons.itemAt(i)
            if (button && button.modelData.visible) {
                total += button.labelledWidth
                shown += 1
            }
        }
        return total + Math.max(0, shown - 1) * toolbarRow.spacing
    }

    function press(button, key) {
        var p = button.mapToItem(null, 0, 0)
        shell.press(key, p.x, p.y, button.width, button.height)
    }

    function openFilter() {
        filterPopup.open()
        filterField.forceActiveFocus()
        filterField.selectAll()
    }

    Connections {
        target: shell
        function onFilterOpenRequested() { pane.openFilter() }
        function onFilterCloseRequested() { filterPopup.close() }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        Flow {
            id: toolbarRow
            objectName: "queueToolbar"
            Layout.fillWidth: true
            spacing: 8
            Repeater {
                id: toolbarButtons
                model: pane.toolbar
                DialogButton {
                    required property var modelData
                    objectName: "toolbar_" + modelData.key
                    roomy: pane.labelledToolbarWidth <= toolbarRow.width
                    text: modelData.text
                    iconName: modelData.icon || ""
                    tip: modelData.tip || ""
                    enabled: modelData.enabled
                    visible: modelData.visible
                    primary: modelData.role === "primary"
                    emphasis: modelData.role === "emphasis"
                    Accessible.description: tip
                    onClicked: pane.press(this, modelData.key)
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Flow {
                id: chips
                objectName: "queueFilters"
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignTop
                spacing: 6
                Repeater {
                    model: pane.filters
                    DialogButton {
                        required property var modelData
                        objectName: "filter_" + modelData.key
                        chip: true
                        checkable: true
                        checked: modelData.checked
                        text: modelData.text
                        visible: modelData.visible
                        Accessible.role: Accessible.RadioButton
                        onClicked: { checked = Qt.binding(() => modelData.checked); shell.chooseFilter(modelData.key) }
                    }
                }
            }
            DialogButton {
                id: filterButton
                objectName: "queueFilterButton"
                Layout.alignment: Qt.AlignTop
                chip: true
                checked: (s.filterButton || {}).checked || false
                iconName: "search"
                tip: (s.filterButton || {}).tip || ""
                Accessible.name: (s.filterButton || {}).accessible || ""
                onClicked: shell.openFilter()
            }
            DialogButton {
                id: sortButton
                objectName: "sortButton"
                Layout.alignment: Qt.AlignTop
                chip: true
                text: (s.sort || {}).text || ""
                iconName: "sort"
                tip: (s.sort || {}).tip || ""
                onClicked: pane.press(this, "sort")
            }
        }

        QueueList {
            objectName: "queueList"
            Layout.fillWidth: true
            Layout.fillHeight: true
        }
    }

    Popup {
        id: filterPopup
        objectName: "queueFilterPopup"
        parent: filterButton
        x: filterButton.width - width
        y: filterButton.height + 4
        width: 260
        padding: 6
        focus: true
        onOpened: shell.filterShown(true)
        onClosed: shell.filterShown(false)
        background: Rectangle {
            color: theme.raised
            radius: 8 * theme.corner
            border.color: theme.border
        }
        contentItem: TextField {
            id: filterField
            objectName: "queueFilterField"
            text: shell.filterText
            placeholderText: (s.filterButton || {}).placeholder || ""
            leftPadding: 30
            rightPadding: clear.visible ? 30 : 10
            implicitHeight: 32
            color: theme.text
            placeholderTextColor: theme.muted
            selectionColor: theme.accent
            selectedTextColor: "white"
            font.pixelSize: 13
            background: Rectangle {
                color: theme.window
                radius: 6 * theme.corner
                border.color: filterField.activeFocus ? theme.accent : theme.border
            }
            Accessible.name: (s.filterButton || {}).accessible || ""
            onTextEdited: shell.setFilterText(text)
            Keys.onReturnPressed: filterPopup.close()
            Keys.onEnterPressed: filterPopup.close()
            ButtonIcon {
                anchors { left: parent.left; leftMargin: 9; verticalCenter: parent.verticalCenter }
                name: "search"
                color: theme.muted
            }
            ToolButton {
                id: clear
                objectName: "queueFilterClear"
                anchors { right: parent.right; rightMargin: 2; verticalCenter: parent.verticalCenter }
                visible: filterField.text !== ""
                text: "✕"
                Accessible.name: (s.filterButton || {}).clear || ""
                ToolTip.visible: hovered
                ToolTip.text: Accessible.name
                onClicked: { shell.setFilterText(""); filterField.forceActiveFocus() }
            }
        }
    }
}
