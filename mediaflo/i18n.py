"""Interface languages. The English text in the code is the key; other languages map it to their own text."""

from PySide6.QtCore import QLocale


SUPPORTED = ("en", "fr")
_language = "en"


def system_language():
    name = QLocale.system().name().split("_")[0]
    return name if name in SUPPORTED else "en"


def configure(preference):
    """Use the saved preference ("system", "en", or "fr"); "system" follows the operating system."""
    global _language
    _language = preference if preference in SUPPORTED else system_language()


def current_language():
    return _language


def tr(text):
    if _language == "en":
        return text
    return FRENCH.get(text, text)


def plural(count, one, many):
    """The translated singular or plural message for `count`. French uses the singular for 0 and 1."""
    singular = count in (0, 1) if _language == "fr" else count == 1
    return tr(one if singular else many)


FRENCH = {}


def register(english, french):
    """Add a translation whose key is defined elsewhere, such as a module's HTML constant."""
    FRENCH[english] = french

FRENCH.update({
    "MediaFlo logo": "Logo de MediaFlo",
    "Organize your movies and TV, one review at a time.": "Organisez vos films et séries, une révision à la fois.",
    "Settings": "Paramètres",
    "Open settings (Ctrl+,)": "Ouvrir les paramètres (Ctrl+,)",
    "Open Settings": "Ouvrir les paramètres",
    "Save artwork sidecar": "Enregistrer l'image d'accompagnement",
    "Also save the selected replacement image beside the renamed file, replacing an existing sidecar with the same name.":
        "Enregistrer aussi l'image de remplacement sélectionnée à côté du fichier renommé, en remplaçant l'image d'accompagnement de même nom.",
    "Apply checked files": "Appliquer les fichiers cochés",
    "Write the checked files (Ctrl+Return)": "Écrire les fichiers cochés (Ctrl+Entrée)",
    "Cancel": "Annuler",
    "Add ▾": "Ajouter ▾",
    "Add videos and subtitles (Ctrl+O), or scan a folder (Ctrl+Shift+O)":
        "Ajouter des vidéos et des sous-titres (Ctrl+O), ou analyser un dossier (Ctrl+Maj+O)",
    "Remove": "Retirer",
    "Remove the selected files from the list (Delete). Files on disk are not changed.":
        "Retirer les fichiers sélectionnés de la liste (Suppr). Les fichiers sur le disque ne sont pas modifiés.",
    "Clear queue": "Vider la liste",
    "Remove all files from the list without deleting or modifying them.": "Retirer tous les fichiers de la liste sans les supprimer ni les modifier.",
    "Batch rename…": "Renommer en lot…",
    "More ▾": "Plus ▾",
    "Clear the queue or batch rename the checked files": "Vider la liste ou renommer en lot les fichiers cochés",
    "Sort the list. Drag a row or use the row menu to move it.": "Trier la liste. Faites glisser une ligne ou utilisez son menu pour la déplacer.",
    "Drop videos, matching SRTs, or folders here. Drag a row to change its order. Space checks the selected rows.":
        "Déposez ici des vidéos, des SRT correspondants ou des dossiers. Faites glisser une ligne pour changer son ordre. Espace coche les lignes sélectionnées.",
    "Match": "Correspondance",
    "Metadata": "Métadonnées",
    "Artwork": "Images",
    "Subtitles": "Sous-titres",
    "Select a file in the list to review its match, metadata, artwork, and subtitles.":
        "Sélectionnez un fichier dans la liste pour vérifier sa correspondance, ses métadonnées, ses images et ses sous-titres.",
    "Choose matches for the selected files, or match every unmatched file at once. Nothing is written until you apply the files.":
        "Choisissez les correspondances des fichiers sélectionnés, ou associez d'un coup tous les fichiers non associés. Rien n'est écrit avant que vous n'appliquiez les fichiers.",
    "Movie": "Film",
    "TV episode": "Épisode de série",
    "Movie or series title": "Titre du film ou de la série",
    "Match selected…": "Associer la sélection…",
    "Find matches for the selected files from every available source and review them together (Ctrl+M).":
        "Rechercher des correspondances pour les fichiers sélectionnés dans toutes les sources disponibles, et les vérifier ensemble (Ctrl+M).",
    "All sources": "Toutes les sources",
    "Match all ▾": "Tout associer ▾",
    "Take the top result for every unmatched file (Ctrl+Shift+M). Choose a source to use only that one. Matches with a different title are flagged for checking.":
        "Prendre le meilleur résultat pour chaque fichier non associé (Ctrl+Maj+M). Choisissez une source pour n'utiliser que celle-là. Les correspondances au titre différent sont signalées pour vérification.",
    "Unmatch": "Dissocier",
    "Clear the selected match and restore its original filename and embedded metadata.":
        "Supprimer la correspondance sélectionnée et restaurer le nom de fichier d'origine et les métadonnées intégrées.",
    "Media properties": "Propriétés du média",
    "Inspect the selected file's video, audio, and subtitle tracks.": "Examiner les pistes vidéo, audio et de sous-titres du fichier sélectionné.",
    "Changed fields are outlined. Keep existing preserves a field's embedded value; ↺ returns it to the proposed value.":
        "Les champs modifiés sont encadrés. « Conserver l'existant » garde la valeur intégrée d'un champ ; ↺ la remplace par la valeur proposée.",
    "Proposed filename": "Nom de fichier proposé",
    "Filename": "Nom de fichier",
    "No artwork": "Aucune image",
    "Matched image uses the poster or still from the matched source. Remove deletes embedded artwork when changes are applied. Existing sidecar files are not deleted.":
        "L'image associée utilise l'affiche ou l'image de la source associée. Supprimer retire les images intégrées à l'application des modifications. Les fichiers d'accompagnement existants ne sont pas supprimés.",
    "Browse artwork…": "Parcourir les images…",
    "Choose a poster or episode image from the source this file was matched with.":
        "Choisir une affiche ou une image d'épisode dans la source associée à ce fichier.",
    "Choose file…": "Choisir un fichier…",
    "Choose a JPEG or PNG image from your computer.": "Choisir une image JPEG ou PNG sur votre ordinateur.",
    "Keep existing artwork": "Conserver les images existantes",
    "Preserve the artwork already embedded in the video, whatever is selected here.":
        "Conserver les images déjà intégrées à la vidéo, quelle que soit la sélection ici.",
    "Rename matching subtitles for all checked videos": "Renommer les sous-titres correspondants pour toutes les vidéos cochées",
    "Update available": "Mise à jour disponible",
    "Download update": "Télécharger la mise à jour",
    "Release page": "Page de la version",
    "Later": "Plus tard",
    "Update downloaded": "Mise à jour téléchargée",
    "Add a TMDB or TheTVDB key in Settings → Metadata to search movies and more sources. TVMaze searches TV without a key.":
        "Ajoutez une clé TMDB ou TheTVDB dans Paramètres → Métadonnées pour chercher des films et d'autres sources. TVMaze cherche les séries sans clé.",
    "Check or uncheck": "Cocher ou décocher",
    "Move up": "Monter",
    "Move down": "Descendre",
    "Show in folder": "Afficher dans le dossier",
    "Remove from list": "Retirer de la liste",
    "Sort": "Trier",
    "Sort:": "Trier :",
    "Reset to the proposed value": "Revenir à la valeur proposée",
    "Keep existing": "Conserver l'existant",
    "Preserve this field's current embedded value, even if it is empty.": "Conserver la valeur intégrée actuelle de ce champ, même si elle est vide.",
    "Update check failed": "Échec de la vérification des mises à jour",
    "Subtitles not linked yet": "Sous-titres pas encore associés",
    "Could not read some files": "Impossible de lire certains fichiers",
    "No files in the list": "Aucun fichier dans la liste",
    "Nothing selected": "Aucune sélection",
    "Check the files you want to rename.": "Cochez les fichiers à renommer.",
    "Renamed {v0} of {v1} files.": "{v0} fichier(s) sur {v1} renommé(s).",
    "Not matched yet. Choose Match selected to find results.": "Pas encore associé. Choisissez « Associer la sélection » pour trouver des résultats.",
    "Local image: {v0}": "Image locale : {v0}",
    "API key needed": "Clé API requise",
    "No alternative artwork is available for this title.": "Aucune autre image n'est disponible pour ce titre.",
    "Subtitle renaming is off for this batch. Turn it on above to rename matching subtitles.":
        "Le renommage des sous-titres est désactivé pour ce lot. Activez-le ci-dessus pour renommer les sous-titres correspondants.",
    "No subtitles are linked to this file. Subtitles must be in the same folder and match this video's name or episode.":
        "Aucun sous-titre n'est associé à ce fichier. Les sous-titres doivent être dans le même dossier et correspondre au nom ou à l'épisode de cette vidéo.",
    "Cancelling…": "Annulation…",
    "{v0}Matched {v1} of {v2} files. Review each match and its subtitles before applying.":
        "{v0}{v1} fichier(s) sur {v2} associé(s). Vérifiez chaque correspondance et ses sous-titres avant d'appliquer.",
    "Unmatch file": "Dissocier le fichier",
    "Remove this match and restore the original filename, embedded metadata, and artwork? Unsaved edits for this file will be discarded.":
        "Supprimer cette correspondance et restaurer le nom de fichier d'origine, les métadonnées et les images intégrées ? Les modifications non enregistrées de ce fichier seront perdues.",
    "Check the files you want to apply.": "Cochez les fichiers à appliquer.",
    "Apply changes": "Appliquer les modifications",
    "Completed {v0} of {v1} files.": "{v0} fichier(s) sur {v1} traité(s).",
    "Please wait for the current operation to finish.": "Veuillez attendre la fin de l'opération en cours.",
    "Unwritten changes": "Modifications non écrites",
    "You have changes that have not been applied to your files. Close MediaFlo and discard them?":
        "Certaines modifications n'ont pas été appliquées à vos fichiers. Fermer MediaFlo et les abandonner ?",
    "MediaFlo {v0}": "MediaFlo {v0}",
    "MediaFlo": "MediaFlo",
    "No language": "Aucune langue",
    "no language": "aucune langue",
    "Add files…": "Ajouter des fichiers…",
    "Scan folder…": "Analyser un dossier…",
    "Up to date": "À jour",
    "MediaFlo {v0} is available. You have {v1}.": "MediaFlo {v0} est disponible. Vous avez la version {v1}.",
    "The new version is saved at:\n{v0}\n\nClose MediaFlo, unzip the file, and copy its contents over this folder, keeping .venv. Then run the installer or launcher again to update the dependencies.":
        "La nouvelle version est enregistrée ici :\n{v0}\n\nFermez MediaFlo, décompressez le fichier et copiez son contenu dans ce dossier en conservant .venv. Relancez ensuite l'installeur ou le lanceur pour mettre à jour les dépendances.",
    "Language": "Langue",
    "Restart MediaFlo to show the menus and messages in the new language.": "Redémarrez MediaFlo pour afficher les menus et les messages dans la nouvelle langue.",
    " · {v0} to check": " · {v0} à vérifier",
    "\n{v0} × {v1} pixels": "\n{v0} × {v1} pixels",
    "Invalid artwork": "Image non valide",
    " · {v0} need attention before this file can be renamed": " · {v0} nécessitent une attention avant le renommage de ce fichier",
    "Remove files": "Retirer les fichiers",
    "Remove the selected files and discard their unwritten changes? The files on disk are not changed.":
        "Retirer les fichiers sélectionnés et abandonner leurs modifications non écrites ? Les fichiers sur le disque ne sont pas modifiés.",
    "Discard unwritten changes for all files and clear the queue? The original files will not be modified or deleted.":
        "Abandonner les modifications non écrites de tous les fichiers et vider la liste ? Les fichiers d'origine ne seront ni modifiés ni supprimés.",
    "Re-match all": "Tout réassocier",
    "Save location: {v0}": "Dossier d'enregistrement : {v0}",
    "{v0} only": "{v0} uniquement",
    "Reset {v0}": "Réinitialiser {v0}",
    "MediaFlo could not check for updates: {v0}": "MediaFlo n'a pas pu vérifier les mises à jour : {v0}",
    "{v0} checked": "{v0} coché(s)",
    "Matched to {v0}{v1} · {v2}.": "Associé à {v0}{v1} · {v2}.",
    "Browse {v0} artwork…": "Parcourir les images {v0}…",
    "Add your {v0} API key in Settings first.": "Ajoutez d'abord votre clé API {v0} dans les paramètres.",
    "Overwrite artwork?": "Remplacer les images ?",
    "{v0}: {v1}": "{v0} : {v1}",
    "You have the latest version ({v0}).": "Vous avez la dernière version ({v0}).",
    "Could not inspect subtitles: {v0}": "Impossible d'analyser les sous-titres : {v0}",
    "Every file is already matched. Re-match all {v0} files? Their current matches and unapplied metadata edits will be replaced.":
        "Tous les fichiers sont déjà associés. Réassocier les {v0} fichiers ? Leurs associations actuelles et leurs modifications de métadonnées non appliquées seront remplacées.",
    "Add your {v0} API key in Settings → Metadata first.": "Ajoutez d'abord votre clé API {v0} dans Paramètres → Métadonnées.",
    "⚠ {v0} linked, needs attention": "⚠ {v0} associé(s), attention requise",
    "✓ {v0} linked": "✓ {v0} associé(s)",
    "Matched to “{v0}”. Confirm it is correct.": "Associé à « {v0} ». Confirmez qu'il est correct.",
    "Choose artwork": "Choisir une image",
    "Choose an image": "Choisir une image",
    "All languages": "Toutes les langues",
    "Select an image to preview it at full resolution": "Sélectionnez une image pour l'afficher en pleine résolution",
    "Use this image": "Utiliser cette image",
    "Downloading the full-resolution image…": "Téléchargement de l'image en pleine résolution…",
    "Sort files": "Trier les fichiers",
    "Batch rename files": "Renommer des fichiers en lot",
    "Rename checked files": "Renommer les fichiers cochés",
    "Files are numbered in the order shown. Names exclude the extension; original extensions are kept. Metadata is not changed.":
        "Les fichiers sont numérotés dans l'ordre affiché. Les noms n'incluent pas l'extension ; les extensions d'origine sont conservées. Les métadonnées ne sont pas modifiées.",
    "Example: {v0} - S01E<Inc Nr:01>": "Exemple : {v0} - S01E<Inc Nr:01>",
    "Insert counter": "Insérer un compteur",
    "Insert original name": "Insérer le nom d'origine",
    "The inserted counter contains its start and padding; Step controls how much it increases per file.":
        "Le compteur inséré contient son départ et son remplissage ; Pas contrôle son incrément par fichier.",
    "Drag rows or use Move up/down to change their order. New-name sorting uses the current preview; counters then update.":
        "Faites glisser les lignes ou utilisez Monter/Descendre pour changer leur ordre. Le tri par nouveau nom utilise l'aperçu actuel ; les compteurs se mettent ensuite à jour.",
    "Rename files": "Renommer les fichiers",
    "MediaFlo settings": "Paramètres de MediaFlo",
    "Customize how MediaFlo looks and handles your files.": "Personnalisez l'apparence de MediaFlo et la gestion de vos fichiers.",
    "Theme": "Thème",
    "Appearance": "Apparence",
    "Interface language": "Langue de l'interface",
    "MediaFlo restarts its menus and messages in the chosen language the next time you open it.":
        "MediaFlo affiche ses menus et messages dans la langue choisie la prochaine fois que vous l'ouvrez.",
    "System follows your desktop theme. On Omarchy, MediaFlo also follows the active color palette.":
        "Le système suit le thème de votre bureau. Sur Omarchy, MediaFlo suit aussi la palette de couleurs active.",
    "Follow the system": "Suivre le système",
    "Save location": "Dossier d'enregistrement",
    "Original folder (default)": "Dossier d'origine (par défaut)",
    "Browse…": "Parcourir…",
    "Organize TV into show and season folders": "Organiser les séries en dossiers de série et de saison",
    "Matched TV: Show Name (Year) / Season 01. If the year is unknown, the show folder has no year. Movies go directly in the save location. Leave the location blank to save beside the original; organizing TV requires a save location. Batch rename stays in the original folder.":
        "Séries associées : Nom de la série (Année) / Saison 01. Si l'année est inconnue, le dossier de la série n'en a pas. Les films vont directement dans le dossier d'enregistrement. Laissez le dossier vide pour enregistrer à côté de l'original ; organiser les séries demande un dossier d'enregistrement. Le renommage en lot reste dans le dossier d'origine.",
    "Release tags": "Étiquettes de version",
    "Keep release tags such as 1080p, 4K, or pt1 in new filenames": "Conserver les étiquettes de version comme 1080p, 4K ou pt1 dans les nouveaux noms de fichier",
    "Tags are left out of the title search either way. When kept, they follow the title, for example Dune (2021).1080p.mp4.":
        "Les étiquettes sont exclues de la recherche de titre dans tous les cas. Lorsqu'elles sont conservées, elles suivent le titre, par exemple Dune (2021).1080p.mp4.",
    "Filenames": "Noms de fichier",
    "Subtitle renaming": "Renommage des sous-titres",
    "Subtitle files are renamed, not tagged. CC and SDH are normalized to .cc after the language code.":
        "Les fichiers de sous-titres sont renommés, pas balisés. Les CC et SDH sont normalisés en .cc après le code de langue.",
    "None (require a language in each filename)": "Aucune (une langue est requise dans chaque nom de fichier)",
    "Optional two- or three-letter language code, such as en or fr, for filenames without one.":
        "Code de langue facultatif à deux ou trois lettres, comme en ou fr, pour les noms de fichier qui n'en ont pas.",
    "Default language": "Langue par défaut",
    "Rename regular subtitles": "Renommer les sous-titres ordinaires",
    "Rename CC / SDH captions": "Renommer les sous-titres CC / SDH",
    "Without a default language, a subtitle missing its language prevents that video from being changed. You can also turn off subtitle renaming for the batch.":
        "Sans langue par défaut, un sous-titre sans langue empêche la modification de cette vidéo. Vous pouvez aussi désactiver le renommage des sous-titres pour le lot.",
    "Sidecar artwork": "Images d'accompagnement",
    "When sidecar artwork is enabled, an existing image with the same destination name is replaced.":
        "Lorsque les images d'accompagnement sont activées, une image existante portant le même nom de destination est remplacée.",
    "Warn before overwriting existing artwork sidecars": "Avertir avant de remplacer les images d'accompagnement existantes",
    "Metadata sources": "Sources de métadonnées",
    "Preferred source": "Source préférée",
    "Every source with a key is searched, and TVMaze is always included. The preferred source is listed first and wins ties. TMDB can also find an episode from its title; the others match by season and episode number.":
        "Chaque source avec une clé est interrogée, et TVMaze est toujours incluse. La source préférée est affichée en premier et l'emporte à égalité. TMDB peut aussi trouver un épisode à partir de son titre ; les autres correspondent par saison et numéro d'épisode.",
    "Languages": "Langues",
    "Titles and episode details": "Titres et détails des épisodes",
    "Country": "Pays",
    "Any language": "Toutes les langues",
    "Artwork in the chosen language is preferred, then images without a language, then the rest; within each group the largest image wins. Country affects TMDB only; TVMaze and TheTVDB do not offer languages or countries.":
        "Les images dans la langue choisie sont préférées, puis les images sans langue, puis les autres ; dans chaque groupe, la plus grande image l'emporte. Le pays n'affecte que TMDB ; TVMaze et TheTVDB ne proposent ni langues ni pays.",
    "TMDB": "TMDB",
    "Enter your TMDB API key": "Saisissez votre clé API TMDB",
    "API key": "Clé API",
    "TheTVDB": "TheTVDB",
    "Enter your TheTVDB API key": "Saisissez votre clé API TheTVDB",
    "About MediaFlo": "À propos de MediaFlo",
    "Check for updates when MediaFlo starts": "Rechercher les mises à jour au démarrage de MediaFlo",
    "Check for updates now": "Rechercher les mises à jour maintenant",
    "Look for a newer MediaFlo release on GitHub.": "Rechercher une version plus récente de MediaFlo sur GitHub.",
    "Metadata and artwork provided by TMDB, TheTVDB, and TVMaze, depending on the sources you enable. This product uses the TMDB API but is not endorsed or certified by TMDB. TheTVDB and TVMaze are not endorsed by this product.\n\nMedia properties use FFprobe from the FFmpeg project, distributed under the GNU LGPL version 3. See the bundled third-party notices for source and license details.":
        "Métadonnées et images fournies par TMDB, TheTVDB et TVMaze, selon les sources activées. Ce produit utilise l'API TMDB mais n'est ni approuvé ni certifié par TMDB. TheTVDB et TVMaze ne sont pas approuvés par ce produit.\n\nLes propriétés du média utilisent FFprobe du projet FFmpeg, distribué sous GNU LGPL version 3. Consultez les notices tierces incluses pour la source et la licence.",
    "About": "À propos",
    "Choose matches": "Choisir les correspondances",
    "Search another title…": "Rechercher un autre titre…",
    "Search": "Rechercher",
    "No poster": "Aucune affiche",
    "Use top suggestions": "Utiliser les meilleures suggestions",
    "Choose the first suggestion for every file that has one.": "Choisir la première suggestion pour chaque fichier qui en a une.",
    "Leave all unchanged": "Tout laisser inchangé",
    "Preview unavailable": "Aperçu indisponible",
    "Could not decode image": "Impossible de décoder l'image",
    "What's new": "Nouveautés",
    "Invalid save location": "Dossier d'enregistrement non valide",
    "Choose an existing folder using an absolute path. A save location is required to organize TV folders.":
        "Choisissez un dossier existant avec un chemin absolu. Un dossier d'enregistrement est requis pour organiser les séries.",
    "Invalid language": "Langue non valide",
    "Enter a two- or three-letter language code, such as en or fr, or leave it blank.":
        "Saisissez un code de langue à deux ou trois lettres, comme en ou fr, ou laissez vide.",
    "{v0}\n→ {v1}": "{v0}\n→ {v1}",
    "{v0} images · largest first": "{v0} images · les plus grandes d'abord",
    "{v0} × {v1} pixels · {v2}. Images are embedded at this size.": "{v0} × {v1} pixels · {v2}. Les images sont intégrées à cette taille.",
    "Use your API key, not the API Read Access Token. The key is stored in the {v0}.":
        "Utilisez votre clé API, pas le jeton d'accès en lecture de l'API. La clé est enregistrée dans le {v0}.",
    "Create a project key at thetvdb.com. It is stored in the {v0}.": "Créez une clé de projet sur thetvdb.com. Elle est enregistrée dans le {v0}.",
    "Results from {v0}. Pick one for each file, or leave it unchanged. Nothing is written until you apply the files.":
        "Résultats de {v0}. Choisissez-en un pour chaque fichier, ou laissez-le inchangé. Rien n'est écrit avant que vous n'appliquiez les fichiers.",
    "{v0} ({v1}) · {v2}": "{v0} ({v1}) · {v2}",
    "Episode S{v0:02d}E{v1:02d} was found from the title.": "L'épisode S{v0:02d}E{v1:02d} a été trouvé à partir du titre.",
    "{v0} · {v1} {v2}": "{v0} · {v1} {v2}",
    "Searching {v0} for “{v1}”…": "Recherche dans {v0} pour « {v1} »…",
    "{v0} × {v1}": "{v0} × {v1}",
    "{v0}\n{v1}": "{v0}\n{v1}",
    "{v0}: A–Z": "{v0} : A–Z",
    "{v0}: Z–A": "{v0} : Z–A",
    "Search failed: {v0}": "Échec de la recherche : {v0}",
    "Enter a valid pattern before sorting by new name.": "Saisissez un motif valide avant de trier par nouveau nom.",
    "≡  {v0}": "≡  {v0}",
    "{v0} ({v1})\n{v2} · {v3}": "{v0} ({v1})\n{v2} · {v3}",
    "{v0} → {v1}": "{v0} → {v1}",
    "Drag the heading to reorder columns; drag its edge to change the width.": "Faites glisser l'en-tête pour réordonner les colonnes ; faites glisser son bord pour changer la largeur.",
    "Sort: queue order": "Ordre de la liste",
    "Original name A–Z": "Nom d'origine A–Z",
    "Original name Z–A": "Nom d'origine Z–A",
    "Proposed name A–Z": "Nouveau nom A–Z",
    "Proposed name Z–A": "Nouveau nom Z–A",
    "Queue order": "Ordre de la liste",
    "English": "Anglais",
    "Français": "Français",
    "French": "Français",
    "German": "Allemand",
    "Spanish": "Espagnol",
    "Italian": "Italien",
    "Portuguese": "Portugais",
    "Japanese": "Japonais",
    "Korean": "Coréen",
    "Chinese": "Chinois",
    "United States": "États-Unis",
    "United Kingdom": "Royaume-Uni",
    "Canada": "Canada",
    "Australia": "Australie",
    "France": "France",
    "Germany": "Allemagne",
    "Spain": "Espagne",
    "Italy": "Italie",
    "Japan": "Japon",
    "South Korea": "Corée du Sud",
    "China": "Chine",
    "Exact title": "Titre exact",
    "Similar title": "Titre similaire",
    "Different title": "Titre différent",
    "The title matches the filename.": "Le titre correspond au nom de fichier.",
    "The title is similar to the filename. Check it before applying.": "Le titre ressemble au nom de fichier. Vérifiez-le avant d'appliquer.",
    "The title differs from the filename. Check it before applying.": "Le titre diffère du nom de fichier. Vérifiez-le avant d'appliquer.",
    "Leave unchanged": "Laisser inchangé",
    "No match found": "Aucune correspondance trouvée",
    "Show poster": "Affiche de la série",
    "Episode still": "Image de l'épisode",
    "Unknown size": "Taille inconnue",
    "Year unknown": "Année inconnue",
    "Needs a match": "À associer",
    "Ready for review": "Prêt à vérifier",
    "Done": "Terminé",
    "Done with warning": "Terminé avec un avertissement",
    "No matches found": "Aucune correspondance trouvée",
    "Match failed: ": "Échec de la correspondance : ",
    "Failed: ": "Échec : ",
    "Search again after changing the match": "Recherchez à nouveau après avoir modifié la correspondance",
    "Check match: title differs — review": "Vérifier la correspondance : le titre diffère — à relire",
    "Matched to": "Associé à",
    "Cannot identify a single language": "Impossible d'identifier une seule langue",
    "Before you start": "Avant de commencer",
    "Undo changes…": "Annuler des modifications…",
    "Undo": "Annuler",
    "There is nothing to undo.": "Il n'y a rien à annuler.",
    "Undo changes": "Annuler des modifications",
    "Recent changes, newest first. Choose one to undo; its names and tags are put back as they were.": "Modifications récentes, de la plus récente à la plus ancienne. Choisissez-en une à annuler ; ses noms et étiquettes seront rétablis.",
    "When": "Quand",
    "Change": "Modification",
    "Files": "Fichiers",
    "“{v0}” from {v1} changed some of the same files. Undo the newer changes first.": "« {v0} » du {v1} a modifié certains des mêmes fichiers. Annulez d'abord les modifications plus récentes.",
    "Undo finished with problems": "Annulation terminée avec des problèmes",
    "Undo “{v0}” from {v1}? Names and tags are put back as they were.": "Annuler « {v0} » du {v1} ? Les noms et étiquettes seront rétablis.",
    "Undid “{v0}”.": "« {v0} » annulé.",
    "Write .nfo files for Kodi, Plex, and Jellyfin": "Écrire des fichiers .nfo pour Kodi, Plex et Jellyfin",
    "Writes a small XML file beside each applied video with its title, plot, and TMDB or TheTVDB ID. Off by default.": "Écrit un petit fichier XML à côté de chaque vidéo appliquée, avec son titre, son résumé et son identifiant TMDB ou TheTVDB. Désactivé par défaut.",
    "Name templates": "Modèles de noms",
    "Movies": "Films",
    "TV episodes": "Épisodes de séries",
    "Fields: {title}, {year}, {series}, {season}, {episode}. Use {season:02d} for two digits. Leave a box empty for the default.": "Champs : {title}, {year}, {series}, {season}, {episode}. Utilisez {season:02d} pour deux chiffres. Laissez une case vide pour la valeur par défaut.",
    "MediaFlo is provided on a best-effort basis, with no warranty. It can rename, retag, and move files, and metadata sources can be wrong. Back up your media before applying changes. The authors accept zero liability for lost, damaged, or incorrectly named files, wrong metadata, or any other loss from using this app.": "MediaFlo est fourni sans garantie, au mieux de nos capacités. Il peut renommer, réétiqueter et déplacer des fichiers, et les sources de métadonnées peuvent être erronées. Sauvegardez vos médias avant d'appliquer des modifications. Les auteurs n'acceptent aucune responsabilité pour les fichiers perdus, endommagés ou mal nommés, les métadonnées incorrectes, ni toute autre perte liée à l'utilisation de cette application.",
    "Invalid name template": "Modèle de nom invalide",
    "The template produces an invalid filename.": "Le modèle produit un nom de fichier invalide.",
    "The template has an unmatched brace or an invalid format.": "Le modèle contient une accolade non fermée ou un format invalide.",
    "Use only these fields: {v0}": "Utilisez seulement ces champs : {v0}",
    "The filename template could not be used: {v0}": "Le modèle de nom de fichier n'a pas pu être utilisé : {v0}",
    "The NFO file already exists, so it was left unchanged: {v0}": "Le fichier NFO existe déjà, il n'a donc pas été modifié : {v0}",
    "The NFO file could not be written: {v0}: {v1}": "Le fichier NFO n'a pas pu être écrit : {v0} : {v1}",
    "Could not rename {v0} back: the original name is taken or the file is missing.": "Impossible de rétablir le nom de {v0} : le nom d'origine est pris ou le fichier est introuvable.",
    "Could not remove {v0}: {v1}": "Impossible de supprimer {v0} : {v1}",
    "Could not restore {v0}: {v1}": "Impossible de restaurer {v0} : {v1}",
    "Could not restore the tags of {v0}: {v1}": "Impossible de restaurer les étiquettes de {v0} : {v1}",
    "Could not rename {v0} back: {v1}": "Impossible de rétablir le nom de {v0} : {v1}",
})

