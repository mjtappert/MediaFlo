from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from PySide6.QtCore import QSettings

from mediaflo import keystore
from mediaflo.core import TMDB, Item
from mediaflo.providers import TVDB, TVMaze, make_client


def response(payload, status=200):
    fake = MagicMock()
    fake.json.return_value = payload
    fake.status_code = status
    if status >= 400:
        fake.raise_for_status.side_effect = requests.HTTPError(f"{status} error", response=fake)
    else:
        fake.raise_for_status.return_value = None
    fake.__enter__.return_value = fake
    return fake


class MakeClientTests(unittest.TestCase):
    def test_each_source_gets_its_own_client(self):
        self.assertIsInstance(make_client("tmdb", "key"), TMDB)
        self.assertIsInstance(make_client("tvmaze"), TVMaze)
        self.assertIsInstance(make_client("tvdb", "key"), TVDB)


class TVMazeTests(unittest.TestCase):
    def test_search_returns_tmdb_shaped_results(self):
        client = TVMaze()
        payload = [{"show": {"id": 7, "name": "Show", "premiered": "2020-01-02", "summary": "<p>Hello <b>there</b></p>",
                             "image": {"medium": "https://img/m.jpg"}}}]
        with patch.object(client.session, "get", return_value=response(payload)) as get:
            results = client.search("tv", "Show")
        get.assert_called_once()
        self.assertEqual(results, [{"id": 7, "name": "Show", "first_air_date": "2020-01-02",
                                    "overview": "Hello there", "poster_path": "https://img/m.jpg"}])

    def test_movies_are_refused_with_a_clear_message(self):
        with self.assertRaisesRegex(ValueError, "TV shows only"):
            TVMaze().search("movie", "Dune")

    def test_details_map_the_episode(self):
        client = TVMaze()
        show = {"id": 7, "name": "Show", "premiered": "2020-01-02", "genres": ["Drama"], "network": {"name": "HBO"},
                "_embedded": {"cast": [{"person": {"name": "Regular"}}],
                              "crew": [{"type": "Executive Producer", "person": {"name": "Producer"}},
                                       {"type": "Director", "person": {"name": "Show Director"}}]}}
        episode = {"id": 10, "name": "Pilot", "airdate": "2020-01-02", "summary": "<p>Start.</p>",
                   "image": {"original": "https://img/e.jpg"}}
        extended = {**episode, "rating": {"average": 8.2},
                    "_embedded": {"guestcast": [{"person": {"name": "Regular"}}, {"person": {"name": "Guest"}}],
                                  "guestcrew": [{"guestCrewType": "Director", "person": {"name": "Director"}}]}}
        item = Item(path=Path("/tmp/Show.mp4"), kind="tv", season=1, episode=1)
        with patch.object(client.session, "get", side_effect=[response(show), response(episode), response(extended)]) as get:
            values, image = client.details(item, {"id": 7})
        self.assertEqual(get.call_args.args[0], "https://api.tvmaze.com/episodes/10")
        self.assertEqual(get.call_args.kwargs["params"], {"embed[]": ["guestcast", "guestcrew"]})
        self.assertEqual(values["title"], "Pilot")
        self.assertEqual(values["series"], "Show")
        self.assertEqual(values["episode_id"], "S01E01")
        self.assertEqual(values["network"], "HBO")
        self.assertEqual(values["description"], "Start.")
        self.assertEqual([values[key] for key in ("cast", "directors", "producers", "viewer_score")],
                         ["Regular; Guest", "Director; Show Director", "Producer", "8.2"])
        self.assertNotIn("content_rating", values)
        self.assertNotIn("studio", values)
        self.assertEqual(image, "https://img/e.jpg")

    def test_missing_episode_is_reported(self):
        client = TVMaze()
        item = Item(path=Path("/tmp/Show.mp4"), kind="tv", season=9, episode=9)
        with patch.object(client.session, "get", side_effect=[response({"name": "Show"}), response({}, status=404)]):
            with self.assertRaisesRegex(ValueError, "no episode S09E09"):
                client.details(item, {"id": 7})


