"""Finding matches for files, reviewing them, and using the chosen ones. Part of MainWindow."""

from PySide6.QtWidgets import QDialog, QMessageBox

from .i18n import tr
from . import keystore
from .core import SOURCE_NAMES, fetch_candidate, proposed_filename
from .dialogs import MatchReviewDialog, ResultsDialog
from .providers import make_client
from .ui_helpers import gather_candidates, make_clients, use_candidate_identity


class Matching:
    def metadata_source(self):
        return self.settings.value("metadata/source", "tmdb", type=str)

    def match_episodes_by_title(self):
        return self.settings.value("metadata/match_episodes", "number", type=str) == "title"

    def language_settings(self):
        """(metadata language, artwork language, country) from Settings → Metadata."""
        return (self.settings.value("metadata/language", "en", type=str),
                self.settings.value("artwork/language", "en", type=str),
                self.settings.value("metadata/country", "US", type=str))

    def source_keys(self):
        """Keys for each source that can search, preferred source first. TVMaze needs no key and is always included."""
        keys = {}
        for source in [self.metadata_source(), "tmdb", "tvdb", "tvmaze"]:
            if source in keys:
                continue
            key = "" if source == "tvmaze" else keystore.load_key(self.settings, source)
            if key or source == "tvmaze":
                keys[source] = key
        return keys

    def find_matches(self):
        if self.busy:
            return
        self.save_current()
        items = self.target_items()
        if not items:
            self.statusBar().showMessage("Select one or more files to find matches for.", 8000)
            return
        keys = self.source_keys()
        languages = self.language_settings()
        by_title = self.match_episodes_by_title()

        def search_all(control):
            clients = make_clients(keys, languages)
            rows = []
            for index, item in enumerate(items):
                if control.cancelled:
                    break
                control.report(index, len(items))
                rows.append(gather_candidates(clients, item, by_title))
            control.report(len(items), len(items))
            return rows

        self.run_worker(search_all, lambda rows: self.review_matches(rows, keys), message="Searching…", progress=True)

    def review_matches(self, rows, keys):
        for item, candidates, error in rows:
            if error:
                item.status = "Match failed: " + error
            elif not candidates:
                item.status = "No matches found"
        self.refresh()
        self.load_current()
        languages = self.language_settings()
        dialog = MatchReviewDialog([(item, candidates) for item, candidates, _ in rows], keys, self, languages)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = dialog.selected()
        if not chosen:
            return

        def fetch_chosen(control):
            clients = make_clients(keys, languages)
            tvmaze = make_client("tvmaze", "", *languages)
            outcomes = []
            for index, (item, candidate) in enumerate(chosen):
                if control.cancelled:
                    break
                control.report(index, len(chosen))
                client = clients[candidate.source]
                try:
                    outcomes.append((item, candidate, fetch_candidate(client, item, candidate, tvmaze)))
                except Exception as error:
                    outcomes.append((item, candidate, client.redact(error)))
            control.report(len(chosen), len(chosen))
            return outcomes

        self.run_worker(fetch_chosen, self.batch_matched, message="Fetching metadata and artwork…", progress=True)

    def match_all(self, only=None):
        """Match every unmatched file with the top result from all sources, or from one source when `only` is given."""
        if self.busy:
            return
        self.save_current()
        items = [item for item in self.items if not item.matched and not self.jobs.locked(item)]
        if not items:
            if not self.items:
                return
            if QMessageBox.question(self, tr("Re-match all"), tr("Every file is already matched. Re-match all {v0} files? Their current matches and unapplied metadata edits will be replaced.").format(v0=len(self.items)),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            items = list(self.items)
        keys = self.source_keys()
        languages = self.language_settings()
        by_title = self.match_episodes_by_title()
        if only is not None:
            if only not in keys:
                QMessageBox.information(self, tr("API key needed"), tr("Add your {v0} API key in Settings → Metadata first.").format(v0=SOURCE_NAMES[only]))
                return
            keys = {only: keys[only]}

        def match_everything(control):
            clients = make_clients(keys, languages)
            tvmaze = make_client("tvmaze", "", *languages)
            outcomes = []
            for index, item in enumerate(items):
                if control.cancelled:
                    break
                control.report(index, len(items))
                _, candidates, error = gather_candidates(clients, item, by_title)
                if not candidates:
                    outcomes.append((item, None, error or "No matches found"))
                    continue
                candidate = candidates[0]
                client = clients[candidate.source]
                try:
                    outcomes.append((item, candidate, fetch_candidate(client, item, candidate, tvmaze)))
                except Exception as error:
                    outcomes.append((item, None, client.redact(error)))
            control.report(len(items), len(items))
            return outcomes

        self.run_worker(match_everything, self.batch_matched, message="Matching all files…", progress=True)

    def batch_matched(self, outcomes):
        rows = []
        count = 0
        for item, candidate, outcome in outcomes:
            if candidate is None or isinstance(outcome, str):
                item.status = outcome if outcome == "No matches found" else "Match failed: " + outcome
                if item.matched and candidate is not None:
                    # The earlier match is kept rather than lost, but it must not look like the new one.
                    kept = tr("Still matched to {v0} {v1}; the {v2} result could not be loaded.").format(
                        v0=SOURCE_NAMES.get(item.match_source, ""), v1=item.tmdb_id, v2=SOURCE_NAMES[candidate.source])
                    item.status = "Match failed: " + kept + " " + outcome
                    rows.append((item.path.name, tr("Kept previous match"), kept + " " + outcome))
                else:
                    rows.append((item.path.name, tr("Not matched"), outcome))
                continue
            use_candidate_identity(item, candidate)
            item.match_source = candidate.source
            warning = self.set_match(item, outcome)
            item.match_confidence = candidate.confidence
            if candidate.confidence == "exact":
                item.status = "Ready for review"
            else:
                item.status = "Check match: title differs — review"
                rows.append((item.path.name, tr("Check match"), tr("Matched to “{v0}”. Confirm it is correct.").format(v0=candidate.title)))
            count += 1
            if warning:
                rows.append((item.path.name, tr("Artwork missing"), warning))
        self.refresh()
        self.load_current()
        note = "Cancelled. " if self.last_cancelled else ""
        message = tr("{v0}Matched {v1} of {v2} files. Review each match and its subtitles before applying.").format(v0=note, v1=count, v2=len(outcomes))
        if rows:
            ResultsDialog("Match results", message, rows, self).exec()
        self.read_details_for_names([item for item, _, _ in outcomes], "" if rows else message)

    def unmatch(self):
        self.save_current()
        item = self.current
        if item is None:
            return
        if QMessageBox.question(self, tr("Unmatch file"), tr("Remove this match and restore the original filename, embedded metadata, and artwork? Unsaved edits for this file will be discarded.")) != QMessageBox.StandardButton.Yes:
            return
        item.matched = False
        item.match_signature = None
        item.match_confidence = ""
        item.match_source = ""
        item.values = item.existing.copy()
        item.proposed = {}
        item.filename = item.path.name
        item.tmdb_artwork = None
        item.tmdb_artwork_type = ""
        item.custom_artwork = None
        item.custom_artwork_type = ""
        item.custom_artwork_source = ""
        item.artwork_choice = "auto"
        item.tmdb_id = None
        item.status = "Needs a match"
        self.refresh()
        self.load_current()

    def set_match(self, item, result):
        values, artwork, image_type, warning, item.tmdb_id = result
        item.tmdb_artwork, item.tmdb_artwork_type = artwork, image_type
        item.values = {**item.existing, **values}
        item.proposed = dict(item.values)
        try:
            item.filename = proposed_filename(item, *self.naming())
        except ValueError:
            item.filename = item.path.name
        item.matched = True
        item.match_signature = (item.kind, item.query, item.season, item.episode)
        item.status = "Ready for review"
        return warning
