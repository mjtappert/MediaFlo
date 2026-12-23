import QtQuick
import QtQuick.Controls

// One of the app's menus, built from the entries Python's Menu gives (see menus.py). A submenu is filled when it
// opens, as a QMenu's aboutToShow fills it, and a menu rebuilds itself when its entries change while it is open.
Menu {
    id: menu
    property string menuId: ""
    property var entries: []
    property bool submenu: false

    function clearEntries() {
        while (count > 0) {
            const submenu = menuAt(0)
            if (submenu) {
                takeMenu(0)
                submenu.destroy()
            } else {
                const item = takeItem(0)
                if (item) item.destroy()
            }
        }
    }

    function build() {
        clearEntries()
        // When any entry has art, every entry leaves room for it, so the text lines up.
        const lead = entries.some(entry => entry.icon || entry.logoLight) ? 22 : 0
        // With art, a check would cover it, so checks then get their own column before the art.
        const checks = lead > 0 && entries.some(entry => entry.checkable) ? 16 : 0
        for (let index = 0; index < entries.length; ++index) {
            const entry = entries[index]
            if (entry.kind === "separator") {
                addItem(separatorComponent.createObject(null))
            } else if (entry.kind === "menu") {
                const submenu = Qt.createComponent("AppMenu.qml").createObject(null, { menuId: entry.id, title: entry.text, submenu: true })
                addMenu(submenu)
                const holder = itemAt(count - 1)
                if (holder) {
                    holder.enabled = entry.enabled
                    holder.leadWidth = lead
                    holder.checkWidth = checks
                    holder.iconName = entry.icon || ""
                    holder.logoLight = entry.logoLight || ""
                    holder.logoDark = entry.logoDark || ""
                }
            } else {
                addItem(itemComponent.createObject(null, {
                    entryId: entry.id, text: entry.text, shortcutText: entry.shortcut, enabled: entry.enabled,
                    checkable: entry.checkable, checked: entry.checked, tip: entry.tip,
                    iconName: entry.icon || "", logoLight: entry.logoLight || "", logoDark: entry.logoDark || "", leadWidth: lead, checkWidth: checks
                }))
            }
        }
    }

    onEntriesChanged: build()
    Component.onCompleted: if (count === 0 && entries.length > 0) build()
    // A submenu is filled as it opens; the top menu was filled before it was opened.
    onAboutToShow: if (submenu) entries = menus.expand(menuId)
    onClosed: menus.closed(menuId)

    Connections {
        target: menus
        function onRefreshed(changedId, changed) {
            if (changedId === menu.menuId && menu.visible)
                menu.entries = changed
        }
        function onClosedAll() {
            if (!menu.submenu) menu.dismiss()
        }
    }

    Component {
        id: itemComponent
        MenuItem {
            property string entryId: ""
            onTriggered: menus.trigger(entryId)
        }
    }

    Component {
        id: separatorComponent
        MenuSeparator { }
    }
}
