"""All diaries here are invented. The file layouts follow public write-ups, not a real export."""

import base64
import csv
import io
import json
import zipfile
from datetime import datetime, timedelta

import pytest

import daylio_import as di

HEADER = "full_date,date,weekday,time,mood,activities,note_title,note\n"
MOODS = [
    {"id": 1, "custom_name": "rad"},
    {"id": 2, "custom_name": "good"},
    {"id": 3, "custom_name": ""},
]
TAGS = [{"id": 10, "name": "work"}, {"id": 11, "name": "long walk"}]


def raw_entry(**changes):
    entry = {
        "id": 1,
        "year": 2026,
        "month": 0,
        "day": 31,
        "hour": 21,
        "minute": 5,
        "mood": 2,
        "tags": [11, 10],
        "note_title": "Title",
        "note": "one<br>two",
        "assets": [],
    }
    return entry | changes


def backup(entries, **changes):
    document = {"version": 15, "customMoods": MOODS, "tags": TAGS, "dayEntries": entries} | changes
    return archive(base64.b64encode(json.dumps(document).encode()))


def archive(content, name="backup.daylio"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as target:
        target.writestr(name, content)
    return buffer.getvalue()


def test_csv_keeps_every_field():
    text = "\ufeff" + HEADER + '2026-01-31,Jan 31,Saturday,21:05,good,long walk | work,Title,"a, ""b""<br>c &amp; d"\n'
    result = di.parse_csv(text)
    assert result.complete
    assert result.entries == [
        di.Entry(datetime(2026, 1, 31, 21, 5), "good", ("long walk", "work"), "Title", 'a, "b"\nc & d')
    ]


@pytest.mark.parametrize(
    ("value", "expected"),
    [("9:05 PM", (21, 5)), ("9:05\u202fPM", (21, 5)), ("12:00 AM", (0, 0)), ("00:00", (0, 0)), ("23:59", (23, 59))],
)
def test_csv_time_formats(value, expected):
    entry = di.parse_csv(HEADER + f"2026-01-31,x,x,{value},good,,,\n").entries[0]
    assert (entry.when.hour, entry.when.minute) == expected


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        ("2026-02-30,x,x,21:05,good,,,", "date"),
        ("2026-01-31,x,x,late,good,,,", "time"),
        ("2026-01-31,x,x,21:05,,,,", "no mood"),
        ("2026-01-31,x,x,21:05,good", "columns"),
        ("2026-01-31,x,x,21:05,good,,,,extra", "columns"),
    ],
)
def test_bad_rows_are_reported_and_never_dropped(row, reason):
    result = di.parse_csv(HEADER + row + "\n2026-01-31,x,x,21:05,good,,,\n")
    assert (result.rows, len(result.entries), len(result.problems)) == (2, 1, 1)
    assert "row 1" in result.problems[0] and reason in result.problems[0]
    assert not result.complete


def test_csv_warns_about_what_it_leaves_out():
    result = di.parse_csv("full_date,mood,sleep\n2026-01-31,good,8\n")
    assert len(result.entries) == 1
    assert len(result.warnings) == 2
    assert not result.complete


def test_other_csv_files_are_refused():
    with pytest.raises(di.ImportFailure, match="full_date, mood"):
        di.parse_csv("a,b\n1,2\n")


def test_backup_keeps_every_field():
    result = di.parse_backup(backup([raw_entry()]))
    assert result.complete
    assert result.entries == [
        di.Entry(datetime(2026, 1, 31, 21, 5), "good", ("long walk", "work"), "Title", "one\ntwo")
    ]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"tags": [99]}, "activity"),
        ({"mood": 99}, "mood"),
        ({"month": 12}, "month"),
        ({"day": None}, "layout"),
    ],
)
def test_bad_backup_entries_are_reported(changes, reason):
    result = di.parse_backup(backup([raw_entry(**changes), raw_entry()]))
    assert (result.rows, len(result.entries)) == (2, 1)
    assert "entry 1" in result.problems[0] and reason in result.problems[0]


def test_backup_warns_about_photos_and_unnamed_moods():
    result = di.parse_backup(backup([raw_entry(mood=3, assets=[7, 8])]))
    assert result.entries[0].photos == 2
    assert len(result.warnings) == 2


@pytest.mark.parametrize(
    "data",
    [
        b"not a zip",
        archive(b"x", name="other"),
        archive(b"!"),
        archive(base64.b64encode(b"[]")),
        backup([], dayEntries=None),
        backup([], tags=[{"name": "no id"}]),
    ],
)
def test_unreadable_backups_are_refused(data):
    with pytest.raises(di.ImportFailure):
        di.parse_backup(data)


def test_oversized_backup_is_refused(monkeypatch):
    monkeypatch.setattr(di, "MAX_BACKUP_BYTES", 10)
    with pytest.raises(di.ImportFailure, match="larger"):
        di.parse_backup(backup([raw_entry()]))