FRENCH.update({
    "A file would be renamed more than once: {v0}": "Un fichier serait renommé plusieurs fois : {v0}",
    "A movie title and release year are required.": "Un titre de film et une année de sortie sont requis.",
    "A series and episode title are required.": "Un titre de série et d'épisode sont requis.",
    "Add videos and subtitles": "Ajouter des vidéos et des sous-titres",
    "Ambiguous: may match more than one video; match the other videos or rename or move the subtitle":
        "Ambigu : peut correspondre à plusieurs vidéos ; associez les autres vidéos ou renommez ou déplacez le sous-titre",
    "Artwork exceeds the 20 MB limit.": "L'image dépasse la limite de 20 Mo.",
    "Artwork missing": "Image manquante",
    "Artwork sidecar is not a regular file: {v0}": "L'image d'accompagnement n'est pas un fichier ordinaire : {v0}",
    "Check match": "Vérifier la correspondance",
    "Choose save location": "Choisir le dossier d'enregistrement",
    "Destination already exists: {v0}": "La destination existe déjà : {v0}",
    "Destination is not a regular file": "La destination n'est pas un fichier ordinaire",
    "Details": "Détails",
    "Enter a filename pattern.": "Saisissez un motif de nom de fichier.",
    "Enter a filename without a directory path.": "Saisissez un nom de fichier sans chemin de dossier.",
    "Enter a search term.": "Saisissez un terme de recherche.",
    "Enter your TMDB API key in Settings first.": "Saisissez d'abord votre clé API TMDB dans les paramètres.",
    "Enter your TheTVDB API key in Settings first.": "Saisissez d'abord votre clé API TheTVDB dans les paramètres.",
    "Failed": "Échec",
    "File": "Fichier",
    "Images (*.jpg *.jpeg *.png)": "Images (*.jpg *.jpeg *.png)",
    "Match and review this file before applying changes.": "Associez et vérifiez ce fichier avant d'appliquer les modifications.",
    "Missing language; set a default in Subtitle settings": "Langue manquante ; définissez une langue par défaut dans les paramètres des sous-titres",
    "More than one episode has this title; select the season and episode manually.":
        "Plusieurs épisodes portent ce titre ; choisissez la saison et l'épisode manuellement.",
    "Multiple files would have the same destination: {v0}": "Plusieurs fichiers auraient la même destination : {v0}",
    "Multiple subtitles would have the same destination filename.": "Plusieurs sous-titres auraient le même nom de fichier de destination.",
    "New name": "Nouveau nom",
    "Not a regular file: {v0}": "Ce n'est pas un fichier ordinaire : {v0}",
    "Not a regular video file: {v0}": "Ce n'est pas un fichier vidéo ordinaire : {v0}",
    "Not matched": "Non associé",
    "Original": "Original",
    "Renamed": "Renommé",
    "Renamed with warning": "Renommé avec un avertissement",
    "Result": "Résultat",
    "Save location is not an existing folder: {v0}": "Le dossier d'enregistrement n'existe pas : {v0}",
    "Scan folder and subfolders": "Analyser un dossier et ses sous-dossiers",
    "Search again after changing the title, type, season, or episode.":
        "Recherchez à nouveau après avoir modifié le titre, le type, la saison ou l'épisode.",
    "Skipped by subtitle settings": "Ignoré selon les paramètres des sous-titres",
    "Status": "État",
    "Subtitle destination already exists: {v0}": "La destination du sous-titre existe déjà : {v0}",
    "Subtitle file": "Fichier de sous-titres",
    "Subtitle is a symbolic link; move it manually: {v0}": "Le sous-titre est un lien symbolique ; déplacez-le manuellement : {v0}",
    "Subtitles suggest more than one series; select the series and episode manually.":
        "Les sous-titres suggèrent plusieurs séries ; choisissez la série et l'épisode manuellement.",
    "TVMaze covers TV shows only. Match movies with TMDB or TheTVDB.":
        "TVMaze ne couvre que les séries TV. Associez les films avec TMDB ou TheTVDB.",
    "TVMaze has no episode S{v0:02d}E{v1:02d} for {v2}.": "TVMaze n'a pas l'épisode S{v0:02d}E{v1:02d} pour {v2}.",
    "The counter step must be at least 1.": "Le pas du compteur doit être au moins 1.",
    "The downloaded artwork is not a JPEG or PNG image.": "L'image téléchargée n'est pas une image JPEG ou PNG.",
    "The filename contains unsupported characters or has a different extension.":
        "Le nom de fichier contient des caractères non pris en charge ou a une autre extension.",
    "The pattern produces an invalid filename. Avoid unsupported characters and leading or trailing spaces or dots.":
        "Le motif produit un nom de fichier non valide. Évitez les caractères non pris en charge et les espaces ou points en début ou fin.",
    "The proposed filename is empty.": "Le nom de fichier proposé est vide.",
    "TheTVDB has no episode S{v0:02d}E{v1:02d} for {v2}.": "TheTVDB n'a pas l'épisode S{v0:02d}E{v1:02d} pour {v2}.",
    "Too many seasons to identify an episode by title; select it manually.":
        "Trop de saisons pour identifier un épisode par son titre ; choisissez-le manuellement.",
    "Too many series match this title; select a series and episode manually.":
        "Trop de séries correspondent à ce titre ; choisissez une série et un épisode manuellement.",
    "Unknown or incomplete token. Use <Original> or <Inc Nr:01>.":
        "Jeton inconnu ou incomplet. Utilisez <Original> ou <Inc Nr:01>.",
    "Unrecognized language": "Langue non reconnue",
    "Video and subtitles (*.mp4 *.m4v *.mkv *.srt *.MP4 *.M4V *.MKV *.SRT)": "Vidéos et sous-titres (*.mp4 *.m4v *.mkv *.srt *.MP4 *.M4V *.MKV *.SRT)",
    "Will be renamed to": "Sera renommé en",
    "local settings (no keyring available)": "paramètres locaux (aucun trousseau disponible)",
    "system keyring": "trousseau du système",
    "{v0} must be a non-negative integer.": "{v0} doit être un entier positif ou nul.",
    "– Not renamed": "– Non renommé",
    "⚠ Needs attention": "⚠ Attention requise",
    "✓ Already named": "✓ Déjà nommé",
    "✓ Will rename": "✓ Sera renommé",
})

