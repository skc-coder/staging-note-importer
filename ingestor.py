"""
Schema-agnostic, dynamic Anki collection ingestor for Staging Notes.
"""

from __future__ import annotations

import datetime
import html
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .importer_parser import (
    ImportHeaders,
    ParsedRecord,
    field_html_to_plain_text,
    parse_payload,
)


@dataclass
class RecordError:
    row_number: int
    reason: str
    raw_text: str


@dataclass
class IngestSummary:
    staging_notes_scanned: int = 0
    staging_notes_processed: int = 0
    succeeded: int = 0
    failed: int = 0
    destinations: Dict[Tuple[str, str], int] = field(default_factory=dict)  # (deck, notetype) -> count
    errors: List[RecordError] = field(default_factory=list)
    fatal_errors: List[str] = field(default_factory=list)


def _resolve_notetype(col: Any, identifier: Optional[str]) -> Optional[Dict[str, Any]]:
    if not identifier:
        return None
    ident = identifier.strip()
    nt = col.models.by_name(ident)
    if nt is not None:
        return nt
    if ident.isdigit():
        nt = col.models.get(int(ident))
        if nt is not None:
            return nt
    return None


def _resolve_deck_id(col: Any, identifier: Optional[str]) -> Tuple[int, str]:
    """
    Resolve deck name or numeric ID. Creates nested subdecks automatically
    if a name is given and doesn't exist yet.
    """
    if not identifier or not identifier.strip():
        did = col.decks.id("Default")
        return did, "Default"

    ident = identifier.strip()
    if ident.isdigit():
        existing = col.decks.get(int(ident))
        if existing is not None:
            return int(ident), existing.get("name", ident)

    did = col.decks.id(ident)
    return did, ident


def _process_record(
    col: Any,
    record: ParsedRecord,
    headers: ImportHeaders,
) -> Tuple[Optional[Tuple[str, str]], Optional[str]]:
    """
    Validate and insert a single ParsedRecord into `col`.
    Returns ((deck_name, notetype_name), None) on success,
    or (None, error_message) on failure.
    """
    fields = record.fields
    special_indices = set()

    # 1. Resolve Note Type
    nt_ident = headers.notetype
    if headers.notetype_column is not None:
        idx = headers.notetype_column - 1
        special_indices.add(idx)
        if idx < len(fields) and fields[idx].strip():
            nt_ident = fields[idx].strip()

    if not nt_ident:
        return None, "No note type specified (set #notetype or #notetype column)."

    notetype = _resolve_notetype(col, nt_ident)
    if notetype is None:
        return None, f"Note type '{nt_ident}' does not exist in collection."

    nt_name = notetype["name"]
    nt_field_names = [f["name"] for f in notetype["flds"]]
    if not nt_field_names:
        return None, f"Note type '{nt_name}' has no fields."

    # 2. Resolve Deck
    deck_ident = headers.deck
    if headers.deck_column is not None:
        idx = headers.deck_column - 1
        special_indices.add(idx)
        if idx < len(fields) and fields[idx].strip():
            deck_ident = fields[idx].strip()

    deck_id, deck_name = _resolve_deck_id(col, deck_ident)

    # 3. Resolve Tags
    tags: List[str] = list(headers.tags)
    if headers.tags_column is not None:
        idx = headers.tags_column - 1
        special_indices.add(idx)
        if idx < len(fields) and fields[idx].strip():
            tags.extend(t for t in fields[idx].split() if t)

    # 4. Resolve GUID (excluded from regular fields)
    guid_val: Optional[str] = None
    if headers.guid_column is not None:
        idx = headers.guid_column - 1
        special_indices.add(idx)
        if idx < len(fields) and fields[idx].strip():
            guid_val = fields[idx].strip()

    # 5. Extract regular fields
    regular_values: List[str] = []
    regular_col_names: List[str] = []
    for i, val in enumerate(fields):
        if i in special_indices:
            continue
        regular_values.append(val)
        if headers.columns and i < len(headers.columns):
            regular_col_names.append(headers.columns[i])

    if not regular_values:
        return None, "Record contains no regular field values."

    # 6. Map regular values to target note type fields
    mapped_fields: Dict[str, str] = {}
    use_named_mapping = (
        bool(headers.columns)
        and len(regular_col_names) == len(regular_values)
        and headers.notetype_column is None
    )

    if use_named_mapping:
        nt_field_set = set(nt_field_names)
        for col_name, val in zip(regular_col_names, regular_values):
            if col_name not in nt_field_set:
                return (
                    None,
                    f"Column '{col_name}' does not exist on note type '{nt_name}' "
                    f"(available: {', '.join(nt_field_names)}).",
                )
            mapped_fields[col_name] = val
    else:
        # Standard Anki positional mapping (1st regular col -> 1st field, etc.)
        for idx, val in enumerate(regular_values):
            if idx < len(nt_field_names):
                mapped_fields[nt_field_names[idx]] = val

    # Validate required first field is non-empty
    first_field_name = nt_field_names[0]
    if not mapped_fields.get(first_field_name, "").strip():
        return None, f"First field '{first_field_name}' on note type '{nt_name}' cannot be empty."

    # 7. Create and populate note
    note = col.new_note(notetype)
    for fname, val in mapped_fields.items():
        if headers.html is False:
            val = html.escape(val, quote=False).replace("\n", "<br>")
        note[fname] = val

    for t in tags:
        note.add_tag(t)

    if guid_val:
        note.guid = guid_val

    col.add_note(note, deck_id)
    return (deck_name, nt_name), None


