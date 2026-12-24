import QtQuick

Item {
    id: root
    property var field: ({})
    property var bridge
    property bool showLabel: false
    // A dropdown fills the field's width instead of fitting its choices, so dropdowns in a column line up.
    property bool fill: false
    implicitWidth: Math.max(labelText.implicitWidth, loader.implicitWidth)
    implicitHeight: content.implicitHeight

    Column {
        id: content
        width: root.width
        spacing: root.showLabel ? 4 : 0
        Text {
            id: labelText
            width: parent.width
            visible: root.showLabel && root.field.label !== ""
            text: root.field.label || ""
            color: theme.muted
            font.pixelSize: 11
            wrapMode: Text.WordWrap
        }
        Loader {
            id: loader
            // A Loader with a width forces it on its item, so a dropdown's fitted width is applied here. Every
            // dropdown is at least 260 wide, so the dropdowns on a page line up whatever their choices.
            width: root.field.type === "select" && item && !root.fill ? Math.min(parent.width, Math.max(260, item.implicitWidth)) : parent.width
            height: item ? item.implicitHeight : 0
            sourceComponent: root.field.type === "switch" ? switchField
                             : root.field.type === "select" ? selectField
                             : root.field.type === "text" || root.field.type === "password" ? textField
                             : root.field.type === "textarea" ? textAreaField
                             : root.field.type === "number" ? numberField
                             : root.field.type === "menu" ? menuField : buttonField
        }
    }

    Component {
        id: switchField
        SettingsToggle {
            width: parent.width
            label: root.field.label || ""
            checked: root.field.value
            enabled: root.field.enabled
            onToggled: checked => root.bridge.setChecked(root.field.key, checked)
        }
    }
    Component {
        id: selectField
        InspectorSelect {
            id: select
            objectName: "settingsSelectControl"
            // As wide as the longest choice plus room for the arrow, so short lists get short dropdowns.
            readonly property real fitWidth: Math.max(140, Math.ceil(root.field.options.reduce(
                (widest, label) => Math.max(widest, optionMetrics.advanceWidth(String(label))), 0)) + 48)
            preferredWidth: Math.min(fitWidth, 360)
            FontMetrics {
                id: optionMetrics
                font.pixelSize: 12
            }
            selected: String(root.field.value)
            options: root.field.options.map((label, index) => ({ value: String(index), label: label }))
            enabled: root.field.enabled
            onChosen: value => root.bridge.setIndex(root.field.key, Number(value))
        }
    }
    Component {
        id: textField
        InspectorTextField {
            width: Math.min(parent.width, 520)
            accessibleName: root.field.label || root.field.placeholder || ""
            text: root.field.value
            placeholder: root.field.placeholder
            enabled: root.field.enabled
            echoMode: root.field.type === "password"
            onAccepted: value => {
                if (value !== root.field.value)
                    root.bridge.setText(root.field.key, value)
            }
        }
    }
    Component {
        id: textAreaField
        SettingsTextArea {
            width: parent.width
            text: root.field.value
            placeholder: root.field.placeholder
            preferredHeight: root.field.height
            enabled: root.field.enabled
            onEdited: value => root.bridge.setText(root.field.key, value)
        }
    }
    Component {
        id: numberField
        InspectorNumber {
            objectName: "settingsNumberControl"
            width: Math.min(parent.width, 200)
            accessibleName: root.field.label || ""
            suffix: root.field.suffix || ""
            value: root.field.value
            minimum: root.field.minimum
            maximum: root.field.maximum
            enabled: root.field.enabled
            onAccepted: value => root.bridge.setIndex(root.field.key, value)
        }
    }
    Component {
        id: menuField
        SettingsMenu {
            label: root.field.label
            key: root.field.key
            options: root.field.options
            enabled: root.field.enabled
            onChosen: (key, index) => root.bridge.triggerMenu(key, index)
        }
    }
    Component {
        id: buttonField
        InspectorButton {
            label: root.field.label
            iconName: root.field.icon || ""
            tip: root.field.label ? "" : root.field.tooltip || ""
            enabled: root.field.enabled
            onClicked: {
                const bridge = root.bridge
                const key = root.field.key
                // Taking focus ends an edit still in a text field, so the click sees what was typed.
                forceActiveFocus()
                bridge.click(key)
            }
        }
    }
}
