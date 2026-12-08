from tests import isolation  # noqa: F401  First: settings and app data go to a scratch folder, not the real ones.
import unittest

from mediaflo import i18n


class PluralTests(unittest.TestCase):
    def tearDown(self):
        i18n.configure("en")

    def test_english_uses_the_singular_only_for_one(self):
        i18n.configure("en")
        self.assertEqual(i18n.plural(1, "Added {v0} file.", "Added {v0} files.").format(v0=1), "Added 1 file.")
        self.assertEqual(i18n.plural(0, "Added {v0} file.", "Added {v0} files.").format(v0=0), "Added 0 files.")
        self.assertEqual(i18n.plural(3, "Added {v0} file.", "Added {v0} files.").format(v0=3), "Added 3 files.")

    def test_french_uses_the_singular_for_zero_and_one(self):
        i18n.configure("fr")
        self.assertEqual(i18n.plural(0, "Added {v0} file.", "Added {v0} files.").format(v0=0), "0 fichier ajouté.")
        self.assertEqual(i18n.plural(2, "Added {v0} file.", "Added {v0} files.").format(v0=2), "2 fichiers ajoutés.")


if __name__ == "__main__":
    unittest.main()