FRENCH.update({
    "Apply": "Appliquer",
    "Proposed": "Proposé",
    "Cancelled before this file was processed.": "Annulé avant le traitement de ce fichier.",
    "Not applied": "Non appliqué",
    "Not renamed": "Non renommé",
    "Stopped after an earlier failure": "Arrêté après un échec précédent",
})

FRENCH.update({
    "Compare tracks": "Comparer les pistes",
    "Check which audio and subtitle tracks match and which differ across the files in the list.": "Vérifiez quelles pistes audio et de sous-titres correspondent ou diffèrent entre les fichiers de la liste.",
    "{v0} of {v1} readable files differ from the most common tracks. Most common audio: {v2}. Most common subtitles: {v3}.": "{v0} fichier(s) lisible(s) sur {v1} diffèrent des pistes les plus courantes. Audio le plus courant : {v2}. Sous-titres les plus courants : {v3}.",
    "Audio": "Audio",
    "Differences": "Différences",
    "audio": "audio",
    "subtitles": "sous-titres",
    "None": "Aucune",
    "Matches": "Identique",
    "Could not read: {v0}": "Lecture impossible : {v0}",
    "Missing {v0}: {v1}": "Manque {v0} : {v1}",
    "Extra {v0}: {v1}": "En trop {v0} : {v1}",
})

