from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import datetime
from io import StringIO
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from mediaflo import automation, cli


def make_video(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.1", "-c:v", "mpeg4", "-y", str(path)], check=True)


def age(path, seconds=3600):
    """Make a file look like it was last written `seconds` ago."""
    then = time.time() - seconds
    os.utime(path, (then, then))


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
class AutomationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.inbox = self.root / "Downloads"
        self.library = self.root / "Media"
        self.inbox.mkdir()
        self.library.mkdir()
        environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "config"), "XDG_DATA_HOME": str(self.root / "data")})
        environment.start()
        self.addCleanup(environment.stop)
        for patcher in (patch("mediaflo.appsettings.source_keys", return_value={"tmdb": "key", "tvmaze": ""}),
                        patch("mediaflo.core.TMDB.search", side_effect=self.search),
                        patch("mediaflo.core.TMDB.details", side_effect=lambda *args, **kwargs: ({"title": "Dune", "date": "2021-09-15"}, None)),
                        patch("mediaflo.core.TMDB.artwork_options", return_value=[]),
                        patch("mediaflo.core.TMDB.artwork", return_value=(None, "")),
                        patch("mediaflo.providers.TVMaze.search", return_value=[])):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.settings = QSettings(str(self.root / "settings.ini"), QSettings.Format.IniFormat)
        self.settings.setValue("output/directory", str(self.library))
        self.settings.setValue("output/collections", "Main\nKids")
        automation.save_options(self.settings, automation.Options(enabled=True, folders=(str(self.inbox),), movie_collection="Kids"))

    @staticmethod
    def search(kind, query, *args, **kwargs):
        # Dune is found under its own title; anything else only finds a film with a different one.
        if "dune" in query.lower():
            return [{"id": 1, "title": "Dune", "release_date": "2021-09-15"}]
        return [{"id": 2, "title": "Something Else Entirely", "release_date": "1999-01-01"}]

    def run_pass(self, **options):
        return automation.run_pass(self.settings, memory=automation.Memory(self.root / "automation.json"), **options)

    def test_a_confident_match_is_tagged_and_moved_into_the_default_folders_and_its_collection_as_one_undo(self):
        video = self.inbox / "Dune.2021.1080p.mp4"
        make_video(video)
        age(video)
        result = self.run_pass()
        target = self.library / "Movies" / "Kids" / "Dune (2021)" / "Dune (2021).mp4"
        self.assertEqual([(old, new) for old, new, _ in result.applied], [(video, target)])
        self.assertTrue(target.is_file())
        self.assertFalse(video.exists())
        self.assertEqual([batch["description"] for batch in cli.history(self.settings).batches()], ["Automatically applied 1 file"])
        self.assertIn("applied 1 file", result.summary())

    def test_a_movie_already_in_the_library_has_its_new_copy_put_in_its_folder(self):
        shelf = self.library / "Films" / "Sci-Fi" / "Dune (2021)"
        shelf.mkdir(parents=True)
        (shelf / "Dune.2021.Extended.mkv").write_bytes(b"")
        video = self.inbox / "Dune.2021.1080p.mp4"
        make_video(video)
        age(video)
        from mediaflo import library

        library.refresh(self.library)
        result = self.run_pass()
        self.assertEqual([new for _, new, _ in result.applied], [shelf / "Dune (2021).mp4"])

    def test_a_movie_already_in_a_collection_stays_in_it_rather_than_the_default_one(self):
        shelf = self.library / "Movies" / "Main" / "Dune (2021)"
        shelf.mkdir(parents=True)
        (shelf / "Dune.2021.Extended.mkv").write_bytes(b"")
        video = self.inbox / "Dune.2021.1080p.mp4"
        make_video(video)
        age(video)
        from mediaflo import library

        library.refresh(self.library)
        result = self.run_pass()  # The default collection for movies is Kids.
        self.assertEqual([new for _, new, _ in result.applied], [shelf / "Dune (2021).mp4"])

    def test_a_subtitle_on_its_own_is_put_beside_its_movie_in_the_library(self):
        shelf = self.library / "Movies" / "Main" / "Dune (2021)"
        make_video(shelf / "Dune (2021).mp4")
        from mediaflo import library

        library.refresh(self.library)
        subtitle = self.inbox / "Subtext" / "Dune (2021).en.cc.srt"
        subtitle.parent.mkdir()
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nThe spice must flow.\n\n", encoding="utf-8")
        age(subtitle)
        result = self.run_pass()
        self.assertEqual([(old, new) for old, new, _ in result.applied], [(subtitle, shelf / "Dune (2021).en.cc.srt")])
        self.assertTrue((shelf / "Dune (2021).en.cc.srt").is_file())
        self.assertFalse(subtitle.exists())

    def test_a_subtitle_beside_its_video_still_goes_with_the_video(self):
        video = self.inbox / "Dune.2021.1080p.mp4"
        make_video(video)
        subtitle = self.inbox / "Dune.2021.1080p.en.srt"
        subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nThe spice must flow.\n\n", encoding="utf-8")
        age(video)
        age(subtitle)
        result = self.run_pass()
        target = self.library / "Movies" / "Kids" / "Dune (2021)"
        self.assertEqual([new for _, new, _ in result.applied], [target / "Dune (2021).mp4"])
        self.assertTrue((target / "Dune (2021).en.srt").is_file())

    def test_the_labels_chosen_for_movies_go_in_their_names(self):
        automation.save_options(self.settings, automation.Options(enabled=True, folders=(str(self.inbox),), movie_labels=("Director's Cut",),
                                                                  tv_labels=("Never used",)))
        video = self.inbox / "Dune.2021.1080p.mp4"
        make_video(video)
        age(video)
        result = self.run_pass()
        self.assertEqual([new.name for _, new, _ in result.applied], ["Dune (2021).Director's Cut.mp4"])

    def test_a_window_started_without_a_console_still_applies_files(self):
        # Started from a shortcut on Windows, MediaFlo has no stdin or stdout at all.
        video = self.inbox / "Dune.2021.1080p.mp4"
        make_video(video)
        age(video)
        with patch("sys.stdin", None), patch("sys.stdout", None):
            result = self.run_pass()
        self.assertEqual(len(result.applied), 1)

    def test_each_file_is_reported_as_it_moves_through_the_look(self):
        dune, mystery, fresh = self.inbox / "Dune.2021.1080p.mp4", self.inbox / "Mystery.Film.2003.mp4", self.inbox / "Fresh.Film.2024.mp4"
        for video in (dune, mystery, fresh):
            make_video(video)
        age(dune)
        age(mystery)
        reports = []
        self.run_pass(report=lambda path, state, why="": reports.append((path.name, state, why)))
        self.assertEqual([state for name, state, _ in reports if name == dune.name], ["queued", "matching", "queued", "applying", "applied"])
        self.assertEqual([state for name, state, _ in reports if name == mystery.name], ["queued", "matching", "left"])
        self.assertEqual([state for name, state, _ in reports if name == fresh.name], ["settling"])
        self.assertTrue(reports[-1][2].endswith("Dune (2021).mp4"))

    def test_files_passed_over_are_reported_with_why(self):
        listed, mystery, fresh, ahead = (self.inbox / name for name in ("Dune.2021.mp4", "Mystery.Film.2003.mp4", "Fresh.Film.2024.mp4", "Ahead.Film.2020.mp4"))
        for video in (listed, mystery, fresh, ahead):
            make_video(video)
        age(listed)
        age(mystery)
        # Two hours ahead, as from a network drive whose clock is off: not a file being written, so it is not waited for.
        age(ahead, -7200)
        first = self.run_pass(skip=[listed])
        self.assertEqual(sorted(path.name for path, _ in first.left), [ahead.name, mystery.name])
        reports = []
        result = self.run_pass(skip=[listed], report=lambda path, state, why="": reports.append((path.name, state, why)))
        states = {name: (state, why) for name, state, why in reports}
        self.assertEqual(states[listed.name][0], "listed")
        self.assertEqual(states[fresh.name][0], "settling")
        self.assertEqual(states[mystery.name][0], "set_aside")
        self.assertRegex(states[mystery.name][1], r"^Set aside at \d\d:\d\d: skipped, the top result \(Something Else Entirely\) scored \d+, below 75\.$")
        self.assertEqual((result.waiting, result.set_aside, result.listed), (1, 2, 1))
        self.assertEqual(result.summary(), "Automation: 1 still being written, 2 set aside earlier, 1 in your list.")

    def test_a_file_still_being_written_waits_for_a_later_look(self):
        video = self.inbox / "Dune.2021.mp4"
        make_video(video)
        result = self.run_pass()
        self.assertEqual((result.applied, result.waiting), ([], 1))
        self.assertTrue(video.exists())

    def test_try_now_skips_wait_for_only_one_file_and_does_not_override_the_queue(self):
        video = self.inbox / "Dune.2021.mp4"
        other = self.inbox / "Fresh.Film.2024.mp4"
        for path in (video, other):
            make_video(path)
        skipped = self.run_pass(skip=[video], bypass_settle=video)
        self.assertEqual((skipped.listed, skipped.waiting, skipped.applied), (1, 1, []))
        result = self.run_pass(bypass_settle=video)
        self.assertEqual([path for path, _, _ in result.applied], [video])
        self.assertEqual(result.waiting, 1)
        self.assertTrue(other.exists())
        self.assertEqual(self.run_pass().waiting, 1)

    def test_a_file_it_is_not_sure_of_is_left_and_only_looked_at_again_once_it_changes(self):
        video = self.inbox / "Mystery.Film.2003.mp4"
        make_video(video)
        age(video)
        first = self.run_pass()
        self.assertEqual([path for path, _ in first.left], [video])
        self.assertTrue(video.exists())
        self.assertEqual(self.run_pass().left, [])
        age(video, 1800)
        self.assertEqual([path for path, _ in self.run_pass().left], [video])

    def test_files_in_the_list_and_files_already_in_the_library_are_not_touched(self):
        listed = self.inbox / "Dune.2021.mp4"
        make_video(listed)
        age(listed)
        self.assertEqual(self.run_pass(skip=[listed]).applied, [])
        shelved = self.library / "Movies" / "Main" / "Dune (2021)" / "Dune.2021.mp4"
        make_video(shelved)
        age(shelved)
        automation.save_options(self.settings, automation.Options(enabled=True, folders=(str(self.root),)))
        result = self.run_pass(skip=[listed])
        self.assertEqual(result.applied, [])
        self.assertTrue(shelved.exists())

    def test_a_watched_folder_inside_the_library_is_still_looked_through(self):
        inbox = self.library / "Inbox"
        video = inbox / "Dune.2021.mp4"
        make_video(video)
        age(video)
        automation.save_options(self.settings, automation.Options(enabled=True, folders=(str(inbox),)))
        result = self.run_pass()
        self.assertEqual([new for _, new, _ in result.applied], [self.library / "Movies" / "Main" / "Dune (2021)" / "Dune (2021).mp4"])

    def test_nothing_happens_without_a_save_location(self):
        video = self.inbox / "Dune.2021.mp4"
        make_video(video)
        age(video)
        self.settings.setValue("output/directory", "")
        result = self.run_pass()
        self.assertIn("save location", result.problem)
        self.assertTrue(video.exists())

    def test_a_missing_save_location_stops_the_look_without_setting_files_aside(self):
        video = self.inbox / "Dune.2021.mp4"
        make_video(video)
        age(video)
        self.library.rmdir()
        result = self.run_pass()
        self.assertIn("waiting for the save location", result.problem)
        self.library.mkdir()
        self.assertEqual(len(self.run_pass().applied), 1)

    def test_automation_waits_while_the_save_locations_share_is_not_mounted(self):
        video = self.inbox / "Dune.2021.mp4"
        make_video(video)
        age(video)
        with patch("mediaflo.core.fstab_mount_points", return_value={str(self.library)}):
            result = self.run_pass()
        self.assertIn("not connected", result.problem)
        self.assertTrue(video.exists())
        self.assertEqual(len(self.run_pass().applied), 1)

    def test_a_file_set_aside_is_looked_at_again_a_day_later(self):
        video = self.inbox / "Mystery.Film.2003.mp4"
        make_video(video)
        age(video)
        memory = automation.Memory(self.root / "automation.json")
        automation.run_pass(self.settings, memory=memory)
        self.assertTrue(memory.unchanged(video))
        self.assertFalse(memory.unchanged(video, now=time.time() + automation.REMEMBER_FOR + 60))

    def test_the_command_line_watches_once(self):
        video = self.inbox / "Dune.2021.mp4"
        make_video(video)
        age(video)
        output = StringIO()
        with patch("mediaflo.appsettings.open_settings", return_value=self.settings), patch("sys.stdout", output):
            code = cli.main(["watch", "--once", str(self.inbox)])
        self.assertEqual(code, 0, output.getvalue())
        self.assertIn("applied 1 file", output.getvalue())
        self.assertTrue((self.library / "Movies" / "Kids" / "Dune (2021)" / "Dune (2021).mp4").is_file())


    def choose(self, **options):
        automation.save_options(self.settings, automation.Options(enabled=True, folders=(str(self.inbox),), **options))

    def test_a_dry_run_applies_nothing_and_leaves_the_memory_as_it_was(self):
        dune, mystery, fresh = self.inbox / "Dune.2021.1080p.mp4", self.inbox / "Mystery.Film.2003.mp4", self.inbox / "Fresh.Film.2024.mp4"
        for video in (dune, mystery, fresh):
            make_video(video)
        age(dune)
        age(mystery)
        memory_file = self.root / "automation.json"
        reports = []
        result = self.run_pass(dry_run=True, report=lambda path, state, why="": reports.append((path.name, state)))
        self.assertTrue(result.dry_run)
        self.assertEqual((result.applied, result.left, result.failed), ([], [], []))
        self.assertTrue(dune.exists() and mystery.exists() and fresh.exists())
        self.assertEqual(list(self.library.iterdir()), [])
        self.assertEqual(cli.history(self.settings).batches(), [])
        self.assertFalse(memory_file.exists())
        self.assertIn((dune.name, "would_apply"), reports)
        self.assertIn((mystery.name, "would_leave"), reports)
        self.assertIn((fresh.name, "would_skip"), reports)
        # A real pass afterwards still handles the same files.
        real = self.run_pass()
        self.assertEqual([old for old, _, _ in real.applied], [dune])
        self.assertEqual([path for path, _ in real.left], [mystery])

    def test_a_dry_run_says_what_would_happen_and_why(self):
        listed, mystery, fresh, dune = (self.inbox / name for name in ("Dune.2020.mp4", "Mystery.Film.2003.mp4", "Fresh.Film.2024.mp4", "Dune.2021.mp4"))
        for video in (listed, mystery, fresh, dune):
            make_video(video)
        for video in (listed, mystery, dune):
            age(video)
        self.run_pass()  # Sets the mystery film aside, and the one that is not sure either.
        again = self.run_pass(dry_run=True, skip=[listed])
        outcomes = {entry.path.name: entry for entry in again.preview}
        self.assertEqual(outcomes[fresh.name].outcome, "skip")
        self.assertIn("still changing within the Wait time", outcomes[fresh.name].why)
        self.assertEqual(outcomes[mystery.name].outcome, "skip")
        self.assertIn("already handled", outcomes[mystery.name].why)
        self.assertEqual(outcomes[listed.name].outcome, "skip")
        self.assertEqual(again.counts(), {"apply": 0, "leave": 0, "skip": 3})
        self.assertEqual(again.summary(), "Automation: would apply 0 files, would leave 0 for you to check, would skip 3. Nothing was changed.")

    def test_a_dry_run_gives_the_match_score_and_reason_for_a_file_left_for_you(self):
        low = self.inbox / "Dune.2019.mp4"
        make_video(low)
        age(low)
        entry = self.run_pass(dry_run=True).preview[0]
        self.assertEqual((entry.outcome, entry.match, entry.score), ("leave", "Dune (2021)", 55))
        self.assertIn("scored 55, below 75", entry.why)
        self.assertIn("Would leave for you to check | " + str(low) + " | Dune (2021), score 55", self.run_pass(dry_run=True).report_text())

    def test_a_dry_run_says_when_a_kind_is_turned_off_or_nothing_matched(self):
        video = self.inbox / "Dune.2021.mp4"
        make_video(video)
        age(video)
        self.choose(movies=False)
        entry = self.run_pass(dry_run=True).preview[0]
        self.assertEqual(entry.outcome, "skip")
        self.assertIn("Movies are turned off", entry.why)
        self.assertTrue(video.exists())
        self.assertIn("Would skip", self.run_pass(dry_run=True).report_text())
        self.choose(movies=True)
        with patch("mediaflo.core.TMDB.search", return_value=[]):
            entry = self.run_pass(dry_run=True).preview[0]
        self.assertEqual((entry.outcome, entry.match), ("skip", ""))
        self.assertIn("no match found", entry.why)

    def test_a_dry_run_reports_a_missing_save_location_as_a_pass_does(self):
        self.settings.setValue("output/directory", "")
        result = self.run_pass(dry_run=True)
        self.assertEqual(result.preview, [])
        self.assertIn("save location", result.summary())

    def test_a_report_only_pass_changes_nothing_and_says_what_it_would_do(self):
        dune = self.inbox / "Dune.2021.mp4"
        make_video(dune)
        age(dune)
        self.choose(report_only=True)
        self.assertTrue(automation.options(self.settings).report_only)
        reports = []
        result = self.run_pass(report=lambda path, state, why="": reports.append((state, why)))
        self.assertEqual(result.applied, [])
        self.assertTrue(dune.exists())
        self.assertIn(("would_apply", "Dune (2021)"), reports)
        self.assertEqual(result.counts()["apply"], 1)
        self.assertFalse((self.root / "automation.json").exists())
        self.choose(report_only=False)
        self.assertEqual(len(self.run_pass().applied), 1)

    def test_a_title_with_its_own_floor_uses_it_instead_of_the_minimum(self):
        low = self.inbox / "Dune.2019.mp4"
        make_video(low)
        age(low)
        # 55 is below the usual 75, but this title may be applied from 50.
        self.choose(floors=("dune = 50",))
        entry = self.run_pass(dry_run=True).preview[0]
        self.assertEqual((entry.outcome, entry.score), ("apply", 55))
        self.assertIn("set for this title", entry.why)
        # A floor higher than the minimum holds back a match that would otherwise go through.
        self.choose(min_score=50, floors=("Dune (2021) = 60",))
        entry = self.run_pass(dry_run=True).preview[0]
        self.assertEqual(entry.outcome, "leave")
        self.assertIn("below the 60 set for Dune", entry.why)
        # A floor for another year, or another title, does not count.
        self.choose(min_score=50, floors=("Dune (1984) = 60", "Arrival = 99"))
        self.assertEqual(self.run_pass(dry_run=True).preview[0].outcome, "apply")

    def test_floors_decide_real_passes_too(self):
        low = self.inbox / "Dune.2019.mp4"
        make_video(low)
        age(low)
        self.choose(min_score=50, floors=("Dune = 60",))
        result = self.run_pass()
        self.assertEqual(result.applied, [])
        self.assertIn("below the 60 set for Dune", result.left[0][1])
        self.assertTrue(low.exists())
        age(low, 1800)
        self.choose(min_score=75, floors=("Dune = 50",))
        self.assertEqual(len(self.run_pass().applied), 1)

    def test_floors_are_read_checked_and_kept(self):
        self.assertEqual(automation.parse_floor("Dune (2021) = 90"), ("Dune", "2021", 90))
        self.assertEqual(automation.parse_floor("The Office = 80%"), ("The Office", "", 80))
        for line in ("Dune", "Dune = high", "Dune = 101", "= 90"):
            with self.assertRaises(ValueError, msg=line):
                automation.parse_floor(line)
        self.assertEqual(automation.floor_problem(["Dune = 90"]), "")
        self.assertIn("Dune = x", automation.floor_problem(["Dune = 90", "Dune = x"]))
        floors = ("Dune = 70", "Dune (2021) = 90")
        self.assertEqual(automation.floor_for(floors, "DUNE", "2021"), 90)
        self.assertEqual(automation.floor_for(floors, "dune", "1984"), 70)
        self.assertIsNone(automation.floor_for(floors, "Arrival", "2016"))
        self.choose(report_only=True, floors=("Dune = 90",))
        chosen = automation.options(self.settings)
        self.assertEqual((chosen.report_only, chosen.floors), (True, ("Dune = 90",)))
        self.assertEqual(automation.options(QSettings(str(self.root / "other.ini"), QSettings.Format.IniFormat)).floors, ())

    def test_nothing_changes_for_those_who_set_neither(self):
        dune = self.inbox / "Dune.2021.1080p.mp4"
        make_video(dune)
        age(dune)
        self.assertEqual(len(self.run_pass().applied), 1)


class AutomationSettingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_automation_is_off_until_turned_on_and_its_choices_are_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
            self.assertFalse(automation.options(settings).enabled)
            chosen = automation.Options(enabled=True, folders=("/media/in", "/media/more"), interval=30, settle=2, min_score=90,
                                        movies=False, tv=True, movie_collection="Main", tv_collection="Kids", list_left=False,
                                        movie_labels=("{quality}", "{plex_id}"), tv_labels=("[{codec}]",))
            automation.save_options(settings, chosen)
            self.assertEqual(automation.options(settings), chosen)

    def test_the_old_similar_titles_switch_becomes_a_score(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
            self.assertEqual(automation.options(settings).min_score, 75)
            settings.setValue("automation/similar_titles", True)
            self.assertEqual(automation.options(settings).min_score, 60)
            automation.save_options(settings, automation.options(settings))
            self.assertFalse(settings.contains("automation/similar_titles"))
            self.assertEqual(automation.options(settings).min_score, 60)

    def test_a_watched_folder_can_be_typed_with_a_tilde(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
            settings.setValue("automation/folders", "~/Downloads")
            self.assertEqual(automation.options(settings).folders, (str(Path.home() / "Downloads"),))

    def test_the_settings_tab_reads_and_returns_the_choices(self):
        from mediaflo import appsettings
        from mediaflo.dialogs import SettingsDialog

        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
            settings.setValue("output/collections", "Main\nKids")
            chosen = automation.Options(enabled=True, folders=("/media/in",), interval=20, tv_collection="Kids")
            automation.save_options(settings, chosen)
            dialog = SettingsDialog(settings, "system", appsettings.subtitle_options(settings))
            self.assertEqual(dialog.automation_options(), chosen)
            dialog.automation_enabled.setChecked(False)
            self.assertFalse(dialog.automation_options().enabled)

    def test_the_settings_tab_returns_report_only_and_the_title_floors(self):
        from mediaflo import appsettings
        from mediaflo.dialogs import SettingsDialog

        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
            automation.save_options(settings, automation.Options(report_only=True, floors=("Dune = 90",)))
            dialog = SettingsDialog(settings, "system", appsettings.subtitle_options(settings))
            self.assertTrue(dialog.automation_report_only.isChecked())
            self.assertEqual(dialog.automation_floors.toPlainText(), "Dune = 90")
            dialog.automation_floors.setPlainText("Dune = 90\n\n Arrival (2016) = 70 ")
            self.assertEqual(dialog.automation_options().floors, ("Dune = 90", "Arrival (2016) = 70"))
            dialog.automation_floors.setPlainText("Dune = lots")
            with patch("mediaflo.dialogs.QMessageBox.warning") as warning:
                dialog.accept()
            self.assertIn("Dune = lots", warning.call_args.args[2])
            self.assertNotEqual(dialog.result(), dialog.DialogCode.Accepted)

    def test_the_preview_window_lists_each_file_and_copies_the_report(self):
        from PySide6.QtGui import QGuiApplication

        from mediaflo.dialogs import AutomationPreviewDialog

        result = automation.PassResult(dry_run=True, preview=[
            automation.PreviewEntry(Path("/in/Dune.2021.mp4"), "apply", "Dune (2021)", 100),
            automation.PreviewEntry(Path("/in/Odd.mp4"), "leave", "Odd (1999)", 40, "its top match scored 40, below the 75 set in Settings"),
            automation.PreviewEntry(Path("/in/New.mp4"), "skip", "", None, "still changing within the Wait time. Looked at after 14:00")])
        dialog = AutomationPreviewDialog(result)
        self.assertEqual([row["result"] for row in dialog.model.rows], ["Would apply", "Would leave for you to check", "Would skip"])
        self.assertEqual(dialog.model.rows[1]["score"], "40")
        dialog.copy_report()
        text = QGuiApplication.clipboard().text()
        self.assertTrue(text.startswith("Automation: would apply 1 file, would leave 1 for you to check, would skip 1. Nothing was changed."))
        self.assertIn("Would skip | /in/New.mp4 | still changing", text)
        dialog.deleteLater()

    def test_a_look_that_only_reports_is_listed_with_would_words(self):
        from mediaflo.automation_activity import STATES, ActivityLog

        log = ActivityLog()
        look = log.start()
        log.report(look, {"path": "/in/Dune.mp4", "state": "would_apply", "why": "Dune (2021)"})
        log.finish(look, automation.PassResult(dry_run=True, preview=[automation.PreviewEntry(Path("/in/Dune.mp4"), "apply", "Dune (2021)", 100)]))
        self.assertEqual((look.level, STATES["would_apply"][1]), ("ready", "Would apply"))
        self.assertIn("would apply 1 file", look.summary)
        # The same report next time replaces it instead of piling up.
        again = log.start()
        log.report(again, {"path": "/in/Dune.mp4", "state": "would_apply", "why": "Dune (2021)"})
        log.finish(again, automation.PassResult(dry_run=True, preview=[automation.PreviewEntry(Path("/in/Dune.mp4"), "apply", "Dune (2021)", 100)]))
        self.assertEqual(len(log.looks), 1)

    def test_the_library_can_be_read_again_from_settings(self):
        from mediaflo import appsettings
        from mediaflo.dialogs import SettingsDialog

        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
            show = Path(folder) / "Media" / "TV" / "Bluey (2018)" / "Season 01"
            show.mkdir(parents=True)
            (show / "Bluey - S01E01.mkv").write_bytes(b"")
            settings.setValue("output/directory", str(Path(folder) / "Media"))
            dialog = SettingsDialog(settings, "system", appsettings.subtitle_options(settings))
            dialog.reread_library()
            self.assertEqual(dialog.reread_button.text(), "Stop reading")
            from PySide6.QtCore import QThreadPool

            QThreadPool.globalInstance().waitForDone(10_000)
            for _ in range(50):
                QApplication.processEvents()
                if dialog.library_worker is None:
                    break
            self.assertIn("1 show and 0 movies", dialog.library_status.text())
            self.assertEqual(dialog.reread_button.text(), "Read the library again")

    def test_turning_automation_on_keeps_mediaflo_in_the_tray_too(self):
        from mediaflo import appsettings
        from mediaflo.dialogs import SettingsDialog

        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=True):
            settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
            dialog = SettingsDialog(settings, "system", appsettings.subtitle_options(settings))
            self.assertFalse(dialog.keep_in_tray.isChecked())
            dialog.automation_enabled.setChecked(True)
            self.assertTrue(dialog.keep_in_tray.isChecked())
            dialog.keep_in_tray.setChecked(False)
            self.assertTrue(dialog.automation_enabled.isChecked())

    def test_the_window_only_looks_when_automation_is_on_and_it_is_the_real_app(self):
        from mediaflo.ui import MainWindow

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_CONFIG_HOME": folder, "XDG_DATA_HOME": folder}):
            window = MainWindow()
            self.addCleanup(window.close)
            window.settings.setValue("automation/enabled", True)
            window.schedule_automation()
            self.assertFalse(window.automation_timer.isActive())
            window.automate = True
            window.schedule_automation()
            self.assertTrue(window.automation_timer.isActive())
            window.settings.setValue("automation/enabled", False)
            window.schedule_automation()
            self.assertFalse(window.automation_timer.isActive())
            self.assertFalse(window.automation_action.isEnabled())

    def make_window(self, folder):
        from mediaflo.ui import MainWindow

        environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": folder, "XDG_DATA_HOME": folder})
        environment.start()
        self.addCleanup(environment.stop)
        settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
        with patch("mediaflo.ui.QSettings", return_value=settings):
            window = MainWindow(automate=True)
        window.automation_timer.stop()
        self.addCleanup(lambda: (setattr(window, "quitting", True), window.close(), QApplication.instance().setQuitOnLastWindowClosed(True)))
        return window

    def test_keeping_mediaflo_in_the_tray_works_with_or_without_automation(self):
        from mediaflo import tray

        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=True):
            window = self.make_window(folder)
            self.assertIsNone(window.tray)
            window.settings.setValue(tray.SETTING, True)
            window.schedule_automation()
            self.assertIsNotNone(window.tray)
            self.assertFalse(window.tray.run_action.isEnabled())
            window.settings.setValue("automation/enabled", True)
            window.schedule_automation()
            self.assertTrue(window.tray.run_action.isEnabled())
            self.assertFalse(QApplication.instance().quitOnLastWindowClosed())
            window.show()
            with patch.object(window.tray, "notify") as notify:
                self.assertFalse(window.close())
                self.assertFalse(window.isVisible())
                notify.assert_called_once()
                window.close()
                notify.assert_called_once()  # Said only the first time.
            window.tray.show_window()
            self.assertTrue(window.isVisible())
            window.tray.pause_action.setChecked(True)
            self.assertFalse(window.automation_timer.isActive())
            window.tray.pause_action.setChecked(False)
            self.assertTrue(window.automation_timer.isActive())
            with patch.object(QApplication.instance(), "quit") as quit_app:
                window.quit_from_tray()
            quit_app.assert_called_once()
            window.settings.setValue(tray.SETTING, False)
            window.schedule_automation()
            self.assertIsNone(window.tray)
            self.assertTrue(QApplication.instance().quitOnLastWindowClosed())

    def test_the_tray_menu_opens_each_configured_plugin(self):
        import json
        from mediaflo import tray

        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=True):
            plugin = Path(folder) / "plugin"
            plugin.mkdir()
            (plugin / "Example.qml").write_text("import QtQuick\nItem {}\n", encoding="utf-8")
            (plugin / "plugin.json").write_text(json.dumps(dict(api=1, id="example", name="Example", entry="Example.qml",
                                                                icon="video")), encoding="utf-8")
            window = self.make_window(folder)
            window.settings.setValue(tray.SETTING, True)
            window.schedule_automation()
            self.assertEqual(window.tray.plugin_actions, [])
            self.assertFalse(window.tray.plugins_separator.isVisible())
            window.settings.setValue("plugins/enabled", True)
            window.settings.setValue("plugins/folder", str(plugin))
            window.load_configured_plugin()
            [action] = window.tray.plugin_actions
            self.assertEqual(action.text(), "Open Example")
            self.assertTrue(all(not item.icon().isNull() for item in window.tray.menu.actions() if not item.isSeparator()))
            # The desktop draws the tray menu in the system's colors, so a dark system gets light icons even with
            # MediaFlo set to light.
            from PySide6.QtCore import Qt
            from PySide6.QtGui import QGuiApplication
            for scheme, light in ((Qt.ColorScheme.Dark, True), (Qt.ColorScheme.Light, False)):
                with patch.object(type(QGuiApplication.styleHints()), "colorScheme", return_value=scheme), \
                        patch("mediaflo.tray.sys.platform", "linux"):
                    window.tray.recolor()
                image = action.icon().pixmap(16, 16).toImage()
                inked = [image.pixelColor(x, y) for x in range(16) for y in range(16) if image.pixelColor(x, y).alpha() > 200]
                self.assertTrue(inked)
                self.assertEqual(all(color.lightness() > 128 for color in inked), light)
            actions = window.tray.menu.actions()
            self.assertLess(actions.index(action), actions.index(window.tray.quit_separator))
            self.assertTrue(window.tray.plugins_separator.isVisible())
            window.hide()
            action.trigger()
            self.assertIn(plugin.resolve(), window.plugin_dialogs)
            self.assertTrue(window.plugin_dialogs[plugin.resolve()].isVisible())
            window.plugin_dialogs[plugin.resolve()].reject()
            window.settings.setValue("plugins/enabled", False)
            window.load_configured_plugin()
            self.assertEqual(window.tray.plugin_actions, [])

    def test_only_one_mediaflo_runs_automation_and_has_the_tray_icon(self):
        from mediaflo import tray

        from mediaflo import appsettings

        # The window and mediaflo-cli share one app name, and so one lock, as they do outside the tests.
        appsettings.identify_app()
        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=True):
            first = self.make_window(folder)
            first.settings.setValue(tray.SETTING, True)
            first.settings.setValue("automation/enabled", True)
            first.schedule_automation()
            second = self.make_window(folder)
            second.schedule_automation()
            self.assertIsNotNone(first.tray)
            self.assertIn("Automation on", first.tray.icon.toolTip())
            self.assertIsNone(second.tray)
            self.assertFalse(second.automation_timer.isActive())
            self.assertFalse(second.automation_action.isEnabled())
            output = StringIO()
            with patch("sys.stdout", output), patch("sys.stderr", output):
                self.assertEqual(cli.main(["watch", "--once", folder]), 2)
            self.assertIn("already running", output.getvalue())
            first.quitting = True
            first.close()
            second.schedule_automation()
            self.assertIsNotNone(second.tray)
            self.assertTrue(second.automation_timer.isActive())

    def test_the_status_bar_and_activity_window_show_what_automation_is_doing(self):
        from PySide6.QtQuick import QQuickItem
        from PySide6.QtQuickWidgets import QQuickWidget

        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=False):
            window = self.make_window(folder)
            video, target = Path(folder) / "Downloads" / "Dune.mp4", Path(folder) / "Media" / "Dune.mp4"
            window.settings.setValue("automation/enabled", True)
            window.schedule_automation()
            window.footer_view.bridge.sync()
            self.assertTrue(window.footer_view.bridge.state["automation"]["visible"])
            self.assertIn("next look", window.automation_button.text())
            look = window.automation_log.start(manual=True)
            window.automation_log.report(look, {"path": str(video), "state": "applying"})
            self.assertEqual(window.automation_button.text(), "Automation: 0 of 1")
            window.show_automation_activity()
            dialog = window.activity_dialog
            self.addCleanup(dialog.close)
            self.assertEqual(dialog.view.status(), QQuickWidget.Status.Ready)
            run_button = dialog.view.root.findChild(QQuickItem, "automationRun")
            row = dialog.model.rows[1]
            self.assertEqual((row["label"], row["status"]), ("Dune.mp4", "Applying"))
            self.assertFalse(run_button.isEnabled())
            window.automation_log.report(look, {"path": str(video), "state": "applied", "why": str(target)})
            window.automation_done(automation.PassResult(applied=[(video, target, [])]), True, look)
            self.assertIn("applied 1 file", dialog.model.rows[0]["label"])
            self.assertEqual(dialog.model.rows[1]["status"], "Applied")
            self.assertIn("next look", window.automation_button.text())
            self.assertTrue(run_button.isEnabled())
            running = window.automation_log.start()
            self.assertTrue(dialog.state["canClear"])
            dialog.clearHistory()
            self.assertEqual(window.automation_log.looks, [running])
            self.assertFalse(dialog.state["canClear"])
            self.assertIs(window.automation_log.last, look)  # Still said as the last look.
            window.automation_log.finish(running, automation.PassResult())
            dialog.togglePause()
            self.assertTrue(window.automation_paused)
            self.assertEqual(window.automation_button.text(), "Automation paused")
            self.assertEqual(dialog.state["pause"], "Resume automation")

    def test_activity_try_now_confirms_the_file_and_rejects_outdated_status(self):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtQuick import QQuickItem
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox

        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=False):
            window = self.make_window(folder)
            window.settings.setValue("automation/enabled", True)
            window.schedule_automation()
            video = Path(folder) / "Dune.mp4"
            look = window.automation_log.start()
            window.automation_log.report(look, {"path": str(video), "state": "settling"})
            window.automation_log.finish(look, automation.PassResult(waiting=1))
            window.show_automation_activity()
            dialog = window.activity_dialog
            self.addCleanup(dialog.close)
            history = dialog.view.root.findChild(QQuickItem, "automationActivity")
            QTest.qWait(50)
            self.assertTrue(dialog.model.rows[1]["canOverride"])

            def find(item):
                if item.objectName() == "automationTryNow" and item.isVisible():
                    return item
                for child in item.childItems():
                    if button := find(child):
                        return button
                return None

            button = find(history)
            self.assertIsNotNone(button)
            center = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
            with patch.object(window, "run_automation") as run, patch.object(QMessageBox, "question") as confirm:
                confirm.return_value = QMessageBox.StandardButton.Cancel
                QTest.mouseClick(dialog.view, Qt.MouseButton.LeftButton, pos=center)
                confirm.assert_called_once()
                run.assert_not_called()
                confirm.return_value = QMessageBox.StandardButton.Yes
                QTest.mouseClick(dialog.view, Qt.MouseButton.LeftButton, pos=center)
                run.assert_called_once_with(manual=True, bypass_settle=video)
            newer = window.automation_log.start()
            window.automation_log.report(newer, {"path": str(video), "state": "listed"})
            window.automation_log.finish(newer, automation.PassResult(listed=1))
            dialog.toggleLook(str(id(look)))
            self.assertFalse(any(row["canOverride"] for row in dialog.model.rows))

    def test_taskbar_tracks_active_work_and_clears_after_the_last_task(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from mediaflo.taskbar_progress import BUSY

        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=False):
            window = self.make_window(folder)
            window.show()
            native = Mock()
            window.taskbar_progress.backend = native
            look = window.automation_log.start()
            native.update.assert_called_with(BUSY)
            for name, state in (("Ready.mp4", "applied"), ("Waiting.mp4", "applying")):
                window.automation_log.report(look, {"path": str(Path(folder) / name), "state": state})
            native.update.assert_called_with(0.5)

            job = SimpleNamespace(progress=(0, 2), detail={"size": 1, "percent": 60, "index": 0}, description="Writing")
            with patch.object(window, "jobs", SimpleNamespace(active=True, current=job, jobs=[job])):
                window.update_jobs_status()
                native.update.assert_called_with(0.3)
            with patch("mediaflo.ui.Worker.start"):
                window.run_worker(lambda: None, lambda result: None)
                native.update.assert_called_with(BUSY)
                window.update_progress(3, 4)
                native.update.assert_called_with(0.75)
                window.end_task()
                native.update.assert_called_with(0.5)
            window.automation_log.finish(look, automation.PassResult())
            native.update.assert_called_with(None)

    def test_look_again_forgets_the_files_set_aside_and_looks_now(self):
        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=False):
            window = self.make_window(folder)
            video = Path(folder) / "Mystery.mp4"
            video.write_bytes(b"")
            memory = automation.Memory(automation.memory_path())
            memory.remember(video, why="no match it was sure of")
            memory.save()
            with patch.object(window, "run_automation") as run:
                window.look_again()
            run.assert_called_once_with(manual=True)
            self.assertEqual(automation.Memory(automation.memory_path()).left, {})

    def test_the_tray_uses_the_symbolic_icon_when_the_icon_theme_has_it(self):
        from PySide6.QtGui import QIcon
        from mediaflo import tray

        icon_name = "mediaflotesttrayicon"
        with tempfile.TemporaryDirectory() as folder, patch.object(tray, "SYMBOLIC", icon_name):
            window = self.make_window(folder)
            # An icon theme with MediaFlo's symbolic icon, as the packages install it.
            theme = Path(folder) / "icons" / "hicolor"
            (theme / "scalable" / "apps").mkdir(parents=True)
            (theme / "index.theme").write_text("[Icon Theme]\nName=Hicolor\nDirectories=scalable/apps\n\n[scalable/apps]\nSize=16\nMinSize=8\nMaxSize=512\nType=Scalable\n", encoding="utf-8")
            symbolic = Path(tray.__file__).with_name("assets") / "mediaflo-symbolic.svg"
            (theme / "scalable" / "apps" / f"{icon_name}.svg").write_bytes(symbolic.read_bytes())
            # Set as a desktop's platform theme sets them; the offscreen platform the tests use has none.
            paths, name = QIcon.themeSearchPaths(), QIcon.themeName()
            self.addCleanup(QIcon.setThemeSearchPaths, paths)
            self.addCleanup(QIcon.setThemeName, name)
            QIcon.setThemeSearchPaths([str(theme.parent)] + paths)
            QIcon.setThemeName("hicolor")
            self.assertEqual(tray.icon(window).name(), icon_name)
            # Without it, as on Windows, a Mac, or from an AppImage, MediaFlo's own icon.
            QIcon.setThemeSearchPaths([str(Path(folder) / "none")])
            fallback = tray.icon(window)
            self.assertEqual(fallback.cacheKey(), window.windowIcon().cacheKey())

    def test_without_a_tray_closing_the_window_quits_as_before(self):
        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=False):
            window = self.make_window(folder)
            window.settings.setValue("tray/keep_running", True)
            window.schedule_automation()
            self.assertIsNone(window.tray)
            window.show()
            self.assertTrue(window.close())

    def test_logging_out_closes_mediaflo_rather_than_hiding_it(self):
        with tempfile.TemporaryDirectory() as folder, patch("mediaflo.tray.available", return_value=True):
            window = self.make_window(folder)
            window.settings.setValue("tray/keep_running", True)
            window.schedule_automation()
            self.assertIsNotNone(window.tray)
            window.show()
            window.session_ending(None)
            self.assertTrue(window.close())


