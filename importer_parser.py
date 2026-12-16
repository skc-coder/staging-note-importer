"""
Anki 2.1.54+ Standard Text-Import Parser for Staging Note Payloads.

Supports:
- #key:value file headers (separator, html, tags, columns, notetype, deck,
  notetype column, deck column, tags column, guid column)
- # comments and blank lines
- CSV-style quoting ("...") with "" escaped quotes and multiline fields
- Automatic separator detection when #separator is omitted
- Exact raw-record tracking so valid records can be stripped while invalid
  records (and headers) remain intact in the Staging Note's Payload field.
"""

from __future__ import annotations

import csv
import html
import io
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


SEPARATOR_MAP: Dict[str, str] = {
    "comma": ",",
    "semicolon": ";",
    "tab": "\t",
    "space": " ",
    "pipe": "|",
    "colon": ":",
}

KNOWN_HEADER_KEYS = {
    "separator",
    "html",
    "tags",
    "columns",
    "notetype",
    "deck",
    "notetype column",
    "deck column",
    "tags column",
    "guid column",
}


@dataclass
class ImportHeaders:
    separator: Optional[str] = None
    html: Optional[bool] = None
    tags: List[str] = field(default_factory=list)
    columns: List[str] = field(default_factory=list)
    notetype: Optional[str] = None
    deck: Optional[str] = None
    notetype_column: Optional[int] = None  # 1-based
    deck_column: Optional[int] = None      # 1-based
    tags_column: Optional[int] = None      # 1-based
    guid_column: Optional[int] = None      # 1-based
    raw_header_lines: List[str] = field(default_factory=list)


@dataclass
class ParsedRecord:
    row_number: int          # 1-based data record index
    fields: List[str]
    raw_text: str            # Exact raw lines for this record


@dataclass
class ParseResult:
    headers: ImportHeaders
    records: List[ParsedRecord]
    warnings: List[str] = field(default_factory=list)


def field_html_to_plain_text(raw_field_html: str) -> str:
    """
    Convert Anki rich-text field HTML (from desktop/mobile paste) back into
    plain text lines suitable for Anki's text-import parser.
    """
    if not raw_field_html:
        return ""

    text = raw_field_html.replace("\r\n", "\n").replace("\r", "\n")

    # Convert block-level breaks produced by Anki's editor into newlines
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(?:div|p)>\s*<(?:div|p)[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</?(?:div|p)[^>]*>", "\n", text, flags=re.IGNORECASE)

    # Unescape common HTML entities introduced by the editor
    text = text.replace("&nbsp;", " ")
    text = html.unescape(text)

    # Collapse leading/trailing blank lines
    return text.strip("\n")


def _parse_separator_value(val: str) -> Optional[str]:
    v = val.strip()
    lower = v.lower()
    if lower in SEPARATOR_MAP:
        return SEPARATOR_MAP[lower]
    if len(v) == 1:
        return v
    if v == r"\t":
        return "\t"
    return None


def _detect_separator(sample_line: str) -> str:
    """Guess the field separator from the first non-comment data line."""
    for candidate in ("\t", ";", ",", "|", ":"):
        if candidate in sample_line:
            return candidate
    return "\t"


def _split_csv_line(line: str, separator: str) -> List[str]:
    reader = csv.reader(io.StringIO(line), delimiter=separator, quotechar='"', doublequote=True)
    for row in reader:
        return row
    return []


def _parse_header_line(line: str, headers: ImportHeaders, warnings: List[str]) -> bool:
    """
    If `line` is a `#key:value` header, update `headers` and return True.
    Otherwise return False.
    """
    if not line.startswith("#"):
        return False
    body = line[1:]
    if ":" not in body:
        return False

    key_raw, val_raw = body.split(":", 1)
    key = key_raw.strip().lower()
    val = val_raw.strip()

    if key not in KNOWN_HEADER_KEYS:
        return False

    headers.raw_header_lines.append(line)

    if key == "separator":
        sep = _parse_separator_value(val)
        if sep is not None:
            headers.separator = sep
        else:
            warnings.append(f"Unknown separator '{val}' in #separator header.")
    elif key == "html":
        headers.html = val.lower() in ("true", "1", "yes")
    elif key == "tags":
        headers.tags = [t for t in val.split() if t]
    elif key == "columns":
        sep = headers.separator or _detect_separator(val)
        headers.columns = [c.strip() for c in _split_csv_line(val, sep)]
    elif key == "notetype":
        headers.notetype = val
    elif key == "deck":
        headers.deck = val
    elif key == "notetype column":
        if val.isdigit() and int(val) >= 1:
            headers.notetype_column = int(val)
        else:
            warnings.append(f"Invalid #notetype column value: '{val}'")
    elif key == "deck column":
        if val.isdigit() and int(val) >= 1:
            headers.deck_column = int(val)
        else:
            warnings.append(f"Invalid #deck column value: '{val}'")
    elif key == "tags column":
        if val.isdigit() and int(val) >= 1:
            headers.tags_column = int(val)
        else:
            warnings.append(f"Invalid #tags column value: '{val}'")
    elif key == "guid column":
        if val.isdigit() and int(val) >= 1:
            headers.guid_column = int(val)
        else:
            warnings.append(f"Invalid #guid column value: '{val}'")

    return True


def _extract_raw_records(data_lines: List[str], separator: str) -> List[ParsedRecord]:
    """
    Group data_lines into logical CSV records (respecting quoted multiline
    fields) and parse each record's fields while keeping its exact raw_text.
    """
    records: List[ParsedRecord] = []
    buffer_lines: List[str] = []
    in_quotes = False
    row_num = 0

    for line in data_lines:
        if not buffer_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue

        buffer_lines.append(line)

        # Count unescaped quotes to determine if we are inside a multiline quoted field
        quote_count = 0
        i = 0
        while i < len(line):
            if line[i] == '"':
                if i + 1 < len(line) and line[i + 1] == '"':
                    i += 2
                    continue
                quote_count += 1
            i += 1

        if quote_count % 2 == 1:
            in_quotes = not in_quotes

        if not in_quotes:
            raw_text = "\n".join(buffer_lines)
            fields = _split_csv_line(raw_text, separator)
            row_num += 1
            records.append(ParsedRecord(row_number=row_num, fields=fields, raw_text=raw_text))
            buffer_lines = []

    # Handle unclosed quote at EOF gracefully
    if buffer_lines:
        raw_text = "\n".join(buffer_lines)
        fields = _split_csv_line(raw_text, separator)
        row_num += 1
        records.append(ParsedRecord(row_number=row_num, fields=fields, raw_text=raw_text))

    return records


def parse_payload(plain_text: str, default_html: bool = True) -> ParseResult:
    """
    Parse a plain-text Anki import payload into headers and records.
    """
    headers = ImportHeaders(html=default_html)
    warnings: List[str] = []

    lines = plain_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    # 1. Process top #key:value headers (and leading comments/blank lines)
    data_start_idx = 0
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            data_start_idx = idx + 1
            continue
        if stripped.startswith("#"):
            _parse_header_line(stripped, headers, warnings)
            data_start_idx = idx + 1
            continue
        break

    data_lines = lines[data_start_idx:]

    # 2. Determine separator if not explicitly set
    if headers.separator is None:
        first_data = next(
            (ln for ln in data_lines if ln.strip() and not ln.strip().startswith("#")),
            "",
        )
        headers.separator = _detect_separator(first_data)

    # 3. Parse records
    records = _extract_raw_records(data_lines, headers.separator)

    return ParseResult(headers=headers, records=records, warnings=warnings)
