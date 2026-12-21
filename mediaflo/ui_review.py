"""The review tabs beside the file list: Match, Metadata, Artwork, and Subtitles, with posters and frame grabs. Part of MainWindow."""

import html
from dataclasses import replace
import os
from pathlib import Path
import shiboken6
from PySide6.QtCore import QLocale, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPalette, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QMenu, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QTabWidget,
                               QTextEdit, QToolButton, QVBoxLayout, QWidget)

from .i18n import plural, tr
from . import appsettings, keystore
from .credits import MOVIE_INFO_FIELDS
from .core import (FIELDS, ORDER_KINDS, SOURCE_NAMES, Candidate, fetch_candidate, order_key, order_kind_words, order_of_kind,
                   output_path, sidecar_kind, subtitle_entries, tvmaze_still_option)
from .audio_tracks import (Cancelled, audio_tracks, edit_tracks, mkv_track_streams, move_to_trash, reorder_mkv_tracks,
                           remove_audio_tracks, subtitle_tracks, track_kind, track_state)
from .dialogs import (ArtworkPicker, AudioLanguagesDialog, AudioTracksDialog, SubtitleTracksDialog, TrackNamesDialog, TrackOrderDialog,
                      MediaPropertiesDialog, PosterSetDialog, ResultsDialog, TrackComparisonDialog, FrameGrabDialog)
from .properties import file_size_text, probe_media, read_media_details, read_track_languages
from .providers import make_client
from .frames import grab_frame, timestamp, video_info
from .art_tiles import ArtTile, ReplaceArtworkDialog
from .icons import set_icon
from .artwork import ART, ART_KINDS, art_choice_key, art_options, art_place, fetch_previews, naming_title, square_from, square_source
from .crop_dialog import SquareCropDialog
from .posters import existing_posters, poster_options, show_folder
from .poster_sets import poster_set_key, poster_set_place, read_poster_set, season_from_filename, write_poster_set
from .cards import Card, banner_label, hint, row_of, set_banner
from .cleanup_dialog import SubtitleCleanupDialog
from .subtitle_cleanup import DEFAULT_FIXES, FIXES, clean, encoded
from .subtitle_convert import CONVERTIBLE, convert_to_srt
from .source_logos import LOGOS, SourceLogo
from .subtitle_cards import SubtitleList, own_summary_state, summary_state
from .workers import Worker
from .ui_helpers import (CONFIDENCE_TEXT, INSPECTOR_LABEL_WIDTH, LOW_CONFIDENCE, fast_start_state, linked_subtitle_labels,
                         match_url, read_image_file, subtitle_kind)
from .quick import QuickPanel
from .review_view import ReviewBridge


