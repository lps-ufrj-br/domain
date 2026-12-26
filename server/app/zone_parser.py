from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from .schemas import RecordType

_TTL_RE = re.compile(r"^\d+[smhdwSMHDW]?$")
_VALID_TYPES = {t.value for t in RecordType}


@dataclass
class ParsedRecord:
    id: str
    zone: str
    name: str
    ttl: Optional[str]
    record_class: str
    type: RecordType
    value: str
    priority: Optional[int]
    comment: Optional[str]
    section: Optional[str]
    line_index: int  # 0-based index into splitlines()


def make_record_id(zone: str, rtype: str, name: str, value: str, priority: Optional[int] = None) -> str:
    raw = f"{zone.lower()}|{rtype.upper()}|{name.lower()}|{value.strip()}|{priority if priority is not None else ''}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _split_comment(line: str) -> Tuple[str, Optional[str]]:
    """Split a BIND zone line into (code, inline_comment) ignoring `;` inside double quotes."""
    in_quotes = False
    for idx, ch in enumerate(line):
        if ch == '"' and (idx == 0 or line[idx - 1] != "\\"):
            in_quotes = not in_quotes
        elif ch == ";" and not in_quotes:
            comment = line[idx + 1 :].strip()
            return line[:idx].rstrip(), (comment if comment else None)
    return line.rstrip(), None


def _tokenize_zone_code(code: str) -> List[str]:
    """Tokenize BIND record fields keeping double-quoted strings intact."""
    tokens: List[str] = []
    i = 0
    n = len(code)
    while i < n:
        while i < n and code[i].isspace():
            i += 1
        if i >= n:
            break
        if code[i] == '"':
            j = i + 1
            while j < n:
                if code[j] == '"' and code[j - 1] != "\\":
                    j += 1
                    break
                j += 1
            tokens.append(code[i:j])
            i = j
        else:
            j = i
            while j < n and not code[j].isspace():
                j += 1
            tokens.append(code[i:j])
            i = j
    return tokens


def extract_soa_serial(content: str) -> str:
    """Extract the 10-digit (or numeric) SOA serial from a BIND zone file."""
    m = re.search(r"(\d{8,12})\s*;\s*Serial", content, re.IGNORECASE)
    if m:
        return m.group(1)
    m2 = re.search(r"\bSOA\b[^()]*\(\s*(\d{6,12})", content, re.IGNORECASE | re.DOTALL)
    if m2:
        return m2.group(1)
    return "0"


def bump_soa_serial(content: str, *, now: Optional[datetime] = None) -> Tuple[str, str]:
    """Increment SOA serial (YYYYMMDDNN) guaranteeing strict monotonic increase."""
    dt = now or datetime.now(timezone.utc)
    today_prefix = dt.strftime("%Y%m%d")
    today_base = int(f"{today_prefix}00")

    def compute_next(old_str: str) -> str:
        try:
            old_val = int(old_str)
        except ValueError:
            return f"{today_prefix}00"
        if old_val >= today_base:
            return str(old_val + 1)
        return f"{today_prefix}00"

    pattern1 = re.compile(r"(\s+)(\d{8,12})(\s*;\s*Serial.*)", re.IGNORECASE)
    m1 = pattern1.search(content)
    if m1:
        new_serial = compute_next(m1.group(2))
        updated = pattern1.sub(rf"\g<1>{new_serial}\g<3>", content, count=1)
        return updated, new_serial

    pattern2 = re.compile(r"(\bSOA\b[^()]*\(\s*)(\d{6,12})", re.IGNORECASE | re.DOTALL)
    m2 = pattern2.search(content)
    if m2:
        new_serial = compute_next(m2.group(2))
        updated = pattern2.sub(rf"\g<1>{new_serial}", content, count=1)
        return updated, new_serial

    return content, extract_soa_serial(content)


