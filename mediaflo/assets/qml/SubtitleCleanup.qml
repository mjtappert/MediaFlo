import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Qt.labs.qmlmodels

// Subtitle cleanup preview: the fixes and timing on the left, every change they make on the right with the text
// before and after it side by side, what was taken out and put in marked.
DialogPage {
    id: page
    title: words.title
    summary: words.summary
    // Esc is handled by the dialog, which leaves full screen first.
    readonly property int wantedRow: dialog.state.current === undefined ? -1 : dialog.state.current

    onWantedRowChanged: {
        changes.currentIndex = wantedRow
        if (wantedRow >= 0)
            changes.positionViewAtIndex(wantedRow, ListView.Center)
    }

    Shortcut {
        sequences: ["Return", "Enter"]
        enabled: !shiftField.editing && !findField.editing && !replaceField.editing
        onActivated: dialog.apply()
    }
    Shortcut {
        sequences: ["Ctrl+Return", "Ctrl+Enter"]
        onActivated: dialog.apply()
    }
    Shortcut {
        sequences: [StandardKey.Find]
        onActivated: findField.focusField()
    }
    Timer {
        id: searchTimer
        interval: 180
        onTriggered: dialog.set_search(findField.text)
    }

    RowLayout {
        anchors.fill: parent
        spacing: 16

        // The fixes and timing, scrolling when the window is shorter than they are.
        Flickable {
            id: side
            objectName: "cleanupFixes"
            Layout.preferredWidth: Math.max(270, Math.min(340, page.width * 0.25))
            Layout.fillHeight: true
            contentHeight: sideColumn.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: MediaScrollBar { id: sideBar }
            FastWheel { flickable: side }

            Column {
                id: sideColumn
                width: side.width - sideBar.implicitWidth - 4
                spacing: 12

                InspectorCard {
                    width: parent.width
                    title: words.fixes
                    Repeater {
                        model: fixList
                        FixRow {}
                    }
                }
                InspectorCard {
                    width: parent.width
                    title: words.timing
                    description: words.timingHint
                    FieldLabel { text: words.shiftBy }
                    ShiftField { id: shiftField; width: parent.width }
                    Hint { text: words.shiftHint }
                    Row {
                        width: parent.width
                        spacing: 10
                        Column {
                            width: (parent.width - 10) / 2
                            spacing: 4
                            FieldLabel { text: words.from }
                            InspectorSelect {
                                objectName: "cleanupRateFrom"
                                width: parent.width
                                preferredWidth: parent.width
                                options: rates
                                selected: dialog.state.rateFrom || ""
                                Accessible.name: words.fromName
                                onChosen: value => dialog.set_rate("rate_from", value)
                            }
                        }
                        Column {
                            width: (parent.width - 10) / 2
                            spacing: 4
                            FieldLabel { text: words.to }
                            InspectorSelect {
                                objectName: "cleanupRateTo"
                                width: parent.width
                                preferredWidth: parent.width
                                options: rates
                                selected: dialog.state.rateTo || ""
                                Accessible.name: words.toName
                                onChosen: value => dialog.set_rate("rate_to", value)
                            }
                        }
                    }
                    Hint { text: words.ratesHint }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                BusyIndicator {
                    visible: dialog.state.busy === true
                    running: visible
                    Layout.preferredWidth: 22
                    Layout.preferredHeight: 22
                }
                Text {
                    objectName: "cleanupStatus"
                    Layout.fillWidth: true
                    text: dialog.state.status || ""
                    color: theme.text
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
            }

            // Find in every subtitle, replace what is found, and list every subtitle rather than only the changes.
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                SearchField {
                    id: findField
                    objectName: "cleanupFind"
                    Layout.fillWidth: true
                    placeholder: words.find
                    glyph: "⌕"
                    onEdited: searchTimer.restart()
                    onSubmitted: text => { searchTimer.stop(); dialog.set_search(text) }
                }
                Text {
                    objectName: "cleanupMatches"
                    visible: text !== ""
                    text: dialog.state.matches || ""
                    color: theme.muted
                    font.pixelSize: 12
                }
                // Which kinds of change are listed, so one that touches nearly every subtitle, such as line breaks,
                // can be put out of the way while the others are checked.
                DialogButton {
                    id: kindsButton
                    objectName: "cleanupKinds"
                    readonly property var kinds: dialog.state.kinds || []
                    readonly property int shownCount: kinds.filter(kind => kind.shown).length
                    readonly property string summary: shownCount === kinds.length ? words.allChanges
                        : shownCount === 0 ? words.noChanges
                        : words.someKinds.replace("{v0}", shownCount).replace("{v1}", kinds.length)
                    visible: kinds.length > 1
                    enabled: dialog.state.showAll !== true && findField.text === ""
                    text: summary + "  \u2304"
                    tip: words.kindsTip
                    Accessible.name: words.kindsName.replace("{v0}", summary)
                    onClicked: kindsMenu.opened ? kindsMenu.close() : kindsMenu.popup(kindsButton, 0, kindsButton.height + 4)
                    Menu {
                        id: kindsMenu
                        objectName: "cleanupKindsMenu"
                        MenuItem {
                            text: words.showEveryKind
                            iconName: "check"
                            leadWidth: 18
                            onTriggered: dialog.set_kind_shown("", true)
                        }
                        MenuItem {
                            text: words.hideEveryKind
                            iconName: "remove"
                            leadWidth: 18
                            onTriggered: dialog.set_kind_shown("", false)
                        }
                        MenuSeparator {}
                        Instantiator {
                            model: kindsButton.kinds
                            // Check boxes rather than menu items, so the menu stays open while several are changed.
                            delegate: KindCheck {
                                required property var modelData
                                objectName: "cleanupKind_" + modelData.fix
                                width: kindsMenu.availableWidth
                                text: modelData.name + " · " + modelData.count
                                checked: modelData.shown
                                onToggled: dialog.set_kind_shown(modelData.fix, checked)
                            }
                            onObjectAdded: (index, object) => kindsMenu.insertItem(index + 3, object)
                            onObjectRemoved: (index, object) => kindsMenu.removeItem(object)
                        }
                    }
                }
                SettingsToggle {
                    objectName: "cleanupShowAll"
                    label: words.showAll
                    checked: dialog.state.showAll === true
                    onToggled: checked => dialog.set_show_all(checked)
                    HoverHandler { id: showAllHover }
                    ToolTip.visible: showAllHover.hovered
                    ToolTip.text: words.showAllTip
                    ToolTip.delay: 500
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                SearchField {
                    id: replaceField
                    objectName: "cleanupReplace"
                    Layout.fillWidth: true
                    placeholder: words.replaceWith
                    glyph: "⇄"
                    onSubmitted: replaceButton.clicked()
                }
                DialogButton {
                    id: replaceButton
                    objectName: "cleanupReplaceAll"
                    text: words.replaceAll
                    tip: words.replaceTip
                    enabled: findField.text !== ""
                    onClicked: dialog.replace_all(findField.text, replaceField.text)
                }
                SettingsToggle {
                    objectName: "cleanupMatchCase"
                    label: words.matchCase
                    checked: dialog.state.matchCase === true
                    onToggled: checked => dialog.set_match_case(checked)
                }
                SettingsToggle {
                    objectName: "cleanupWholeWords"
                    label: words.wholeWords
                    checked: dialog.state.wholeWords === true
                    onToggled: checked => dialog.set_whole_word(checked)
                }
            }
            // The replacements made so far, each of which can be taken back.
            Flow {
                Layout.fillWidth: true
                visible: (dialog.state.replacements || []).length > 0
                spacing: 6
                Text {
                    height: 26
                    verticalAlignment: Text.AlignVCenter
                    text: words.replacing
                    color: theme.muted
                    font.pixelSize: 12
                }
                Repeater {
                    model: dialog.state.replacements || []
                    Rectangle {
                        required property string modelData
                        required property int index
                        objectName: "cleanupReplacement" + index
                        height: 26
                        width: replacementText.implicitWidth + 40
                        radius: theme.corner > 0 ? 13 : 2
                        color: theme.panel
                        border.color: theme.border
                        Text {
                            id: replacementText
                            x: 10
                            anchors.verticalCenter: parent.verticalCenter
                            text: parent.modelData
                            textFormat: Text.PlainText
                            color: theme.text
                            font.pixelSize: 12
                        }
                        Rectangle {
                            width: 20; height: 20; radius: 10
                            anchors { right: parent.right; rightMargin: 4; verticalCenter: parent.verticalCenter }
                            color: removePointer.containsMouse ? theme.raised : "transparent"
                            Accessible.role: Accessible.Button
                            Accessible.name: words.removeReplacement
                            Text { anchors.centerIn: parent; text: "×"; color: theme.muted; font.pixelSize: 14 }
                            MouseArea {
                                id: removePointer
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: dialog.remove_replacement(parent.parent.index)
                            }
                            ToolTip.visible: removePointer.containsMouse
                            ToolTip.text: words.removeReplacement
                            ToolTip.delay: 500
                        }
                    }
                }
            }

            Rectangle {
                id: table
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: theme.sunken
                radius: 10 * theme.corner
                border.color: theme.border
                // Column widths shared by the header and the rows.
                readonly property real rowWidth: changes.width - changesBar.implicitWidth
                readonly property real checkWidth: 30
                readonly property real changeWidth: Math.min(240, Math.max(170, rowWidth * 0.22))
                readonly property real correctWidth: 92
                readonly property real arrowWidth: 22
                readonly property real textRoom: rowWidth - 24 - checkWidth - changeWidth - correctWidth - 30
                // Before above after when there is too little room for them side by side.
                readonly property bool stacked: textRoom < 520
                readonly property real textWidth: stacked ? textRoom : (textRoom - arrowWidth - 20) / 2

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 1
                    spacing: 0

                    Row {
                        Layout.fillWidth: true
                        Layout.leftMargin: 12 + table.checkWidth
                        Layout.topMargin: 9
                        Layout.bottomMargin: 7
                        spacing: 10
                        HeaderText { width: table.changeWidth; text: words.change }
                        HeaderText { visible: !table.stacked; width: table.textWidth; text: words.before }
                        Item { visible: !table.stacked; width: table.arrowWidth; height: 1 }
                        HeaderText { visible: !table.stacked; width: table.textWidth; text: words.after }
                        HeaderText { visible: table.stacked; width: table.textWidth; text: words.before + "  →  " + words.after }
                    }
                    Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: theme.border }

                    ListView {
                        id: changes
                        property var layout: table
                        objectName: "cleanupChanges"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        model: changeRows
                        currentIndex: -1
                        focus: true
                        keyNavigationEnabled: true
                        boundsBehavior: Flickable.StopAtBounds
                        reuseItems: true
                        cacheBuffer: 800
                        highlightMoveDuration: 0
                        onCurrentIndexChanged: if (dialog.state.hasPictures) dialog.show_pictures_of(currentItem ? currentItem.entry : -1)
                        ScrollBar.vertical: MediaScrollBar { id: changesBar }
                        FastWheel { flickable: changes }
                        Component.onCompleted: forceActiveFocus()

                        Keys.onSpacePressed: {
                            var row = changes.currentItem
                            if (row && row.entryKind !== "error")
                                dialog.set_checked(row.entry, !row.isTicked)
                        }
                        Keys.onPressed: event => {
                            var row = changes.currentItem
                            if (!row)
                                return
                            if (event.key === Qt.Key_F2 && row.canCorrect) {
                                dialog.correct(row.entry)
                                event.accepted = true
                            } else if (event.key === Qt.Key_Menu) {
                                var point = row.mapToGlobal(40, row.height)
                                dialog.show_menu(row.entry, point.x, point.y)
                                event.accepted = true
                            } else if (row.entryKind === "file" && ((event.key === Qt.Key_Left && !row.folded) || (event.key === Qt.Key_Right && row.folded))) {
                                dialog.toggle_file(row.entry)
                                event.accepted = true
                            }
                        }

                        delegate: DelegateChooser {
                            role: "kind"
                            DelegateChoice { roleValue: "file"; FileRow {} }
                            DelegateChoice { roleValue: "change"; ChangeRow {} }
                            DelegateChoice { roleValue: "line"; LineRow {} }
                            DelegateChoice { roleValue: "error"; ErrorRow {} }
                        }
                    }
                }
                Text {
                    anchors.centerIn: parent
                    width: parent.width - 40
                    visible: changes.count === 0 && dialog.state.busy !== true
                    text: dialog.state.search ? words.noMatches : words.nothing
                    color: theme.muted
                    font.pixelSize: 13
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                }
            }
            ColumnLayout {
                objectName: "cleanupPictures"
                visible: dialog.state.hasPictures === true
                Layout.fillWidth: true
                spacing: 6
                RowLayout {
                    Layout.fillWidth: true
                    HeaderText { Layout.fillWidth: true; text: words.picturesTitle }
                    DialogButton {
                        objectName: "cleanupPicturesToggle"
                        text: dialog.state.showPictures ? words.hidePictures : words.showPictures
                        onClicked: dialog.set_show_pictures(!dialog.state.showPictures)
                    }
                }
                SubtitlePictures {
                    visible: dialog.state.showPictures === true
                    Layout.fillWidth: true
                    surfaceHeight: 140
                    pictures: dialog.state.pictures || []
                    mode: dialog.state.pictureMode || "source"
                    caption: dialog.state.pictureCue || ""
                    placeholder: dialog.state.pictureState === "none" ? words.noPicture : words.pictureHint
                    onModeChosen: mode => dialog.set_picture_mode(mode)
                }
            }
            Hint { Layout.fillWidth: true; text: words.hint }
        }
    }

    titleEnd: WindowSizeButton {
        tip: words.windowSize
    }
    footer: [
        DialogButton {
            objectName: "cleanupCancel"
            text: words.cancel
            onClicked: dialog.reject()
        },
        DialogButton {
            objectName: "cleanupApply"
            text: dialog.state.applyText || ""
            primary: true
            enabled: dialog.state.canApply === true
            onClicked: dialog.apply()
        }
    ]

    // A check box in a menu, drawn as the dialog's ticks are.
    component KindCheck: CheckBox {
        id: kindCheck
        leftPadding: 10
        rightPadding: 12
        topPadding: 6
        bottomPadding: 6
        spacing: 8
        indicator: Rectangle {
            x: kindCheck.leftPadding
            y: (kindCheck.height - height) / 2
            width: 18
            height: 18
            radius: 5 * theme.corner
            color: kindCheck.checked ? theme.accent : theme.window
            border.width: kindCheck.checked ? 0 : 1
            border.color: kindCheck.visualFocus ? theme.accent : theme.border
            Text {
                anchors.centerIn: parent
                visible: kindCheck.checked
                text: "\u2713"
                color: theme.accentText
                font.pixelSize: 12
                font.weight: Font.Bold
            }
        }
        contentItem: Text {
            leftPadding: kindCheck.indicator.width + kindCheck.spacing
            text: kindCheck.text
            color: theme.text
            font.pixelSize: 13
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle { color: kindCheck.hovered ? theme.raised : "transparent"; radius: 6 * theme.corner }
    }

    component Hint: Text {
        width: parent ? parent.width : 0
        color: theme.muted
        font.pixelSize: 12
        wrapMode: Text.Wrap
    }
    component FieldLabel: Text {
        color: theme.muted
        font.pixelSize: 12
    }
    component HeaderText: Text {
        color: theme.muted
        font.pixelSize: 11
        font.weight: Font.DemiBold
        font.letterSpacing: 0.6
        elide: Text.ElideRight
        Component.onCompleted: text = text.toUpperCase()
        onTextChanged: if (text !== text.toUpperCase()) text = text.toUpperCase()
    }

    // A tick box: 0 unticked, 1 partly (some of a file's changes), 2 ticked.
    component Tick: Rectangle {
        property int level: 0
        width: 18; height: 18; radius: 5 * theme.corner
        color: level > 0 ? theme.accent : theme.window
        border.width: level > 0 ? 0 : 1
        border.color: theme.muted
        Text {
            anchors.centerIn: parent
            visible: parent.level > 0
            text: parent.level === 2 ? "✓" : "–"
            color: theme.accentText
            font.pixelSize: 12
            font.weight: Font.Bold
        }
    }

    // One fix that can be ticked, with what it does underneath.
    component FixRow: Rectangle {
        id: fix
        required property var modelData
        readonly property bool ticked: (dialog.state.chosen || []).indexOf(modelData.key) >= 0
        objectName: "cleanupFix_" + modelData.key
        width: parent ? parent.width : 0
        implicitHeight: fixText.implicitHeight + 12
        radius: 8 * theme.corner
        color: fixPointer.hovered ? theme.raised : "transparent"
        border.width: activeFocus ? 1 : 0
        border.color: theme.accent
        activeFocusOnTab: true
        Accessible.role: Accessible.CheckBox
        Accessible.name: modelData.name
        Accessible.description: modelData.description
        Accessible.checked: ticked
        Keys.onSpacePressed: dialog.set_fix(modelData.key, !ticked)
        HoverHandler { id: fixPointer; cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: dialog.set_fix(fix.modelData.key, !fix.ticked) }
        Tick {
            x: 6; y: 8
            level: fix.ticked ? 2 : 0
        }
        Column {
            id: fixText
            x: 34; y: 6
            width: fix.width - 40
            spacing: 2
            Text {
                width: parent.width
                text: fix.modelData.name
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 13
                wrapMode: Text.Wrap
            }
            Text {
                width: parent.width
                text: fix.modelData.description
                textFormat: Text.PlainText
                color: theme.muted
                font.pixelSize: 11
                wrapMode: Text.Wrap
            }
        }
    }

    // Seconds to move every subtitle by, typed or stepped a tenth at a time.
    component ShiftField: Rectangle {
        id: shift
        readonly property bool editing: shiftInput.activeFocus
        readonly property real value: dialog.state.shift || 0
        function show(seconds) { return Number(seconds).toFixed(3) }
        function commit(seconds) {
            dialog.set_shift(seconds)
            shiftInput.text = Qt.binding(() => shift.show(shift.value))
        }
        implicitHeight: 36
        radius: 8 * theme.corner
        color: theme.window
        border.width: shiftInput.activeFocus ? 1 : 0
        border.color: theme.accent
        RowLayout {
            anchors.fill: parent
            anchors.margins: 3
            spacing: 2
            ShiftStep { field: shift; glyph: "−"; delta: -0.1 }
            TextInput {
                id: shiftInput
                objectName: "cleanupShift"
                Layout.fillWidth: true
                Layout.fillHeight: true
                text: shift.show(shift.value)
                color: theme.text
                font.pixelSize: 13
                horizontalAlignment: TextInput.AlignHCenter
                verticalAlignment: TextInput.AlignVCenter
                selectByMouse: true
                activeFocusOnTab: true
                clip: true
                Accessible.name: words.shiftName
                validator: RegularExpressionValidator { regularExpression: /-?\d{0,4}([.,]\d{0,3})?/ }
                onEditingFinished: {
                    var seconds = Number(text.replace(",", "."))
                    shift.commit(isNaN(seconds) ? shift.value : seconds)
                }
                Keys.onUpPressed: shift.commit(shift.value + 0.1)
                Keys.onDownPressed: shift.commit(shift.value - 0.1)
            }
            Text {
                text: words.seconds
                color: theme.muted
                font.pixelSize: 12
                rightPadding: 4
            }
            ShiftStep { field: shift; glyph: "+"; delta: 0.1 }
        }
    }
    component ShiftStep: Rectangle {
        required property var field
        required property string glyph
        required property real delta
        Layout.preferredWidth: 30
        Layout.fillHeight: true
        radius: 5 * theme.corner
        color: stepPointer.containsMouse ? theme.raised : "transparent"
        Text { anchors.centerIn: parent; text: parent.glyph; color: theme.text; font.pixelSize: 16 }
        MouseArea {
            id: stepPointer
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: parent.field.commit(parent.field.value + parent.delta)
        }
    }

    // A file: fold its changes away, or tick or untick them all.
    component FileRow: Rectangle {
        id: fileRow
        required property var model
        required property int index
        readonly property var list: ListView.view
        readonly property var table: ListView.view.layout
        readonly property int entry: model.entry
        readonly property string entryKind: "file"
        readonly property bool isTicked: model.check === 2
        readonly property bool folded: model.collapsed
        readonly property bool canCorrect: false
        width: table.rowWidth
        height: 40
        color: ListView.isCurrentItem ? theme.selected : theme.raised
        border.width: ListView.isCurrentItem ? 1 : 0
        border.color: theme.accent
        HoverHandler { id: fileHover }
        TapHandler {
            onTapped: { fileRow.list.currentIndex = fileRow.index; fileRow.list.forceActiveFocus() }
            onDoubleTapped: dialog.toggle_file(fileRow.entry)
        }
        ToolTip.visible: fileHover.hovered && fileRow.model.tip !== ""
        ToolTip.text: fileRow.model.tip
        ToolTip.delay: 700
        Row {
            x: 6
            anchors.verticalCenter: parent.verticalCenter
            spacing: 8
            Rectangle {
                width: 24; height: 24; radius: 6 * theme.corner
                anchors.verticalCenter: parent.verticalCenter
                color: foldPointer.containsMouse ? theme.panel : "transparent"
                Accessible.role: Accessible.Button
                Accessible.name: fileRow.folded ? words.unfold : words.fold
                Text {
                    anchors.centerIn: parent
                    text: "›"
                    rotation: fileRow.folded ? 0 : 90
                    color: theme.muted
                    font.pixelSize: 18
                    font.weight: Font.Bold
                }
                MouseArea {
                    id: foldPointer
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: dialog.toggle_file(fileRow.entry)
                }
            }
            Item {
                width: 22; height: 24
                anchors.verticalCenter: parent.verticalCenter
                Tick { anchors.centerIn: parent; level: fileRow.model.check }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: dialog.set_checked(fileRow.entry, !fileRow.isTicked)
                }
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, fileRow.width - 220)
                text: fileRow.model.name
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 14
                font.weight: Font.Bold
                elide: Text.ElideMiddle
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: fileRow.model.label
                color: theme.muted
                font.pixelSize: 12
            }
        }
    }

    // A file that could not be read.
    component ErrorRow: Rectangle {
        id: errorRow
        required property var model
        required property int index
        readonly property var list: ListView.view
        readonly property var table: ListView.view.layout
        readonly property int entry: model.entry
        readonly property string entryKind: "error"
        readonly property bool isTicked: false
        readonly property bool folded: false
        readonly property bool canCorrect: false
        width: table.rowWidth
        height: Math.max(40, errorText.implicitHeight + 16)
        color: theme.raised
        Row {
            x: 12
            width: parent.width - 24
            anchors.verticalCenter: parent.verticalCenter
            spacing: 12
            Text {
                id: errorName
                width: Math.min(implicitWidth, parent.width / 3)
                text: errorRow.model.name
                textFormat: Text.PlainText
                color: theme.text
                font.pixelSize: 14
                font.weight: Font.Bold
                elide: Text.ElideMiddle
            }
            Text {
                id: errorText
                width: parent.width - errorName.width - 12
                text: errorRow.model.before
                textFormat: Text.PlainText
                color: theme.red
                font.pixelSize: 13
                wrapMode: Text.Wrap
            }
        }
    }

    // One change: tick, where and which fix, the text before and after it, and a button to correct it by hand.
    component ChangeRow: Rectangle {
        id: row
        required property var model
        required property int index
        readonly property var list: ListView.view
        readonly property var table: ListView.view.layout
        readonly property int entry: model.entry
        readonly property string entryKind: "change"
        readonly property bool isTicked: model.check === 2
        readonly property bool anyTicked: model.check > 0
        readonly property bool folded: false
        readonly property bool canCorrect: model.editable
        readonly property bool current: ListView.isCurrentItem
        function escaped(text) {
            return String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\n/g, "<br>")
        }
        // Text in parts [[text, changed], ...] as rich text, with the changed parts on a tint of `colour`.
        function marked(parts, colour) {
            var tint = Qt.tint(theme.sunken, Qt.rgba(colour.r, colour.g, colour.b, theme.dark ? 0.42 : 0.3))
            var html = "<span style=\"white-space: pre-wrap\">"
            for (var i = 0; i < parts.length; ++i) {
                var text = escaped(parts[i][0])
                html += parts[i][1] ? "<span style=\"background-color: " + tint + "; color: " + theme.text + "\">" + text + "</span>" : text
            }
            return html + "</span>"
        }
        width: table.rowWidth
        height: Math.max(40, Math.max(texts.implicitHeight, fixName.implicitHeight) + 18)
        color: current ? theme.selected : rowHover.hovered ? theme.panel : "transparent"
        border.width: current ? 1 : 0
        border.color: theme.accent
        HoverHandler { id: rowHover }
        TapHandler {
            onTapped: { row.list.currentIndex = row.index; row.list.forceActiveFocus() }
            onDoubleTapped: if (row.canCorrect) dialog.correct(row.entry)
        }
        TapHandler {
            acceptedButtons: Qt.RightButton
            onTapped: (point) => {
                row.list.currentIndex = row.index
                var global = row.mapToGlobal(point.position.x, point.position.y)
                dialog.show_menu(row.entry, global.x, global.y)
            }
        }
        // Text typed by hand stands out from what the fixes did.
        Rectangle {
            visible: row.model.edit
            width: 3
            height: parent.height - 8
            anchors.verticalCenter: parent.verticalCenter
            x: 2
            radius: 1.5
            color: theme.accent
        }
        Row {
            x: 12
            y: 9
            spacing: 10
            Item {
                width: table.checkWidth - 10
                height: 22
                Tick { anchors.centerIn: parent; level: row.model.check }
                MouseArea {
                    anchors.fill: parent
                    anchors.margins: -4
                    cursorShape: Qt.PointingHandCursor
                    onClicked: dialog.set_checked(row.entry, !row.isTicked)
                }
            }
            Row {
                width: table.changeWidth
                spacing: 8
                Text {
                    id: where
                    width: 44
                    text: row.model.where
                    color: theme.muted
                    font.pixelSize: 12
                    font.features: { "tnum": 1 }
                    topPadding: 2
                    elide: Text.ElideRight
                }
                // A chip for each change made to the subtitle; clicking one leaves just that change out.
                Flow {
                    id: fixName
                    width: table.changeWidth - where.width - 8
                    spacing: 4
                    Repeater {
                        model: row.model.chips
                        ChangeChip { owner: row }
                    }
                }
            }
            Grid {
                id: texts
                columns: table.stacked ? 1 : 3
                columnSpacing: 10
                rowSpacing: 4
                Text {
                    id: beforeText
                    width: table.textWidth
                    text: row.marked(row.model.beforeParts, theme.red)
                    textFormat: Text.RichText
                    color: theme.muted
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                    opacity: row.anyTicked ? 1 : 0.5
                }
                Text {
                    visible: !table.stacked
                    width: table.arrowWidth
                    text: "→"
                    color: theme.muted
                    font.pixelSize: 13
                    horizontalAlignment: Text.AlignHCenter
                    opacity: row.anyTicked ? 1 : 0.5
                }
                Text {
                    id: afterText
                    width: table.textWidth
                    text: row.marked(row.model.afterParts, theme.ready)
                    textFormat: Text.RichText
                    color: theme.text
                    font.pixelSize: 13
                    wrapMode: Text.Wrap
                    opacity: row.anyTicked ? 1 : 0.5
                }
            }
        }
        DialogButton {
            objectName: "cleanupCorrect"
            // Shown on the row pointed at or selected, so a long list is not a wall of buttons.
            visible: row.canCorrect && (rowHover.hovered || row.current)
            anchors { right: parent.right; rightMargin: 8; top: parent.top; topMargin: 4 }
            width: table.correctWidth - 8
            implicitHeight: 30
            leftPadding: 8
            rightPadding: 8
            focusPolicy: Qt.NoFocus
            text: words.correct
            tip: words.correctTip
            onClicked: dialog.correct(row.entry)
        }
    }

    // One change made to a subtitle: filled while it is kept, crossed out once left out.
    component ChangeChip: Rectangle {
        id: chip
        required property var modelData
        required property var owner
        readonly property bool kept: modelData.checked
        readonly property color tone: modelData.edit ? theme.accent : theme.text
        objectName: "cleanupChip_" + modelData.fix
        width: Math.min(chipText.implicitWidth + 16, parent ? parent.width : 200)
        height: chipText.implicitHeight + 6
        radius: theme.corner > 0 ? height / 2 : 2
        color: kept ? Qt.rgba(tone.r, tone.g, tone.b, modelData.edit ? 0.22 : 0.1) : "transparent"
        border.width: 1
        border.color: kept ? Qt.rgba(tone.r, tone.g, tone.b, 0.35) : theme.border
        Accessible.role: Accessible.CheckBox
        Accessible.name: modelData.name
        Accessible.checked: kept
        Text {
            id: chipText
            anchors.centerIn: parent
            width: Math.min(implicitWidth, chip.width - 16)
            text: chip.modelData.name
            textFormat: Text.PlainText
            color: chip.kept ? chip.tone : theme.muted
            font.pixelSize: 11
            font.weight: chip.modelData.edit ? Font.DemiBold : Font.Normal
            font.strikeout: !chip.kept
            elide: Text.ElideRight
        }
        MouseArea {
            id: chipPointer
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: dialog.set_change(chip.owner.entry, chip.modelData.fix, !chip.kept)
        }
        ToolTip.visible: chipPointer.containsMouse
        ToolTip.text: chip.kept ? words.leaveOut : words.keepChange
        ToolTip.delay: 500
    }

    // A subtitle nothing changes, listed with Show every line or when it matches the search; double-click to correct.
    component LineRow: Rectangle {
        id: line
        required property var model
        required property int index
        readonly property var list: ListView.view
        readonly property var table: ListView.view.layout
        readonly property int entry: model.entry
        readonly property string entryKind: "line"
        readonly property bool isTicked: false
        readonly property bool folded: false
        readonly property bool canCorrect: true
        readonly property bool current: ListView.isCurrentItem
        function marked(parts) {
            var tint = Qt.tint(theme.sunken, Qt.rgba(theme.accent.r, theme.accent.g, theme.accent.b, theme.dark ? 0.45 : 0.32))
            var html = "<span style=\"white-space: pre-wrap\">"
            for (var i = 0; i < parts.length; ++i) {
                var text = String(parts[i][0]).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\n/g, "<br>")
                html += parts[i][1] ? "<span style=\"background-color: " + tint + "; color: " + theme.text + "\">" + text + "</span>" : text
            }
            return html + "</span>"
        }
        width: table.rowWidth
        height: Math.max(36, lineText.implicitHeight + 16)
        color: current ? theme.selected : lineHover.hovered ? theme.panel : "transparent"
        border.width: current ? 1 : 0
        border.color: theme.accent
        HoverHandler { id: lineHover }
        TapHandler {
            onTapped: { line.list.currentIndex = line.index; line.list.forceActiveFocus() }
            onDoubleTapped: dialog.correct(line.entry)
        }
        TapHandler {
            acceptedButtons: Qt.RightButton
            onTapped: (point) => {
                line.list.currentIndex = line.index
                var global = line.mapToGlobal(point.position.x, point.position.y)
                dialog.show_menu(line.entry, global.x, global.y)
            }
        }
        Row {
            x: 12 + table.checkWidth
            y: 8
            spacing: 10
            Text {
                width: table.changeWidth
                text: line.model.where
                color: theme.muted
                font.pixelSize: 12
                font.features: { "tnum": 1 }
                topPadding: 1
            }
            Text {
                id: lineText
                width: table.textRoom
                text: line.marked(line.model.found)
                textFormat: Text.RichText
                color: theme.text
                font.pixelSize: 13
                wrapMode: Text.Wrap
            }
        }
        DialogButton {
            objectName: "cleanupCorrectLine"
            visible: lineHover.hovered || line.current
            anchors { right: parent.right; rightMargin: 8; top: parent.top; topMargin: 3 }
            width: table.correctWidth - 8
            implicitHeight: 30
            leftPadding: 8
            rightPadding: 8
            focusPolicy: Qt.NoFocus
            text: words.correct
            tip: words.correctTip
            onClicked: dialog.correct(line.entry)
        }
    }

    // A one-line text box with a symbol before it, which reports each edit.
    component SearchField: Rectangle {
        id: field
        property alias text: input.text
        property string placeholder: ""
        property string glyph: ""
        readonly property bool editing: input.activeFocus
        signal edited()
        signal submitted(string text)
        function focusField() { input.forceActiveFocus(); input.selectAll() }
        implicitHeight: 34
        implicitWidth: 200
        radius: 8 * theme.corner
        color: theme.window
        border.width: 1
        border.color: input.activeFocus ? theme.accent : theme.border
        Text {
            id: glyphText
            x: 10
            anchors.verticalCenter: parent.verticalCenter
            text: field.glyph
            color: theme.muted
            font.pixelSize: 14
        }
        TextInput {
            id: input
            anchors { left: glyphText.right; leftMargin: 8; right: clear.left; rightMargin: 4; verticalCenter: parent.verticalCenter }
            color: theme.text
            font.pixelSize: 13
            selectByMouse: true
            activeFocusOnTab: true
            clip: true
            Accessible.name: field.placeholder
            onTextEdited: field.edited()
            onAccepted: field.submitted(text)
            Keys.onEscapePressed: event => {
                if (text !== "") {
                    text = ""
                    field.edited()
                    event.accepted = true
                } else {
                    event.accepted = false
                }
            }
        }
        Text {
            anchors { left: input.left; verticalCenter: parent.verticalCenter }
            visible: input.text === "" && !input.activeFocus
            text: field.placeholder
            color: theme.muted
            font.pixelSize: 13
        }
        Rectangle {
            id: clear
            width: 22; height: 22; radius: 11
            anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter }
            visible: input.text !== ""
            color: clearPointer.containsMouse ? theme.raised : "transparent"
            Accessible.role: Accessible.Button
            Accessible.name: words.clearSearch
            Text { anchors.centerIn: parent; text: "×"; color: theme.muted; font.pixelSize: 14 }
            MouseArea {
                id: clearPointer
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: { input.text = ""; field.edited(); input.forceActiveFocus() }
            }
        }
    }
}