def sharp_thumbnail(pixmap, width, height, scale=3):
    """`pixmap` fitted in width × height, with `scale` times the pixels so it stays sharp on high-DPI screens and when
    the QML inspector shows it larger."""
    thumbnail = pixmap.scaled(width * scale, height * scale, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    thumbnail.setDevicePixelRatio(scale)
    return thumbnail


class ReviewTabs:
    def build_inspector(self):
        self.review_controls = QWidget(self)
        self.review_controls.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.review_controls.hide()
        self.details = QTabWidget()
        self.details.setObjectName("inspector")
        self.details.tabBar().setObjectName("inspectorTabs")
        self.details.currentChanged.connect(self.mark_inspector_tab)
        self.details.addTab(self.scrolled(self.build_match_page()), tr("Match"))
        self.details.addTab(self.scrolled(self.build_metadata_page()), tr("Metadata"))
        self.details.addTab(self.scrolled(self.build_artwork_page()), tr("Artwork"))
        self.subtitle_tab = self.scrolled(self.build_subtitle_page())
        self.details.addTab(self.subtitle_tab, tr("Subtitles"))
        self.details.setEnabled(False)
        self.mark_inspector_tab(0)
        self.placeholder = QLabel(tr("Select a file to review its match, metadata, artwork, and subtitles."))
        self.placeholder.setObjectName("welcome")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.review_page = QWidget()
        review = QVBoxLayout(self.review_page)
        review.setContentsMargins(0, 0, 0, 0)
        review.setSpacing(6)
        self.inspector_header = QLabel()
        self.inspector_header.setTextFormat(Qt.TextFormat.RichText)
        self.inspector_header.setWordWrap(True)
        self.inspector_header.setContentsMargins(4, 0, 4, 0)
        review.addWidget(self.inspector_header)
        self.lock_banner = banner_label()
        self.lock_banner.setVisible(False)
        review.addWidget(self.lock_banner)
        review.addWidget(self.details, 1)
        self.review_stack = QStackedWidget()
        self.review_stack.addWidget(self.placeholder)
        self.review_stack.addWidget(self.review_page)
        controller_layout = QVBoxLayout(self.review_controls)
        controller_layout.setContentsMargins(0, 0, 0, 0)
        controller_layout.addWidget(self.review_stack)
        self.review_controls.setFixedSize(1, 1)

        self.review_bridge = ReviewBridge(self, self)
        self.details.currentChanged.connect(self.review_bridge.sync)
        self.inspector_view = QuickPanel("Inspector", "review", {"review": self.review_bridge})
        self.inspector_view.setAccessibleName(tr("File review"))
        self.review_bridge.panel = self.inspector_view
        self.review_bridge.sync()
        return self.inspector_view

    def sync_review(self):
        bridge = getattr(self, "review_bridge", None)
        if bridge is not None:
            bridge.sync()

    def mark_inspector_tab(self, index=None):
        """Show the active inspector tab in the full text colour and the others muted."""
        active = self.details.currentIndex() if index is None else index
        bright = self.palette().color(QPalette.ColorRole.WindowText)
        muted = QColor(bright)
        muted.setAlphaF(0.7)
        for tab in range(self.details.count()):
            self.details.tabBar().setTabTextColor(tab, bright if tab == active else muted)

    @staticmethod
    def scrolled(widget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def inspector_page(self, *widgets):
        """A review tab's contents: a status banner and cards, spaced like the Subtitles tab."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        for widget in widgets:
            layout.addWidget(widget)
        layout.addStretch()
        return page

    def build_match_page(self):
        self.match_banner = banner_label()
        self.match_card = Card(tr("Match"), label_width=0)
        result = QWidget()
        result_layout = QHBoxLayout(result)
        result_layout.setContentsMargins(0, 0, 0, 0)
        result_layout.setSpacing(14)
        self.match_poster = QLabel()
        self.match_poster.setObjectName("artworkPreview")
        self.match_poster.setFixedSize(92, 138)
        self.match_poster.setAlignment(Qt.AlignmentFlag.AlignCenter)
        result_layout.addWidget(self.match_poster, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(4)
        self.match_title = QLabel()
        self.match_title.setObjectName("cardTitle")
        self.match_title.setWordWrap(True)
        self.match_meta = hint("")
        self.match_overview = hint("")
        self.match_link = QLabel()
        self.match_link.setOpenExternalLinks(True)
        # The source's logo beside the link credits where the match's details come from.
        self.match_source_logo = SourceLogo(height=14)
        for widget in (self.match_title, self.match_meta, self.match_overview):
            info.addWidget(widget)
        info.addWidget(row_of(self.match_source_logo, self.match_link))
        # The order the show's season and episode numbers count in, when it is not the usual one.
        self.episode_order_label = hint("")
        self.episode_order_label.setToolTip(tr("Change it for the selected files with More ▾ → Episode order."))
        info.addWidget(self.episode_order_label)
        info.addStretch()
        result_layout.addLayout(info, 1)
        self.match_card.add_wide(result)

        search = Card(tr("Search"), tr("Change these and search again if the match is wrong."), label_width=INSPECTOR_LABEL_WIDTH)
        self.kind = QComboBox()
        self.kind.addItem(tr("Movie"), "movie")
        self.kind.addItem(tr("TV episode"), "tv")
        self.kind.currentIndexChanged.connect(self.update_episode_fields)
        search.add_row(tr("Type"), self.kind)
        self.query = QLineEdit()
        self.query.setPlaceholderText(tr("Movie or series title"))
        self.query.returnPressed.connect(self.find_matches)
        search.add_row(tr("Title"), self.query)
        self.season = QSpinBox()
        self.season.setRange(0, 999)
        self.season.setPrefix("Season ")
        self.episode = QSpinBox()
        self.episode.setRange(0, 9999)
        self.episode.setPrefix("Episode ")
        self.episode_fields = row_of(self.season, self.episode)
        self.episode_label = QLabel(tr("Episode"))
        self.episode_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        search.grid.addWidget(self.episode_label, search.next_row, 0)
        search.grid.addWidget(self.episode_fields, search.next_row, 1)
        search.next_row += 1
        self.search_again_button = QPushButton(tr("Search again"))
        self.search_again_button.setObjectName("emphasis")
        set_icon(self.search_again_button, "search")
        self.search_again_button.setToolTip(tr("Search every source for the selected files and review the results (Ctrl+M)."))
        self.search_again_button.clicked.connect(self.find_matches)
        self.unmatch_button = QPushButton(tr("Unmatch"))
        self.unmatch_button.setToolTip(tr("Clear the match and go back to the file's own name and tags."))
        self.unmatch_button.clicked.connect(self.unmatch)
        search.add_row("", row_of(self.search_again_button, self.unmatch_button))

        # The buttons for every file sit above the list; these only build the menu they share.
        self.search_button = QPushButton(tr("Match selected"))
        self.search_button.setObjectName("emphasis")
        set_icon(self.search_button, "search")
        self.search_button.setToolTip(tr("Search every source for the selected files and review the results (Ctrl+M)."))
        self.search_button.clicked.connect(self.find_matches)
        match_all_menu = QMenu(self)
        match_all_menu.addAction(tr("All sources"), lambda: self.match_all(None))
        for source in ("tmdb", "tvdb", "tvmaze"):
            match_all_menu.addAction(tr("{v0} only").format(v0=SOURCE_NAMES[source]), lambda _checked=False, name=source: self.match_all(name))
        match_all_menu.addSeparator()
        # The kind of episode order TV files are matched in; the same choice as in Settings → Matching & metadata.
        order_menu = match_all_menu.addMenu(tr("TV episode order"))
        order_menu.aboutToShow.connect(lambda: self.fill_match_order_menu(order_menu))
        self.match_all_button = QPushButton()
        self.match_all_button.setText(tr("Match all ▾"))
        self.match_all_button.setToolTip(tr("Use the top result for every unmatched file (Ctrl+Shift+M). Pick a source to use only that one. Title mismatches are flagged."))
        self.match_all_button.setMenu(match_all_menu)
        set_icon(self.match_all_button, "wand")

        file_card = Card(tr("File"), label_width=0)
        self.properties_button = set_icon(QPushButton(tr("Media properties")), "info")
        self.properties_button.setToolTip(tr("Inspect the selected file's video, audio, and subtitle tracks."))
        self.properties_button.clicked.connect(self.show_media_properties)
        self.audio_languages_button = set_icon(QPushButton(tr("Audio languages")), "audio")
        self.audio_languages_button.setToolTip(tr("Change the language of audio tracks, without re-encoding or copying the file."))
        self.audio_languages_button.clicked.connect(self.change_audio_languages)
        # Every change to a file's tracks, none of which re-encodes anything, in one menu.
        tracks_menu = QMenu(self)
        self.audio_tracks_action = tracks_menu.addAction(tr("Remove audio tracks…"), self.change_audio_tracks)
        self.audio_tracks_action.setToolTip(tr("Remove audio tracks or change the default track, without re-encoding."))
        self.subtitle_tracks_action = tracks_menu.addAction(tr("Subtitle tracks…"), self.change_subtitle_tracks)
        self.subtitle_tracks_action.setToolTip(tr("Set the language and the default, forced, and SDH flags of embedded subtitles, in place."))
        self.track_names_action = tracks_menu.addAction(tr("Track names…"), self.change_track_names)
        self.track_names_action.setToolTip(tr("Rename or clear the names of audio and subtitle tracks in MKV files, in place."))
        self.track_order_action = tracks_menu.addAction(tr("Track order…"), self.change_track_order)
        self.track_order_action.setToolTip(tr("Change the playback order of MKV tracks without re-encoding."))
        tracks_menu.addSeparator()
        self.compare_tracks_action = tracks_menu.addAction(tr("Compare tracks…"), self.show_track_comparison)
        self.compare_tracks_action.setToolTip(tr("See which audio and subtitle tracks differ between the files in the list."))
        self.compare_tracks_action.setEnabled(False)
        tracks_menu.setToolTipsVisible(True)
        self.tracks_menu = tracks_menu
        self.tracks_button = QPushButton(tr("Tracks ▾"))
        self.tracks_button.setToolTip(tr("Remove audio tracks, change subtitle flags, track names, or playback order without re-encoding, or compare tracks across files."))
        self.tracks_button.setMenu(tracks_menu)
        file_card.add_wide(row_of(self.properties_button, self.audio_languages_button, self.tracks_button))
        self.file_summary = hint("")
        self.file_facts: list[dict[str, str]] = []
        self.file_layout: tuple[str, str, str] | None = None
        file_card.add_wide(self.file_summary)
        return self.inspector_page(self.match_banner, self.match_card, search, file_card)

    def build_metadata_page(self):
        self.metadata_banner = banner_label()
        name_card = Card(tr("Name"), label_width=INSPECTOR_LABEL_WIDTH)
        self.filename = QLineEdit()
        self.filename.setPlaceholderText(tr("Proposed filename"))
        self.filename.textEdited.connect(self.filename_edited)
        self.filename.editingFinished.connect(self.refresh_subtitles)
        self.filename_note = name_card.add_row(tr("Filename"), self.filename, " ")
        cards = {"details": Card(tr("Details"), label_width=INSPECTOR_LABEL_WIDTH),
                 "episode": Card(tr("Episode"), label_width=INSPECTOR_LABEL_WIDTH),
                 "credits": Card(tr("Credits"), label_width=INSPECTOR_LABEL_WIDTH),
                 "more": Card(tr("More"), label_width=INSPECTOR_LABEL_WIDTH)}
        groups = {"title": "details", "date": "details", "description": "details", "genre": "details",
                  "content_rating": "details", "viewer_score": "details",
                  "series": "episode", "season": "episode", "episode": "episode", "episode_id": "episode", "network": "episode"}
        for name, (label, _) in FIELDS.items():
            editor = QTextEdit() if name == "description" else QLineEdit()
            if name == "description":
                editor.setFixedHeight(84)
            editor.textChanged.connect(self.update_field_states)
            reset = QToolButton()
            reset.setObjectName("icon")
            reset.setText("↺")
            reset.setToolTip(tr("Reset to the proposed value"))
            reset.setAccessibleName(tr("Reset {v0}").format(v0=label))
            reset.clicked.connect(lambda _checked=False, field_name=name: self.reset_field(field_name))
            lock = QToolButton()
            lock.setObjectName("keep")
            lock.setText(tr("Keep"))
            lock.setCheckable(True)
            lock.setToolTip(tr("Keep the file's current value for this field, even if empty."))
            lock.setAccessibleName(tr("Keep the existing {v0}").format(v0=tr(label)))
            lock.toggled.connect(self.update_field_states)
            controls = row_of(editor, reset, lock, stretch=False)
            controls.layout().setStretch(0, 1)
            note = cards["credits" if name in MOVIE_INFO_FIELDS else groups.get(name, "more")].add_row(tr(label), controls, " ")
            note.setObjectName("fieldNote")
            self.editors[name] = editor
            self.locks[name] = lock
            self.field_notes[name] = note
            self.reset_buttons[name] = reset
        self.episode_card = cards["episode"]
        return self.inspector_page(self.metadata_banner, name_card, *cards.values())

    def build_artwork_page(self):
        self.artwork_banner = banner_label()
        cover = Card(tr("Cover art"), label_width=0)
        top = QWidget()
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(14)
        self.artwork_label = QLabel(tr("No artwork"))
        self.artwork_label.setObjectName("artworkPreview")
        self.artwork_label.setFixedSize(150, 150)
        self.artwork_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_layout.addWidget(self.artwork_label, 0, Qt.AlignmentFlag.AlignTop)
        controls = QVBoxLayout()
        controls.setSpacing(8)
        self.artwork_mode = QComboBox()
        self.artwork_mode.setObjectName("artworkMode")
        for label, value in (("Use matched image", "auto"), ("Keep embedded", "keep"),
                             ("Remove artwork", "remove"), ("Chosen image", "custom")):
            self.artwork_mode.addItem(tr(label), value)
        self.artwork_mode.setToolTip(tr("Matched image uses the match's poster or still. Remove deletes the embedded artwork on apply, but not sidecar images."))
        self.artwork_mode.currentIndexChanged.connect(self.artwork_mode_changed)
        controls.addWidget(self.artwork_mode)
        self.artwork_lock = QCheckBox(tr("Keep existing artwork"))
        self.artwork_lock.setToolTip(tr("Keep the video's embedded artwork, whatever is selected here."))
        self.artwork_lock.toggled.connect(self.update_artwork_preview)
        self.artwork_lock.clicked.connect(self.artwork_lock_clicked)
        controls.addWidget(self.artwork_lock)
        self.artwork_all = QCheckBox()
        self.artwork_all.setToolTip(tr("Give every selected file the same artwork choice, lock, and image. Browse artwork stays per file."))
        self.artwork_all.setChecked(self.settings.value("artwork/apply_to_selected", False, type=bool))
        self.artwork_all.toggled.connect(lambda checked: self.settings.setValue("artwork/apply_to_selected", checked))
        self.artwork_all.setVisible(False)
        controls.addWidget(self.artwork_all)
        self.artwork_info = hint("")
        controls.addWidget(self.artwork_info)
        controls.addStretch()
        top_layout.addLayout(controls, 1)
        cover.add_wide(top)
        self.artwork_tmdb = set_icon(QPushButton(tr("Browse artwork")), "image")
        self.artwork_tmdb.setToolTip(tr("Choose a poster or episode image from the matched source."))
        self.artwork_tmdb.clicked.connect(self.choose_tmdb_artwork)
        self.artwork_local = set_icon(QPushButton(tr("Choose file")), "folder")
        self.artwork_local.setToolTip(tr("Choose a JPEG or PNG image from your computer."))
        self.artwork_local.clicked.connect(self.choose_local_artwork)
        self.artwork_frame = set_icon(QPushButton(tr("Grab frame")), "camera")
        self.artwork_frame.setToolTip(tr("Use a full-quality frame from the video as artwork."))
        self.artwork_frame.clicked.connect(self.grab_frame_artwork)
        cover.add_wide(row_of(self.artwork_tmdb, self.artwork_local, self.artwork_frame))
        self.artwork_hint = hint("")
        cover.add_wide(self.artwork_hint)
        sidecar = Card(tr("Sidecar image"), label_width=0)
        self.sidecar = QCheckBox(tr("Save artwork as an image file beside each video you apply"))
        self.sidecar.setToolTip(tr("Also save the image beside the file, replacing any sidecar with the same name."))
        self.sidecar.setChecked(self.settings.value("artwork/save_sidecar", False, type=bool))
        sidecar.add_wide(self.sidecar)
        return self.inspector_page(self.artwork_banner, cover, sidecar, self.build_poster_group())

    def build_poster_group(self):
        """Artwork for media servers: a tile for each kind of image, previewing the one that will be saved."""
        self.poster_group = Card(tr("Artwork for media servers"), tr("Saved beside the files when they are applied, for Plex, Jellyfin, and Kodi®. Click a picture to choose another."),
                                 label_width=0)
        # The best image of each kind, found in the background when a file is shown: {preview key: (path, thumbnail)}.
        self.art_previews, self.art_loading, self.art_unavailable = {}, set(), set()
        grid_holder = QWidget()
        grid = QGridLayout(grid_holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        self.poster_rows = {}
        for number, which in enumerate(("show", "season", *(kind.key for kind in ART_KINDS))):
            tile = ArtTile(which, crops=which == "square")
            tile.browse.connect(self.browse_poster)
            tile.adjust.connect(self.adjust_square)
            tile.choose_file.connect(self.choose_poster_file)
            tile.use_best.connect(self.reset_poster)
            tile.toggled.connect(self.art_switched)
            grid.addWidget(tile, number // 3, number % 3, Qt.AlignmentFlag.AlignTop)
            self.poster_rows[which] = tile
        grid.setColumnStretch(3, 1)
        self.poster_group.add_wide(grid_holder)
        posterdb = QLabel(f"<a href='https://theposterdb.com/'>{html.escape(tr('Open ThePosterDB'))} ↗</a>")
        posterdb.setOpenExternalLinks(True)
        posterdb.setToolTip(tr("Open ThePosterDB in your browser. Download a poster there, then choose it with ▾ → Choose file…"))
        self.poster_group.add_wide(posterdb)
        self.import_poster_set_button = set_icon(QPushButton(tr("Import poster set")), "import")
        self.import_poster_set_button.setToolTip(tr("Choose downloaded images or a ZIP, assign show and season posters, and save them in one undoable step."))
        self.import_poster_set_button.clicked.connect(self.import_poster_set)
        self.poster_group.add_wide(self.import_poster_set_button)
        self.poster_group.setVisible(False)
        return self.poster_group

    def poster_key(self, item, which):
        if which in ("show", "season"):
            return (item.match_source or self.metadata_source(), item.tmdb_id, None if which == "show" else item.season)
        return art_choice_key(item, which)

    def preview_key(self, item, which):
        return ("poster", *self.poster_key(item, which)) if which in ("show", "season") else self.poster_key(item, which)

    def art_switched(self, which, on):
        """A tile's Save switch: the same choices as Settings → Artwork, kept straight away."""
        if which in ("show", "season"):
            # Each poster has its own switch; turning one on or off leaves the other as it is.
            kinds = [key for key in appsettings.poster_kinds(self.settings) if key != which] + ([which] if on else [])
            appsettings.set_poster_kinds(self.settings, kinds)
        else:
            kinds = [key for key in appsettings.art_kinds(self.settings) if key != which] + ([which] if on else [])
            self.settings.setValue("output/write_art", " ".join(kind.key for kind in ART_KINDS if kind.key in kinds))
        self.settings.sync()
        self.update_poster_controls()
        self.refresh()

    def planned_target(self, item):
        """`item` as it will be once applied, for where its artwork goes."""
        destination, layout = self.output_location()
        path = output_path(item, destination or None, layout) if destination else item.path.parent / item.filename
        return replace(item, path=path), layout

    def update_poster_controls(self):
        """The tiles for the selected file: show and season posters for TV, and the other kinds for TV and movies, each
        with the image that will be saved, or the one already there."""
        item = self.current
        visible = item is not None and item.matched and item.kind in ("tv", "movie") and item.tmdb_id is not None and not sidecar_kind(item.path)
        self.poster_group.setVisible(visible)
        if not visible:
            self.sync_review()
            return
        posters_on = appsettings.poster_kinds(self.settings)
        kinds_on, names = appsettings.art_kinds(self.settings), appsettings.art_names(self.settings)
        target, layout = self.planned_target(item)
        show = show_folder(target.path, layout) if item.kind == "tv" else None
        source = SOURCE_NAMES.get(item.match_source, tr("the matched source"))
        missing = []
        queued = {target: data for target, data, _type in
                  self.queued_poster_sets.get(poster_set_key(item), {}).get("images", [])}
        for which, tile in self.poster_rows.items():
            if which in ("show", "season"):
                tile.setVisible(item.kind == "tv")
                if item.kind != "tv":
                    continue
                name = tr("Show poster") if which == "show" else tr("Season {v0} poster").format(v0=item.season)
                servers, on, extension = naming_title(appsettings.art_naming(self.settings)), which in posters_on, "jpg"
            else:
                kind = ART[which]
                name, servers, on, extension = kind.name, kind.servers, which in kinds_on, "png" if which == "logo" else "jpg"
                tile.setToolTip(kind.purpose)
            place = art_place(target, layout, which, names)
            choice = self.poster_choices.get(self.poster_key(item, which))
            preview = self.art_previews.get(self.preview_key(item, which))
            if which == "square" and not choice:
                # Cut from the show poster chosen here, or the movie's cover art, when there is one.
                poster = self.square_poster(item)
                if poster is not None:
                    preview = ("poster", self.cut_square(poster))
            existing = existing_posters(*place) if place is not None else []
            # Where it goes, from the show folder: a season poster can be in the season folder.
            if place is None:
                caption = servers
            else:
                where = f"{place[1]}.{extension}" if show is None or place[0] == show else f"{place[0].name}/{place[1]}.{extension}"
                caption = f"{where} · {servers}"
            if place is None:
                reason = tr("A movie needs a folder of its own for this.") if which == "square" else tr("Needs a show folder to go in.")
                status = tr("Chosen: {v0}").format(v0=choice[2]) + " · " + reason if choice else reason
                image, placeholder = (choice[0] if choice else None), "—"
            elif which in ("show", "season") and queued.get("show" if which == "show" else f"season:{item.season}"):
                image, placeholder = queued["show" if which == "show" else f"season:{item.season}"], ""
                size = QImage.fromData(image).size()
                facts = tr("ThePosterDB · {v0} × {v1} px").format(v0=size.width(), v1=size.height())
                status = (tr("⚠ Replaces the existing {v0} with {v1}").format(v0=existing[0].name, v1=facts) if existing
                          else facts + " · " + tr("saved when you apply"))
            elif choice and existing:
                status, image, placeholder = tr("⚠ Replaces the existing {v0} with {v1}").format(v0=existing[0].name, v1=choice[2]), choice[0], ""
            elif choice:
                status, image, placeholder = tr("Chosen: {v0}").format(v0=choice[2]), choice[0], ""
            elif existing:
                status, image, placeholder = tr("Keeps the existing {v0}").format(v0=existing[0].name), existing[0].read_bytes(), ""
            elif preview is None:
                status, image, placeholder = tr("Looking at {v0}…").format(v0=source), None, tr("Loading…")
                missing.append(which)
            elif preview[0] is None:
                status, image, placeholder = tr("{v0} has none").format(v0=source), None, tr("None available")
            elif which == "square" and preview[0] == "poster":
                status, image, placeholder = tr("Cut from the poster, avoiding its words"), preview[1], ""
            else:
                status, image, placeholder = tr("Best from {v0}").format(v0=source), preview[1], ""
            tile.show_state(name, caption, status, on, image, placeholder)
        if missing:
            self.load_art_previews(item, missing)
        self.sync_review()

    def art_destination(self, item, which):
        """(folder, stem) where `item`'s image of the kind `which` goes once applied, or None."""
        target, layout = self.planned_target(item)
        return art_place(target, layout, which, appsettings.art_names(self.settings))

    def record_art_choice(self, item, which, data, image_type, label):
        """Use a picked image for `which`. One already beside the videos is only replaced if you say so, after seeing
        both."""
        place = self.art_destination(item, which)
        existing = existing_posters(*place) if place is not None else []
        if existing:
            dialog = ReplaceArtworkDialog(existing[0].read_bytes(), data, existing[0].name, self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
        self.poster_choices[self.poster_key(item, which)] = (data, image_type, label)
        self.update_poster_controls()
        self.refresh()
        return True

    def square_poster(self, item):
        """The poster square art is cut from that is already here: the show poster chosen in this tab, or the movie's
        cover art. None to use the source's best poster."""
        if item.kind == "tv":
            chosen = self.poster_choices.get(self.poster_key(item, "show"))
            return chosen[0] if chosen else None
        return item.artwork or None

    def cut_square(self, data):
        """square_from(data), remembered, as the tiles are shown again often."""
        cache = self.__dict__.setdefault("square_cache", {})
        if id(data) not in cache:
            cache.clear()
            cache[id(data)] = (data, square_from(data))
        return cache[id(data)][1]

    def adjust_square(self, which):
        """Open the crop editor on the full poster square art is cut from, fetching the best one if none is here."""
        item = self.current
        if item is None or self.busy:
            return
        poster = self.square_poster(item)
        if poster is not None:
            self.edit_square(item, poster)
            return
        source = item.match_source or self.metadata_source()
        key = "" if source == "tvmaze" else keystore.load_key(self.settings, source)
        languages, media, identifier = self.language_settings(), item.kind, item.tmdb_id
        self.run_worker(lambda: square_source(make_client(source, key, *languages), media, identifier),
                        lambda data: self.edit_square(item, data) if data else QMessageBox.information(
                            self, tr("Square art"), tr("{v0} has no poster to cut it from.").format(v0=SOURCE_NAMES.get(source, source))),
                        key, "Loading the poster…")

    def edit_square(self, item, poster):
        dialog = SquareCropDialog(poster, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        square = square_from(poster, dialog.crop)
        if square:
            self.record_art_choice(item, "square", square, "jpeg", tr("your square of the poster"))

    def load_art_previews(self, item, keys):
        """Find the best image of each kind in `keys` in the background, so the tiles can show it."""
        source = item.match_source or self.metadata_source()
        keys = [key for key in keys if self.preview_key(item, key) not in self.art_loading]
        api_key = "" if source == "tvmaze" else keystore.load_key(self.settings, source)
        if not keys or (source != "tvmaze" and not api_key):
            return
        for key in keys:
            self.art_loading.add(self.preview_key(item, key))
        languages, media, identifier, season = self.language_settings(), item.kind, item.tmdb_id, item.season
        worker = Worker(lambda: fetch_previews(make_client(source, api_key, *languages), media, identifier, season, keys), api_key)

        def loaded(previews):
            gone = False
            for key, found in previews.items():
                self.art_previews[self.preview_key(item, key)] = found
                if found[0] is None:
                    # The list then stops saying this kind will be saved.
                    self.art_unavailable.add(self.poster_key(item, key))
                    gone = True
            if not shiboken6.isValid(self.poster_group):
                return
            if item is self.current:
                self.update_poster_controls()
            if gone and not self.busy:
                self.refresh()

        def failed(_message):
            for key in keys:
                self.art_previews[self.preview_key(item, key)] = (None, None)
            if item is self.current and shiboken6.isValid(self.poster_group):
                self.update_poster_controls()

        worker.signals.finished.connect(loaded)
        worker.signals.failed.connect(failed)
        worker.start(self.pool)

    def choose_poster_file(self, which):
        item = self.current
        if item is None:
            return
        filename, _ = QFileDialog.getOpenFileName(self, tr("Choose a poster"), str(item.path.parent), tr("Images (*.jpg *.jpeg *.png)"))
        if not filename:
            return
        try:
            data, image_type = read_image_file(filename)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Invalid artwork"), str(error))
            return
        self.record_art_choice(item, which, data, image_type, Path(filename).name)

    def import_poster_set(self):
        item = self.current
        if self.busy or item is None or not item.matched or item.kind not in ("tv", "movie") or item.tmdb_id is None:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Choose poster images or a ZIP"), str(item.path.parent),
            tr("Poster images and ZIP files (*.jpg *.jpeg *.png *.zip *.JPG *.JPEG *.PNG *.ZIP)"))
        if not paths:
            return
        try:
            images = read_poster_set(paths)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Could not read poster set"), str(error))
            return

        target, layout = self.planned_target(item)
        names = appsettings.art_names(self.settings)
        file_named = appsettings.art_naming(self.settings) == "mediaflo"
        root = show_folder(target.path, layout) if item.kind == "tv" else target.path.parent
        if root is None:
            QMessageBox.warning(self, tr("Poster folder not found"),
                                tr("MediaFlo could not tell which folder this show's posters go in."))
            return

        target_options = [{"value": "show" if item.kind == "tv" else "movie",
                           "label": tr("Show poster") if item.kind == "tv" else tr("Movie poster")}]
        seasons = set()
        if item.kind == "tv":
            seasons.update(candidate.season for candidate in self.items
                           if candidate.matched and candidate.kind == "tv" and candidate.match_source == item.match_source
                           and candidate.tmdb_id == item.tmdb_id)
            seasons.update(image["season"] for image in images if image["season"] is not None)
            for season in sorted(seasons):
                label = tr("Specials poster") if season == 0 else tr("Season {v0} poster").format(v0=season)
                target_options.append({"value": f"season:{season}", "label": label})

        def resolve_target(value, image):
            place = poster_set_place(target, layout, names, value, file_named)
            if place is None:
                return None
            folder, stem = place
            extension = "png" if image["type"] == "png" else "jpg"
            return {"folder": folder, "stem": stem, "destination": folder / f"{stem}.{extension}",
                    "existing": existing_posters(folder, stem)}

        def apply_set(assignments, remove_alternates, queue=False):
            if queue:
                earlier = self.queued_poster_sets.get(poster_set_key(item), {})
                self.queued_poster_sets[poster_set_key(item)] = {"covers": earlier.get("covers", {}),
                    "images": [(entry["target"], entry["data"], entry["type"]) for entry in assignments],
                    "names": names, "file_named": file_named, "remove_alternates": remove_alternates}
                if item.kind == "movie":
                    self.use_queued_cover(item, next((entry for entry in assignments if entry["target"] == "movie"), None))
                self.statusBar().showMessage(plural(len(assignments), "{v0} poster will be saved when its files are applied.",
                                                    "{v0} posters will be saved when their files are applied.").format(
                    v0=len(assignments)), 8000)
                self.update_poster_controls()
                self.refresh()
                return
            if not root.is_dir():
                raise FileNotFoundError(tr("The poster folder does not exist yet: {v0}. Use Save with video to save "
                                           "the posters when the files are applied.").format(v0=root))
            batch_id, count = write_poster_set(
                [(entry["folder"], entry["stem"], entry["data"], entry["type"]) for entry in assignments],
                self.history, remove_alternates)
            if batch_id:
                self.statusBar().showMessage(
                    tr("Imported {v0} posters. Use Undo to restore earlier files.").format(v0=count), 8000)
            self.update_poster_controls()

        dialog = PosterSetDialog(images, target_options, resolve_target, apply_set, self)
        dialog.exec()

    def use_queued_cover(self, item, entry):
        """Make a movie poster saved to go with its video the cover art of that movie's files, so the preview shows it
        and the files get it too. Files whose artwork is kept are left alone."""
        if entry is None:
            return
        key = poster_set_key(item)
        covers = self.queued_poster_sets[key]["covers"]
        for target in self.items:
            if (target is item or not target.lock_artwork) and poster_set_key(target) == key and not sidecar_kind(target.path):
                covers.setdefault(id(target), (target, target.custom_artwork, target.custom_artwork_type,
                                               target.custom_artwork_source, target.artwork_choice))
                target.custom_artwork, target.custom_artwork_type = entry["data"], entry["type"]
                target.custom_artwork_source = "ThePosterDB"
                target.artwork_choice = "custom"
        self.update_artwork_preview()

    def discard_queued_posters(self, item):
        """Forget the poster set waiting for `item`'s files, and the cover art it gave a movie's files."""
        entry = self.queued_poster_sets.pop(poster_set_key(item), None)
        if entry is None:
            return
        posters = [data for target, data, _type in entry["images"] if target == "movie"]
        for target, *before in entry.get("covers", {}).values():
            # Only files still showing the imported poster go back; a cover chosen since is kept.
            if posters and target.custom_artwork is posters[0]:
                (target.custom_artwork, target.custom_artwork_type, target.custom_artwork_source,
                 target.artwork_choice) = before
        self.update_artwork_preview()
        self.update_poster_controls()
        self.refresh()

    def reset_poster(self, which):
        if self.current is not None:
            self.poster_choices.pop(self.poster_key(self.current, which), None)
            self.update_poster_controls()

    def browse_poster(self, which):
        item = self.current
        if item is None or self.busy or not item.matched or item.tmdb_id is None:
            return
        source = self.poster_key(item, which)[0]
        key = "" if source == "tvmaze" else keystore.load_key(self.settings, source)
        if source != "tvmaze" and not key:
            self.explain_settings(tr("API key needed"), tr("Add your {v0} API key in Settings → Matching & metadata first.").format(v0=SOURCE_NAMES[source]), "metadata")
            return
        languages = self.language_settings()
        if which in ("show", "season"):
            _, series_id, season = self.poster_key(item, which)
            load = lambda: poster_options(make_client(source, key, *languages), series_id, season)
        else:
            media, identifier = item.kind, item.tmdb_id
            load = lambda: art_options(make_client(source, key, *languages), media, identifier, which)
        self.run_worker(load, lambda options: self.show_poster_options(item, which, source, key, options), key, "Loading artwork…")

    def show_poster_options(self, item, which, source, key, options):
        if not options:
            what = tr("posters") if which in ("show", "season") else ART[which].name.lower()
            QMessageBox.information(self, tr("Artwork"), tr("{v0} has no {v1} for this.").format(v0=SOURCE_NAMES[source], v1=what))
            return
        dialog = ArtworkPicker(options, make_client(source, key, *self.language_settings()), self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selection:
            data, image_type = dialog.selection
            self.record_art_choice(item, which, data, image_type, SOURCE_NAMES[dialog.selection_source])

    def build_subtitle_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        self.subtitles = QCheckBox(tr("Rename matching subtitles with the videos you apply"))
        self.subtitles.setChecked(self.settings.value("subtitles/rename", True, type=bool))
        self.subtitles.toggled.connect(self.subtitle_rename_changed)
        layout.addWidget(self.subtitles)
        self.subtitle_banner = QLabel()
        self.subtitle_banner.setObjectName("subtitleSummary")
        self.subtitle_banner.setWordWrap(True)
        self.subtitle_banner.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.subtitle_banner)
        self.subtitle_hint = QLabel()
        self.subtitle_hint.setObjectName("hint")
        self.subtitle_hint.setWordWrap(True)
        layout.addWidget(self.subtitle_hint)
        self.subtitle_list = SubtitleList(self.override_subtitle)
        layout.addWidget(self.subtitle_list)
        layout.addStretch()
        return page

    def update_episode_fields(self):
        tv = self.kind.currentData() == "tv"
        self.episode_fields.setVisible(tv)
        self.episode_label.setVisible(tv)

    def update_match_summary(self):
        """The Match tab's banner and match card: what the file is matched to, and how sure the match is."""
        item = self.current
        if item is None:
            self.sync_review()
            return
        source = SOURCE_NAMES.get(item.match_source, "")
        self.match_card.setVisible(item.matched)
        if item.status.startswith("Match failed: "):
            set_banner(self.match_banner, "red", tr("The last match did not work"), tr(item.status))
        elif not item.matched:
            set_banner(self.match_banner, "muted", tr("Not matched yet"), tr("Use Match selected above, or change the search below."))
        elif item.match_confidence in LOW_CONFIDENCE or item.status.startswith("Check match"):
            set_banner(self.match_banner, "orange", tr("Check this match"), tr("The title from {v0} differs from the filename. Make sure it is the right one.").format(v0=source or tr("the source")))
        else:
            confidence = CONFIDENCE_TEXT.get(item.match_confidence, "checked")
            set_banner(self.match_banner, "ready", tr("Matched to {v0} · {v1}").format(v0=source or tr("the source"), v1=confidence))
        if item.matched:
            values = item.values
            if item.kind == "tv":
                year = values.get("series_year", "")
                self.match_title.setText(values.get("series", "") + (f" · {year}" if year else ""))
                parts = [f"S{item.season:02d}E{item.episode:02d}", values.get("title", ""), values.get("date", "")]
            else:
                self.match_title.setText(values.get("title", "") + (f" · {values.get('date', '')[:4]}" if values.get("date") else ""))
                parts = [values.get("date", ""), values.get("genre", "")]
            self.match_meta.setText(" · ".join(part for part in parts if part))
            overview = values.get("description", "")
            self.match_overview.setText(overview if len(overview) <= 320 else overview[:317].rsplit(" ", 1)[0] + "…")
            self.match_overview.setVisible(bool(overview))
            url = match_url(item)
            self.match_link.setText(f"<a href='{url}'>{html.escape(tr('Open on {v0}').format(v0=source))} ↗</a>" if url else "")
            self.match_link.setToolTip(tr("{v0} ID {v1}").format(v0=source, v1=item.tmdb_id))
            # A source with no logo is already named by the link beside it.
            self.match_source_logo.set_source(item.match_source or "tmdb" if (item.match_source or "tmdb") in LOGOS else "", url)
            pixmap = QPixmap()
            data = item.tmdb_artwork or item.existing_artwork_data
            if data and pixmap.loadFromData(data):
                self.match_poster_sharp = sharp_thumbnail(pixmap, 92, 138)
                self.match_poster.setPixmap(self.match_poster_sharp)
            else:
                self.match_poster_sharp = None
                self.match_poster.clear()
                self.match_poster.setText(tr("No image"))
        ordered = item.matched and item.kind == "tv" and bool(item.episode_order)
        self.episode_order_label.setText(tr("Episode order: {v0}").format(v0=item.episode_order_name or tr("Chosen order")) if ordered else "")
        self.episode_order_label.setVisible(ordered)
        self.update_file_summary()
        self.sync_review()

    def fill_cleanup_menu(self, menu):
        """Clean up the selected files' subtitles: the usual fixes together, or one fix at a time."""
        menu.clear()
        menu.setToolTipsVisible(True)
        common = menu.addAction(tr("Fix common errors…"), lambda: self.clean_up_subtitles(appsettings.cleanup_fixes(self.settings), remember=True))
        common.setToolTip(tr("Check the selected files' subtitles for the usual problems, and see every change before it is made."))
        menu.addSeparator()
        for key, (name, description, _, _) in FIXES.items():
            action = menu.addAction(tr(name) + "…", lambda key=key: self.clean_up_subtitles({key}))
            action.setToolTip(html.escape(tr(description)))
        menu.addSeparator()
        convert = menu.addAction(tr("Convert ASS, SSA, and WebVTT to SRT…"), self.convert_subtitles)
        convert.setToolTip(tr("Make an SRT copy of other subtitle formats beside the selected videos, so they are linked, renamed, and cleaned up."))

    def convertible_subtitles(self):
        """(subtitle, SRT to make) for the ASS, SSA, and WebVTT files named after the selected videos, beside them."""
        found = {}
        for item in self.target_items():
            if sidecar_kind(item.path):
                continue
            stem = item.path.stem.casefold()
            try:
                listing = list(item.path.parent.iterdir())
            except OSError:
                continue
            for candidate in listing:
                if candidate.suffix.lower() in CONVERTIBLE and candidate.name.casefold().startswith(stem) and candidate.is_file():
                    found[candidate] = candidate.with_suffix(".srt")
        return sorted(found.items())

    def convert_subtitles(self):
        """Make SRT copies of the selected videos' ASS, SSA, and WebVTT subtitles; the originals are kept."""
        if self.busy:
            return
        pairs = self.convertible_subtitles()
        if not pairs:
            QMessageBox.information(self, tr("Convert to SRT"), tr("No ASS, SSA, or WebVTT subtitles were found beside the selected videos."))
            return
        ready = [(source, target) for source, target in pairs if not (target.exists() or target.is_symlink())]
        taken = [target.name for source, target in pairs if (source, target) not in ready]
        text = "\n".join(f"{source.name} → {target.name}" for source, target in ready)
        if taken:
            text += "\n\n" + tr("These already have an SRT, which is kept:") + "\n" + "\n".join(taken)
        if not ready:
            QMessageBox.information(self, tr("Convert to SRT"), text)
            return
        question = plural(len(ready), "Convert {v0} subtitle file to SRT? The original is kept.", "Convert {v0} subtitle files to SRT? The originals are kept.")
        if QMessageBox.question(self, tr("Convert to SRT"), question.format(v0=len(ready)) + "\n\n" + text) != QMessageBox.StandardButton.Yes:
            return

        def convert(control):
            logs, problems = [], []
            for index, (source, target) in enumerate(ready):
                control.report(index, len(ready))
                try:
                    srt, count = convert_to_srt(source.read_bytes(), source.suffix)
                    if not count:
                        problems.append((source.name, tr("No subtitles were found in it.")))
                        continue
                    # "x" never replaces a file that appeared in the meantime.
                    with open(target, "x", encoding="utf-8", newline="") as output:
                        output.write(srt)
                    logs.append({"original": str(target), "current": str(target), "renames": [], "created": [str(target)],
                                 "replaced": [], "tags": None, "had_artwork": False, "artwork": None})
                except (OSError, ValueError) as error:
                    problems.append((source.name, str(error)))
            control.report(len(ready), len(ready))
            return logs, problems

        self.run_worker(convert, self.subtitles_converted, message="Converting subtitles…", progress=True)

    def subtitles_converted(self, result):
        logs, problems = result
        if logs:
            self.history.record(plural(len(logs), "Converted {v0} subtitle file to SRT", "Converted {v0} subtitle files to SRT").format(v0=len(logs)), logs)
        self.refresh()
        self.load_current()
        message = plural(len(logs), "Made {v0} SRT subtitle. Undo removes it.", "Made {v0} SRT subtitles. Undo removes them.").format(v0=len(logs))
        if problems:
            ResultsDialog("Convert to SRT", message, [(name, tr("Not converted"), problem) for name, problem in problems], self).exec()
        else:
            self.statusBar().showMessage(message, 8000)

    def cleanup_targets(self):
        """[(path, language)] for the subtitles of the selected files: their linked subtitles, and subtitles listed on
        their own."""
        targets = {}
        for item in self.target_items():
            for entry in self.subtitle_cache.get(id(item), []):
                if entry.path.suffix.lower() == ".srt" and entry.path.is_file():
                    targets.setdefault(entry.path, entry.language or entry.detected_language)
        return list(targets.items())

    def clean_up_subtitles(self, fixes, remember=False):
        """Preview the chosen fixes on the selected files' subtitles, then write the changes that were kept. With
        `remember`, the fixes used become the ones Fix common errors starts with next time."""
        if self.busy:
            return
        self.save_current()
        files = self.cleanup_targets()
        if not files:
            QMessageBox.information(self, tr("Clean up subtitles"), tr("Select videos with subtitles, or subtitle files, first."))
            return
        dialog = SubtitleCleanupDialog(files, fixes, self, appsettings.cleanup_options(self.settings),
                                       lambda word: appsettings.ignore_word(self.settings, word))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if remember:
            self.settings.setValue("subtitles/cleanup_fixes", sorted(dialog.chosen_fixes()))
        chosen = dialog.chosen()

        def write(control):
            logs, problems = [], []
            for index, (path, data, language, fixes, skip, options, edits) in enumerate(chosen):
                control.report(index, len(chosen))
                try:
                    # A file changed since it was checked is left alone rather than overwritten.
                    if path.read_bytes() != data:
                        problems.append((path.name, tr("It changed since it was checked, so it was left alone.")))
                        continue
                    cleaned = clean(data, fixes, language, skip, options, edits)
                    if not cleaned.changes:
                        continue
                    temp = path.with_name(f".mediaflo-{path.name}")
                    temp.write_bytes(encoded(cleaned, data))
                    os.replace(temp, path)
                    logs.append({"original": str(path), "current": str(path), "renames": [], "created": [],
                                 "replaced": [{"path": str(path), "data": data}], "tags": None, "had_artwork": False, "artwork": None})
                except OSError as error:
                    problems.append((path.name, str(error)))
            control.report(len(chosen), len(chosen))
            return logs, problems

        self.run_worker(write, self.subtitles_cleaned, message="Cleaning up subtitles…", progress=True)

    def subtitles_cleaned(self, result):
        logs, problems = result
        if logs:
            self.history.record(plural(len(logs), "Cleaned up {v0} subtitle file", "Cleaned up {v0} subtitle files").format(v0=len(logs)), logs)
        self.refresh()
        self.load_current()
        message = plural(len(logs), "Cleaned up {v0} subtitle file. Undo puts it back.", "Cleaned up {v0} subtitle files. Undo puts them back.").format(v0=len(logs))
        if problems:
            ResultsDialog("Clean up subtitles", message, [(name, tr("Not changed"), problem) for name, problem in problems], self).exec()
        else:
            self.statusBar().showMessage(message, 8000)

    def fill_episode_order_menu(self, menu):
        """The kinds of episode order, for numbering the selected TV files' shows in one of them, and, when the
        selected files are all one show's, every order that show has. Below them, the same orders to renumber the
        files into, which renames them."""
        menu.clear()
        menu.setToolTipsVisible(True)
        self.open_order_menu = menu
        menu.addAction(tr("The files are numbered in:")).setEnabled(False)
        self.add_order_actions(menu, renumber=False)
        renumber = menu.addMenu(tr("Renumber the files into"))
        renumber.setToolTipsVisible(True)
        self.add_order_actions(renumber, renumber=True)

    def add_order_actions(self, menu, renumber):
        tip = (tr("Give the selected episodes their numbers in each show's own order of this kind; applying renames them.") if renumber
               else tr("Look the selected episodes up in each show's own order of this kind, and keep it for the show."))
        for kind, name in ORDER_KINDS.items():
            action = menu.addAction(tr(name), lambda kind=kind: self.set_episode_order(kind, renumber=renumber))
            action.setToolTip(tip)
        show = self.selected_show()
        if show is None:
            return
        key, series, source = show
        menu.addSeparator()
        menu.addAction(tr("{v0} on {v1}").format(v0=series, v1=SOURCE_NAMES.get(source, source))).setEnabled(False)
        orders = self.show_orders.get(key)
        if orders is None:
            menu.addAction(tr("Looking for other orders…")).setEnabled(False)
            self.load_show_orders()
            return
        if not orders:
            menu.addAction(tr("No other orders")).setEnabled(False)
        current = {item.episode_order for item in self.target_items()}
        for order, name, _ in orders:
            action = menu.addAction(name, lambda order=order, name=name: self.set_episode_order(chosen=(order, name), renumber=renumber))
            action.setCheckable(not renumber)
            action.setChecked(not renumber and current == {order})

    def selected_show(self):
        """(order_key(), series name, source) when the selected files are matched episodes of one show, else None."""
        shows = {(item.match_source or "tmdb", item.tmdb_id) for item in self.target_items()
                 if item.matched and item.kind == "tv" and item.tmdb_id is not None}
        items = self.target_items()
        if len(shows) != 1 or len(items) != sum(1 for item in items if item.matched and item.kind == "tv"):
            return None
        source, identifier = next(iter(shows))
        return order_key(source, identifier), items[0].values.get("series") or items[0].query, source

    def load_show_orders(self):
        """Look up the selected show's own episode orders in the background; the open Episode order menu shows them
        when they arrive."""
        show = self.selected_show()
        if show is None or show[0] in self.show_orders or show[0] in self.show_orders_loading:
            return
        key, _, source = show
        secret = "" if source == "tvmaze" else keystore.load_key(self.settings, source)
        if source != "tvmaze" and not secret:
            self.show_orders[key] = []
            return
        identifier = self.target_items()[0].tmdb_id
        languages = self.language_settings()
        self.show_orders_loading.add(key)
        worker = Worker(lambda: make_client(source, secret, *languages).episode_orders(identifier), secret)
        worker.signals.finished.connect(lambda orders, key=key: self.show_orders_loaded(key, orders))
        worker.signals.failed.connect(lambda _error, key=key: self.show_orders_loaded(key, []))
        worker.start(self.pool)

    def show_orders_loaded(self, key, orders):
        self.show_orders_loading.discard(key)
        self.show_orders[key] = orders
        menu = self.open_order_menu
        if menu is not None and shiboken6.isValid(menu) and menu.isVisible():
            self.fill_episode_order_menu(menu)

    def fill_match_order_menu(self, menu):
        """The kind of episode order Match all and Match selected start from, with the one in use ticked."""
        menu.clear()
        current = appsettings.episode_order_kind(self.settings)
        for kind, name in ORDER_KINDS.items():
            action = menu.addAction(tr(name), lambda kind=kind: self.settings.setValue("metadata/episode_order", kind))
            action.setCheckable(True)
            action.setChecked(kind == current)

    def set_episode_order(self, kind="aired", chosen=None, renumber=False):
        """Number the selected TV files' shows in their own order of `kind`, from ORDER_KINDS, or in the `chosen`
        (order, name) of their one show, and keep it for each show. A show without an order of that kind keeps its
        usual order, and its files are marked to check. With `renumber`, the files keep their episodes and get their
        numbers in that order instead, so applying renames them."""
        if self.busy:
            return
        self.save_current()
        items = [item for item in self.target_items() if item.matched and item.kind == "tv" and item.tmdb_id is not None
                 and not sidecar_kind(item.path)]
        if not items:
            QMessageBox.information(self, tr("Episode order"), tr("Select matched TV episodes first."))
            return
        shows = {}
        for item in items:
            shows.setdefault((item.match_source or "tmdb", item.tmdb_id), []).append(item)
        secrets = {source: "" if source == "tvmaze" else keystore.load_key(self.settings, source) for source, _ in shows}
        languages = self.language_settings()

        def refetch(control):
            tvmaze = make_client("tvmaze", "", *languages)
            outcomes, done = [], 0
            for (source, identifier), files in shows.items():
                client = make_client(source, secrets[source], *languages)
                key = order_key(source, identifier)
                try:
                    found = chosen if chosen is not None else order_of_kind(client.episode_orders(identifier), kind)
                except Exception as error:
                    outcomes += [(item, key, None, client.redact(error), None) for item in files]
                    continue
                for item in files:
                    if control.cancelled:
                        return outcomes
                    control.report(done, len(items))
                    done += 1
                    series = item.values.get("series") or item.query
                    candidate = Candidate({"id": identifier, "name": series}, item.match_confidence or "exact", source=source)
                    try:
                        numbers = None
                        if renumber and found is not None:
                            # The episode the file is now, by its usual numbers, then where it sits in the new order.
                            aired = client.aired_episode(identifier, item) if item.episode_order else (item.season, item.episode)
                            if aired is None:
                                raise ValueError(tr("{v0} cannot tell which episode this is in its current order.").format(v0=SOURCE_NAMES.get(source, source)))
                            numbers = client.order_position(identifier, found[0], *aired)
                        numbered = replace(item, season=numbers[0], episode=numbers[1]) if numbers else item
                        result = fetch_candidate(client, numbered, candidate, tvmaze, {key: found or ("", "")})
                        outcomes.append((item, key, found, result, numbers))
                    except Exception as error:
                        outcomes.append((item, key, found, client.redact(error), None))
            control.report(len(items), len(items))
            return outcomes

        self.run_worker(refetch, lambda outcomes: self.episode_order_fetched(outcomes, kind, chosen, renumber), "",
                        "Fetching episodes in the chosen order…", progress=True)

    def episode_order_fetched(self, outcomes, kind, chosen=None, renumber=False):
        rows, changed, missing = [], [], set()
        for item, key, found, outcome, numbers in outcomes:
            if isinstance(outcome, str):
                rows.append((item.path.name, tr("Kept previous match"), outcome))
                continue
            if found is not None:
                appsettings.remember_episode_order(self.settings, key, *found)
            if numbers:
                item.season, item.episode = numbers
            confidence = item.match_confidence
            self.set_match(item, outcome)
            item.match_confidence = confidence
            if found is None:
                item.status = "Check match: episode order — review"
                missing.add(key)
                rows.append((item.path.name, tr("Check match"), tr("{v0} has no {v1} for this show, so its usual order was used.").format(
                    v0=SOURCE_NAMES.get(item.match_source, item.match_source), v1=order_kind_words(kind))))
            elif confidence not in ("", "exact"):
                item.status = "Check match: title differs — review"
            changed.append(item)
        self.refresh()
        self.load_current()
        words = ("{v0} episode renumbered into {v1}; applying renames it.", "{v0} episodes renumbered into {v1}; applying renames them.") if renumber \
            else ("{v0} episode now uses {v1}.", "{v0} episodes now use {v1}.")
        message = plural(len(changed), *words).format(v0=len(changed), v1=chosen[1] if chosen and chosen[0] else order_kind_words(kind))
        if rows:
            ResultsDialog("Episode order", message, rows, self).exec()
        self.read_details_for_names(changed, "" if rows else message)

    def update_file_summary(self):
        """Show the selected file's details, reading them in the background the first time they're needed."""
        self.file_facts = []
        self.file_layout = None
        self.file_summary.setToolTip("")
        item = self.current
        if item is None:
            self.sync_review()
            return
        kind = sidecar_kind(item.path)
        self.properties_button.setEnabled(not kind)
        self.audio_languages_button.setEnabled(not kind)
        # Comparing tracks looks at the whole list, so the menu stays open to it beside a subtitle or image.
        for action in (self.audio_tracks_action, self.subtitle_tracks_action, self.track_names_action):
            action.setEnabled(not kind)
        self.track_order_action.setEnabled(not kind and item.path.suffix.lower() == ".mkv")
        if kind:
            self.file_summary.setText(tr("A subtitle listed on its own: applying it only renames it.") if kind == "subtitle"
                                      else tr("An image listed on its own: applying it only renames it."))
            self.sync_review()
            return
        self.file_layout = fast_start_state(item, appsettings.keep_fast_start(self.settings))
        if item.media is None:
            self.file_summary.setText(tr("Reading video details…"))
            self.read_file_details(item)
            self.sync_review()
            return
        details = item.media
        if details and "audio_track_count" not in details:
            self.read_file_details(item)
        audio_count = details.get("audio_track_count") or 0
        audio = " ".join(filter(None, (details.get("audio"), details.get("channels"))))
        language = details.get("language") or ""
        languages = []
        seen = set()
        for code in filter(None, (language, *(details.get("languages") or "").split("+"))):
            identity = QLocale.codeToLanguage(code.lower())
            key = code if identity == QLocale.Language.AnyLanguage else identity
            if key in seen:
                continue
            seen.add(key)
            if code != language:
                languages.append(code)
        audio_tip = language_tip = ""
        if "audio_track_count" in details and details["audio_track_count"] is None:
            audio_tip = tr("The audio track count could not be read.")
        if audio_count:
            audio = audio or tr("Unknown audio format")
            language = language or tr("Unknown language")
        if audio_count > 1:
            audio += f" +{audio_count - 1}"
            audio_tip = tr("Other audio tracks: {v0}").format(v0=audio_count - 1)
        if languages:
            language = f"{language or tr('Unknown language')} +{len(languages)}"
            language_tip = tr("Other audio languages: {v0}").format(v0=", ".join(languages))
        facts = (
            ("video", "Video", " · ".join(filter(None, (details.get("resolution"), details.get("codec"), details.get("hdr")))), ""),
            ("audio", "Audio", audio, audio_tip),
            ("language", "Language", language, language_tip),
            ("size", "Size", file_size_text(item.path, appsettings.size_units(self.settings)), ""),
        )
        self.file_facts = [{"kind": key, "label": tr(label), "value": value, **({"tip": tip} if tip else {})}
                           for key, label, value, tip in facts if value]
        summary = " · ".join([fact["value"] for fact in self.file_facts] + ([self.file_layout[1]] if self.file_layout else []))
        self.file_summary.setText(summary or tr("The video details could not be read. Open Media properties for its tracks."))
        self.file_summary.setToolTip(self.file_layout[2] if self.file_layout else "")
        self.sync_review()

    def read_file_details(self, item):
        """Read one file's video details without stopping the window; a file being written waits until it is done."""
        if id(item) in self.details_reading or self.jobs.locked(item):
            return
        self.details_reading.add(id(item))
        path = item.path
        previous = item.media
        worker = Worker(lambda: read_media_details(path))
        worker.signals.finished.connect(lambda details: self.file_details_read(item, previous, details))
        worker.signals.failed.connect(lambda _error: self.file_details_read(item, previous, None))
        worker.start(self.pool)

    def file_details_read(self, item, previous, details):
        # A read can finish after its window has closed.
        if not shiboken6.isValid(self.file_summary):
            return
        self.details_reading.discard(id(item))
        # Details read for names in the meantime, or after the file was written, are newer.
        if item.media is previous and not self.jobs.locked(item):
            # Keep old details if a restored file's track count can't be read, without retrying at every selection.
            if details is not None:
                item.media = details
            elif previous:
                item.media = {**previous, "audio_track_count": None}
            else:
                item.media = {}
        self.refresh_statuses()
        if item is self.current:
            self.update_file_summary()

    def update_field_states(self):
        item = self.current
        if item is None:
            self.sync_review()
            return
        # A subtitle or image has no tags, so its fields only show what it was matched to.
        sidecar = bool(sidecar_kind(item.path))
        changed = []
        for name, editor in self.editors.items():
            value = self.current_value(name)
            existing = item.existing.get(name, "")
            locked = self.locks[name].isChecked()
            editor.setProperty("changed", not locked and value != existing)
            editor.style().unpolish(editor)
            editor.style().polish(editor)
            if not locked and value != existing and not sidecar:
                changed.append(tr(FIELDS[name][0]))
            proposed = item.proposed.get(name, "")
            self.reset_buttons[name].setEnabled(item.matched and value != proposed and not sidecar)
            self.locks[name].setEnabled(not sidecar)
            editor.setEnabled(not locked and not sidecar)
            note = self.field_notes[name]
            # Only say what is in the file when it differs from what will be written.
            if locked:
                text = tr("Kept as it is in the file: {v0}").format(v0=existing or tr("(empty)"))
            elif existing and value != existing:
                text = tr("In the file now: {v0}").format(v0=existing)
            elif name == "content_rating" and value and value == proposed and item.values.get("content_rating_country"):
                text = tr("Rating for {v0}, from the country in Settings → Matching & metadata").format(v0=item.values["content_rating_country"])
            else:
                text = ""
            note.setText(note.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(editor.width(), 200)))
            note.setToolTip(existing or tr("No embedded value"))
            note.setVisible(bool(text))
        renamed = item.filename and self.filename.text().strip() != item.path.name
        self.filename_note.setText(tr("Now: {v0}").format(v0=item.path.name) if renamed else "")
        self.filename_note.setVisible(bool(renamed))
        self.episode_card.setVisible(item.kind == "tv" or any(self.current_value(name) for name in ("series", "season", "episode", "episode_id", "network")))
        if sidecar:
            set_banner(self.metadata_banner, "muted", tr("Only the name changes"),
                       tr("Subtitles and images have no tags. Matching proposes their name from these details."))
        elif changed:
            set_banner(self.metadata_banner, "rename", plural(len(changed), "{v0} field will change when you apply", "{v0} fields will change when you apply").format(v0=len(changed)),
                       ", ".join(changed) + ". " + tr("Keep leaves a field as it is in the file."))
        else:
            set_banner(self.metadata_banner, "muted", tr("The file's tags stay as they are"), tr("Edit a field to change it, or match the file to fill them in."))
        self.sync_review()

    def reset_field(self, name):
        item = self.current
        if item is None or not item.matched:
            return
        value = item.proposed.get(name, "")
        editor = self.editors[name]
        if isinstance(editor, QTextEdit):
            editor.setPlainText(value)
        else:
            editor.setText(value)

    def artwork_targets(self):
        """The files an artwork change applies to: the current one, and with Apply to all, every selected file."""
        item = self.current
        if item is None:
            return []
        others = [other for other in self.target_items() if other is not item] if self.artwork_all.isChecked() else []
        return [item, *others]

    def report_artwork_batch(self, count):
        if count > 1:
            self.statusBar().showMessage(plural(count, "Changed the artwork of {v0} file.", "Changed the artwork of {v0} files.").format(v0=count), 6000)

    def update_artwork_scope(self):
        selected = len(self.target_items())
        self.artwork_all.setVisible(selected > 1)
        self.artwork_all.setText(tr("Apply to all {v0} selected files").format(v0=selected))

    def artwork_mode_changed(self, index):
        item = self.current
        if item is None or self.busy:
            return
        choice = self.artwork_mode.itemData(index)
        # A chosen image only applies to files that have one; the others keep their choice.
        targets = [target for target in self.artwork_targets() if not target.lock_artwork or target is item]
        targets = [target for target in targets if choice != "custom" or target.custom_artwork is not None]
        for target in targets:
            target.artwork_choice = choice
        self.update_artwork_preview()
        self.report_artwork_batch(len(targets))

    def artwork_lock_clicked(self, checked):
        """Lock or unlock the artwork of every file the change applies to. Only a click does this, not loading a file."""
        targets = self.artwork_targets()
        for target in targets:
            target.lock_artwork = checked
        self.report_artwork_batch(len(targets))

    def update_artwork_preview(self):
        item = self.current
        self.update_poster_controls()
        self.update_artwork_scope()
        if item is None:
            self.sync_review()
            return
        sidecar = bool(sidecar_kind(item.path))
        self.artwork_lock.setEnabled(not sidecar)
        if sidecar:
            for control in (self.artwork_mode, self.artwork_tmdb, self.artwork_local, self.artwork_frame):
                control.setEnabled(False)
            self.artwork_sharp = None
            self.artwork_label.clear()
            self.artwork_label.setText(tr("No artwork"))
            self.artwork_info.setText("")
            self.artwork_hint.setText("")
            set_banner(self.artwork_banner, "muted", tr("No artwork for this file"),
                       tr("Subtitles and images listed on their own are only renamed."))
            self.sync_review()
            return
        locked = self.artwork_lock.isChecked()
        choice = item.artwork_choice
        if locked or choice == "keep" or (choice in {"auto", "custom"} and not item.artwork):
            data = item.existing_artwork_data
            source = "Embedded in media file" if item.existing_artwork else "No artwork"
        elif choice == "remove":
            data = None
            source = "No artwork — embedded artwork will be removed"
        else:
            data = item.artwork
            source = item.artwork_source or "Selected artwork"
        pixmap = QPixmap()
        if data and pixmap.loadFromData(data):
            # The inspector shows cover art up to 128 × 173; the larger thumbnail keeps it sharp when scaled.
            self.artwork_sharp = sharp_thumbnail(pixmap, 170, 225)
            self.artwork_label.setPixmap(pixmap.scaled(136, 136, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            source += tr("\n{v0} × {v1} pixels").format(v0=pixmap.width(), v1=pixmap.height())
        else:
            self.artwork_sharp = None
            self.artwork_label.clear()
            self.artwork_label.setText("Preview unavailable" if data else "No artwork")
            if data:
                source += "\nResolution unavailable"
        if locked:
            source += "\nLocked: existing artwork will be preserved."
        self.artwork_info.setText(source)
        self.artwork_mode.blockSignals(True)
        self.artwork_mode.setCurrentIndex(self.artwork_mode.findData(choice))
        self.artwork_mode.blockSignals(False)
        self.artwork_mode.model().item(self.artwork_mode.findData("custom")).setEnabled(item.custom_artwork is not None)
        can_browse = item.matched and item.tmdb_id is not None
        self.artwork_tmdb.setEnabled(not locked and can_browse)
        source = SOURCE_NAMES.get(item.match_source, "")
        self.artwork_tmdb.setText(tr("Browse artwork"))
        self.artwork_tmdb.setToolTip("Choose a poster or episode image from the matched source." if can_browse
                                     else "Match the file first.")
        self.artwork_hint.setText("Unlock artwork to choose a different option." if locked else
                                  "Match this file to browse its artwork." if not can_browse else
                                  "Changes are written when you apply the file.")
        self.artwork_mode.setEnabled(not locked)
        self.artwork_local.setEnabled(not locked)
        self.artwork_frame.setEnabled(not locked)
        if locked:
            set_banner(self.artwork_banner, "muted", tr("The embedded artwork is kept"), tr("Untick Keep existing artwork to change it."))
        elif choice == "remove":
            set_banner(self.artwork_banner, "orange", tr("The embedded artwork will be removed"), tr("Existing sidecar files are not deleted."))
        elif choice in {"auto", "custom"} and item.artwork:
            set_banner(self.artwork_banner, "rename", tr("New cover art will be written"), self.artwork_info.text().replace("\n", " · "))
        else:
            set_banner(self.artwork_banner, "muted", tr("The artwork stays as it is") if item.existing_artwork else tr("No artwork"),
                       tr("Browse, choose a file, or grab a frame to add one.") if not item.existing_artwork else "")
        self.sync_review()

    def choose_local_artwork(self):
        item = self.current
        if item is None or self.artwork_lock.isChecked():
            return
        filename, _ = QFileDialog.getOpenFileName(self, tr("Choose artwork"), str(item.path.parent), tr("Images (*.jpg *.jpeg *.png)"))
        if not filename:
            return
        try:
            data, image_type = read_image_file(filename)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, tr("Invalid artwork"), str(error))
            return
        targets = [target for target in self.artwork_targets() if target is item or not target.lock_artwork]
        for target in targets:
            target.custom_artwork, target.custom_artwork_type = data, image_type
            target.custom_artwork_source = tr("Local image: {v0}").format(v0=Path(filename).name)
            target.artwork_choice = "custom"
        self.update_artwork_preview()
        self.report_artwork_batch(len(targets))

    def grab_frame_artwork(self):
        """Take a frame from the current video, or from every selected video at the same time, as artwork."""
        self.save_current()
        item = self.current
        if item is None or self.busy or item.lock_artwork or sidecar_kind(item.path):
            return
        path = item.path
        self.run_worker(lambda: video_info(path), lambda info: self.show_frame_grab(item, info), message="Reading the video…")

    def show_frame_grab(self, item, info):
        selected = [target for target in self.target_items() if not target.lock_artwork and not sidecar_kind(target.path)]
        everything = [target for target in self.items if not target.lock_artwork and not self.jobs.locked(target) and not sidecar_kind(target.path)]
        dialog = FrameGrabDialog(item.path, info, len(selected), len(everything), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.selection:
            self.use_frame(item, dialog.selection, dialog.seconds)
            return
        targets = everything if dialog.scope() == "all" else selected
        seconds = dialog.seconds

        def grab_all(control):
            frames = []
            for index, target in enumerate(targets):
                if control.cancelled:
                    break
                control.report(index, len(targets))
                try:
                    target_info = video_info(target.path)
                    moment = min(seconds, max(target_info["duration"] - 1, 0))
                    frames.append((target, grab_frame(target.path, moment, target_info["stream"]), moment, ""))
                except RuntimeError as error:
                    frames.append((target, None, seconds, str(error)))
            control.report(len(targets), len(targets))
            return frames

        self.run_worker(grab_all, self.frames_grabbed, message="Taking frames…", progress=True)

    def use_frame(self, item, frame, seconds):
        item.custom_artwork, item.custom_artwork_type = frame
        item.custom_artwork_source = tr("Frame at {v0}").format(v0=timestamp(seconds))
        item.artwork_choice = "custom"
        if self.current is item:
            self.load_current()

    def frames_grabbed(self, frames):
        problems = []
        for item, frame, seconds, error in frames:
            if frame is None:
                problems.append((item.path.name, tr("Not taken"), error))
            else:
                self.use_frame(item, frame, seconds)
        self.refresh()
        taken = sum(frame is not None for _, frame, _, _ in frames)
        summary = plural(taken, "Took a frame from {v0} file.", "Took frames from {v0} files.").format(v0=taken)
        if problems:
            ResultsDialog("Grab frames", summary, problems, self).exec()
        else:
            self.statusBar().showMessage(summary, 8000)

    def choose_tmdb_artwork(self):
        self.save_current()
        item = self.current
        if item is None or item.lock_artwork or not item.matched or item.tmdb_id is None:
            return
        source = item.match_source or self.metadata_source()
        key = "" if source == "tvmaze" else keystore.load_key(self.settings, source)
        if source != "tvmaze" and not key:
            self.explain_settings(tr("API key needed"), tr("Add your {v0} API key in Settings → Matching & metadata first.").format(v0=SOURCE_NAMES[source]), "metadata")
            return
        signature = (item.kind, item.tmdb_id, item.season, item.episode)
        languages = self.language_settings()
        series = item.values.get("series") or item.query

        def load_options():
            client = make_client(source, key, *languages)
            # Stills are found by the episode's usual numbers, which differ from the file's in another episode order.
            aired = client.aired_episode(item.tmdb_id, item) if signature[0] == "tv" else signature[2:]
            options = client.artwork_options(signature[0], signature[1], *(aired or signature[2:]))
            if signature[0] == "tv" and source != "tvmaze" and aired is not None:
                still = tvmaze_still_option(make_client("tvmaze", "", *languages), series, *aired)
                options = [*options, still] if still else options
            return options

        self.run_worker(load_options, lambda options: self.show_artwork_options(item, signature, source, key, options),
                        key, "Loading artwork options…")

    def show_artwork_options(self, item, signature, source, key, options):
        if not any(candidate is item for candidate in self.items) or not item.matched or signature != (item.kind, item.tmdb_id, item.season, item.episode):
            return
        if not any(option.get("file_path") for option in options):
            QMessageBox.information(self, tr("Artwork"), tr("No alternative artwork is available for this title."))
            return
        dialog = ArtworkPicker(options, make_client(source, key, *self.language_settings()), self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selection:
            item.custom_artwork, item.custom_artwork_type = dialog.selection
            item.custom_artwork_source = SOURCE_NAMES[dialog.selection_source]
            item.artwork_choice = "custom"
            if self.current is item:
                self.update_artwork_preview()

    def refresh_subtitles(self):
        self.subtitle_list.set_entries([], {})
        self.details.setTabText(self.details.indexOf(self.subtitle_tab), tr("Subtitles"))
        self.subtitle_hint.clear()
        # Renaming subtitles with videos is a batch choice that does not apply to a subtitle or image listed on its own.
        self.subtitles.setVisible(self.current is None or not sidecar_kind(self.current.path))
        if self.current is None:
            self.show_subtitle_banner("muted", tr("Select a file to see its subtitles."))
            return
        kind = sidecar_kind(self.current.path)
        if kind == "image":
            self.show_subtitle_banner("muted", tr("This image is listed on its own and has no subtitles."))
            return
        if not kind and not self.subtitles.isChecked():
            self.show_subtitle_banner("muted", tr("Subtitle renaming is off for this batch. Turn it on above to rename matching subtitles."))
            return
        try:
            entries = subtitle_entries(self.current, self.filename.text().strip(), self.subtitle_options(), self.items)
        except OSError as error:
            self.show_subtitle_banner("red", tr("Could not inspect subtitles: {v0}").format(v0=error))
            return
        if not entries:
            self.show_subtitle_banner("muted", tr("No linked subtitles. They must be in the same folder and match this video's name or episode."))
            return
        self.show_subtitle_banner(*(own_summary_state(entries[0]) if kind else summary_state(entries)))
        blocked = sum(entry.blocking for entry in entries)
        self.details.setTabText(self.details.indexOf(self.subtitle_tab), tr("Subtitles") + (f"  ⚠ {blocked}" if blocked else ""))
        selected = len(self.target_items())
        if selected > 1:
            self.subtitle_hint.setText(tr("{v0} files are selected: a change below also applies to their subtitles named the same way.").format(v0=selected))
        else:
            self.subtitle_hint.setText(tr("If a subtitle's language, CC/SDH, or Forced was read wrongly, change it on its card."))
        self.subtitle_list.set_entries(entries, self.current.subtitle_overrides)
        self.sync_review()

    def update_inspector_header(self):
        """Name the file being reviewed, what it will be called, and what it is matched to."""
        item = self.current
        if item is None:
            self.sync_review()
            return
        parts = []
        if item.filename and item.filename != item.path.name:
            parts.append("→ " + html.escape(item.filename))
        if item.matched:
            parts.append(html.escape(tr("matched to {v0} {v1}").format(v0=SOURCE_NAMES.get(item.match_source, ""), v1=item.tmdb_id)))
        else:
            parts.append(html.escape(tr("not matched yet")))
        muted = self.palette().color(QPalette.ColorRole.PlaceholderText).name()
        self.inspector_header.setText(f"<b>{html.escape(item.path.name)}</b><br><span style='color: {muted}'>{' · '.join(parts)}</span>")
        self.sync_review()

    def show_subtitle_banner(self, level, headline, details=""):
        set_banner(self.subtitle_banner, level, headline, details)
        self.sync_review()

    def override_subtitle(self, entry, **changes):
        """Use a language or CC/SDH chosen by hand for a subtitle of the current file. With several files selected,
        the other files' subtitles whose names were read the same way (same language and CC/SDH) get the same
        change, so a batch of subtitles without a language can be set to French at once."""
        item = self.current
        if item is None or self.busy:
            return
        self.save_current()
        targets = [(item, entry)]
        others = [other for other in self.target_items() if other is not item]
        kind = subtitle_kind(entry)
        try:
            alike = [found.path for found in subtitle_entries(item, self.filename.text().strip(), self.subtitle_options(), self.items)
                     if subtitle_kind(found) == kind] if others else []
        except OSError:
            alike = []
        unclear = 0
        for other in others:
            try:
                entries = subtitle_entries(other, other.filename or other.path.name, self.subtitle_options(), self.items)
            except OSError:
                continue
            matching = [found for found in entries if subtitle_kind(found) == kind]
            # Several subtitles read the same way are paired in name order, as long as each file has as many.
            if len(matching) == 1:
                targets.append((other, matching[0]))
            elif matching and len(matching) == len(alike) and entry.path in alike:
                targets.append((other, matching[alike.index(entry.path)]))
            elif matching:
                unclear += 1
        # A subtitle listed on its own ends its name with its language, so a proposed name follows the change.
        proposals = {id(target): self.proposal(target) for target, _ in targets if sidecar_kind(target.path)}
        changed = [target for target, found in targets if self.set_subtitle_override(target, found, changes)]
        for target in changed:
            old = proposals.get(id(target))
            if target.matched and old is not None and target.filename == old:
                target.filename = self.proposal(target) or target.filename
        if any(target is item for target in changed) and sidecar_kind(item.path):
            self.filename.setText(item.filename)
            self.update_inspector_header()
            self.update_field_states()
        if unclear:
            self.statusBar().showMessage(plural(unclear, "{v0} selected file has a different number of subtitles named this way, so it was left alone.",
                                                "{v0} selected files have a different number of subtitles named this way, so they were left alone.").format(v0=unclear), 10000)
        if not changed:
            return
        if others:
            message = plural(len(changed), "Changed {v0} subtitle in the selected files.", "Changed {v0} subtitles in the selected files.").format(v0=len(changed))
            if unclear:
                message += " " + self.statusBar().currentMessage()
            self.statusBar().showMessage(message, 10000)
        # The table is rebuilt after the signal that asked for it has finished.
        QTimer.singleShot(0, self.refresh_after_subtitle_change)

    def exclude_subtitle(self, index):
        item = self.current
        if item is None or self.busy or sidecar_kind(item.path) or not 0 <= index < len(self.subtitle_list.cards):
            return
        entry = self.subtitle_list.cards[index].entry
        self.save_current()
        choice = dict(item.subtitle_overrides.get(str(entry.path), {}))
        if choice.get("skip"):
            return
        choice["skip"] = True
        item.subtitle_overrides[str(entry.path)] = choice
        self.refresh()
        self.refresh_subtitles()
        self.statusBar().showMessage(tr("Stopped linking {v0} to this video.").format(v0=entry.path.name), 10000)

    def trash_subtitle(self, index):
        item = self.current
        if item is None or self.busy or not 0 <= index < len(self.subtitle_list.cards):
            return
        entry = self.subtitle_list.cards[index].entry
        if not move_to_trash(entry.path):
            QMessageBox.warning(self, tr("Could not move subtitle to trash"), tr("The subtitle could not be moved to the trash."))
            return
        self.save_current()
        for target in self.items:
            target.subtitle_overrides.pop(str(entry.path), None)
        if sidecar_kind(item.path):
            row = self.items.index(item)
            self.items.pop(row)
            self.queue_order = [queued for queued in self.queue_order if queued is not item]
            self.item_baselines.pop(id(item), None)
            self.current = None
            self.refresh()
            if self.items:
                self.table.selectRow(min(row, len(self.items) - 1))
                self.current = self.items[min(row, len(self.items) - 1)]
            self.load_current()
        else:
            self.refresh()
            self.refresh_subtitles()
        self.statusBar().showMessage(tr("Moved {v0} to the trash.").format(v0=entry.path.name), 10000)

    @staticmethod
    def set_subtitle_override(item, entry, changes):
        """Apply `changes` to one subtitle's override. A choice that matches the subtitle's name, or an empty
        language, removes it. Returns whether anything changed."""
        old = item.subtitle_overrides.get(str(entry.path), {})
        choice = dict(old)
        for key, value in changes.items():
            value = value.strip().lower() if key == "language" else value
            detected = {"language": entry.detected_language, "captions": entry.detected_captions, "forced": entry.detected_forced}[key]
            if value == detected or value == "":
                choice.pop(key, None)
            else:
                choice[key] = value
        if choice == old:
            return False
        if choice:
            item.subtitle_overrides[str(entry.path)] = choice
        else:
            item.subtitle_overrides.pop(str(entry.path), None)
        return True

    def refresh_after_subtitle_change(self):
        self.refresh()
        self.refresh_subtitles()

    def show_media_properties(self):
        if self.busy or self.current is None or sidecar_kind(self.current.path):
            return
        path = self.current.path
        self.run_worker(lambda: probe_media(path),
                        lambda data: MediaPropertiesDialog(path, data, self, appsettings.size_units(self.settings)).exec(),
                        message="Reading media properties…")

    def show_track_comparison(self):
        if self.busy or not self.items:
            return
        files = [(item.path, linked_subtitle_labels(self.subtitle_cache.get(id(item), []))) for item in self.items if not sidecar_kind(item.path)]
        if not files:
            return
        self.run_worker(lambda: read_track_languages(files), lambda results: TrackComparisonDialog(results, self).exec(),
                        message="Comparing audio and subtitle tracks…")

    def read_tracks(self, then, message="Reading audio tracks…"):
        """Probe the selected files, or the current one, in the background, then call `then` with (item, probe data or
        None, error) for each."""
        self.save_current()
        targets = self.target_items() or ([self.current] if self.current is not None else [])
        targets = [target for target in targets if not sidecar_kind(target.path)]
        if self.busy or not targets:
            return

        def read_all(control):
            results = []
            for index, target in enumerate(targets):
                if control.cancelled:
                    break
                control.report(index, len(targets))
                try:
                    results.append((target, probe_media(target.path), ""))
                except RuntimeError as error:
                    results.append((target, None, str(error)))
            return results

        self.run_worker(read_all, then, message=tr(message), progress=True)

    def read_audio_tracks(self, then):
        """Read the audio tracks of the selected files, or the current one, in the background, then call `then` with
        (item, tracks or None, error) for each."""
        self.read_tracks(lambda results: then([(target, audio_tracks(data) if data is not None else None, error)
                                               for target, data, error in results]))

    def change_audio_tracks(self):
        """Remove audio tracks from the selected files, or choose their default track; every file gets the same choice."""
        self.read_audio_tracks(self.show_audio_tracks)

    def change_audio_languages(self):
        """Change the language of audio tracks in the selected files, in place; every file gets the same choice."""
        self.read_tracks(self.show_audio_languages)

    def change_subtitle_tracks(self):
        """Change the language and flags of the subtitle tracks embedded in the selected files, in place."""
        self.read_tracks(self.show_subtitle_tracks, "Reading subtitle tracks…")

    def change_track_names(self):
        """Rename or clear the names of audio and subtitle tracks in the selected MKV files, in place."""
        self.read_tracks(self.show_track_names, "Reading track names…")

    def change_track_order(self):
        if self.busy:
            return
        targets = [target for target in self.target_items() if not sidecar_kind(target.path)]
        if len(targets) != 1:
            QMessageBox.information(self, tr("Track order"), tr("Select one MKV file at a time to change its track order."))
            return
        if targets[0].path.suffix.lower() != ".mkv":
            QMessageBox.information(self, tr("Track order"), tr("Track order can only be changed in MKV files."))
            return
        self.read_tracks(self.show_track_order, "Reading track order…")

    def show_track_order(self, results):
        if not results or self.last_cancelled:
            return
        target, data, error = results[0]
        if data is None:
            QMessageBox.warning(self, tr("Track order"), error)
            return
        streams = mkv_track_streams(data)
        if len(streams) < 2:
            QMessageBox.information(self, tr("Track order"), tr("This file has fewer than two tracks."))
            return
        kinds = {"video": tr("Video"), "audio": tr("Audio"), "subtitle": tr("Subtitle")}
        rows = []
        for position, stream in enumerate(streams):
            tags = stream.get("tags") or {}
            language = (tags.get("language") or "").upper()
            title = tags.get("title") or tags.get("name") or ""
            details = [kinds.get(stream.get("codec_type"), tr("Other")), (stream.get("codec_name") or "").upper(), language, title]
            rows.append((position, " · ".join(value for value in details if value)))
        dialog = TrackOrderDialog(target.path.name, rows, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        order = dialog.track_order()
        if order != list(range(len(order))):
            self.run_track_order(target, order)

    def run_track_order(self, target, order):
        logs = []

        def change_all(control):
            control.describe(file=target.path.name, index=0, count=1, percent=0)

            def report(percent):
                control.report(percent, 100)
                control.describe(file=target.path.name, index=0, count=1, percent=percent)

            try:
                previous_order = reorder_mkv_tracks(target.path, order, report, lambda: control.cancelled)
            except Cancelled:
                outcome = (target, tr("Not changed"), tr("Cancelled before the file was replaced."), None)
            except RuntimeError as error:
                outcome = (target, tr("Failed"), str(error), None)
            else:
                logs.append({"original": str(target.path), "current": str(target.path), "renames": [], "created": [],
                             "tags": None, "had_artwork": False, "artwork": None, "track_order": previous_order})
                outcome = (target, tr("Done"), "", read_media_details(target.path))
            return [outcome]

        def finished(outcomes, cancelled):
            if logs:
                self.history.record(tr("Reordered the tracks of one file"), logs)
            self.audio_tracks_changed(outcomes, title="Track order",
                                      words=("Reordered the tracks of {v0} file.", "Reordered the tracks of {v0} files."))

        self.run_job(tr("Reordering tracks in {v0}").format(v0=target.path.name), [target], change_all, finished)

    def subtitle_languages(self, target, data):
        """The languages of a file's embedded subtitles and of the subtitle files linked to it."""
        from .health import bibliographic
        languages = [track["language"] for track in subtitle_tracks(data) if not track["forced"]]
        languages += [entry.language for entry in self.subtitle_cache.get(id(target), []) if entry.language and not entry.forced]
        return [bibliographic(language) for language in languages]

    def show_audio_languages(self, results):
        from .health import subtitle_suggestion
        if not results or self.last_cancelled:
            return
        readable = [(target, audio_tracks(data), data) for target, data, _ in results if data is not None and audio_tracks(data)]
        skipped = [(target.path.name, tr("Not changed"), error or tr("It has no audio tracks."))
                   for target, data, error in results if data is None or not audio_tracks(data)]
        if not readable:
            QMessageBox.warning(self, tr("Audio languages"), "\n".join(f"{name}: {details}" for name, _, details in skipped))
            return
        # Each kind of track with no language is offered the language the subtitles of every file that has it share.
        languages = {}
        for target, tracks, data in readable:
            found = self.subtitle_languages(target, data)
            for track in tracks:
                if not track["language"]:
                    languages.setdefault(track_kind(track), []).append(subtitle_suggestion(found))
        suggestions = {kind: codes[0] for kind, codes in languages.items() if codes[0] and len(set(codes)) == 1}
        dialog = AudioLanguagesDialog([(target.path.name, tracks) for target, tracks, _ in readable], self, suggestions)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        work = []
        for (target, _, _), (name, changes, reason) in zip(readable, dialog.plans()):
            if reason:
                skipped.append((name, tr("Not changed"), reason))
            else:
                work.append((target, {index: {"language": code} for index, code in changes.items()}))
        self.run_track_edits(work, skipped, "Audio languages",
                             ("Change the audio languages of {v0} file", "Change the audio languages of {v0} files"),
                             ("Changed the audio languages of {v0} file.", "Changed the audio languages of {v0} files."))

    def show_subtitle_tracks(self, results):
        from .mkv import MKV_SUFFIXES
        if not results or self.last_cancelled:
            return
        readable = [(target, subtitle_tracks(data)) for target, data, _ in results if data is not None and subtitle_tracks(data)]
        skipped = [(target.path.name, tr("Not changed"), error or tr("It has no embedded subtitle tracks."))
                   for target, data, error in results if data is None or not subtitle_tracks(data)]
        if not readable:
            QMessageBox.information(self, tr("Subtitle tracks"), "\n".join(f"{name}: {details}" for name, _, details in skipped))
            return
        dialog = SubtitleTracksDialog([(target.path.name, tracks, target.path.suffix.lower() in MKV_SUFFIXES) for target, tracks in readable], self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        work = []
        for (target, _), (name, edits, reason) in zip(readable, dialog.plans()):
            if reason:
                skipped.append((name, tr("Not changed"), reason))
            else:
                work.append((target, edits))
        self.run_track_edits(work, skipped, "Subtitle tracks",
                             ("Change the subtitle tracks of {v0} file", "Change the subtitle tracks of {v0} files"),
                             ("Changed the subtitle tracks of {v0} file.", "Changed the subtitle tracks of {v0} files."))

    def show_track_names(self, results):
        from .mkv import MKV_SUFFIXES
        if not results or self.last_cancelled:
            return
        readable = [(target, [dict(state, index=index) for index, state in track_state(data).items()]) for target, data, _ in results if data is not None]
        skipped = [(target.path.name, tr("Not changed"), error) for target, data, error in results if data is None]
        if not readable:
            QMessageBox.warning(self, tr("Track names"), "\n".join(f"{name}: {details}" for name, _, details in skipped))
            return
        dialog = TrackNamesDialog([(target.path.name, tracks, target.path.suffix.lower() in MKV_SUFFIXES) for target, tracks in readable], self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        work = []
        for (target, _), (name, edits, reason) in zip(readable, dialog.plans()):
            if reason:
                skipped.append((name, tr("Not changed"), reason))
            else:
                work.append((target, edits))
        self.run_track_edits(work, skipped, "Track names",
                             ("Change the track names of {v0} file", "Change the track names of {v0} files"),
                             ("Changed the track names of {v0} file.", "Changed the track names of {v0} files."))

    def run_track_edits(self, work, skipped, title, job_words, done_words):
        """Make the track changes in `work`, [(item, {stream index: {field: value}})], in the write queue, and keep
        what each file had before so Undo can put it back."""
        if not work:
            if skipped:
                self.show_results(title, plural(0, *done_words).format(v0=0), skipped)
            return
        logs = []

        def change_all(control):
            outcomes = []
            for number, (target, edits) in enumerate(work):
                if control.cancelled:
                    break
                control.report(number, len(work))
                control.describe(file=target.path.name, index=number, count=len(work), percent=0)
                try:
                    before = edit_tracks(target.path, edits)
                except RuntimeError as error:
                    outcomes.append((target, tr("Failed"), str(error), None))
                    continue
                logs.append({"original": str(target.path), "current": str(target.path), "renames": [], "created": [], "tags": None,
                             "had_artwork": False, "artwork": None, "tracks": before})
                outcomes.append((target, tr("Done"), "", read_media_details(target.path)))
            return outcomes

        def finished(outcomes, cancelled):
            if logs:
                self.history.record(plural(len(logs), *done_words).format(v0=len(logs)).rstrip("."), logs)
            self.audio_tracks_changed(outcomes, skipped, title, done_words)

        self.run_job(plural(len(work), *job_words).format(v0=len(work)), [target for target, _ in work], change_all, finished)

    def show_audio_tracks(self, results):
        if not results or self.last_cancelled:
            return
        readable = [(target, tracks) for target, tracks, _ in results if tracks]
        skipped = [(target.path.name, tr("Not changed"), error or tr("It has no audio tracks."))
                   for target, tracks, error in results if not tracks]
        if not readable:
            QMessageBox.warning(self, tr("Remove audio tracks"), "\n".join(f"{name}: {details}" for name, _, details in skipped))
            return
        dialog = AudioTracksDialog([(target.path.name, tracks) for target, tracks in readable], self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        trash = dialog.trash.isChecked()
        work = []
        for (target, _), (name, keep, default, reason) in zip(readable, dialog.plans()):
            if reason:
                skipped.append((name, tr("Not changed"), reason))
            else:
                work.append((target, keep, default))

        def change_all(control):
            outcomes = []
            for number, (target, keep, default) in enumerate(work):
                if control.cancelled:
                    break

                def report(percent, number=number, name=target.path.name):
                    control.report(number * 100 + percent, len(work) * 100)
                    control.describe(file=name, index=number, count=len(work), percent=percent)

                report(0)
                try:
                    remove_audio_tracks(target.path, keep, default, trash, report, lambda: control.cancelled)
                except Cancelled:
                    outcomes.append((target, tr("Not changed"), tr("Cancelled before the file was replaced."), None))
                    break
                except RuntimeError as error:
                    outcomes.append((target, tr("Failed"), str(error), None))
                    continue
                outcomes.append((target, tr("Done"), tr("Moved the original to the trash.") if trash else "", read_media_details(target.path)))
            return outcomes

        self.run_job(plural(len(work), "Remove audio tracks from {v0} file", "Remove audio tracks from {v0} files").format(v0=len(work)),
                     [target for target, _, _ in work], change_all, lambda outcomes, cancelled: self.audio_tracks_changed(outcomes, skipped))

    def audio_tracks_changed(self, outcomes, skipped, title="Remove audio tracks",
                             words=("Changed the audio tracks of {v0} file.", "Changed the audio tracks of {v0} files.")):
        for target, result, _, details in outcomes:
            if result == tr("Done") and details is not None:
                old = self.proposal(target)
                target.media = details
                new = self.proposal(target)
                if new is not None and target.filename == old:
                    target.filename = new
        self.finish_job([target for target, *_ in outcomes])
        done = sum(result == tr("Done") for _, result, _, _ in outcomes)
        summary = plural(done, *words).format(v0=done)
        rows = [(target.path.name, result, details) for target, result, details, _ in outcomes] + skipped
        if len(rows) > 1 or done != len(rows):
            self.show_results(title, summary, rows)
        else:
            self.statusBar().showMessage(summary, 8000)
