"""Editable credit lists and the MP4/iTunes movie-information tag."""

import logging
import plistlib
from xml.parsers.expat import ExpatError

from mutagen.mp4 import MP4FreeForm

from .i18n import tr


MOVIE_INFO_ATOM = "----:com.apple.iTunes:iTunMOVI"
MOVIE_INFO_FIELDS = {"directors": "directors", "producers": "producers", "cast": "cast", "studio": "studio"}
logger = logging.getLogger(__name__)


def joined_names(names):
    return "; ".join(dict.fromkeys(name.strip() for name in names if name and name.strip()))


def split_names(value):
    return [name.strip() for name in value.split(";") if name.strip()]


def is_producer(role):
    role = (role or "").casefold()
    return role == "producer" or role.endswith((" producer", "-producer"))


def movie_info(tags):
    atoms = tags.get(MOVIE_INFO_ATOM, [])
    if not atoms:
        return {}
    try:
        info = plistlib.loads(bytes(atoms[0]))
    except (plistlib.InvalidFileException, ExpatError, ValueError, OverflowError) as error:
        raise ValueError(tr("The existing MP4 movie-info tag could not be read; it was left unchanged.")) from error
    if not isinstance(info, dict) or len(atoms) != 1:
        raise ValueError(tr("The existing MP4 movie-info tag could not be read; it was left unchanged."))
    return info


def movie_info_value(info, key):
    value = info.get(key)
    if key == "studio":
        return value if isinstance(value, str) else ""
    if not isinstance(value, list):
        return ""
    return joined_names(person["name"] for person in value
                        if isinstance(person, dict) and isinstance(person.get("name"), str))


def read_movie_info(tags, path):
    try:
        info = movie_info(tags)
    except ValueError as error:
        logger.warning("%s: %s", path, error)
        return {}
    return {field: value for field, key in MOVIE_INFO_FIELDS.items() if (value := movie_info_value(info, key))}


def write_movie_info(tags, values, locks):
    changes = {key: value.strip() for field, key in MOVIE_INFO_FIELDS.items()
               if field not in locks and (value := values.get(field, "")).strip()}
    if not changes:
        return
    info = movie_info(tags)
    changed = False
    for key, value in changes.items():
        if value == movie_info_value(info, key):
            continue
        if key == "studio":
            info[key] = value
        else:
            people = info.get(key)
            by_name = {person["name"]: person for person in people
                       if isinstance(person, dict) and isinstance(person.get("name"), str)} if isinstance(people, list) else {}
            info[key] = [by_name.get(name, {"name": name}) for name in dict.fromkeys(split_names(value))]
        changed = True
    if changed:
        tags[MOVIE_INFO_ATOM] = [MP4FreeForm(plistlib.dumps(info))]