FRENCH.update({
    "unidentified": "non identifié",
    "file": "fichier",
})

FRENCH.update({
    "No videos found": "Aucune vidéo trouvée",
})

FRENCH.update({
    "Scanning {v0}…": "Analyse de {v0}…",
    "Scanning…": "Analyse…",
    "No MP4 or M4V files were found in {v0} or its subfolders.": "Aucun fichier MP4 ou M4V trouvé dans {v0} ni dans ses sous-dossiers.",
})

FRENCH.update({
    "Match episodes by": "Associer les épisodes par",
    "Season and episode number": "Numéro de saison et d'épisode",
    "Episode title (TMDB only)": "Titre de l'épisode (TMDB uniquement)",
})

FRENCH.update({
})

FRENCH.update({
})

FRENCH.update({
    "Apply {v0} file": "Appliquer {v0} fichier",
    "Apply {v0} files": "Appliquer {v0} fichiers",
    "{v0} file · {v1} matched": "{v0} fichier · {v1} associé(s)",
    "{v0} files · {v1} matched": "{v0} fichiers · {v1} associé(s)",
    "{v0} subtitle linked to this file: {v1} will be renamed": "{v0} sous-titre associé à ce fichier : {v1} sera renommé",
    "{v0} subtitles linked to this file: {v1} will be renamed": "{v0} sous-titres associés à ce fichier : {v1} seront renommés",
    "Choose matches for {v0} file": "Choisir les correspondances pour {v0} fichier",
    "Choose matches for {v0} files": "Choisir les correspondances pour {v0} fichiers",
    "Previewing {v0} checked file. No files have been changed yet.": "Aperçu de {v0} fichier coché. Aucun fichier n'a encore été modifié.",
    "Previewing {v0} checked files. No files have been changed yet.": "Aperçu de {v0} fichiers cochés. Aucun fichier n'a encore été modifié.",
    "Rename {v0} checked file and the subtitles shown in the preview? Metadata will not be changed.": "Renommer {v0} fichier coché et les sous-titres affichés dans l'aperçu ? Les métadonnées ne seront pas modifiées.",
    "Rename {v0} checked files and the subtitles shown in the preview? Metadata will not be changed.": "Renommer {v0} fichiers cochés et les sous-titres affichés dans l'aperçu ? Les métadonnées ne seront pas modifiées.",
    "Match {v0} file": "Associer {v0} fichier",
    "Match {v0} files": "Associer {v0} fichiers",
    "Renamed {v0} file": "{v0} fichier renommé",
    "Renamed {v0} files": "{v0} fichiers renommés",
    "Applied {v0} file": "{v0} fichier appliqué",
    "Applied {v0} files": "{v0} fichiers appliqués",
    "Added {v0} file.": "{v0} fichier ajouté.",
    "Added {v0} files.": "{v0} fichiers ajoutés.",
    "Scan cancelled. Added {v0} file.": "Analyse annulée. {v0} fichier ajouté.",
    "Scan cancelled. Added {v0} files.": "Analyse annulée. {v0} fichiers ajoutés.",
})