def year_of_entries():
    """A year with two entries on some days, plus the CSV Daylio would write for it."""
    raws, output = [], io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(HEADER.strip().split(","))
    moments = [datetime(2025, 1, 1, 8) + timedelta(hours=18 * step) for step in range(487)]
    for step, when in enumerate(moments):
        note = f'day {step}, "quoted"<br>line two 🙂' if step % 3 else ""
        tags = [[], [10], [10, 11]][step % 3]
        raws.append(
            raw_entry(
                year=when.year,
                month=when.month - 1,
                day=when.day,
                hour=when.hour,
                minute=0,
                mood=1 + step % 2,
                tags=tags,
                note=note,
            )
        )
        names = " | ".join(tag["name"] for tag in TAGS if tag["id"] in tags)
        writer.writerow([when.date(), "", "", f"{when:%H:%M}", MOODS[step % 2]["custom_name"], names, "Title", note])
    return raws, output.getvalue()


def test_a_year_reads_the_same_from_both_files(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    raws, text = year_of_entries()
    (tmp_path / "a.csv").write_text(text, encoding="utf-8", newline="")
    (tmp_path / "a.daylio").write_bytes(backup(raws))
    assert di.main(["a.csv", "--backup", "a.daylio"]) == 0
    output = capsys.readouterr().out
    assert "487 rows, 487 imported, 0 not imported" in output
    assert "everything was imported" in output
    assert "quoted" not in output and "work" not in output


def test_a_missing_or_changed_entry_is_found(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    raws, text = year_of_entries()
    raws[5]["note"] = "changed"
    (tmp_path / "a.csv").write_text(text, encoding="utf-8", newline="")
    (tmp_path / "a.daylio").write_bytes(backup(raws[:-1]))
    assert di.main(["a.csv", "--backup", "a.daylio"]) == 1
    assert "whole entries 2, when 1, mood 1, activities 1, title 1, note 2" in capsys.readouterr().out


def test_moods_that_differ_between_files_are_found():
    raws, text = year_of_entries()
    raws[5]["mood"] = 1 if raws[5]["mood"] == 2 else 2
    assert di.compare(di.parse_csv(text), di.parse_backup(backup(raws)))["mood"] == 1


def test_moods_without_a_name_are_not_counted_as_different():
    raws, text = year_of_entries()
    raws[5]["mood"] = 3
    result = di.parse_backup(backup(raws))
    assert di.compare(di.parse_csv(text), result)["mood"] == 0
    assert not result.complete


def test_errors_do_not_print_file_content(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "a.csv"
    path.write_text("my secret diary\n", encoding="utf-8")
    assert di.main(["a.csv"]) == 2
    assert "secret" not in capsys.readouterr().err
    assert di.main(["missing.csv"]) == 2


def test_only_diary_files_in_the_current_folder_are_read(tmp_path, capsys, monkeypatch):
    inside = tmp_path / "diary"
    inside.mkdir()
    outside = tmp_path / "other.csv"
    outside.write_text("full_date,mood\n2026-01-31,good\n", encoding="utf-8")
    (inside / "link.csv").symlink_to(outside)
    (inside / "notes.txt").write_text("x", encoding="utf-8")
    monkeypatch.chdir(inside)
    for name in ("../other.csv", str(outside), "link.csv", "notes.txt", "missing.csv"):
        assert di.main([name]) == 2
        assert "no .csv file with that name in the current folder" in capsys.readouterr().err


def test_notes_swapped_between_entries_at_the_same_time_are_found():
    rows = HEADER + "2026-01-31,x,x,21:05,rad,,,{}\n2026-01-31,x,x,21:05,good,,,{}\n"
    differences = di.compare(di.parse_csv(rows.format("first", "second")), di.parse_csv(rows.format("second", "first")))
    assert differences["whole entries"] == 2
    assert differences["note"] == differences["mood"] == 0


@pytest.mark.parametrize("column", ["scale", "scales"])
def test_scale_columns_are_reported_as_not_imported(column):
    result = di.parse_csv(f"full_date,time,mood,{column}\n2026-01-31,21:05,good,8\n")
    assert result.warnings == ["1 column(s) not imported"]
    assert not result.complete


def test_an_unclosed_quote_stops_the_import():
    text = HEADER + '2026-01-31,x,x,21:05,good,,,"unfinished\n2026-02-01,x,x,21:05,good,,,\n'
    with pytest.raises(di.ImportFailure, match="damaged CSV"):
        di.parse_csv(text)


@pytest.mark.parametrize("value", ["", " "])
def test_an_entry_without_a_time_is_reported(value):
    result = di.parse_csv(HEADER + f"2026-01-31,x,x,{value},good,,,\n")
    assert len(result.entries) == 1
    assert "1 row(s) have no time" in result.warnings[0]
    assert not result.complete


def test_empty_lists_may_be_null_in_the_backup():
    result = di.parse_backup(backup([raw_entry(tags=None, assets=None)], tags=None))
    assert result.complete
    assert result.entries[0].activities == ()
    assert di.parse_backup(backup([raw_entry()], customMoods=None)).problems == [
        "entry 1: mood id not defined in the backup"
    ]


def test_repeated_column_names_are_refused():
    with pytest.raises(di.ImportFailure, match="repeats a column"):
        di.parse_csv("full_date,time,mood,note,note\n2026-01-31,12:00,good,first,second\n")