def parse_zone_records(zone: str, content: str) -> List[ParsedRecord]:
    """Parse resource records from a BIND9 zone file while preserving line indices and section comments."""
    lines = content.splitlines()
    records: List[ParsedRecord] = []
    in_parens = False
    last_owner = "@"
    current_section: Optional[str] = None
    seen_ids: dict[str, int] = {}

    for idx, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if not stripped:
            continue

        # Pure comment line -> track meaningful section title
        if stripped.startswith(";"):
            text = stripped.lstrip(";").strip()
            if text and not set(text).issubset({";", "-", "=", "*"}):
                current_section = text[:120]
            continue

        # Directive ($TTL, $ORIGIN, $INCLUDE)
        if stripped.startswith("$"):
            continue

        code, comment = _split_comment(raw_line)
        if not code.strip():
            continue

        # Multi-line parenthesized block (typically SOA)
        if in_parens:
            if ")" in code:
                in_parens = False
            continue
        if "(" in code and ")" not in code:
            in_parens = True
            continue

        starts_with_ws = raw_line[0].isspace()
        tokens = _tokenize_zone_code(code)
        if not tokens:
            continue

        pos = 0
        if starts_with_ws:
            owner = last_owner
        else:
            owner = tokens[0]
            last_owner = owner
            pos = 1

        ttl: Optional[str] = None
        record_class = "IN"

        # Optional TTL and/or class IN (in either order)
        for _ in range(2):
            if pos >= len(tokens):
                break
            tok = tokens[pos]
            if tok.upper() == "IN":
                record_class = "IN"
                pos += 1
            elif _TTL_RE.match(tok):
                ttl = tok
                pos += 1
            else:
                break

        if pos >= len(tokens):
            continue

        rtype_str = tokens[pos].upper()
        pos += 1
        if rtype_str == "SOA" or rtype_str not in _VALID_TYPES:
            continue

        rest = tokens[pos:]
        if not rest:
            continue

        priority: Optional[int] = None
        if rtype_str == "MX" and len(rest) >= 2 and rest[0].isdigit():
            priority = int(rest[0])
            value = " ".join(rest[1:])
        elif rtype_str == "SRV" and len(rest) >= 4 and rest[0].isdigit():
            priority = int(rest[0])
            value = " ".join(rest[1:])
        else:
            value = " ".join(rest)

        base_id = make_record_id(zone, rtype_str, owner, value, priority)
        count = seen_ids.get(base_id, 0)
        seen_ids[base_id] = count + 1
        rec_id = base_id if count == 0 else f"{base_id}-{count}"

        records.append(
            ParsedRecord(
                id=rec_id,
                zone=zone,
                name=owner,
                ttl=ttl,
                record_class=record_class,
                type=RecordType(rtype_str),
                value=value,
                priority=priority,
                comment=comment,
                section=current_section,
                line_index=idx,
            )
        )

    return records


def format_record_line(
    *,
    name: str,
    rtype: RecordType,
    value: str,
    ttl: Optional[str] = None,
    priority: Optional[int] = None,
    comment: Optional[str] = None,
    is_reverse: bool = False,
) -> str:
    """Format a clean BIND9 zone file line matching existing LPS style."""
    val_part = f"{priority} {value}" if (priority is not None and rtype in (RecordType.MX, RecordType.SRV)) else value
    if is_reverse:
        if ttl:
            line = f"{name:<6} {ttl:<6} IN  {rtype.value:<5} {val_part}"
        else:
            line = f"{name:<6} IN  {rtype.value:<5} {val_part}"
    else:
        if ttl:
            line = f"{name:<26} {ttl:<6} IN    {rtype.value:<6} {val_part}"
        else:
            line = f"{name:<27} IN    {rtype.value:<6} {val_part}"
    if comment:
        line = f"{line} ; {comment.strip()}"
    return line


def append_record_line(content: str, line: str, *, section: Optional[str] = None) -> str:
    """Append a formatted record line preserving trailing newline."""
    lines = content.splitlines()
    if section:
        # Insert after matching section header block if present, otherwise append with new section comment
        marker = section.strip().lower()
        insert_at: Optional[int] = None
        for idx, raw in enumerate(lines):
            if raw.strip().startswith(";") and marker in raw.lower():
                j = idx + 1
                while j < len(lines) and (lines[j].strip() != "" or (j + 1 < len(lines) and lines[j + 1].strip() != "")):
                    if lines[j].strip().startswith(";") and j > idx + 1:
                        break
                    j += 1
                insert_at = j
                break
        if insert_at is not None:
            lines.insert(insert_at, line)
            return "\n".join(lines) + "\n"
        lines.extend(["", f"; {section.strip()}", line])
        return "\n".join(lines) + "\n"

    lines.append(line)
    return "\n".join(lines) + "\n"


def replace_record_line(content: str, line_index: int, new_line: str) -> str:
    lines = content.splitlines()
    lines[line_index] = new_line
    return "\n".join(lines) + "\n"


def delete_record_line(content: str, line_index: int) -> str:
    lines = content.splitlines()
    del lines[line_index]
    return "\n".join(lines) + "\n"