class ActivityTests(unittest.TestCase):
    def test_a_look_that_found_nothing_is_not_listed_but_is_the_last_look(self):
        from mediaflo.automation_activity import ActivityLog, status

        log = ActivityLog()
        look = log.start()
        self.assertIs(log.current, look)
        self.assertEqual(status(log, True, False, True, None)[3], "Automation: looking…")
        log.finish(look, automation.PassResult())
        self.assertEqual(log.looks, [])
        level, headline, details, words = status(log, True, False, True, datetime(2026, 1, 1, 14, 30))
        self.assertEqual((headline, words), ("Next look at 14:30", "Automation: next look 14:30"))
        self.assertIn("nothing new", details)

    def test_files_passed_over_are_listed_once_until_something_changes(self):
        from mediaflo.automation_activity import ActivityLog

        log = ActivityLog()
        passed_over = [{"path": "/in/Dune.mp4", "state": "settling", "why": "Looked at after 14:30"},
                       {"path": "/in/Alien.mp4", "state": "listed", "why": ""},
                       {"path": "/in/Mystery.mp4", "state": "set_aside", "why": "Set aside at 03:49: no match it was sure of"}]
        for _ in range(3):
            look = log.start()
            for detail in passed_over:
                log.report(look, detail)
            log.finish(look, automation.PassResult(waiting=1, listed=1, set_aside=1))
        self.assertEqual(len(log.looks), 1)
        self.assertEqual(log.looks[0].progress(), (0, 0))
        self.assertIn("1 still being written, 1 set aside earlier, 1 in your list", log.looks[0].summary)
        look = log.start()
        log.report(look, passed_over[1])
        log.finish(look, automation.PassResult(listed=1))
        self.assertEqual(len(log.looks), 2)

    def test_files_show_how_far_the_look_has_got_and_a_failed_look_marks_the_unfinished_ones(self):
        from mediaflo.automation_activity import ActivityLog, status

        log = ActivityLog()
        look = log.start(manual=True)
        log.report(look, {"path": "/in/A.mp4", "state": "applied", "why": "/library/A.mp4"})
        log.report(look, {"path": "/in/B.mp4", "state": "matching"})
        log.report(look, {"path": "/in/C.mp4", "state": "settling"})
        self.assertEqual(status(log, True, False, True, None)[3], "Automation: 1 of 2")
        log.fail(look, "no connection")
        self.assertEqual([state for _, state, _ in look.files.values()], ["applied", "stopped", "settling"])
        self.assertEqual(log.looks, [look])
        self.assertIsNone(log.current)
        self.assertIn("no connection", look.summary)

    def test_the_same_problem_again_replaces_the_one_before(self):
        from mediaflo.automation_activity import ActivityLog

        log = ActivityLog()
        for _ in range(3):
            log.finish(log.start(), automation.PassResult(problem="The share is not mounted."))
        self.assertEqual(len(log.looks), 1)
        log.finish(log.start(), automation.PassResult(problem="Something else."))
        self.assertEqual([look.problem for look in log.looks], ["Something else.", "The share is not mounted."])