class TVDBTests(unittest.TestCase):
    def test_a_key_is_required(self):
        with self.assertRaisesRegex(ValueError, "TheTVDB API key"):
            TVDB("  ")

    def test_login_sends_the_key_and_then_uses_the_token(self):
        client = TVDB("secret")
        with patch.object(client.session, "post", return_value=response({"data": {"token": "tok"}})) as post, \
             patch.object(client.session, "get", return_value=response({"data": []})) as get:
            client.search("tv", "Show")
            client.search("tv", "Show")
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs["json"], {"apikey": "secret"})
        self.assertEqual(client.session.headers["Authorization"], "Bearer tok")
        self.assertEqual(get.call_args.kwargs["params"]["type"], "series")

    def test_search_maps_results(self):
        client = TVDB("secret")
        payload = {"data": [{"tvdb_id": "123", "name": "Show", "year": "2021", "overview": "Text", "image_url": "https://img/p.jpg"}]}
        with patch.object(client.session, "post", return_value=response({"data": {"token": "t"}})), \
             patch.object(client.session, "get", return_value=response(payload)):
            results = client.search("tv", "Show")
        self.assertEqual(results, [{"id": 123, "name": "Show", "release_date": "2021", "first_air_date": "2021",
                                    "overview": "Text", "poster_path": "https://img/p.jpg"}])

    def test_episode_details_match_season_and_number(self):
        client = TVDB("secret", country="GB")
        series = {"name": "Show", "firstAired": "2019-05-01", "genres": [{"name": "Drama"}],
                  "originalNetwork": {"name": "BBC"}, "characters": [{"peopleType": "Actor", "personName": "Lead"}],
                  "companies": [{"name": "Studio", "companyType": {"companyTypeName": "Production Company"}}],
                  "contentRatings": [{"country": "gbr", "name": "15"}]}
        episodes = {"episodes": [{"seasonNumber": 1, "number": 2, "name": "Other"},
                                 {"id": 44, "seasonNumber": 1, "number": 1, "name": "Pilot", "aired": "2019-05-01",
                                  "overview": "Start.", "image": "https://img/e.jpg"}]}
        extended = {"characters": [{"peopleType": "Guest Star", "name": "Character", "personName": "Guest"},
                                   {"peopleType": "Director", "personName": "Director"}],
                    "contentRatings": [{"country": "usa", "name": "TV-MA"}]}
        item = Item(path=Path("/tmp/Show.mp4"), kind="tv", season=1, episode=1)
        with patch.object(client.session, "post", return_value=response({"data": {"token": "t"}})), \
             patch.object(client.session, "get", side_effect=[response({"data": data})
                                                             for data in (series, episodes, extended)]) as get:
            values, image = client.details(item, {"id": 123})
        self.assertTrue(get.call_args.args[0].endswith("/episodes/44/extended"))
        self.assertEqual(values["title"], "Pilot")
        self.assertEqual(values["series_year"], "2019")
        self.assertEqual(values["network"], "BBC")
        self.assertEqual([values[key] for key in ("cast", "directors", "studio", "content_rating", "content_rating_country")],
                         ["Lead; Guest", "Director", "Studio", "15", "GB"])
        self.assertEqual(image, "https://img/e.jpg")

    def test_movie_maps_production_companies_and_certification_not_popularity(self):
        client = make_client("tvdb", "secret", country="AU")
        movie = {"name": "Movie", "score": 8.2, "companies": {"production": [{"name": "Studio"}],
                 "distributor": [{"name": "Distributor"}]},
                 "characters": [{"peopleType": "Executive Producer", "personName": "Producer"}],
                 "contentRatings": [{"country": "usa", "name": "R"}, {"country": "aus", "name": "M"}]}
        with patch.object(client, "get", return_value=movie):
            values, _ = client.details(Item(path=Path("Movie.mp4")), {"id": 24})
        self.assertEqual([values[key] for key in ("producers", "studio", "content_rating", "content_rating_country")],
                         ["Producer", "Studio", "M", "AU"])
        self.assertNotIn("viewer_score", values)

    def test_series_studio_fallback_reads_the_tvdb_company_groups(self):
        client = TVDB("secret")
        series = {"name": "Show", "firstAired": "2020-01-01", "genres": [], "companies": {
            "studio": [{"name": "Studio"}], "production": [{"name": "Producer Company"}],
            "network": [{"name": "Network"}]}}
        episodes = {"episodes": [{"id": 44, "seasonNumber": 1, "number": 1, "name": "Pilot"}]}
        with patch.object(client, "get", side_effect=[series, episodes, {}]):
            values, _ = client.details(Item(path=Path("Show.mp4"), kind="tv", season=1, episode=1), {"id": 7})
        self.assertEqual(values["studio"], "Studio; Producer Company")


class MetadataSourceSettingTests(unittest.TestCase):
    def test_each_source_keeps_its_own_key(self):
        keyring = FakeKeyring()
        settings = QSettings(str(Path(tempfile.mkdtemp()) / "s.ini"), QSettings.Format.IniFormat)
        with patch.object(keystore, "_keyring", return_value=keyring):
            keystore.save_key(settings, "tmdb-key")
            keystore.save_key(settings, "tvdb-key", "tvdb")
            self.assertEqual(keystore.load_key(settings), "tmdb-key")
            self.assertEqual(keystore.load_key(settings, "tvdb"), "tvdb-key")
        self.assertEqual(keyring.passwords[(keystore.SERVICE, "tvdb-api-key")], "tvdb-key")


