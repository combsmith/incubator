# Mood tracker import spike

A throwaway spike for one question from the [decision brief](../../ideas/mood-tracker/brief.md):
**can someone move their Daylio history without losing anything?**

## Result so far

**Not answered yet.** The importer reads an invented diary of 487 entries over a year with no loss, from both the
CSV export and the `.daylio` backup. The file layouts come from public write-ups. **No real Daylio file has been tested.**

| Data | CSV export | `.daylio` backup |
|---|---|---|
| Date and time, mood, activities, note title, note | Read | Read |
| Names of built-in moods | Read | May be missing; reported |
| Scales, or any other extra column | Not imported; reported | Not imported, **and not reported** |
| Text formatting in notes | Turned into plain text | Turned into plain text |
| Photos and voice recordings | Not in the file, as far as we know | Counted, not imported |
| Goals, reminders, mood colors | Not imported | Not imported, **and not reported** |

## Test it with a real diary

You need Python 3.11 or newer. Export the CSV and a backup from the same diary on the same day, then open a
terminal in the folder that holds both files and run this, with the path to your copy of the repository:

```bash
python3 path/to/incubator/pocs/mood-tracker/daylio_import.py export.csv --backup backup.daylio
```

It only reads `.csv` and `.daylio` files in the current folder.
It runs on your computer, sends nothing, and prints only counts, dates and row numbers. It never prints moods,
activities or notes. Keep diary files outside this repository; `.gitignore` also blocks them in this folder.

Exit codes: `0` everything imported, `1` something was missing or different, `2` the file could not be read.

## Sources for the formats

- CSV columns: [daylio-parser](https://github.com/staticf0x/daylio-parser)
- Backup layout: [Mathis Gauthey's write-up](https://mathisgauthey.github.io/how-i-reverse-engineered-daylio-backup-to-allow-for-csv-file-importing)
  and [pixels2daylio](https://github.com/ablomer/pixels2daylio). Neither is official.
