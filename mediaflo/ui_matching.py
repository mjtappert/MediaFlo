"""Finding matches for files, reviewing them, and using the chosen ones. Part of MainWindow."""

from PySide6.QtWidgets import QDialog, QMessageBox

from .i18n import tr
from . import appsettings
from .core import SOURCE_NAMES, fetch_candidate
from .dialogs import MatchReviewDialog, ResultsDialog
from .providers import make_client
from .matching import fetch_first, gather_candidates, make_clients, set_match, use_candidate_identity


class Matching:
    def metadata_source(self):
        return appsettings.metadata_source(self.settings)

    def match_episodes_by_title(self):
        return appsettings.match_episodes_by_title(self.settings)

    def language_settings(self):
        """(metadata language, artwork language, country) from Settings → Matching & metadata and Artwork."""
        return appsettings.language_settings(self.settings)

    def source_keys(self):
        """Keys for each source that can search, preferred source first. TVmaze needs no key and is always included."""
        return appsettings.source_keys(self.settings)

    def find_matches(self):
        if self.busy:
            return
        self.save_current()
        items = self.target_items()
        if not items:
            self.statusBar().showMessage(tr("Select one or more files to find matches for."), 8000)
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
        remembered = appsettings.episode_orders(self.settings)
        dialog = MatchReviewDialog([(item, candidates) for item, candidates, _ in rows], keys, self, languages,
                                   remembered, appsettings.episode_order_kind(self.settings))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = dialog.selected()
        if not chosen:
            return
        # An order picked for one show in the window is kept for the show; the rest follow the kind chosen there.
        for key, order in dialog.chosen_orders().items():
            appsettings.remember_episode_order(self.settings, key, *order)
        orders = {**remembered, **dialog.chosen_orders()}
        kind = dialog.order_kind()

        def fetch_chosen(control):
            clients = make_clients(keys, languages)
            tvmaze = appsettings.tvmaze_stills(self.settings, languages)
            outcomes = []
            for index, (item, candidate) in enumerate(chosen):
                if control.cancelled:
                    break
                control.report(index, len(chosen))
                client = clients[candidate.source]
                try:
                    outcomes.append((item, candidate, fetch_candidate(client, item, candidate, tvmaze, orders, kind)))
                except Exception as error:
                    outcomes.append((item, candidate, client.redact(error)))
            control.report(len(chosen), len(chosen))
            return outcomes

        self.run_worker(fetch_chosen, self.batch_matched, message="Fetching metadata and artwork…", progress=True)

    def match_all(self, only=None, items=None, quiet=False):
        """Match every unmatched file with the top result from all sources, or from one source when `only` is given.
        Given `items`, those are matched instead. A `quiet` match, asked for from another computer, opens no window
        here."""
        if self.busy:
            return
        self.save_current()
        if items is None:
            items = [item for item in self.items if not item.matched and not self.jobs.locked(item)]
        if not items:
            if not self.items:
                return
            if QMessageBox.question(None, tr("Re-match all"), tr("Every file is already matched. Match all {v0} again? Current matches and unapplied edits are replaced.").format(v0=len(self.items)),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            items = list(self.items)
        keys = self.source_keys()
        languages = self.language_settings()
        by_title = self.match_episodes_by_title()
        if only is not None:
            if only not in keys:
                self.explain_settings(tr("API key needed"), tr("Add your {v0} API key in Settings → Matching & metadata first.").format(v0=SOURCE_NAMES[only]), "metadata")
                return
            keys = {only: keys[only]}

        orders = appsettings.episode_orders(self.settings)
        kind = appsettings.episode_order_kind(self.settings)

        def match_everything(control):
            clients = make_clients(keys, languages)
            tvmaze = appsettings.tvmaze_stills(self.settings, languages)
            outcomes = []
            for index, item in enumerate(items):
                if control.cancelled:
                    break
                control.report(index, len(items))
                _, candidates, error = gather_candidates(clients, item, by_title)
                if not candidates:
                    outcomes.append((item, None, error or "No matches found"))
                    continue
                try:
                    candidate, result = fetch_first(clients, item, candidates, tvmaze, orders, kind)
                    outcomes.append((item, candidate, result))
                except Exception as error:
                    outcomes.append((item, None, clients[candidates[0].source].redact(error)))
            control.report(len(items), len(items))
            return outcomes

        self.run_worker(match_everything, lambda outcomes: self.batch_matched(outcomes, quiet), message="Matching all files…", progress=True)

    def batch_matched(self, outcomes, quiet=False):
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
            item.match_confidence, item.match_score = candidate.confidence, candidate.score
            item.match_reasons = candidate.reasons
            # A show without the episode order asked for was matched in its usual order, which needs checking.
            order_note = outcome[7] if len(outcome) > 7 else ""
            if order_note:
                item.status = "Check match: episode order — review"
                rows.append((item.path.name, tr("Check match"), order_note))
            elif candidate.confidence == "exact":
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
        if rows and not quiet:
            ResultsDialog("Match results", message, rows, self).exec()
        elif quiet:
            self.toast(message, "warning" if rows else "good")
        self.read_details_for_names([item for item, _, _ in outcomes], "" if rows else message)

    def unmatch(self):
        self.save_current()
        item = self.current
        if item is None:
            return
        if QMessageBox.question(None, tr("Unmatch file"), tr("Remove this match? The filename, tags, and artwork go back to what is in the file, and your edits are discarded.")) != QMessageBox.StandardButton.Yes:
            return
        item.matched = False
        item.match_signature = None
        item.match_confidence, item.match_score = "", 0
        item.match_reasons = ()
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
        return set_match(item, result, self.naming())