FRENCH.update({
    "Will be renamed from {v0}": "Sera renommé depuis {v0}",
    "Name unchanged": "Nom inchangé",
})

FRENCH.update({
    "Welcome to MediaFlo": "Bienvenue dans MediaFlo",
    "Metadata keys": "Clés des métadonnées",
    "TMDB API key": "Clé d'API TMDB",
    "TheTVDB API key": "Clé d'API TheTVDB",
    "A TMDB or TheTVDB key is needed to search movies; add one or both. TVMaze searches TV without a key. You can change these later in Settings → Metadata.": "Une clé TMDB ou TheTVDB est nécessaire pour rechercher des films ; ajoutez l'une des deux, ou les deux. TVMaze recherche les séries sans clé. Vous pourrez les modifier plus tard dans Paramètres → Métadonnées.",
    "Get started": "Commencer",
})

FRENCH.update({
    "Restoring the file list…": "Restauration de la liste des fichiers…",
    "Restored {v0} file from your last session.": "{v0} fichier restauré depuis votre dernière session.",
    "Restored {v0} files from your last session.": "{v0} fichiers restaurés depuis votre dernière session.",
    "{v0} file was moved or deleted and was left out.": "{v0} fichier déplacé ou supprimé a été ignoré.",
    "{v0} files were moved or deleted and were left out.": "{v0} fichiers déplacés ou supprimés ont été ignorés.",
    "The file list could not be saved: {v0}": "La liste des fichiers n'a pas pu être enregistrée : {v0}",
    "Startup": "Démarrage",
    "Restore the file list when MediaFlo starts": "Restaurer la liste des fichiers au démarrage de MediaFlo",
    "Files, matches, and edits are kept when MediaFlo closes. Files that were moved or deleted are left out.": "Les fichiers, correspondances et modifications sont conservés à la fermeture de MediaFlo. Les fichiers déplacés ou supprimés sont ignorés.",
})