def _format_log_entry(
    timestamp: str,
    succeeded: int,
    failed: int,
    destinations: Dict[Tuple[str, str], int],
    errors: List[RecordError],
) -> str:
    lines = [f"[{timestamp}] Imported: {succeeded} | Failed: {failed}"]
    for (deck, nt), count in sorted(destinations.items()):
        lines.append(f"  + {count} -> Deck: {deck} | NoteType: {nt}")
    for err in errors:
        lines.append(f"  ! Row {err.row_number}: {err.reason}")
    return "<br>".join(html.escape(ln) for ln in lines)


def ensure_staging_notetype(col: Any, config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Return the staging note type, creating it (with Payload and StatusLog
    fields and a basic card template) if it does not exist yet.
    """
    nt_name = config.get("staging_notetype_name", "Staging Queue")
    payload_field = config.get("payload_field_name", "Payload")
    log_field = config.get("log_field_name", "StatusLog")

    staging_nt = col.models.by_name(nt_name)
    if staging_nt is not None:
        return staging_nt

    mm = col.models
    model = mm.new(nt_name)
    mm.add_field(model, mm.new_field(payload_field))
    mm.add_field(model, mm.new_field(log_field))

    tmpl = mm.new_template("Staging Card")
    tmpl["qfmt"] = f"{{{{{payload_field}}}}}"
    tmpl["afmt"] = f"{{{{FrontSide}}}}<hr id=answer>{{{{{log_field}}}}}"
    mm.add_template(model, tmpl)
    mm.add(model)
    return model


def process_staging_notes(col: Any, config: Dict[str, Any]) -> IngestSummary:
    """
    Scan all notes of `staging_notetype_name`, parse their `payload_field_name`,
    import valid records, strip them from the payload, and append a timestamped
    summary to `log_field_name`.
    """
    summary = IngestSummary()

    nt_name = config.get("staging_notetype_name", "Staging Queue")
    payload_field = config.get("payload_field_name", "Payload")
    log_field = config.get("log_field_name", "StatusLog")
    default_html = bool(config.get("default_html", True))

    staging_nt = ensure_staging_notetype(col, config)

    nt_fields = {f["name"] for f in staging_nt["flds"]}
    if payload_field not in nt_fields:
        summary.fatal_errors.append(
            f"Payload field '{payload_field}' not found on note type '{nt_name}'."
        )
        return summary
    if log_field not in nt_fields:
        summary.fatal_errors.append(
            f"Log field '{log_field}' not found on note type '{nt_name}'."
        )
        return summary

    note_ids = col.find_notes(f'"note:{nt_name}"')
    summary.staging_notes_scanned = len(note_ids)

    for nid in note_ids:
        staging_note = col.get_note(nid)
        raw_html = staging_note[payload_field]
        plain_text = field_html_to_plain_text(raw_html)
        if not plain_text.strip():
            continue

        summary.staging_notes_processed += 1
        parse_res = parse_payload(plain_text, default_html=default_html)

        note_succeeded = 0
        note_destinations: Dict[Tuple[str, str], int] = {}
        note_errors: List[RecordError] = []
        failed_raw_blocks: List[str] = []

        for rec in parse_res.records:
            dest, err_msg = _process_record(col, rec, parse_res.headers)
            if err_msg is None and dest is not None:
                note_succeeded += 1
                summary.succeeded += 1
                note_destinations[dest] = note_destinations.get(dest, 0) + 1
                summary.destinations[dest] = summary.destinations.get(dest, 0) + 1
            else:
                err = RecordError(
                    row_number=rec.row_number,
                    reason=err_msg or "Unknown error",
                    raw_text=rec.raw_text,
                )
                note_errors.append(err)
                summary.errors.append(err)
                summary.failed += 1
                failed_raw_blocks.append(rec.raw_text)

        # Update Payload field: clear if all succeeded, else keep headers + failed blocks
        if not failed_raw_blocks:
            staging_note[payload_field] = ""
        else:
            preserved_parts: List[str] = []
            if parse_res.headers.raw_header_lines:
                preserved_parts.extend(parse_res.headers.raw_header_lines)
            preserved_parts.extend(failed_raw_blocks)
            staging_note[payload_field] = "<br>".join(
                html.escape(part).replace("\n", "<br>") for part in preserved_parts
            )

        # Prepend timestamped log entry to StatusLog
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry_html = _format_log_entry(
            ts, note_succeeded, len(note_errors), note_destinations, note_errors
        )
        existing_log = staging_note[log_field].strip()
        staging_note[log_field] = (
            f"{entry_html}<br><br>{existing_log}" if existing_log else entry_html
        )

        col.update_note(staging_note)

    return summary
