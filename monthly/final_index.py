"""finals/index.json, the list of final reports, read strictly.

History and the month rows show what it says, and marking a report final adds to it. An index that
is not as expected is a StorageError: it must not be shown, and never be written over.
"""
from __future__ import annotations

import datetime as dt
import json
import re

from .github_store import StorageError
from .properties import load_properties

INDEX = "finals/index.json"
MONTH = re.compile(r"20[0-9]{2}-(0[1-9]|1[0-2])")
VERSION = re.compile(r"v[1-9][0-9]{0,3}")
BROKEN_INDEX = "The list of final reports could not be read"
PROPERTIES = load_properties()
TEXTS = ("finalAt", "finalBy", "run", "rev", "builtAt")


def _good(entry) -> bool:
    """Whether one entry holds all it should. What is missing or of another kind may raise instead."""
    dt.datetime.fromisoformat(entry["finalAt"])
    return bool(entry["code"] in PROPERTIES and MONTH.fullmatch(entry["month"])
                and VERSION.fullmatch(entry["version"]) and type(entry["current"]) is bool
                and type(entry["figures"]) is dict and all(type(entry[key]) is str for key in TEXTS))


def entries_of(data: bytes | None) -> list[dict]:
    """The entries of the index file, [] if there is none.

    Each version is listed once, and each property and month has exactly one current version.
    """
    if data is None:
        return []
    try:
        entries = json.loads(data)["finals"]
        good = isinstance(entries, list) and all(map(_good, entries))
        if good:
            versions = [(e["code"], e["month"], e["version"]) for e in entries]
            current = [(e["code"], e["month"]) for e in entries if e["current"]]
            good = (len(set(versions)) == len(versions)
                    and len(set(current)) == len(current) and set(current) == {v[:2] for v in versions})
    except (ValueError, KeyError, TypeError):  # "from None": the cause can quote the file
        raise StorageError(BROKEN_INDEX) from None
    if not good:
        raise StorageError(BROKEN_INDEX)
    return entries