FRENCH.update({
    "Quality": "Qualité",
    "No problems found": "Aucun problème détecté",
    "Click to open the Subtitles tab for details.": "Cliquez pour ouvrir l'onglet Sous-titres et voir les détails.",
    "{v0}: linked by episode number only": "{v0} : associé seulement par le numéro d'épisode",
    "Could not read the subtitle: {v0}": "Impossible de lire le sous-titre : {v0}",
    "The subtitle file is empty.": "Le fichier de sous-titres est vide.",
    "The text is not UTF-8; some players may show wrong characters.": "Le texte n'est pas en UTF-8 ; certains lecteurs peuvent afficher de mauvais caractères.",
    "No subtitle cues were found; this may not be an SRT file.": "Aucune réplique trouvée ; ce n'est peut-être pas un fichier SRT.",
    "{v0} cue has a malformed timestamp.": "{v0} réplique a un horodatage mal formé.",
    "{v0} cues have malformed timestamps.": "{v0} répliques ont des horodatages mal formés.",
    "{v0} cue ends before it starts.": "{v0} réplique se termine avant de commencer.",
    "{v0} cues end before they start.": "{v0} répliques se terminent avant de commencer.",
    "{v0} cue is out of order.": "{v0} réplique est dans le désordre.",
    "{v0} cues are out of order.": "{v0} répliques sont dans le désordre.",
    "{v0} cue overlaps the one before it.": "{v0} réplique chevauche la précédente.",
    "{v0} cues overlap the one before them.": "{v0} répliques chevauchent la précédente.",
    "{v0} cue has no text.": "{v0} réplique n'a pas de texte.",
    "{v0} cues have no text.": "{v0} répliques n'ont pas de texte.",
    "The text looks like {v0}, but the file is labelled {v1}.": "Le texte semble être en {v0}, mais le fichier est étiqueté {v1}.",
})

