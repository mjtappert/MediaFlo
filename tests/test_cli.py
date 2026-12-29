from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from mediaflo import cli


def make_video(path):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=0.1", "-c:v", "mpeg4", "-y", str(path)], check=True)


class InteractiveTests(unittest.TestCase):
    def test_questions_need_a_terminal_and_questionary(self):
        terminal = MagicMock(**{"isatty.return_value": True})
        with patch("sys.stdin", terminal), patch("sys.stdout", terminal):
            with patch("importlib.util.find_spec", return_value=object()):
                self.assertTrue(cli.interactive())
            # Some systems' packages leave questionary out; mediaflo-cli then works as with --auto.
            with patch("importlib.util.find_spec", return_value=None):
                self.assertFalse(cli.interactive())
        # A window started without a console, as on Windows, has no stdin or stdout at all.
        with patch("sys.stdin", None), patch("sys.stdout", None):
            self.assertFalse(cli.interactive())


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.folder = self.root / "files"
        self.folder.mkdir()
        # Settings and Undo history go to this test's folder, not the real ones.
        environment = patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "config"), "XDG_DATA_HOME": str(self.root / "data")})
        environment.start()
        self.addCleanup(environment.stop)
        keys = patch("mediaflo.appsettings.source_keys", return_value={"tmdb": "key", "tvmaze": ""})
        keys.start()
        self.addCleanup(keys.stop)

    def run_cli(self, *args, tty=False):
        output = StringIO()
        with patch("sys.stdout", output), patch("mediaflo.cli.interactive", return_value=tty):
            code = cli.main([str(arg) for arg in args])
        return code, output.getvalue()

    def tmdb(self, title="Dune", date="2021-09-15"):
        return [patch("mediaflo.core.TMDB.search", return_value=[{"id": 1, "title": title, "release_date": date}]),
                patch("mediaflo.core.TMDB.details", return_value=({"title": title, "date": date}, None)),
                patch("mediaflo.core.TMDB.artwork_options", return_value=[]),
                patch("mediaflo.core.TMDB.artwork", return_value=(None, "")),
                patch("mediaflo.providers.TVMaze.search", return_value=[])]

    def start(self, patches):
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_scan_reads_names_like_the_window(self):
        (self.folder / "Firefly.S01E02.Safe.mkv").write_bytes(b"x")
        (self.folder / "Heartland_S20E02.en-us.Dialog.Subtitle.srt").write_text("subtitle")
        code, output = self.run_cli("scan", self.folder, "--json")
        found = {Path(entry["file"]).name: entry for entry in json.loads(output)}
        self.assertEqual(found["Heartland_S20E02.en-us.Dialog.Subtitle.srt"]["season"], 20)
        self.assertEqual(code, 1)  # The fake MKV cannot be read, and that is reported.

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
    def test_match_with_auto_and_yes_renames_tags_and_can_be_undone(self):
        video = self.folder / "dune.2021.mp4"
        make_video(video)
        (self.folder / "dune.2021.en.srt").write_text("subtitle")
        self.start(self.tmdb())
        code, output = self.run_cli("match", self.folder, "--auto", "--yes", "--here")
        self.assertEqual(code, 0, output)
        self.assertTrue((self.folder / "Dune (2021).mp4").exists())
        self.assertTrue((self.folder / "Dune (2021).en.srt").exists())
        self.assertIn("Rename · 2 tags · 1 subtitle", output)
        code, output = self.run_cli("undo", "--last", "--yes")
        self.assertEqual(code, 0, output)
        self.assertTrue(video.exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
    def test_match_asks_for_a_result_and_which_files_to_apply(self):
        make_video(self.folder / "dune.mp4")
        self.start(self.tmdb())
        picked, ticked = [], []

        def choose(item, candidates):
            picked.append([candidate.title for candidate in candidates])
            return candidates[0]

        with patch("mediaflo.cli.choose_candidate", choose), patch("mediaflo.cli.pick_files", lambda rows, message: ticked.append(rows) or []):
            code, output = self.run_cli("match", self.folder, "--here", tty=True)
        self.assertEqual(picked, [["Dune"]])
        self.assertEqual(len(ticked[0]), 1)
        # Nothing was ticked, so nothing changed.
        self.assertTrue((self.folder / "dune.mp4").exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
    def test_without_a_terminal_match_only_previews_and_a_weak_result_is_skipped(self):
        make_video(self.folder / "dune.mp4")
        self.start(self.tmdb())
        code, output = self.run_cli("match", self.folder, "--here")
        self.assertIn("Use --yes to apply", output)
        self.assertTrue((self.folder / "dune.mp4").exists())
        self.start(self.tmdb(title="Something Else"))
        code, output = self.run_cli("match", self.folder, "--auto", "--here")
        self.assertIn("skipped, the top result has a different title", output)
        self.assertEqual(code, 1)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
    def test_min_score_takes_a_result_by_its_score_not_its_title(self):
        make_video(self.folder / "dune.mp4")
        self.start(self.tmdb())
        code, output = self.run_cli("match", self.folder, "--auto", "--here", "--min-score", "90")
        self.assertIn("skipped, the top result (Dune) scored 80, below 90.", output)
        code, output = self.run_cli("match", self.folder, "--auto", "--here", "--min-score", "80")
        self.assertNotIn("skipped", output)
        self.assertIn("Use --yes to apply", output)

    def test_rename_numbers_subtitles_together_and_needs_yes_without_a_terminal(self):
        disc = "DISC_3"
        for name in (f"{disc}.Title201_eng_4608.srt", f"{disc}.Title201_fra_4608.srt"):
            (self.folder / name).write_text("subtitle")
        code, output = self.run_cli("rename", self.folder, "--pattern", "Show - S03E<Inc Nr:01>")
        self.assertIn("→ Show - S03E01.en.srt", output)
        self.assertIn("→ Show - S03E01.fr.srt", output)
        self.assertTrue((self.folder / f"{disc}.Title201_eng_4608.srt").exists())
        code, output = self.run_cli("rename", self.folder, "--pattern", "Show - S03E<Inc Nr:01>", "--yes")
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ["Show - S03E01.en.srt", "Show - S03E01.fr.srt"])
        code, output = self.run_cli("undo", "--list")
        self.assertIn("Renamed 2 files", output)

    def test_clean_subtitles_previews_and_needs_yes_without_a_terminal(self):
        subtitle = self.folder / "Show" / "Show - S01E01.en.srt"
        subtitle.parent.mkdir()
        original = b"1\r\n00:00:01,000 --> 00:00:02,000\r\nJ Over the rainbow J\r\n"
        subtitle.write_bytes(original)
        code, output = self.run_cli("clean-subtitles", self.folder, "--fix", "music", "--shift", "1", "-v")
        self.assertEqual(code, 0)
        self.assertIn("#1 Fix music notes (♪)", output)
        self.assertIn("file Shift timing", output)
        self.assertIn("Use --yes", output)
        self.assertEqual(subtitle.read_bytes(), original)
        code, output = self.run_cli("clean-subtitles", subtitle, "--fix", "music", "--yes")
        self.assertEqual((code, subtitle.read_text(encoding="utf-8")), (0, "1\n00:00:01,000 --> 00:00:02,000\n♪ Over the rainbow ♪\n"))
        code, output = self.run_cli("undo", "--last", "--yes")
        self.assertEqual((code, subtitle.read_bytes()), (0, original))
        # An unknown fix stops with a message, as other problems with the command do.
        code, output = self.run_cli("clean-subtitles", subtitle, "--fix", "nope")
        self.assertEqual(code, 2)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed to create test videos")
    def test_an_unknown_source_lists_the_ones_that_can_be_used(self):
        make_video(self.folder / "dune.mp4")
        errors = StringIO()
        with patch("mediaflo.appsettings.source_keys", return_value={"tmdb": "key", "tvmaze": "", "anibase": ""}), \
                patch("sys.stderr", errors):
            code, _ = self.run_cli("match", self.folder, "--source", "anybase")
        self.assertEqual(code, 2)
        self.assertIn("Sources you can use: tmdb, tvmaze, anibase.", errors.getvalue())

    def test_problems_are_reported_with_an_exit_code(self):
        errors = StringIO()
        with patch("sys.stderr", errors):
            self.assertEqual(self.run_cli("scan", self.root / "missing")[0], 2)
            self.assertEqual(self.run_cli("rename", self.folder, "--pattern", "x")[0], 2)
        self.assertIn("Not found", errors.getvalue())


if __name__ == "__main__":
    unittest.main()


class VersionTests(unittest.TestCase):
    def test_version_is_the_first_line_then_python_and_qt(self):
        import platform
        from contextlib import redirect_stdout
        from mediaflo import __version__
        out = StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            cli.parser().parse_args(["--version"])
        first, second = out.getvalue().splitlines()
        self.assertEqual(first, f"MediaFlo {__version__}")
        self.assertTrue(second.startswith(f"Python {platform.python_version()} (from this computer) · Qt "), second)
