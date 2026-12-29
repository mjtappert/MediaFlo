import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "plugin"

DialogPage {
    id: page
    title: words.title
    summary: words.summary
    readonly property int labelWidth: 96
    readonly property var removeOptions: [{label: words.characters, value: "characters"}, {label: words.firstCharacters, value: "first"},
        {label: words.lastCharacters, value: "last"}, {label: words.brackets, value: "brackets"}, {label: words.releaseTags, value: "tags"}]
    readonly property var insertOptions: [{label: words.atStart, value: "start"}, {label: words.atEnd, value: "end"},
        {label: words.atPosition, value: "position"}]
    readonly property var caseOptions: [{label: words.titleCase, value: "title"}, {label: words.lowerCase, value: "lower"},
        {label: words.upperCase, value: "upper"}, {label: words.sentenceCase, value: "sentence"}]

    Component.onCompleted: pattern.forceActiveFocus()

    ColumnLayout {
        id: main
        anchors.fill: parent
        spacing: 12

        // The settings scroll when the window is too small to show them with the file list.
        Flickable {
            id: topScroll
            objectName: "renameTop"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(contentHeight, Math.max(120, main.height - 280))
            Layout.minimumHeight: 120
            contentWidth: width
            contentHeight: topColumn.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: MediaScrollBar { id: topBar }
            FastWheel { flickable: topScroll }

        ColumnLayout {
            id: topColumn
            width: topScroll.width - topBar.implicitWidth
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
                        objectName: "renameInsertToken"
                        text: words.insertToken
                        onClicked: dialog.open_token_menu(pattern.selectionStart, pattern.selectionEnd)
                    }
                    DialogButton {
                        objectName: "renameLabels"
                        text: words.labelsMenu
                        onClicked: dialog.open_labels_menu()
                        HoverHandler { id: labelsHover }
                        ToolTip.visible: labelsHover.hovered
                        ToolTip.text: words.labelsTip
                        ToolTip.delay: 500
                    }
                }

                Item { visible: problemText.visible; Layout.preferredWidth: 1; Layout.preferredHeight: 1 }
                Text {
                    id: problemText
                    objectName: "renamePatternProblem"
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: dialog.state.patternProblem
                    color: theme.red
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }

                FormLabel {
                    text: words.counter
                    HoverHandler { id: counterHover }
                    ToolTip.visible: counterHover.hovered
                    ToolTip.text: words.counterHint
                    ToolTip.delay: 500
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        InlineLabel { text: words.start; height: 36; verticalAlignment: Text.AlignVCenter }
                        InspectorNumber {
                            objectName: "renameStart"
                            width: 150
                            accessibleName: words.start
                            minimum: 0
                            maximum: 999999999
                            value: dialog.state.start
                            onAccepted: value => dialog.set_start(value)
                            Keys.onReturnPressed: page.acceptIfReady()
                            Keys.onEnterPressed: page.acceptIfReady()
                        }
                        InlineLabel { text: words.digits; leftPadding: 8; height: 36; verticalAlignment: Text.AlignVCenter }
                        InspectorNumber {
                            objectName: "renameDigits"
                            width: 104
                            accessibleName: words.digits
                            minimum: 1
                            maximum: 10
                            value: dialog.state.digits
                            onAccepted: value => dialog.set_digits(value)
                            Keys.onReturnPressed: page.acceptIfReady()
                            Keys.onEnterPressed: page.acceptIfReady()
                        }
                        InlineLabel { text: words.step; leftPadding: 8; height: 36; verticalAlignment: Text.AlignVCenter }
                        InspectorNumber {
                            objectName: "renameStep"
                            width: 130
                            accessibleName: words.step
                            minimum: 1
                            maximum: 999999999
                            value: dialog.state.step
                            onAccepted: value => dialog.set_step(value)
                            Keys.onReturnPressed: page.acceptIfReady()
                            Keys.onEnterPressed: page.acceptIfReady()
                        }
                        InspectorCheck {
                            objectName: "renameRestartInFolders"
                            height: 36
                            label: words.restartInFolders
                            checked: dialog.state.perFolder
                            onToggled: checked => dialog.set_per_folder(checked)
                            HoverHandler { id: restartHover }
                            ToolTip.visible: restartHover.hovered
                            ToolTip.text: words.restartTip
                            ToolTip.delay: 500
                        }
                    }
                }

                FormLabel { text: words.options; Layout.minimumHeight: 24 }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    GridLayout {
                        Layout.fillWidth: true
                        columns: width < 560 ? 1 : 2
                        columnSpacing: 18
                        rowSpacing: 6
                        SettingsToggle {
                            objectName: "renameShowFromNames"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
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
                            Layout.preferredWidth: 1
                            label: words.shareNumbers
                            checked: dialog.state.shareNumbers
                            onToggled: checked => dialog.set_share_numbers(checked)
                            HoverHandler { id: shareHover }
                            ToolTip.visible: shareHover.hovered
                            ToolTip.text: words.shareNumbersTip
                            ToolTip.delay: 500
                        }
                        SettingsToggle {
                            objectName: "renameKeepLabels"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            label: words.keepLabels
                            checked: dialog.state.keepLabels
                            onToggled: checked => dialog.set_keep_labels(checked)
                            HoverHandler { id: keepHover }
                            ToolTip.visible: keepHover.hovered
                            ToolTip.text: words.keepLabelsTip
                            ToolTip.delay: 500
                        }
                        Text {
                            objectName: "renameChosenLabels"
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            text: words.chosenLabels + " " + (dialog.state.chosenLabels !== "" ? dialog.state.chosenLabels : words.noLabels)
                            color: dialog.state.chosenLabels !== "" ? theme.text : theme.muted
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                        }
                    }
                    Hint { text: words.subtitleNote }
                }

                // Where folders in the pattern start, and what happens to the extension: each a labelled row like
                // Pattern and Counter, with its control right beside the label.
                FormLabel { text: words.foldersFrom }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    InspectorSelect {
                        objectName: "renameFoldersFrom"
                        enabled: dialog.state.canSaveFolders || dialog.state.foldersFrom === "save"
                        preferredWidth: 240
                        options: [{label: words.foldersFile, value: "file"}, {label: words.foldersSave, value: "save"}]
                        selected: dialog.state.foldersFrom
                        onChosen: value => dialog.set_folders_from(value)
                        HoverHandler { id: foldersHover }
                        ToolTip.visible: foldersHover.hovered
                        ToolTip.text: words.foldersTip
                        ToolTip.delay: 500
                    }
                    Hint {
                        objectName: "renameFoldersHint"
                        visible: !dialog.state.canSaveFolders
                        text: words.foldersNoSave
                    }
                }

                FormLabel { text: words.extension }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        InspectorSelect {
                            objectName: "renameExtensionMode"
                            preferredWidth: 240
                            options: [{label: words.extensionKeep, value: "keep"}, {label: words.extensionChange, value: "change"},
                                {label: words.extensionLower, value: "lower"}, {label: words.extensionUpper, value: "upper"}]
                            selected: dialog.state.extensionMode
                            onChosen: value => dialog.set_extension_mode(value)
                            HoverHandler { id: extensionHover }
                            ToolTip.visible: extensionHover.hovered
                            ToolTip.text: words.extensionTip
                            ToolTip.delay: 500
                        }
                        StepInput {
                            objectName: "renameExtension"
                            visible: dialog.state.extensionMode === "change"
                            width: 120
                            text: dialog.state.extension
                            placeholder: words.extensionField
                            onEdited: value => dialog.set_extension(value)
                        }
                    }
                    Text {
                        objectName: "renameExtensionProblem"
                        Layout.fillWidth: true
                        visible: dialog.state.extensionMode === "change" && dialog.state.extensionProblem !== ""
                        text: dialog.state.extensionProblem
                        color: theme.red
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: stepsColumn.implicitHeight + 24
            radius: 14 * theme.corner
            color: theme.panel
            border.color: theme.border

            ColumnLayout {
                id: stepsColumn
                anchors { fill: parent; margins: 12 }
                spacing: 8

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Text {
                        text: words.steps
                        color: theme.muted
                        font.pixelSize: 13
                        Layout.preferredWidth: page.labelWidth - 2
                    }
                    DialogButton {
                        objectName: "renameAddStep"
                        text: words.addStep
                        onClicked: dialog.open_step_menu()
                    }
                    DialogButton {
                        objectName: "renamePresets"
                        text: words.presets
                        onClicked: dialog.open_presets_menu()
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: dialog.state.steps === 0
                        text: words.noSteps
                        color: theme.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        leftPadding: 6
                    }
                    Item { Layout.fillWidth: dialog.state.steps > 0 }
                }
                Text {
                    objectName: "renameStepsHint"
                    Layout.fillWidth: true
                    visible: dialog.state.stepsUnused
                    text: words.stepsHint
                    color: theme.red
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }

                ListView {
                    id: stepList
                    objectName: "renameSteps"
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(contentHeight, 154)
                    visible: count > 0
                    clip: true
                    spacing: 4
                    model: renameSteps
                    boundsBehavior: Flickable.StopAtBounds
                    property int dragFrom: -1
                    property int dropAt: -1
                    ScrollBar.vertical: MediaScrollBar { id: stepBar }

                    delegate: Item {
                        id: stepRow
                        required property int index
                        required property string kind
                        required property bool active
                        required property string find
                        required property string replace
                        required property bool regex
                        required property bool matchCase
                        required property string mode
                        required property string text
                        required property int count
                        required property string where
                        required property int position
                        required property string caseMode
                        required property bool toSpaces
                        required property bool collapse
                        required property bool trim
                        required property string problem
                        width: stepList.width - stepBar.implicitWidth
                        implicitHeight: stepContent.implicitHeight + 8
                        height: implicitHeight
                        opacity: stepList.dragFrom === index ? 0.5 : 1

                        Rectangle {
                            anchors.fill: parent
                            radius: 8 * theme.corner
                            color: theme.window
                            opacity: 0.55
                        }
                        ColumnLayout {
                            id: stepContent
                            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 8; rightMargin: 6 }
                            spacing: 2
                            GridLayout {
                                id: stepGrid
                                readonly property bool narrow: stepRow.width < 700
                                Layout.fillWidth: true
                                columns: narrow ? 2 : 3
                                columnSpacing: 8
                                rowSpacing: 4

                                RowLayout {
                                spacing: 8
                                opacity: stepRow.active ? 1 : 0.55
                                Layout.row: 0
                                Layout.column: 0

                                Text {
                                    id: stepGrip
                                    text: "≡"
                                    color: theme.muted
                                    font.pixelSize: 16
                                    Layout.preferredWidth: 14
                                    HoverHandler { id: stepGripHover }
                                    ToolTip.visible: stepGripHover.hovered && stepList.dragFrom < 0
                                    ToolTip.text: words.stepDragTip
                                    ToolTip.delay: 500
                                    MouseArea {
                                        anchors { fill: parent; margins: -6 }
                                        cursorShape: stepList.dragFrom >= 0 ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                                        property real pressY: 0
                                        onPressed: mouse => { pressY = mouse.y }
                                        onPositionChanged: mouse => {
                                            if (!pressed)
                                                return
                                            if (stepList.dragFrom < 0 && Math.abs(mouse.y - pressY) > 6)
                                                stepList.dragFrom = stepRow.index
                                            if (stepList.dragFrom >= 0) {
                                                const point = mapToItem(stepList.contentItem, mouse.x, mouse.y)
                                                stepList.dropAt = page.stepDropIndex(point.y)
                                            }
                                        }
                                        onReleased: {
                                            const from = stepList.dragFrom, to = stepList.dropAt
                                            stepList.dragFrom = -1
                                            stepList.dropAt = -1
                                            if (from >= 0 && to >= 0 && to !== from && to !== from + 1)
                                                dialog.move_step(from, to)
                                        }
                                        onCanceled: { stepList.dragFrom = -1; stepList.dropAt = -1 }
                                    }
                                }
                                InspectorSwitch {
                                    objectName: "renameStepOn"
                                    checked: stepRow.active
                                    Accessible.name: words.stepOn
                                    onToggled: checked => dialog.set_step_field(stepRow.index, "enabled", checked)
                                }
                                Text {
                                    Layout.preferredWidth: 84
                                    text: stepRow.kind === "replace" ? words.replace : stepRow.kind === "remove" ? words.remove
                                        : stepRow.kind === "insert" ? words.insert : stepRow.kind === "case" ? words.changeCase : words.separators
                                    color: theme.text
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    elide: Text.ElideRight
                                }

                                }
                                RowLayout {
                                spacing: 8
                                opacity: stepRow.active ? 1 : 0.55
                                Layout.fillWidth: true
                                Layout.row: stepGrid.narrow ? 1 : 0
                                Layout.column: stepGrid.narrow ? 0 : 1
                                Layout.columnSpan: stepGrid.narrow ? 2 : 1
                                Layout.leftMargin: stepGrid.narrow ? 22 : 0

                                // Replace
                                StepInput {
                                    visible: stepRow.kind === "replace"
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    Layout.minimumWidth: 90
                                    objectName: "renameStepFind"
                                    text: stepRow.find
                                    placeholder: words.find
                                    onEdited: value => dialog.set_step_field(stepRow.index, "find", value)
                                }
                                StepInput {
                                    visible: stepRow.kind === "replace"
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    Layout.minimumWidth: 90
                                    objectName: "renameStepReplace"
                                    text: stepRow.replace
                                    placeholder: words.replaceWith
                                    onEdited: value => dialog.set_step_field(stepRow.index, "replace", value)
                                }
                                InspectorCheck {
                                    visible: stepRow.kind === "replace"
                                    objectName: "renameStepRegex"
                                    label: words.regex
                                    checked: stepRow.regex
                                    onToggled: checked => dialog.set_step_field(stepRow.index, "regex", checked)
                                }
                                InspectorCheck {
                                    visible: stepRow.kind === "replace"
                                    objectName: "renameStepMatchCase"
                                    label: words.matchCase
                                    checked: stepRow.matchCase
                                    onToggled: checked => dialog.set_step_field(stepRow.index, "match_case", checked)
                                }

                                // Remove
                                InspectorSelect {
                                    visible: stepRow.kind === "remove"
                                    objectName: "renameStepMode"
                                    preferredWidth: 170
                                    options: page.removeOptions
                                    selected: stepRow.mode
                                    onChosen: value => dialog.set_step_field(stepRow.index, "mode", value)
                                }
                                StepInput {
                                    visible: stepRow.kind === "remove" && stepRow.mode === "characters"
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    objectName: "renameStepCharacters"
                                    text: stepRow.text
                                    placeholder: words.charactersToRemove
                                    onEdited: value => dialog.set_step_field(stepRow.index, "text", value)
                                }
                                InspectorNumber {
                                    visible: stepRow.kind === "remove" && (stepRow.mode === "first" || stepRow.mode === "last")
                                    objectName: "renameStepCount"
                                    Layout.preferredWidth: 120
                                    Layout.fillWidth: false
                                    accessibleName: words.howMany
                                    minimum: 0
                                    maximum: 999
                                    value: stepRow.count
                                    onAccepted: value => dialog.set_step_field(stepRow.index, "count", value)
                                }

                                // Insert
                                StepInput {
                                    visible: stepRow.kind === "insert"
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    Layout.minimumWidth: 90
                                    objectName: "renameStepText"
                                    text: stepRow.text
                                    placeholder: words.text
                                    onEdited: value => dialog.set_step_field(stepRow.index, "text", value)
                                }
                                InspectorSelect {
                                    visible: stepRow.kind === "insert"
                                    objectName: "renameStepWhere"
                                    preferredWidth: 150
                                    options: page.insertOptions
                                    selected: stepRow.where
                                    onChosen: value => dialog.set_step_field(stepRow.index, "where", value)
                                }
                                InspectorNumber {
                                    visible: stepRow.kind === "insert" && stepRow.where === "position"
                                    objectName: "renameStepPosition"
                                    Layout.preferredWidth: 120
                                    Layout.fillWidth: false
                                    accessibleName: words.position
                                    minimum: 1
                                    maximum: 999
                                    value: stepRow.position
                                    onAccepted: value => dialog.set_step_field(stepRow.index, "position", value)
                                }

                                // Change case
                                InspectorSelect {
                                    visible: stepRow.kind === "case"
                                    objectName: "renameStepCase"
                                    preferredWidth: 180
                                    options: page.caseOptions
                                    selected: stepRow.caseMode
                                    onChosen: value => dialog.set_step_field(stepRow.index, "mode", value)
                                }

                                // Separators
                                Flow {
                                    visible: stepRow.kind === "separators"
                                    Layout.fillWidth: true
                                    spacing: 14
                                InspectorCheck {
                                    visible: stepRow.kind === "separators"
                                    objectName: "renameStepToSpaces"
                                    label: words.toSpaces
                                    checked: stepRow.toSpaces
                                    onToggled: checked => dialog.set_step_field(stepRow.index, "to_spaces", checked)
                                }
                                InspectorCheck {
                                    visible: stepRow.kind === "separators"
                                    objectName: "renameStepCollapse"
                                    label: words.collapse
                                    checked: stepRow.collapse
                                    onToggled: checked => dialog.set_step_field(stepRow.index, "collapse", checked)
                                }
                                InspectorCheck {
                                    visible: stepRow.kind === "separators"
                                    objectName: "renameStepTrim"
                                    label: words.trim
                                    checked: stepRow.trim
                                    onToggled: checked => dialog.set_step_field(stepRow.index, "trim", checked)
                                }
                                }

                                Item { Layout.fillWidth: true; visible: stepRow.kind === "case" || stepRow.kind === "separators" || (stepRow.kind === "remove" && stepRow.mode !== "characters" && stepRow.mode !== "first" && stepRow.mode !== "last") }
                                }
                                InspectorIconButton {
                                    Layout.row: 0
                                    Layout.column: stepGrid.narrow ? 1 : 2
                                    Layout.alignment: Qt.AlignRight | Qt.AlignTop
                                    objectName: "renameStepRemove"
                                    glyph: "✕"
                                    tip: words.removeStep
                                    onClicked: dialog.remove_step(stepRow.index)
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                Layout.leftMargin: 22
                                visible: stepRow.problem !== ""
                                text: stepRow.problem
                                color: theme.red
                                font.pixelSize: 12
                                elide: Text.ElideRight
                            }
                        }
                    }

                    Rectangle {
                        objectName: "renameStepDropMarker"
                        visible: stepList.dropAt >= 0
                        parent: stepList.contentItem
                        x: 4
                        width: stepList.width - stepBar.implicitWidth - 8
                        height: 2
                        radius: 1
                        color: theme.accent
                        y: stepList.dropAt < 0 ? 0 : stepList.dropAt < stepList.count ? stepList.itemAtIndex(stepList.dropAt).y - 3
                           : stepList.contentHeight - 1
                    }
                }
            }
        }
        }
        }

        // Sorting and ordering stay in view with the list, outside the settings that scroll.
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: orderRow.implicitHeight + 4
            color: "transparent"

            RowLayout {
                id: orderRow
                anchors { fill: parent; leftMargin: 2; rightMargin: 0; topMargin: 2; bottomMargin: 2 }
                spacing: 8
                InlineLabel { text: words.sort }
                InspectorSelect {
                    objectName: "renameSortOrder"
                    preferredWidth: 220
                    options: sortOptions
                    selected: dialog.state.sort
                    onChosen: value => dialog.set_sort(value)
                }
                DialogButton {
                    objectName: "renameSort"
                    text: words.sortFiles
                    onClicked: dialog.sort_files(dialog.state.sort)
                }
                Item { Layout.fillWidth: true }
                DialogButton {
                    objectName: "renameRemove"
                    text: ""
                    iconName: "remove"
                    Accessible.name: words.removeRow
                    tip: words.removeRow + ". " + words.removeRowTip
                    enabled: dialog.state.current >= 0
                    onClicked: dialog.remove_row(-1)
                }
                DialogButton {
                    objectName: "renameMoveUp"
                    text: words.moveUp
                    iconName: "up"
                    // Labelled while the row has room; a narrow window shows the arrows, named in their tooltips.
                    alwaysIcon: orderRow.width < 760
                    enabled: dialog.state.current > 0
                    onClicked: dialog.move_selected(-1)
                }
                DialogButton {
                    objectName: "renameMoveDown"
                    text: words.moveDown
                    iconName: "down"
                    alwaysIcon: orderRow.width < 760
                    enabled: dialog.state.current >= 0 && dialog.state.current < files.count - 1
                    onClicked: dialog.move_selected(1)
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 150
            color: theme.sunken
            radius: 10 * theme.corner
            border.color: theme.border

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 1
                spacing: 0

                Row {
                    id: header
                    visible: !dialog.state.empty
                    Layout.fillWidth: true
                    Layout.leftMargin: 12
                    Layout.rightMargin: 12 + filesBar.implicitWidth
                    Layout.topMargin: 9
                    Layout.bottomMargin: 7
                    spacing: 12
                    InspectorCheck {
                        objectName: "renameIncludeAll"
                        width: page.checkWidth
                        checked: dialog.state.allIncluded
                        Accessible.name: words.includeAll
                        onToggled: checked => dialog.set_all_included(checked)
                        HoverHandler { id: includeAllHover }
                        ToolTip.visible: includeAllHover.hovered
                        ToolTip.text: words.includeAll
                        ToolTip.delay: 500
                    }
                    HeaderText { width: page.numberWidth; text: "#" }
                    HeaderText { width: page.columnWidth(header.width); text: words.original }
                    HeaderText { width: page.nameWidth(header.width); text: words.new }
                    HeaderText { width: page.columnWidth(header.width); text: words.subtitles }
                }
                Rectangle { visible: !dialog.state.empty; Layout.fillWidth: true; implicitHeight: 1; color: theme.border }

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
                    Keys.onDeletePressed: dialog.remove_row(-1)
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
                        required property string cleaned
                        required property string folders
                        required property bool noName
                        required property string subtitles
                        required property bool included
                        required property bool muted
                        required property string pill
                        required property string pillTip
                        required property string pillLevel
                        readonly property bool current: ListView.isCurrentItem
                        width: files.width - filesBar.implicitWidth
                        implicitHeight: row.cleaned !== "" ? 50 : 36
                        radius: 6 * theme.corner
                        color: current ? theme.selected : rowMouse.containsMouse ? theme.panel : "transparent"
                        border.width: current ? 1 : 0
                        border.color: theme.accent
                        opacity: files.dragFrom === index ? 0.5 : row.included ? 1 : 0.6

                        Row {
                            x: 12
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 12
                            InspectorCheck {
                                objectName: "renameInclude"
                                width: page.checkWidth
                                anchors.verticalCenter: parent.verticalCenter
                                checked: row.included
                                Accessible.name: words.include
                                onToggled: checked => dialog.set_included(row.index, checked)
                            }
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
                                    color: row.muted ? theme.muted : theme.text
                                }
                            }
                            Item {
                                width: page.nameWidth(header.width)
                                height: targetText.implicitHeight + (cleanedText.visible ? cleanedText.implicitHeight + 2 : 0)
                                Cell {
                                    id: foldersText
                                    objectName: "renameFolders"
                                    visible: row.folders !== ""
                                    text: row.folders
                                    color: theme.muted
                                    width: visible ? Math.min(implicitWidth, parent.width * 0.4) : 0
                                    anchors.left: parent.left
                                }
                                Cell {
                                    id: cleanedText
                                    objectName: "renameCleaned"
                                    visible: row.cleaned !== ""
                                    anchors { left: parent.left; right: parent.right; top: targetText.bottom; topMargin: 2 }
                                    text: row.cleaned
                                    color: theme.muted
                                    font.pixelSize: 11
                                    ToolTip.text: words.cleanedTip + ": " + row.cleaned
                                }
                                Cell {
                                    id: targetText
                                    anchors { left: foldersText.visible ? foldersText.right : parent.left; right: namePill.visible ? namePill.left : parent.right; rightMargin: namePill.visible ? 6 : 0 }
                                    text: row.target
                                    font.italic: row.noName
                                    color: row.noName ? theme.red : row.muted ? theme.muted : theme.text
                                }
                                StatusPill {
                                    id: namePill
                                    objectName: "renamePill"
                                    visible: row.pill !== ""
                                    anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                                    width: Math.min(implicitWidth, parent.width * 0.6)
                                    label: row.pill
                                    level: row.pillLevel
                                    HoverHandler { id: pillHover }
                                    ToolTip.visible: pillHover.hovered && row.pillTip !== ""
                                    ToolTip.text: row.pillTip
                                    ToolTip.delay: 300
                                }
                            }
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

            // Nothing listed yet: how to start, in the dashed outline the file list has. It lights up while files are dragged
            // over the window's list, which takes them whether or not it has files.
            Rectangle {
                anchors.fill: parent
                anchors.margins: 1
                radius: 10 * theme.corner
                color: theme.sunken
                opacity: 0.94
                visible: dialog.state.dropping && !dialog.state.empty
            }
            EmptyState {
                id: empty
                objectName: "renameEmpty"
                anchors.fill: parent
                anchors.margins: 14
                visible: dialog.state.empty || dialog.state.dropping
                iconName: "import"
                title: words.emptyTitle
                hint: words.emptyHint
                dropTitle: words.dropTitle
                dropTarget: true
                dropping: dialog.state.dropping
                dropColor: theme.rename
                DialogButton {
                    objectName: "renameAddFiles"
                    roomy: false
                    text: words.addFiles
                    iconName: "add"
                    tip: words.addFilesTip
                    onClicked: dialog.add_files()
                }
                DialogButton {
                    objectName: "renameAddFolder"
                    roomy: false
                    text: words.addFolder
                    iconName: "folder"
                    tip: words.addFolderTip
                    onClicked: dialog.add_folder()
                }
            }
            DropArea {
                objectName: "renameDrop"
                anchors.fill: parent
                onEntered: drag => {
                    dialog.set_dropping(drag.hasUrls)
                    if (!drag.hasUrls) drag.accepted = false
                }
                onExited: dialog.set_dropping(false)
                onDropped: drop => {
                    dialog.set_dropping(false)
                    if (drop.hasUrls) {
                        dialog.drop_urls(drop.urls)
                        drop.acceptProposedAction()
                    }
                }
            }
        }
    }

    titleEnd: WindowSizeButton {
        tip: words.windowSize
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
    readonly property int checkWidth: 18
    function columnWidth(rowWidth) {
        return Math.max(80, (rowWidth - checkWidth - numberWidth - 12 * 4) * 0.27)
    }
    function nameWidth(rowWidth) {
        return Math.max(120, (rowWidth - checkWidth - numberWidth - 12 * 4) * 0.46)
    }
    // The step a dragged step goes before, from a point in the steps list's content: the end below the last step.
    function stepDropIndex(y) {
        const index = stepList.indexAt(8, y)
        if (index < 0)
            return y < 0 ? 0 : stepList.count
        const item = stepList.itemAtIndex(index)
        return y > item.y + item.height / 2 ? index + 1 : index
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
    Connections {
        target: dialog
        function onInserted(cursor) {
            pattern.forceActiveFocus()
            pattern.cursorPosition = cursor
        }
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
    // A text box for a step whose text changes the preview as it is typed.
    component StepInput: Rectangle {
        id: box
        property string text: ""
        property string placeholder: ""
        signal edited(string value)
        implicitHeight: 32
        implicitWidth: 120
        radius: 8 * theme.corner
        color: theme.window
        border.width: input.activeFocus ? 1 : 0
        border.color: theme.accent
        TextInput {
            id: input
            anchors { fill: parent; leftMargin: 8; rightMargin: 8 }
            text: box.text
            color: theme.text
            selectionColor: theme.accent
            selectedTextColor: theme.accentText
            font.pixelSize: 13
            verticalAlignment: TextInput.AlignVCenter
            selectByMouse: true
            activeFocusOnTab: true
            clip: true
            Accessible.name: box.placeholder
            onTextEdited: box.edited(text)
        }
        Text {
            anchors { left: parent.left; leftMargin: 8; right: parent.right; rightMargin: 8; verticalCenter: parent.verticalCenter }
            visible: input.text === ""
            text: box.placeholder
            color: theme.muted
            font.pixelSize: 13
            elide: Text.ElideRight
        }
    }
}
