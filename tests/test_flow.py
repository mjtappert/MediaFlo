from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.

import json
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QSettings

from mediaflo import flow
from mediaflo.plugins import Plugin


def plugin(identifier, manifest_flow, receives=False):
    return Plugin(identifier.title(), Path(f"/plugins/{identifier}/Main.qml"), identifier, receives=receives,
                  flow=json.dumps(manifest_flow))


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.settings = QSettings(str(self.root / "test.ini"), QSettings.Format.IniFormat)

    def tearDown(self):
        self.folder.cleanup()

    def draw(self, plugins):
        graph = flow.Graph()
        graph.node("watch", 0, "Watch folders")
        graph.node("hand", 0, "Added by hand")
        graph.node("mediaflo", 2, "MediaFlo")
        by_id = {item.identifier: item for item in plugins}
        for item in plugins:
            identifier = f"plugin:{item.identifier}"
            graph.node(identifier, 1, item.name, kind="plugin")
            found = flow.plugin_flow(self.settings, item)
            for route in found["inputs"]:
                flow.add_route(graph, item, identifier, route, True, by_id, False, self.settings, set())
            for route in found["outputs"]:
                flow.add_route(graph, item, identifier, route, False, by_id, False, self.settings, set())
        flow.route_gaps(graph)
        return graph

    def test_is_turns_a_setting_into_whether_it_has_that_value(self):
        subtext = plugin("subtext", {"outputs": [
            {"id": "beside", "kind": "beside", "on": {"setting": "saveTo", "default": "folder", "is": "beside"}},
            {"id": "folder", "kind": "folder", "path": "~/Subs", "on": {"setting": "saveTo", "default": "folder", "is": "folder"}}]})
        routes = {route["id"]: route["on"] for route in flow.plugin_flow(self.settings, subtext)["outputs"]}
        self.assertEqual(routes, {"beside": False, "folder": True})
        self.settings.setValue("plugins/subtext/settings", {"saveTo": "beside"})
        routes = {route["id"]: route["on"] for route in flow.plugin_flow(self.settings, subtext)["outputs"]}
        self.assertEqual(routes, {"beside": True, "folder": False})

    def test_a_plugin_sending_to_the_plugin_its_setting_names_is_drawn_and_marked_when_it_wont_take_files(self):
        spindle = plugin("spindle", {"outputs": [{"id": "send", "kind": "plugin", "to": {"setting": "sendTo"},
                                                  "label": "sends rips", "on": {"setting": "sendTo"}}]})
        tme = plugin("tme", {}, receives=True)
        self.assertFalse([edge for edge in self.draw([spindle, tme]).edges if edge["to"] == "plugin:tme"])
        self.settings.setValue("plugins/spindle/settings", {"sendTo": "tme"})
        sent = [edge for edge in self.draw([spindle, tme]).edges if edge["to"] == "plugin:tme"]
        self.assertEqual([(edge["from"], edge["label"], edge["problem"]) for edge in sent],
                         [("plugin:spindle", "sends rips", "Tme isn't taking files")])
        self.settings.setValue("plugins/tme/accepts_files", True)
        self.assertEqual([edge["problem"] for edge in self.draw([spindle, tme]).edges if edge["to"] == "plugin:tme"], [""])

    def test_a_folder_automation_watches_is_an_arrow_to_watch_folders_not_a_tile_of_its_own(self):
        inbox = self.root / "Inbox"
        inbox.mkdir()
        self.settings.setValue("automation/folders", str(inbox))
        tme = plugin("tme", {"outputs": [{"id": "encodes", "kind": "folder", "label": "Encodes", "path": str(inbox), "auto": True}]})
        graph = self.draw([tme])
        self.assertIn(("plugin:tme", "watch", "Encodes"), [(edge["from"], edge["to"], edge["label"]) for edge in graph.edges])
        self.assertNotIn("plugin:tme:encodes", [node["id"] for node in graph.nodes])

    def test_a_plugins_card_lists_its_watch_folder_and_the_folders_its_flow_names_once_each(self):
        self.settings.setValue("plugins/subtext/settings", {"outputFolder": "/media/subs"})
        subtext = plugin("subtext", {"outputs": [
            {"id": "folder", "kind": "folder", "label": "Subtitles", "path": {"setting": "outputFolder", "default": "~/Subs"}},
            {"id": "again", "kind": "folder", "label": "Again", "path": "/media/subs"},
            {"id": "off", "kind": "folder", "label": "Off", "path": "/media/off", "on": False},
            {"id": "beside", "kind": "beside", "label": "Beside"}]})
        folders = flow.plugin_folders(flow.plugin_flow(self.settings, subtext), {"enabled": True, "folder": "/media/inbox"})
        self.assertEqual([(entry["path"], entry["note"]) for entry in folders],
                         [("/media/inbox", "Watch folder"), ("/media/subs", "Subtitles")])

    def test_simplify_leaves_out_what_is_turned_off_and_tiles_it_leaves_alone(self):
        graph = flow.Graph()
        graph.node("watch", 0, "Watch folders", off=True)
        graph.node("hand", 0, "Added by hand")
        graph.node("mediaflo", 2, "MediaFlo")
        graph.node("beside", 4, "Beside")
        graph.node("lonely", 4, "Lonely")
        graph.edge("watch", "mediaflo", "new videos", off=True)
        graph.edge("hand", "mediaflo", "by hand")
        graph.edge("mediaflo", "beside", "applied", off=True)
        self.assertEqual(flow.simplify(graph), 3)
        self.assertEqual([node["id"] for node in graph.nodes], ["hand", "mediaflo"])
        self.assertEqual([(edge["from"], edge["to"]) for edge in graph.edges], [("hand", "mediaflo")])

    def test_plugins_that_hand_files_on_sit_one_under_the_next_after_those_that_dont(self):
        self.settings.setValue("plugins/spindle/settings", {"sendTo": "tme"})
        subtext = plugin("subtext", {}, receives=True)
        matcher = plugin("matcher", {})
        spindle = plugin("spindle", {"outputs": [{"id": "send", "kind": "plugin", "to": {"setting": "sendTo"}}]})
        tme = plugin("tme", {"outputs": [{"id": "subtext", "kind": "plugin", "to": "subtext"}]}, receives=True)
        graph = self.draw([subtext, matcher, spindle, tme])
        lane = sorted((node for node in graph.nodes if node["lane"] == 1), key=lambda node: node["laneIndex"])
        self.assertEqual([node["id"] for node in lane], ["plugin:matcher", "plugin:spindle", "plugin:tme", "plugin:subtext"])


if __name__ == "__main__":
    unittest.main()
