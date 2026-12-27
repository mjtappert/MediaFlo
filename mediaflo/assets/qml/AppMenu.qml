import QtQuick
import QtQuick.Controls

// One of the app's menus, built from the entries Python's Menu gives (see menus.py). A submenu is filled when it
// opens, as a QMenu's aboutToShow fills it, and a menu rebuilds itself when its entries change while it is open.
Menu {
    id: menu
    property string menuId: ""
    property var entries: []
    property bool submenu: false
    // What takes entries dragged out of the menu to reorder them, such as the plugins in More plugins (Main.qml).
    property var dragHost: null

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
                    // Qt sets a submenu's entry to its submenu's enabled state, and the submenu, placed on that entry,
                    // takes the entry's: once anything disables the menu for a moment, such as the window being busy,
                    // each would keep the other disabled for good. So the entry is put back to what Python says.
                    const wanted = entry.enabled
                    holder.enabled = wanted
                    holder.enabledChanged.connect(() => {
                        if (wanted && !holder.enabled)
                            Qt.callLater(() => { if (holder.menu === menu) holder.enabled = true })
                    })
                    holder.leadWidth = lead
                    holder.checkWidth = checks
                    holder.iconName = entry.icon || ""
                    holder.logoLight = entry.logoLight || ""
                    holder.logoDark = entry.logoDark || ""
                }
            } else {
                addItem(itemComponent.createObject(null, {
                    entryId: entry.id, dragKey: entry.dragKey || "", text: entry.text, shortcutText: entry.shortcut, enabled: entry.enabled,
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
            id: item
            property string entryId: ""
            property string dragKey: ""
            onTriggered: menus.trigger(entryId)
            opacity: menu && menu.dragHost && dragKey !== "" && menu.dragHost.key === dragKey ? 0.4 : 1
            DragHandler {
                target: null
                enabled: item.dragKey !== "" && !!menu && !!menu.dragHost
                onActiveChanged: active ? menu.dragHost.begin(item.dragKey, item.text.split("\t")[0], item.iconName, menu)
                                        : menu.dragHost.finish()
                onCentroidChanged: if (active) menu.dragHost.update(item, centroid.position.x, centroid.position.y)
            }
        }
    }

    Component {
        id: separatorComponent
        MenuSeparator { }
    }
}