class StartAtLoginTests(unittest.TestCase):
    def test_linux_gets_an_autostart_entry_that_starts_this_copy_in_the_tray(self):
        from mediaflo import autostart

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}):
            self.assertFalse(autostart.enabled("linux"))
            autostart.set_enabled(True, "linux")
            entry = (Path(folder) / "autostart" / "MediaFlo.desktop").read_text(encoding="utf-8")
            self.assertTrue(autostart.enabled("linux"))
            self.assertIn('"-m" "mediaflo" "--tray"', entry)
            self.assertIn(autostart.MARKER, entry)
            autostart.set_enabled(False, "linux")
            self.assertFalse(autostart.enabled("linux"))

    def test_an_entry_mediaflo_did_not_write_is_left_alone(self):
        from mediaflo import autostart

        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}):
            path = Path(folder) / "autostart" / "MediaFlo.desktop"
            path.parent.mkdir()
            path.write_text("[Desktop Entry]\nExec=something-else\n", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                autostart.set_enabled(False, "linux")
            self.assertTrue(path.exists())

    def test_packaged_copies_start_themselves_and_the_appimage_starts_the_appimage(self):
        from mediaflo import autostart

        with patch.object(autostart.sys, "frozen", True, create=True), patch.object(autostart.sys, "executable", "/usr/lib/mediaflo/MediaFlo"):
            self.assertEqual(autostart.command(), ["/usr/lib/mediaflo/MediaFlo", "--tray"])
            with patch.dict(os.environ, {"APPIMAGE": "/home/me/Apps/MediaFlo.AppImage"}):
                self.assertEqual(autostart.command(), ["/home/me/Apps/MediaFlo.AppImage", "--tray"])
                self.assertIsNone(autostart.project_folder())

    def test_a_copy_pacman_installed_starts_with_its_command(self):
        from mediaflo import autostart

        with patch.object(autostart, "system_package", return_value="pacman"), \
             patch.object(autostart.shutil, "which", return_value="/usr/bin/mediaflo"):
            self.assertEqual(autostart.command(), ["/usr/bin/mediaflo", "--tray"])
            # Not Python's own folder for MediaFlo, which moves when Python is upgraded.
            self.assertIsNone(autostart.project_folder())

    def test_a_mac_gets_a_launch_agent(self):
        import plistlib

        from mediaflo import autostart

        with tempfile.TemporaryDirectory() as folder, patch.object(autostart.Path, "home", return_value=Path(folder)):
            autostart.set_enabled(True, "darwin")
            agent = plistlib.loads(autostart.mac_agent_path().read_bytes())
            self.assertEqual((agent["Label"], agent["RunAtLoad"], agent["ProgramArguments"][-1]), (autostart.MAC_LABEL, True, "--tray"))
            autostart.set_enabled(False, "darwin")
            self.assertFalse(autostart.enabled("darwin"))


if __name__ == "__main__":
    unittest.main()

