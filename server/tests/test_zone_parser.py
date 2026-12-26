from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.schemas import RecordType
from app.zone_parser import bump_soa_serial, extract_soa_serial, parse_zone_records

REAL_ZONES_SRC = Path(__file__).resolve().parents[2] / "files" / "bind" / "zones"


def test_parse_real_lps_forward_zone() -> None:
    content = (REAL_ZONES_SRC / "db.lps.ufrj.br").read_text(encoding="utf-8")
    assert extract_soa_serial(content) == "2026111000"

    records = parse_zone_records("lps.ufrj.br", content)
    assert len(records) > 80

    # Check key records, wildcards, TXT quotes, inline comments & inherited owner MX/NS
    auth = next(r for r in records if r.name == "auth-server" and r.type == RecordType.A)
    assert auth.value == "146.164.147.3"
    assert auth.comment == "kerberos and ldap"

    wildcard = next(r for r in records if r.name == "*.dtsp" and r.type == RecordType.A)
    assert wildcard.value == "146.164.147.51"

    mx_recs = [r for r in records if r.type == RecordType.MX]
    assert len(mx_recs) == 5
    assert mx_recs[0].priority == 1
    assert mx_recs[0].ttl == "4w"

    txt_recs = [r for r in records if r.type == RecordType.TXT]
    assert any("include:_spf.google.com" in r.value for r in txt_recs)


def test_bump_soa_serial_is_strictly_monotonic() -> None:
    content = (REAL_ZONES_SRC / "db.lps.ufrj.br").read_text(encoding="utf-8")
    fixed_dt = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    updated1, s1 = bump_soa_serial(content, now=fixed_dt)
    assert s1 == "2026122600"
    assert extract_soa_serial(updated1) == "2026122600"

    updated2, s2 = bump_soa_serial(updated1, now=fixed_dt)
    assert s2 == "2026122601"
    assert extract_soa_serial(updated2) == "2026122601"