FRENCH.update({
    "Dutch": "Néerlandais",
})

FRENCH.update({
    "Review changes": "Vérifier les modifications",
    "What will happen": "Ce qui va se passer",
    "Will not be applied: {v0}": "Ne sera pas appliqué : {v0}",
    "Export…": "Exporter…",
    "Export the planned changes": "Exporter les modifications prévues",
    "CSV files (*.csv)": "Fichiers CSV (*.csv)",
    "Export": "Exporter",
    "The changes could not be exported: {v0}": "Les modifications n'ont pas pu être exportées : {v0}",
    "Review the changes to {v0} checked file before applying.": "Vérifiez les modifications du fichier coché avant d'appliquer.",
    "Review the changes to {v0} checked files before applying.": "Vérifiez les modifications des {v0} fichiers cochés avant d'appliquer.",
    "Save location: original folders": "Dossier d'enregistrement : dossiers d'origine",
    "TV files will be organized into show and season folders.": "Les séries seront rangées dans des dossiers de série et de saison.",
    "Move to {v0}": "Déplacer vers {v0}",
    "Rename to {v0}": "Renommer en {v0}",
    "Update tags: {v0}": "Mettre à jour les étiquettes : {v0}",
    "Remove the embedded artwork": "Supprimer l'image intégrée",
    "Embed new artwork": "Intégrer une nouvelle image",
    "Replace the artwork file {v0}": "Remplacer le fichier d'image {v0}",
    "Write the artwork file {v0}": "Écrire le fichier d'image {v0}",
    "Rename subtitle {v0} to {v1}": "Renommer le sous-titre {v0} en {v1}",
    "Write {v0}": "Écrire {v0}",
    "No changes": "Aucune modification",
})

FRENCH.update({
    "Write tags without copying the video when possible": "Écrire les étiquettes sans copier la vidéo si possible",
    "Faster, and needs no extra disk space. MediaFlo backs up the part of the file it changes while writing. Files that are renamed are moved afterwards; moving to another drive copies the tagged file.": "Plus rapide, et sans espace disque supplémentaire. MediaFlo sauvegarde la partie du fichier qu'il modifie pendant l'écriture. Les fichiers renommés sont ensuite déplacés ; un déplacement vers un autre disque copie le fichier étiqueté.",
    "Files restored": "Fichiers restaurés",
    "MediaFlo closed while writing tags to this file, so it was put back the way it was:": "MediaFlo s'est fermé pendant l'écriture des étiquettes de ce fichier ; il a été remis dans son état d'origine :",
    "MediaFlo closed while writing tags to these files, so they were put back the way they were:": "MediaFlo s'est fermé pendant l'écriture des étiquettes de ces fichiers ; ils ont été remis dans leur état d'origine :",
})

FRENCH.update({
    "Tags and artwork will not be written: install MKVToolNix to tag MKV files": "Les étiquettes et l'image ne seront pas écrites : installez MKVToolNix pour étiqueter les fichiers MKV",
    "MKVToolNix is not installed, so the tags and artwork of {v0} were not written.": "MKVToolNix n'est pas installé ; les étiquettes et l'image de {v0} n'ont pas été écrites.",
    "MKVToolNix is not installed, so MKV tags cannot be written.": "MKVToolNix n'est pas installé ; les étiquettes MKV ne peuvent pas être écrites.",
    "MKVToolNix could not run: {v0}": "MKVToolNix n'a pas pu s'exécuter : {v0}",
    "MKVToolNix could not change the file: {v0}": "MKVToolNix n'a pas pu modifier le fichier : {v0}",
})

