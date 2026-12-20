import unittest

from mediaflo.health import default_fix, duplicates, file_issues, subtitle_suggestion


def audio(index, language="eng", default=False):
    return {"index": index, "codec_type": "audio", "codec_name": "aac", "channels": 2,
            "tags": {"language": language} if language else {}, "disposition": {"default": int(default)}}


class HealthTests(unittest.TestCase):
    def test_subtitles_suggest_a_language_only_when_they_agree(self):
        self.assertEqual(subtitle_suggestion(["en", "eng"]), "eng")
        self.assertEqual(subtitle_suggestion(["fra"]), "fre")
        self.assertEqual(subtitle_suggestion(["eng", "spa"]), "")
        self.assertEqual(subtitle_suggestion(["", "und!"]), "")

    def test_exactly_one_audio_track_is_left_default(self):
        track = lambda index, default: {"index": index, "default": default}
        self.assertEqual(default_fix([track(1, False), track(2, False)]), {1: {"default": True}})
        self.assertEqual(default_fix([track(1, False), track(2, True), track(3, True)]), {3: {"default": False}})
        self.assertEqual(default_fix([track(1, True), track(2, False)]), {})

    def test_problems_found_in_a_file(self):
        data = {"streams": [{"index": 0, "codec_type": "video"}, audio(1, default=True), audio(2, language="", default=True)]}
        self.assertEqual([kind for kind, _ in file_issues(data, False)], ["faststart", "languages", "default"])
        fine = {"streams": [audio(1, default=True)]}
        self.assertEqual(file_issues(fine, True), [])
        self.assertEqual(file_issues(fine, None), [])

    def test_duplicates_share_a_size_and_length_or_a_name_and_length(self):
        files = [(100, 60, "Movie (2020)"), (100, 60, "Other"), (200, 90, "movie (2020)"), (300, 90, "Movie (2020)"), (0, 0, "")]
        self.assertEqual(duplicates(files), [[0, 1], [2, 3]])
