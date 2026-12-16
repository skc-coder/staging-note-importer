# Staging Note Universal Importer

An Anki Desktop add-on that turns a **Staging Queue** note into a universal
import inbox. You paste a plain-text import payload (in [AnkiDroid](#workflow),
AnkiWeb, or Anki Desktop) into the note's `Payload` field, sync, and on
Desktop the add-on parses the payload and creates real notes in the decks /
note types you asked for. Successful rows are stripped from the payload;
failed rows stay put with the headers so you can fix and re-run them, and
every run is summarised in the note's `StatusLog` field.

Requires Anki 2.1.54+ (Desktop). The add-on itself is Desktop-only —
AnkiDroid just syncs the staging note.

## Install

1. Download `staging_note_importer.ankiaddon`.
2. In Anki Desktop: **Tools → Add-ons → Install from file…** and pick it.
3. Restart Anki. On first profile open it auto-creates a note type called
   **Staging Queue** with two fields: `Payload` and `StatusLog`
   (names configurable, see [Configuration](#configuration)).

## Workflow

1. (Desktop, once) The `Staging Queue` note type now exists.
2. (AnkiDroid / anywhere) Create a note of that type and paste your payload
   into `Payload`. See [Payload syntax](#payload-syntax) below.
3. Sync (AnkiWeb).
4. (Desktop) The add-on runs automatically after sync finishes
   (`auto_run_after_sync`), **or** run it manually anytime via
   **Tools → Process Staging Notes**.
5. Check `StatusLog` on the staging note: imported counts, destinations
   (deck + note type), and per-row errors. Fix any rows left in `Payload`,
   sync again, re-run.

## Payload syntax

The payload is Anki's standard text-import format:

- Optional `#key:value` **header lines at the very top** (before the first
  data row). Keys are case-insensitive; the value is everything after the
  first `:`, trimmed.
- Blank lines and `#` comment lines are ignored.
- Then one **data row per line** (or per quoted multi-line block), fields
  split by the separator. Copy-pasting from a spreadsheet (tabs, quotes)
  works as-is.

### Headers

| Header | Meaning | Example |
|---|---|---|
| `#separator:` | Field separator: `comma`, `semicolon`, `tab`, `space`, `pipe`, `colon`, a single character, or `\t`. If omitted, auto-detected from the first data row (tries tab, then `;`, `,`, `\|`, `:`). Put it first — `#columns` uses it. | `#separator:semicolon` |
| `#html:` | `true` = field values are inserted as HTML. `false` = values are literal text (HTML-escaped, line breaks become `<br>`). Default comes from `default_html` config. | `#html:false` |
| `#notetype:` | Default target note type for all rows. **Must already exist** in your Desktop collection (by name, or numeric ID). Overridden per-row by `#notetype column:`. | `#notetype:Basic` |
| `#deck:` | Default deck for all rows. Names create nested subdecks automatically (`A::B`); a numeric ID targets an existing deck. Overridden per-row by `#deck column:`. Default deck if omitted and no deck column. | `#deck:Physics::Mechanics` |
| `#tags:` | Space-separated tags added to every imported note (merged with `#tags column:` values). | `#tags:batch1 calculus` |
| `#columns:` | Field names of the target note type, in the same order as your data columns. Enables named mapping (see below). Split with the `#separator`. | `#columns:Front;Back` |
| `#notetype column:` | 1-based column number holding each row's note type. That column is consumed (not imported as a field) and overrides `#notetype:`. | `#notetype column:1` |
| `#deck column:` | 1-based column number holding each row's deck. Consumed, overrides `#deck:`. | `#deck column:2` |
| `#tags column:` | 1-based column number holding space-separated tags for that row. Consumed, merged with `#tags:`. | `#tags column:3` |
| `#guid column:` | 1-based column number holding the GUID (Note GUID) to set on the created note. Consumed. | `#guid column:4` |

Anything else on a `#` line is treated as a comment.

### How fields map to the note type

- **Positional (default):** 1st regular column → 1st field of the note type,
  2nd → 2nd, and so on (after removing any special columns). Extra columns
  beyond the note type's fields are ignored.
- **Named (`#columns:`):** values are matched to note-type fields *by name*,
  so column order needn't match field order. Only used when `#columns:` is
  present **and** there is no `#notetype column:`. An unknown column name is
  an error (the row is kept in `Payload`).
- The note type's **first field must be non-empty**, otherwise the row fails.

### Quoting & multi-line fields

Fields may be wrapped in `"…"` (CSV style) to contain the separator; a `"`
inside a quoted field is written `""`. A quoted field may span multiple
lines (in AnkiDroid these arrive as `<br>` and are handled):

```
hello;"this is
a ""quoted""
multiline"
```

### Examples

Basic positional import:

```
#separator:semicolon
#notetype:Basic
#deck:Math::Calculus
#tags:calculus batch1
What is d/dx(x^2)?;2x
What is the integral of 1/x?;ln|x|
```

Named columns (order free, matched by field name):

```
#separator:semicolon
#html:true
#notetype:Basic
#columns:Front;Back
What is 2 + 2?;4
```

Mixed note types & decks per row, via special columns:

```
#separator:pipe
#notetype column:1
#deck column:2
#tags column:3
#tags:batch1
Basic|Math::Calculus|integral|What is d/dx(x^2)?|2x
Cloze|Physics::Optics|snell|{{c1::n1 sin(theta1)}} = n2 sin(theta2)|Snell's Law
```

## Errors & the StatusLog

After each run the add-on prepends a timestamped entry to `StatusLog`, e.g.
`Imported: 2 | Failed: 2` plus one line per destination and per failed row.
Common failures (row is **kept** in `Payload` for fixing):

- `Note type '…' does not exist in collection.` — create it on Desktop first.
- `Column '…' does not exist on note type '…'.` — typo in `#columns:`.
- `First field '…' on note type '…' cannot be empty.`
- `No note type specified` — set `#notetype:` or `#notetype column:`.

If every row succeeds, `Payload` is cleared. There is no de-duplication
beyond the optional `#guid column:` — re-running the same payload imports
duplicates, so fix leftovers instead of re-pasting everything.

## Configuration

In the add-on config (`Tools → Add-ons → Staging Note Universal Importer → Config`):

| Key | Default | Meaning |
|---|---|---|
| `staging_notetype_name` | `"Staging Queue"` | Note type used as the staging inbox |
| `payload_field_name` | `"Payload"` | Field holding the payload |
| `log_field_name` | `"StatusLog"` | Field receiving run summaries |
| `auto_run_after_sync` | `true` | Process staging notes when a sync finishes |
| `show_popup_on_sync` | `true` | Show a summary popup after auto-runs |
| `default_html` | `true` | Default for `#html:` when a payload omits it |

## Limitations

- Target note types must already exist on Desktop; only decks are auto-created.
- `#key:value` headers are only recognised above the first data row.
- Desktop (Anki 2.1.54+) only; AnkiDroid's role is creating/syncing the note.

## Development

Packaging: zip `__init__.py`, `ingestor.py`, `importer_parser.py`,
`config.json`, `config.md`, `manifest.json` at the **root** of the zip
(no wrapping folder, no `tests/`, `__pycache__/`, or `.git/`) and rename it
`staging_note_importer.ankiaddon`.

Tests (no Anki needed):

```bash
python3 -m unittest discover -s tests -v
```