@unittest.skipUnless(sys.platform.startswith("linux"), "the Linux keyring shortcut")
class LinuxKeyringTests(unittest.TestCase):
    def choose(self, **environment):
        # A fresh Python, since keyring remembers its choice for the life of the process.
        script = ("import sys, keyring; from mediaflo import keystore; keystore._keyring(); "
                  "print(type(keyring.get_keyring()).__module__, 'keyring.backends.macOS' in sys.modules)")
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60,
                                cwd=Path(__file__).resolve().parents[1], env={**os.environ, **environment})
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.split()

    def test_the_macos_backend_is_not_loaded(self):
        try:
            import keyring  # noqa: F401
        except ImportError:
            self.skipTest("keyring is not installed")
        self.assertEqual(self.choose()[1], "False")

    def test_a_keyring_chosen_in_the_environment_is_still_used(self):
        try:
            import keyring  # noqa: F401
        except ImportError:
            self.skipTest("keyring is not installed")
        self.assertEqual(self.choose(PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring")[0], "keyring.backends.null")


class FakeKeyring:
    def __init__(self):
        self.passwords = {}

    def get_password(self, service, account):
        return self.passwords.get((service, account))

    def set_password(self, service, account, value):
        self.passwords[(service, account)] = value

    def delete_password(self, service, account):
        self.passwords.pop((service, account), None)


if __name__ == "__main__":
    unittest.main()


class LanguageDefaultTests(unittest.TestCase):
    def test_tmdb_defaults_to_english_in_the_united_states(self):
        client = TMDB("key")
        self.assertEqual(client.language, "en-US")
        self.assertEqual(client.region, "US")
        self.assertEqual(make_client("tmdb", "key").language, "en-US")

    def test_tmdb_uses_the_chosen_language_and_country(self):
        client = make_client("tmdb", "key", "fr", "fr", "CA")
        self.assertEqual(client.language, "fr-CA")
        self.assertEqual(client.region, "CA")

    def test_requests_send_the_language_and_region(self):
        client = TMDB("key", "fr", "fr", "FR")
        with patch.object(client.session, "get", return_value=response({"results": []})) as get:
            client.search("movie", "Dune")
        params = get.call_args.kwargs["params"]
        self.assertEqual((params["language"], params["region"]), ("fr-FR", "FR"))

    def test_theTVDB_episodes_use_the_three_letter_code(self):
        client = TVDB("key", "fr")
        self.assertEqual(client.language, "fra")
        self.assertEqual(TVDB("key").language, "eng")


class InterfaceLanguageTests(unittest.TestCase):
    def tearDown(self):
        from mediaflo import i18n
        i18n.configure("en")

    def test_french_is_used_when_chosen_and_english_otherwise(self):
        from mediaflo import i18n
        i18n.configure("fr")
        self.assertEqual(i18n.tr("Settings"), "Paramètres")
        self.assertEqual(i18n.tr("Renamed {v0} of {v1} files."), "{v0} fichier(s) sur {v1} renommé(s).")
        i18n.configure("en")
        self.assertEqual(i18n.tr("Settings"), "Settings")

    def test_text_without_a_translation_stays_in_english(self):
        from mediaflo import i18n
        i18n.configure("fr")
        self.assertEqual(i18n.tr("A sentence nobody translated"), "A sentence nobody translated")

    def test_every_string_marked_for_translation_has_a_french_version(self):
        import ast
        from pathlib import Path
        from mediaflo import i18n
        root = Path(__file__).resolve().parents[1] / "mediaflo"
        missing = []
        for path in sorted(root.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id not in ("tr", "plural"):
                    continue
                # tr(text) and plural(count, one, many)
                for argument in node.args[:1] if node.func.id == "tr" else node.args[1:3]:
                    if isinstance(argument, ast.Constant) and isinstance(argument.value, str) and argument.value not in i18n.FRENCH:
                        missing.append(f"{path.name}: {argument.value}")
        self.assertEqual(missing, [], "Add a msgid and msgstr for each to mediaflo/assets/locale/fr.po")

    def test_the_french_catalog_reads_as_gettext_writes_it(self):
        import tempfile
        from pathlib import Path
        from mediaflo import i18n
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fr.po"
            path.write_text('msgid ""\nmsgstr ""\n"Language: fr\\n"\n\n'
                            '# A comment\nmsgid "Say \\"hi\\""\nmsgstr "Dites \\"salut\\""\n\n'
                            'msgid ""\n"Two "\n"lines\\n"\nmsgstr "Deux "\n"lignes\\n"\n\n'
                            'msgid "Not yet"\nmsgstr ""\n', encoding="utf-8")
            self.assertEqual(i18n.read_catalog(path), {'Say "hi"': 'Dites "salut"', "Two lines\n": "Deux lignes\n"})
        self.assertGreater(len(i18n.FRENCH), 2000)
