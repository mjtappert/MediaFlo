"""The data and actions for the QML review inspector."""

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QCursor, QDesktopServices, QPixmap
from PySide6.QtWidgets import QTextEdit

from . import appsettings
from .core import FIELDS, SOURCE_NAMES, sidecar_kind
from .credits import MOVIE_INFO_FIELDS
from .i18n import tr
from .poster_sets import poster_set_key
from .ui_helpers import match_url, posterdb_url, settings_link_html


class ReviewBridge(QObject):
    """Expose the existing review workflow to QML while keeping its Python models and actions authoritative."""

    stateChanged = Signal()

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self.window = window
        self.panel = None
        self._state = {}
        self._image_urls = {}
        self.sync()

    def get_state(self):
        return self._state

    state = Property("QVariantMap", get_state, notify=stateChanged)

    def image(self, name, pixmap):
        if pixmap is None or pixmap.isNull() or self.panel is None:
            return ""
        image = pixmap.toImage()
        previous = self._image_urls.get(name)
        if previous is not None and previous[1] == image:
            return previous[0]
        url = self.panel.images.put(name, image)
        self._image_urls[name] = (url, image)
        return url

    @staticmethod
    def banner(label):
        # A hidden banner keeps the text it last showed, so it is passed on only while shown.
        shown = not label.isHidden()
        return {
            "level": label.property("bannerLevel") or "muted",
            "headline": (label.property("bannerHeadline") or "") if shown else "",
            "details": label.property("bannerDetails") or "",
        }

    def sync(self):
        w = self.window
        item = w.current
        if item is None:
            self._state = {"enabled": False, "hasItem": False, "tab": w.details.currentIndex(), "title": tr("Select a file to review"),
                           "subtitle": "", "lock": self.banner(w.lock_banner), "issues": getattr(w, "review_issue_count", 0)}
            self.stateChanged.emit()
            return

        source = SOURCE_NAMES.get(item.match_source, "")
        groups = {"title": "details", "date": "details", "description": "details", "genre": "details",
                  "content_rating": "details", "viewer_score": "details", "series": "episode", "season": "episode", "episode": "episode",
                  "episode_id": "episode", "network": "episode"}
        fields = []
        for key, (label, _) in FIELDS.items():
            editor = w.editors[key]
            fields.append({
                "key": key, "label": tr(label), "group": "credits" if key in MOVIE_INFO_FIELDS else groups.get(key, "more"),
                "value": w.current_value(key),
                "enabled": editor.isEnabled(), "multiline": isinstance(editor, QTextEdit),
                "changed": bool(editor.property("changed")),
                "note": w.field_notes[key].text(), "noteLink": settings_link_html(w.field_notes[key].text()),
                "reset": w.reset_buttons[key].isEnabled(),
                "locked": w.locks[key].isChecked(), "lockEnabled": w.locks[key].isEnabled(),
            })

        # QLabel.pixmap() gives a copy scaled to the screen, so QML is given the sharper thumbnail kept beside it.
        artwork = getattr(w, "artwork_sharp", None)
        art_tiles = []
        for key, tile in w.poster_rows.items():
            art_tiles.append({
                "key": key, "name": tile.name.text(), "caption": tile.caption.text(), "status": tile.status.text(),
                "enabled": tile.switch.isEnabled(), "checked": tile.switch.isChecked(),
                "visible": not tile.isHidden(),
                "image": self.image("art-" + key, tile.preview.icon().pixmap(tile.preview.iconSize())),
                "square": key == "square",
            })

        subtitle_rows = []
        for index, card in enumerate(w.subtitle_list.cards):
            entry = card.entry
            subtitle_rows.append({
                "index": index, "name": entry.path.name, "badge": card.badge.text(), "level": card.level,
                "outcome": card.outcome.text(),
                "notes": [{"text": note.text(), "level": level} for note, level in zip(card.notes, card.note_levels)],
                "language": card.language.currentText(), "detected": entry.detected_language or "",
                "captions": card.captions.isChecked(), "forced": card.forced.isChecked(),
                "manual": bool(card.manual), "blocking": entry.blocking,
                "ambiguous": entry.ambiguous,
                "problem": card.level in ("red", "orange", "yellow"),
                "canExclude": not sidecar_kind(item.path),
                "excludeLabel": tr("Don't link this subtitle"), "trashLabel": tr("Move to trash"),
            })

        values = item.values
        if item.kind == "tv":
            title = values.get("series", "") + (f" · {values.get('series_year', '')}" if values.get("series_year") else "")
            meta = " · ".join(part for part in (f"S{item.season:02d}E{item.episode:02d}",
                                                    values.get("title", ""), values.get("date", "")) if part)
        else:
            title = values.get("title", "") + (f" · {values.get('date', '')[:4]}" if values.get("date") else "")
            meta = " · ".join(part for part in (values.get("date", ""), values.get("genre", "")) if part)
        self._state = {
            "enabled": w.details.isEnabled(), "hasItem": True, "tab": w.details.currentIndex(),
            "issues": getattr(w, "review_issue_count", 0),
            "title": item.path.name, "subtitle": " · ".join(filter(None, [
                ("→ " + item.filename) if item.filename and item.filename != item.path.name else "",
                tr("matched to {v0} {v1}").format(v0=source, v1=item.tmdb_id) if item.matched
                else tr("not matched yet"),
            ])),
            "lock": self.banner(w.lock_banner),
            "match": {
                "banner": self.banner(w.match_banner), "matched": item.matched, "title": title,
                "meta": meta, "overview": w.match_overview.text(), "poster": self.image("match-poster", getattr(w, "match_poster_sharp", None)),
                "episodeOrder": w.episode_order_label.text(), "query": w.query.text(),
                "kind": w.kind.currentData(), "season": w.season.value(), "episode": w.episode.value(),
                "episodeVisible": w.kind.currentData() == "tv", "fileSummary": w.file_summary.text(),
                "fileFacts": w.file_facts, "fileLayout": list(w.file_layout or ("", "", "")), "videoLabel": tr("Video"),
                "source": source, "matchUrl": match_url(item) or "",
                "propertiesEnabled": w.properties_button.isEnabled(), "audioLanguagesEnabled": w.audio_languages_button.isEnabled(),
                "tracksEnabled": w.tracks_button.isEnabled(),
            },
            "metadata": {
                "banner": self.banner(w.metadata_banner), "filename": w.filename.text(),
                "filenameNote": w.filename_note.text(), "fields": fields,
                "episodeVisible": not w.episode_card.isHidden(),
                "anyReset": any(field["reset"] for field in fields),
                "canKeep": any(field["lockEnabled"] for field in fields),
                "allKept": any(field["lockEnabled"] for field in fields)
                and all(field["locked"] for field in fields if field["lockEnabled"]),
            },
            "artwork": {
                "banner": self.banner(w.artwork_banner), "preview": self.image("artwork-preview", artwork),
                "info": w.artwork_info.text(), "hint": w.artwork_hint.text(),
                "mode": w.artwork_mode.currentData(), "modeEnabled": w.artwork_mode.isEnabled(),
                "modeChoices": [{"value": w.artwork_mode.itemData(i), "label": w.artwork_mode.itemText(i)}
                                for i in range(w.artwork_mode.count())],
                "customEnabled": item.custom_artwork is not None, "lock": w.artwork_lock.isChecked(),
                "lockEnabled": w.artwork_lock.isEnabled(), "sidecar": w.sidecar.isChecked(),
                "sidecarVisible": not w.sidecar.isHidden(), "sidecarEnabled": w.sidecar.isEnabled(),
                "all": w.artwork_all.isChecked(), "allVisible": not w.artwork_all.isHidden(),
                "allText": w.artwork_all.text(), "browseEnabled": w.artwork_tmdb.isEnabled(),
                "localEnabled": w.artwork_local.isEnabled(), "frameEnabled": w.artwork_frame.isEnabled(),
                "tilesVisible": not w.poster_group.isHidden(), "tiles": art_tiles,
                "importEnabled": not w.busy,
                "posterSetsShown": appsettings.poster_sets_shown(w.settings),
                "queuedPosters": len(w.queued_poster_sets.get(poster_set_key(item), {}).get("images", [])),
            },
            "subtitles": {
                "rename": w.subtitles.isChecked(), "renameVisible": not w.subtitles.isHidden(),
                "banner": self.banner(w.subtitle_banner), "hint": w.subtitle_hint.text(),
                "rows": subtitle_rows,
            },
        }
        self.stateChanged.emit()

    @Slot(str)
    def openLink(self, link):
        self.window.open_link(link)

    @Slot(int)
    def setTab(self, index):
        if 0 <= index < self.window.details.count():
            self.window.details.setCurrentIndex(index)

    @Slot(str)
    def setQuery(self, value):
        self.window.query.setText(value)
        self.sync()

    @Slot(str)
    def setKind(self, value):
        self.window.kind.setCurrentIndex(self.window.kind.findData(value))
        self.window.update_episode_fields()
        self.sync()

    @Slot(int)
    def setSeason(self, value):
        self.window.season.setValue(value)
        self.sync()

    @Slot(int)
    def setEpisode(self, value):
        self.window.episode.setValue(value)
        self.sync()

    @Slot()
    def searchAgain(self):
        self.window.query.setFocus()
        self.window.find_matches()

    @Slot()
    def unmatch(self):
        self.window.unmatch()

    @Slot(str)
    def setFilename(self, value):
        self.window.filename.setText(value)
        self.window.filename_edited(value)
        self.window.update_field_states()
        self.window.refresh_subtitles()
        self.sync()

    @Slot(str, str)
    def setField(self, key, value):
        editor = self.window.editors.get(key)
        if editor is None:
            return
        if isinstance(editor, QTextEdit):
            editor.setPlainText(value)
        else:
            editor.setText(value)
        self.window.update_field_states()
        self.sync()

    @Slot(str, bool)
    def setLocked(self, key, checked):
        lock = self.window.locks.get(key)
        if lock is not None:
            lock.setChecked(checked)
        self.window.update_field_states()
        self.sync()

    @Slot(bool)
    def setAllLocked(self, checked):
        for lock in self.window.locks.values():
            if lock.isEnabled():
                lock.setChecked(checked)
        self.window.update_field_states()
        self.sync()

    @Slot(str)
    def resetField(self, key):
        self.window.reset_field(key)
        self.sync()

    @Slot()
    def resetAllFields(self):
        for key, button in self.window.reset_buttons.items():
            if button.isEnabled():
                self.window.reset_field(key)
        self.window.update_field_states()
        self.sync()

    @Slot(str)
    def setArtworkMode(self, value):
        index = self.window.artwork_mode.findData(value)
        if index >= 0:
            self.window.artwork_mode.setCurrentIndex(index)
        self.sync()

    @Slot(bool)
    def setArtworkLock(self, checked):
        self.window.artwork_lock.setChecked(checked)
        self.window.artwork_lock_clicked(checked)
        self.sync()

    @Slot(bool)
    def setSidecar(self, checked):
        self.window.sidecar.setChecked(checked)
        self.sync()

    @Slot(bool)
    def setArtworkAll(self, checked):
        self.window.artwork_all.setChecked(checked)
        self.window.update_artwork_scope()
        self.sync()

    @Slot(str)
    def browseArtwork(self, key):
        self.window.browse_poster(key)

    @Slot(str)
    def chooseArtworkFile(self, key):
        self.window.choose_poster_file(key)

    @Slot(str)
    def adjustArtwork(self, key):
        self.window.adjust_square(key)

    @Slot(str)
    def resetArtwork(self, key):
        self.window.reset_poster(key)

    @Slot()
    def browseMatchedArtwork(self):
        self.window.choose_tmdb_artwork()

    @Slot()
    def chooseLocalArtwork(self):
        self.window.choose_local_artwork()

    @Slot()
    def grabArtworkFrame(self):
        self.window.grab_frame_artwork()

    @Slot(str, bool)
    def setPosterSave(self, key, checked):
        tile = self.window.poster_rows.get(key)
        if tile is not None:
            tile.switch.setChecked(checked)
        self.sync()

    @Slot(str)
    def showArtworkMenu(self, key):
        tile = self.window.poster_rows.get(key)
        if tile is not None:
            tile.menu.exec(QCursor.pos())

    @Slot()
    def nextIssue(self):
        self.window.next_review_issue()

    @Slot()
    def openPosterDb(self):
        QDesktopServices.openUrl(QUrl(posterdb_url(self.window.current)))

    @Slot()
    def importPosterSet(self):
        self.window.import_poster_set()

    @Slot()
    def discardQueuedPosters(self):
        if self.window.current is not None:
            self.window.discard_queued_posters(self.window.current)

    @Slot(bool)
    def setRenameSubtitles(self, checked):
        self.window.subtitles.setChecked(checked)
        self.sync()

    @Slot(int, str, str)
    def changeSubtitle(self, index, key, value):
        if not 0 <= index < len(self.window.subtitle_list.cards):
            return
        entry = self.window.subtitle_list.cards[index].entry
        if key == "language":
            self.window.override_subtitle(entry, language=value)
        elif key == "captions":
            self.window.override_subtitle(entry, captions=value.lower() == "true")
        elif key == "forced":
            self.window.override_subtitle(entry, forced=value.lower() == "true")
        elif key == "reset":
            self.window.override_subtitle(entry, language="", captions=entry.detected_captions, forced=entry.detected_forced)

    @Slot(int)
    def excludeSubtitle(self, index):
        self.window.exclude_subtitle(index)

    @Slot(int)
    def trashSubtitle(self, index):
        self.window.trash_subtitle(index)

    @Slot()
    def showProperties(self):
        self.window.show_media_properties()

    @Slot()
    def audioLanguages(self):
        self.window.change_audio_languages()

    @Slot()
    def showTracks(self):
        self.window.tracks_menu.exec(QCursor.pos())
