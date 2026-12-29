"""Throwaway spike: can a Daylio history be imported without losing anything?

Reads the CSV export and the .daylio backup, accounts for every row, and compares the two.
The command prints counts and row numbers only, never diary text.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import csv
import html
import io
import json
import os
import re
import sys
import zipfile
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

UNNAMED_MOOD = "built-in mood "
MAX_BACKUP_BYTES = 200 * 1024 * 1024
TIME_FORMATS = ("%H:%M", "%I:%M %p")
REQUIRED_COLUMNS = ("full_date", "mood")
KNOWN_COLUMNS = frozenset(
    ("full_date", "date", "weekday", "time", "mood", "activities", "note_title", "note", "scales", "scale")
)
LINE_BREAK = re.compile(r"<br ?/?>|</p>|</div>|</li>", re.IGNORECASE)
TAG = re.compile(r"<[^<>]*>")


class ImportFailure(Exception):
    """The file as a whole cannot be read."""


@dataclass(frozen=True)
class Entry:
    when: datetime
    mood: str
    activities: tuple[str, ...] = ()
    title: str = ""
    note: str = ""
    photos: int = 0


@dataclass
class Result:
    rows: int = 0
    entries: list[Entry] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return self.rows == len(self.entries) and not self.problems and not self.warnings


def plain_text(value: str) -> str:
    """Turn the light HTML used in notes into plain text."""
    text = TAG.sub("", LINE_BREAK.sub("\n", value))
    lines = html.unescape(text).replace("\xa0", " ").splitlines()
    return "\n".join(line.rstrip() for line in lines).strip()


def _csv_time(value: str) -> tuple[int, int]:
    # some locales put a narrow no-break space before AM/PM
    cleaned = " ".join(value.split())
    for pattern in TIME_FORMATS:
        try:
            parsed = datetime.strptime(cleaned, pattern)
        except ValueError:
            continue
        return parsed.hour, parsed.minute
    raise ValueError("time not understood")


def _csv_entry(row: dict[str, Any]) -> Entry:
    if None in row or None in row.values():
        raise ValueError("wrong number of columns")
    mood = row["mood"].strip()
    if not mood:
        raise ValueError("no mood")
    try:
        day = datetime.strptime(row["full_date"].strip(), "%Y-%m-%d")
    except ValueError:
        raise ValueError("date not understood") from None
    hour, minute = _csv_time(row["time"]) if row.get("time") else (0, 0)
    names = (name.strip() for name in row.get("activities", "").split(" | "))
    return Entry(
        when=day.replace(hour=hour, minute=minute),
        mood=mood,
        activities=tuple(sorted(name for name in names if name)),
        title=plain_text(row.get("note_title", "")),
        note=plain_text(row.get("note", "")),
    )


def parse_csv(text: str) -> Result:
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff"), newline=""))
    columns = reader.fieldnames or []
    missing = [name for name in REQUIRED_COLUMNS if name not in columns]
    if missing:
        raise ImportFailure(f"not a Daylio CSV export: missing {', '.join(missing)}")
    result = Result()
    if "time" not in columns:
        result.warnings.append("the export has no time column; every entry is set to 00:00")
    unknown = sum(name not in KNOWN_COLUMNS for name in columns)
    if unknown:
        result.warnings.append(f"{unknown} column(s) not recognized and not imported")
    for number, row in enumerate(reader, start=1):
        result.rows += 1
        try:
            result.entries.append(_csv_entry(row))
        except ValueError as error:
            result.problems.append(f"row {number}: {error}")
    return result


def _backup_json(data: bytes) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("backup.daylio")
            if info.file_size > MAX_BACKUP_BYTES:
                raise ImportFailure("the backup is larger than this spike accepts")
            document = json.loads(base64.b64decode(archive.read(info)))
    except (zipfile.BadZipFile, KeyError, binascii.Error, ValueError) as error:
        raise ImportFailure(f"not a readable .daylio backup ({type(error).__name__})") from None
    if not isinstance(document, dict) or not isinstance(document.get("dayEntries"), list):
        raise ImportFailure("the backup has no list of entries")
    return document


def _names(items: Iterable[dict[str, Any]], key: str) -> dict[int, str]:
    return {item["id"]: item.get(key) or "" for item in items}


def _backup_entry(raw: dict[str, Any], moods: dict[int, str], tags: dict[int, str]) -> Entry:
    unknown = sum(tag not in tags for tag in raw.get("tags", []))
    if unknown:
        raise ValueError(f"{unknown} activity id(s) not defined in the backup")
    if raw["mood"] not in moods:
        raise ValueError("mood id not defined in the backup")
    return Entry(
        # months count from 0 in the backup; these fields hold the local time the user saw
        when=datetime(raw["year"], raw["month"] + 1, raw["day"], raw["hour"], raw["minute"]),
        mood=moods[raw["mood"]] or f"{UNNAMED_MOOD}{raw['mood']}",
        activities=tuple(sorted(tags[tag].strip() for tag in raw.get("tags", []))),
        title=plain_text(raw.get("note_title") or ""),
        note=plain_text(raw.get("note") or ""),
        photos=len(raw.get("assets", [])),
    )


def parse_backup(data: bytes) -> Result:
    document = _backup_json(data)
    try:
        moods = _names(document.get("customMoods", []), "custom_name")
        tags = _names(document.get("tags", []), "name")
    except (KeyError, TypeError, AttributeError):
        raise ImportFailure("the mood or activity list has an unknown layout") from None
    result = Result()
    for number, raw in enumerate(document["dayEntries"], start=1):
        result.rows += 1
        try:
            result.entries.append(_backup_entry(raw, moods, tags))
        except ValueError as error:
            result.problems.append(f"entry {number}: {error}")
        except (KeyError, TypeError, AttributeError) as error:
            result.problems.append(f"entry {number}: unknown layout ({type(error).__name__})")
    unnamed = sum(entry.mood.startswith(UNNAMED_MOOD) for entry in result.entries)
    if unnamed:
        result.warnings.append(f"{unnamed} entries use a built-in mood whose name is not in the backup")
    photos = sum(entry.photos for entry in result.entries)
    if photos:
        result.warnings.append(f"{photos} photo(s) or recording(s) found but not imported by this spike")
    return result


def compare(left: Result, right: Result) -> dict[str, int]:
    """Count entries that differ between two readings of the same diary."""
    differences: dict[str, int] = {}
    for name in ("when", "activities", "title", "note"):
        a = Counter((entry.when, getattr(entry, name)) for entry in left.entries)
        b = Counter((entry.when, getattr(entry, name)) for entry in right.entries)
        differences[name] = max((a - b).total(), (b - a).total())
    # a mood without a name in the backup cannot be compared; parse_backup warns about those
    skipped = {entry.when for entry in left.entries + right.entries if entry.mood.startswith(UNNAMED_MOOD)}
    a = Counter((entry.when, entry.mood) for entry in left.entries if entry.when not in skipped)
    b = Counter((entry.when, entry.mood) for entry in right.entries if entry.when not in skipped)
    differences["mood"] = max((a - b).total(), (b - a).total())
    return differences


def read_diary_file(name: str, suffix: str) -> bytes:
    """Read a diary file from the current folder; links and paths that lead elsewhere are refused."""
    folder = os.path.realpath(os.getcwd())
    path = os.path.realpath(os.path.join(folder, name))
    if os.path.commonpath([folder, path]) != folder:
        raise ImportFailure("the file is outside the current folder")
    if not path.lower().endswith(suffix):
        raise ImportFailure(f"expected a {suffix} file")
    with open(path, "rb") as source:
        return source.read()


def describe(label: str, result: Result) -> list[str]:
    lines = [f"{label}: {result.rows} rows, {len(result.entries)} imported, {len(result.problems)} not imported"]
    if result.entries:
        days = [entry.when.date() for entry in result.entries]
        lines.append(f"  from {min(days)} to {max(days)}")
    return lines + [f"  ! {text}" for text in result.problems + result.warnings]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that a Daylio history can be imported in full.")
    parser.add_argument("csv", help="CSV export from Daylio, in the current folder")
    parser.add_argument("--backup", help=".daylio backup of the same diary, to compare")
    args = parser.parse_args(argv)
    try:
        exported = parse_csv(read_diary_file(args.csv, ".csv").decode("utf-8"))
        print("\n".join(describe("CSV", exported)))
        complete = exported.complete
        if args.backup:
            backup = parse_backup(read_diary_file(args.backup, ".daylio"))
            print("\n".join(describe("Backup", backup)))
            differences = compare(exported, backup)
            print("Entries that differ: " + ", ".join(f"{name} {count}" for name, count in differences.items()))
            complete = complete and backup.complete and not any(differences.values())
    except (ImportFailure, OSError, UnicodeDecodeError, csv.Error) as error:
        reason = str(error) if isinstance(error, ImportFailure) else type(error).__name__
        print(f"Could not read the file: {reason}", file=sys.stderr)
        return 2
    print("Result: everything was imported" if complete else "Result: NOT complete, see the notes above")
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