FRENCH.update({
    "Treat subtitle files like embedded tracks": "Traiter les fichiers de sous-titres comme des pistes intégrées",
    "Count a linked subtitle file the same as an embedded subtitle track in that language.": "Compter un fichier de sous-titres associé comme une piste intégrée dans la même langue.",
    "Compare codecs and channels": "Comparer les codecs et les canaux",
    "Compare audio by codec and channel count as well as language, for example en AAC 2ch.": "Comparer l'audio par codec et nombre de canaux en plus de la langue, par exemple en AAC 2ch.",
})

FRENCH.update({
    "Show and season posters": "Affiches de la série et des saisons",
    "Choose a poster from the source this show was matched with.": "Choisir une affiche dans la source associée à cette série.",
    "Choose a JPEG or PNG image from your computer, such as one downloaded from ThePosterDB.": "Choisir une image JPEG ou PNG sur votre ordinateur, par exemple téléchargée depuis ThePosterDB.",
    "Use best": "Utiliser la meilleure",
    "Go back to the best poster available from the matched source.": "Revenir à la meilleure affiche disponible dans la source associée.",
    "Open ThePosterDB": "Ouvrir ThePosterDB",
    "Open ThePosterDB in your browser. Download a poster there, then use Choose file.": "Ouvrir ThePosterDB dans votre navigateur. Téléchargez-y une affiche, puis utilisez Choisir un fichier.",
    "Show poster": "Affiche de la série",
    "Season {v0} poster": "Affiche de la saison {v0}",
    "Chosen: {v0}": "Choisie : {v0}",
    "Best available from the matched source": "Meilleure affiche disponible dans la source associée",
    "Saved in the show folder as Poster and Season 01, Season 02, and so on, when the show folder is known. Existing posters are kept unless you choose one here.": "Enregistrées dans le dossier de la série sous Poster, Season 01, Season 02, etc., quand ce dossier est connu. Les affiches existantes sont conservées sauf si vous en choisissez une ici.",
    "Turn on Save show and season posters in Settings → Save location to write these.": "Activez Enregistrer les affiches de la série et des saisons dans Paramètres → Dossier d'enregistrement pour les écrire.",
    "Choose a poster": "Choisir une affiche",
    "Loading posters…": "Chargement des affiches…",
    "Posters": "Affiches",
    "No posters are available for this show from {v0}.": "Aucune affiche n'est disponible pour cette série dans {v0}.",
    "The {v0} poster could not be saved: {v1}": "L'affiche {v0} n'a pas pu être enregistrée : {v1}",
    "Save show and season posters (Poster, Season 01, …)": "Enregistrer les affiches de la série et des saisons (Poster, Season 01, …)",
    "Saves posters in the show folder when it is known: when TV is organized, or when the episode is in a Season folder. Existing posters are kept unless you choose one in the Artwork tab.": "Enregistre les affiches dans le dossier de la série quand il est connu : si les séries sont rangées, ou si l'épisode est dans un dossier de saison. Les affiches existantes sont conservées sauf si vous en choisissez une dans l'onglet Image.",
})

FRENCH.update({
    "Choose a valid JPEG or PNG image.": "Choisissez une image JPEG ou PNG valide.",
})

FRENCH.update({
    "Edit fields": "Modifier les champs",
    "Edit fields…": "Modifier les champs…",
    "Set fields for {v0} selected file. Blank fields are left as they are.": "Définir les champs du fichier sélectionné. Les champs vides restent inchangés.",
    "Set fields for {v0} selected files. Blank fields are left as they are.": "Définir les champs des {v0} fichiers sélectionnés. Les champs vides restent inchangés.",
    "Leave unchanged": "Laisser inchangé",
    "Set fields": "Définir les champs",
    "Season must be a whole number.": "La saison doit être un nombre entier.",
    "Updated fields in {v0} file.": "Champs mis à jour dans {v0} fichier.",
    "Updated fields in {v0} files.": "Champs mis à jour dans {v0} fichiers.",
    "Set the same series, season, genre, or other field in every selected file.": "Définir la même série, saison, le même genre ou un autre champ dans chaque fichier sélectionné.",
})

FRENCH.update({
    "Move to {v0}": "Déplacer vers {v0}",
    " and organize TV into show and season folders": " et ranger les séries dans des dossiers de série et de saison",
    "Move applied files to {v0}{v1}. Uncheck to tag and rename files in their current folders.": "Déplacer les fichiers appliqués vers {v0}{v1}. Décochez pour étiqueter et renommer les fichiers dans leurs dossiers actuels.",
})

FRENCH.update({
    "{v0} finished file was removed from the list.": "{v0} fichier terminé a été retiré de la liste.",
    "{v0} finished files were removed from the list.": "{v0} fichiers terminés ont été retirés de la liste.",
    "File list": "Liste des fichiers",
    "Remove files from the list once they are applied without problems": "Retirer les fichiers de la liste une fois appliqués sans problème",
    "Files with warnings or failures stay in the list. Undo adds files back.": "Les fichiers avec des avertissements ou des échecs restent dans la liste. Annuler les rajoute.",
})

FRENCH.update({
    "Grab a frame": "Prendre une image de la vidéo",
    "Grab frame…": "Prendre une image…",
    "Take a frame from the video at full quality and use it as artwork.": "Prendre une image de la vidéo en pleine qualité et l'utiliser comme illustration.",
    "Choose a moment in {v0}. The frame is taken at the video's full resolution.": "Choisissez un moment dans {v0}. L'image est prise à la pleine résolution de la vidéo.",
    "Loading preview…": "Chargement de l'aperçu…",
    "−5 s": "−5 s",
    "+5 s": "+5 s",
    "Use this frame": "Utiliser cette image",
    "Taking the full-quality frame…": "Prise de l'image en pleine qualité…",
    "Reading the video…": "Lecture de la vidéo…",
    "Taking frames…": "Prise des images…",
    "Frame at {v0}": "Image à {v0}",
    "Not taken": "Non prise",
    "Took a frame from {v0} file.": "Image prise dans {v0} fichier.",
    "Took frames from {v0} files.": "Images prises dans {v0} fichiers.",
    "This file has no video to take a frame from.": "Ce fichier ne contient pas de vidéo dont prendre une image.",
    "FFmpeg is unavailable for this system. Install FFmpeg to grab frames from videos.": "FFmpeg n'est pas disponible sur ce système. Installez FFmpeg pour prendre des images des vidéos.",
    "FFmpeg could not take a frame: {v0}": "FFmpeg n'a pas pu prendre d'image : {v0}",
    "no frame at that time": "aucune image à ce moment",
})

FRENCH.update({
    "Take this frame from": "Prendre cette image dans",
    "This file": "Ce fichier",
    "Selected files ({v0})": "Fichiers sélectionnés ({v0})",
    "All files in the list ({v0})": "Tous les fichiers de la liste ({v0})",
    "Take the frame at the same time from each file, for example the same moment in every episode. Files shorter than that time use their last second.": "Prendre l'image au même moment dans chaque fichier, par exemple le même moment dans chaque épisode. Les fichiers plus courts utilisent leur dernière seconde.",
})
