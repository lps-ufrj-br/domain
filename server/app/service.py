from __future__ import annotations

import difflib
import fcntl
import json
import re
import secrets
import shutil
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .backend import DnsBackend, atomic_write_zone
from .config import Settings, ZoneDef
from .exceptions import (
    EmptyDraftError,
    InvalidRecordError,
    RecordAlreadyExistsError,
    RecordNotFoundError,
    RevisionNotFoundError,
    ZoneNotFoundError,
    ZoneValidationError,
)
from .schemas import (
    AuditFinding,
    AuditResponse,
    AuditSeverity,
    ChangeAction,
    CommitRequest,
    CommitResponse,
    DiscardResponse,
    DnsRecord,
    HealthResponse,
    IPV4_REGEX,
    IpSlot,
    LookupResponse,
    PendingChangeItem,
    PendingChangesResponse,
    RecordCreateRequest,
    RecordListResponse,
    RecordMutationResponse,
    RecordType,
    RecordUpdateRequest,
    RevisionDetailResponse,
    RevisionListResponse,
    RevisionSummary,
    SubnetIpamResponse,
    SubnetListResponse,
    SubnetSummary,
    ValidateResponse,
    ZoneListResponse,
    ZoneRawResponse,
    ZoneSummary,
)
from .security import emit_audit_log
from .zone_parser import (
    ParsedRecord,
    append_record_line,
    bump_soa_serial,
    delete_record_line,
    extract_soa_serial,
    format_record_line,
    parse_zone_records,
    replace_record_line,
)

_IPV4_COMPILED = re.compile(IPV4_REGEX)


class DomainService:
    """Transactional BIND9 DNS & IPAM control plane service (Stage -> Diff -> Validate -> Commit/Rollback)."""

    def __init__(self, backend: DnsBackend, settings: Settings) -> None:
        self.backend = backend
        self.settings = settings
        self._thread_lock = threading.Lock()
        self._zone_map: Dict[str, ZoneDef] = {z.zone: z for z in settings.managed_zones}

    @contextmanager
    def _exclusive_lock(self) -> Iterator[None]:
        with self._thread_lock:
            lock_path = Path(self.settings.lock_file)
            lock_fh = None
            try:
                lock_path.parent.mkdir(parents=True, exist_ok=True)
                lock_fh = open(lock_path, "a+")
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            except OSError:
                lock_fh = None
            try:
                yield
            finally:
                if lock_fh is not None:
                    try:
                        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
                    finally:
                        lock_fh.close()

    # ------------------------------------------------------------------
    # Internal zone & draft helpers
    # ------------------------------------------------------------------
    def _zone_def(self, zone: str) -> ZoneDef:
        if zone not in self._zone_map:
            raise ZoneNotFoundError(f"Zone '{zone}' is not managed by this server.")
        return self._zone_map[zone]

    def _zone_path(self, zdef: ZoneDef) -> Path:
        return Path(self.settings.zone_dir) / zdef.filename

    def _read_live_zones(self) -> Dict[str, str]:
        contents: Dict[str, str] = {}
        for zdef in self.settings.managed_zones:
            path = self._zone_path(zdef)
            if path.is_file():
                contents[zdef.zone] = path.read_text(encoding="utf-8")
        return contents

    def _draft_path(self) -> Path:
        return Path(self.settings.state_dir) / "draft.json"

    def _load_draft_ops(self) -> List[Dict[str, Any]]:
        path = self._draft_path()
        if not path.is_file():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (ValueError, OSError):
            return []

    def _save_draft_ops(self, ops: List[Dict[str, Any]]) -> None:
        path = self._draft_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(ops, indent=2, ensure_ascii=False), encoding="utf-8")

    def _reverse_zone_for_ip(self, ip: str) -> Tuple[Optional[ZoneDef], Optional[str]]:
        if not _IPV4_COMPILED.match(ip):
            return None, None
        for zdef in self.settings.managed_zones:
            if zdef.kind == "reverse" and zdef.prefix and ip.startswith(zdef.prefix):
                octet = ip.rsplit(".", 1)[-1]
                return zdef, octet
        return None, None

    def _fqdn_for_host(self, name: str) -> str:
        clean = name.strip().lower()
        if clean == "@":
            return f"{self.settings.domain_name}."
        if clean.endswith("."):
            return clean
        return f"{clean}.{self.settings.domain_name}."

    def _apply_single_op(self, contents: Dict[str, str], op: Dict[str, Any]) -> None:
        zone = op["zone"]
        if zone not in contents:
            return
        zdef = self._zone_def(zone)
        is_rev = zdef.kind == "reverse"
        action = op["action"]

        if action == "ADD":
            rec = op["after"]
            line = format_record_line(
                name=rec["name"],
                rtype=RecordType(rec["type"]),
                value=rec["value"],
                ttl=rec.get("ttl"),
                priority=rec.get("priority"),
                comment=rec.get("comment"),
                is_reverse=is_rev,
            )
            contents[zone] = append_record_line(contents[zone], line, section=rec.get("section"))
        elif action == "UPDATE":
            target_id = op["target_id"]
            rec = op["after"]
            parsed = parse_zone_records(zone, contents[zone])
            match = next((p for p in parsed if p.id == target_id), None)
            if match is None and op.get("before"):
                b = op["before"]
                match = next(
                    (p for p in parsed if p.type.value == b["type"] and p.name.lower() == b["name"].lower()),
                    None,
                )
            if match is not None:
                line = format_record_line(
                    name=rec["name"],
                    rtype=RecordType(rec["type"]),
                    value=rec["value"],
                    ttl=rec.get("ttl"),
                    priority=rec.get("priority"),
                    comment=rec.get("comment"),
                    is_reverse=is_rev,
                )
                contents[zone] = replace_record_line(contents[zone], match.line_index, line)
        elif action == "DELETE":
            target_id = op["target_id"]
            parsed = parse_zone_records(zone, contents[zone])
            match = next((p for p in parsed if p.id == target_id), None)
            if match is None and op.get("before"):
                b = op["before"]
                match = next(
                    (
                        p
                        for p in parsed
                        if p.type.value == b["type"]
                        and p.name.lower() == b["name"].lower()
                        and p.value == b["value"]
                    ),
                    None,
                )
            if match is not None:
                contents[zone] = delete_record_line(contents[zone], match.line_index)

    def _render_draft_zones(self, ops: Optional[List[Dict[str, Any]]] = None) -> Tuple[Dict[str, str], Dict[str, str]]:
        live = self._read_live_zones()
        draft = dict(live)
        for op in (ops if ops is not None else self._load_draft_ops()):
            self._apply_single_op(draft, op)
        return live, draft

    def _compute_diffs(self, live: Dict[str, str], draft: Dict[str, str]) -> Dict[str, str]:
        diffs: Dict[str, str] = {}
        for zdef in self.settings.managed_zones:
            z = zdef.zone
            if z not in live or z not in draft or live[z] == draft[z]:
                continue
            diff_lines = difflib.unified_diff(
                live[z].splitlines(keepends=True),
                draft[z].splitlines(keepends=True),
                fromfile=f"a/{zdef.filename}",
                tofile=f"b/{zdef.filename}",
            )
            diffs[zdef.filename] = "".join(diff_lines)
        return diffs

    def _ptr_index(self, contents: Dict[str, str]) -> Dict[str, Tuple[str, str, bool]]:
        """Map IPv4 -> (ptr_value, reverse_zone, has_trailing_dot)."""
        idx: Dict[str, Tuple[str, str, bool]] = {}
        for zdef in self.settings.managed_zones:
            if zdef.kind != "reverse" or not zdef.prefix or zdef.zone not in contents:
                continue
            for p in parse_zone_records(zdef.zone, contents[zdef.zone]):
                if p.type != RecordType.PTR or not p.name.isdigit():
                    continue
                ip = f"{zdef.prefix}{p.name}"
                idx[ip] = (p.value, zdef.zone, p.value.endswith("."))
        return idx

    def _to_dns_record(
        self,
        p: ParsedRecord,
        ptr_idx: Dict[str, Tuple[str, str, bool]],
        draft_state: Optional[str] = None,
    ) -> DnsRecord:
        ptr_status: Optional[str] = "N/A"
        if p.type == RecordType.A:
            rev_zdef, _ = self._reverse_zone_for_ip(p.value)
            if rev_zdef is not None:
                if p.value not in ptr_idx:
                    ptr_status = "MISSING"
                else:
                    ptr_val, _, has_dot = ptr_idx[p.value]
                    expected = self._fqdn_for_host(p.name)
                    if not has_dot:
                        ptr_status = "MISSING_DOT"
                    elif ptr_val.lower() == expected.lower():
                        ptr_status = "OK"
                    else:
                        ptr_status = "MISMATCH"
        elif p.type == RecordType.PTR:
            ptr_status = "OK" if p.value.endswith(".") else "MISSING_DOT"

        return DnsRecord(
            id=p.id,
            zone=p.zone,
            name=p.name,
            ttl=p.ttl,
            record_class=p.record_class,
            type=p.type,
            value=p.value,
            priority=p.priority,
            comment=p.comment,
            section=p.section,
            line_number=p.line_index + 1,
            ptr_status=ptr_status,
            draft_state=draft_state,
        )

    def _validate_record_value(self, rtype: RecordType, value: str) -> str:
        val = value.strip()
        if rtype == RecordType.A:
            if not _IPV4_COMPILED.match(val):
                raise InvalidRecordError(f"Invalid IPv4 address for A record: '{val}'.")
        elif rtype == RecordType.PTR:
            if not val.endswith("."):
                val = f"{val}."
        elif rtype == RecordType.CNAME:
            if not re.match(r"^[a-zA-Z0-9._-]+$", val):
                raise InvalidRecordError(f"Invalid CNAME target: '{val}'.")
        return val

    # ------------------------------------------------------------------
    # Health & Zones
    # ------------------------------------------------------------------
    def list_zones(self) -> ZoneListResponse:
        live = self._read_live_zones()
        ops = self._load_draft_ops()
        summaries: List[ZoneSummary] = []
        for zdef in self.settings.managed_zones:
            path = self._zone_path(zdef)
            if not path.is_file():
                continue
            content = live[zdef.zone]
            recs = parse_zone_records(zdef.zone, content)
            ok, _ = self.backend.check_zone(zdef.zone, path)
            pending = sum(1 for o in ops if o["zone"] == zdef.zone)
            summaries.append(
                ZoneSummary(
                    zone=zdef.zone,
                    filename=zdef.filename,
                    kind=zdef.kind,
                    subnet=zdef.subnet,
                    serial=extract_soa_serial(content),
                    records_count=len(recs),
                    syntax_ok=ok,
                    pending_changes=pending,
                )
            )
        return ZoneListResponse(total=len(summaries), zones=summaries)

    def health(self) -> HealthResponse:
        bind_up = self.backend.is_bind_running()
        try:
            conf_ok, _ = self.backend.check_conf()
        except Exception:
            conf_ok = False
        zones_resp = self.list_zones()
        ops = self._load_draft_ops()
        all_zones_ok = all(z.syntax_ok for z in zones_resp.zones) if zones_resp.zones else False
        return HealthResponse(
            status="ok" if (bind_up and conf_ok and all_zones_ok) else "degraded",
            bind_running=bind_up,
            named_checkconf_ok=conf_ok,
            zones_total=zones_resp.total,
            records_total=sum(z.records_count for z in zones_resp.zones),
            pending_changes=len(ops),
            zones=zones_resp.zones,
        )

    def get_zone_raw(self, zone: str, *, view: str = "live") -> ZoneRawResponse:
        zdef = self._zone_def(zone)
        live, draft = self._render_draft_zones()
        selected = draft if view == "draft" else live
        if zone not in selected:
            raise ZoneNotFoundError(f"Zone file '{zdef.filename}' not found in {self.settings.zone_dir}.")
        content = selected[zone]
        return ZoneRawResponse(
            zone=zone,
            filename=zdef.filename,
            view=view,
            serial=extract_soa_serial(content),
            content=content,
        )

    # ------------------------------------------------------------------
    # Records CRUD (Staging + Optional Auto-Commit)
    # ------------------------------------------------------------------
    def list_records(
        self,
        *,
        zone: Optional[str] = None,
        record_type: Optional[RecordType] = None,
        search: Optional[str] = None,
        include_draft: bool = True,
    ) -> RecordListResponse:
        ops = self._load_draft_ops()
        live, draft = self._render_draft_zones(ops)
        source = draft if include_draft else live
        ptr_idx = self._ptr_index(source)

        # Build quick lookup of live IDs to annotate ADDED / MODIFIED draft markers
        live_ids_by_zone: Dict[str, set[str]] = {
            z: {p.id for p in parse_zone_records(z, c)} for z, c in live.items()
        }

        target_zones = [self._zone_def(zone).zone] if zone else list(source.keys())
        out: List[DnsRecord] = []

        for z in target_zones:
            if z not in source:
                continue
            for p in parse_zone_records(z, source[z]):
                if record_type is not None and p.type != record_type:
                    continue
                if search:
                    q = search.strip().lower()
                    if (
                        q not in p.name.lower()
                        and q not in p.value.lower()
                        and q not in (p.comment or "").lower()
                    ):
                        continue
                dstate: Optional[str] = None
                if include_draft and ops and p.id not in live_ids_by_zone.get(z, set()):
                    dstate = "ADDED"
                out.append(self._to_dns_record(p, ptr_idx, draft_state=dstate))

        return RecordListResponse(total=len(out), pending_changes=len(ops), records=out)

    def create_record(
        self, req: RecordCreateRequest, *, client_ip: Optional[str] = None
    ) -> RecordMutationResponse:
        with self._exclusive_lock():
            zdef = self._zone_def(req.zone)
            val = self._validate_record_value(req.type, req.value)

            ops = self._load_draft_ops()
            _, current = self._render_draft_zones(ops)
            if zdef.zone not in current:
                raise ZoneNotFoundError(f"Zone file '{zdef.filename}' does not exist.")

            existing = parse_zone_records(zdef.zone, current[zdef.zone])
            if any(p.type == req.type and p.name.lower() == req.name and p.value.lower() == val.lower() for p in existing):
                raise RecordAlreadyExistsError(
                    f"Record {req.name} {req.type.value} {val} already exists in {zdef.zone}."
                )

            now_iso = datetime.now(timezone.utc).isoformat()
            new_ops: List[Dict[str, Any]] = []
            rec_dict = {
                "zone": zdef.zone,
                "name": req.name,
                "type": req.type.value,
                "value": val,
                "ttl": req.ttl,
                "priority": req.priority,
                "comment": req.comment,
                "section": req.section,
            }
            new_ops.append(
                {
                    "change_id": secrets.token_hex(6),
                    "action": ChangeAction.ADD.value,
                    "zone": zdef.zone,
                    "summary": f"ADD {req.name} {req.type.value} {val} ({zdef.zone})",
                    "created_at": now_iso,
                    "after": rec_dict,
                }
            )

            created_cnames: List[str] = []
            if req.type == RecordType.A and zdef.kind == "forward":
                for alias in req.cname_aliases:
                    al = alias.strip().lower()
                    if not al:
                        continue
                    new_ops.append(
                        {
                            "change_id": secrets.token_hex(6),
                            "action": ChangeAction.ADD.value,
                            "zone": zdef.zone,
                            "summary": f"ADD {al} CNAME {req.name} ({zdef.zone})",
                            "created_at": now_iso,
                            "after": {
                                "zone": zdef.zone,
                                "name": al,
                                "type": RecordType.CNAME.value,
                                "value": req.name,
                                "ttl": req.ttl,
                                "comment": req.comment,
                                "section": req.section,
                            },
                        }
                    )
                    created_cnames.append(al)

            synced_ptr_zone: Optional[str] = None
            if req.sync_ptr and req.type == RecordType.A and zdef.kind == "forward" and not req.name.startswith("*"):
                rev_zdef, octet = self._reverse_zone_for_ip(val)
                if rev_zdef and octet and rev_zdef.zone in current:
                    fqdn = self._fqdn_for_host(req.name)
                    rev_recs = parse_zone_records(rev_zdef.zone, current[rev_zdef.zone])
                    existing_ptr = next((p for p in rev_recs if p.type == RecordType.PTR and p.name == octet), None)
                    if existing_ptr is None:
                        new_ops.append(
                            {
                                "change_id": secrets.token_hex(6),
                                "action": ChangeAction.ADD.value,
                                "zone": rev_zdef.zone,
                                "summary": f"ADD PTR {octet} -> {fqdn} ({rev_zdef.zone})",
                                "created_at": now_iso,
                                "after": {
                                    "zone": rev_zdef.zone,
                                    "name": octet,
                                    "type": RecordType.PTR.value,
                                    "value": fqdn,
                                    "comment": req.comment,
                                },
                            }
                        )
                        synced_ptr_zone = rev_zdef.zone

            ops.extend(new_ops)
            self._save_draft_ops(ops)

            _, updated = self._render_draft_zones(ops)
            ptr_idx = self._ptr_index(updated)
            created_parsed = next(
                p
                for p in reversed(parse_zone_records(zdef.zone, updated[zdef.zone]))
                if p.type == req.type and p.name.lower() == req.name and p.value == val
            )
            created_model = self._to_dns_record(created_parsed, ptr_idx, draft_state=None if req.auto_commit else "ADDED")

            rev_id: Optional[str] = None
            committed = False
            if req.auto_commit:
                msg = req.commit_message or f"Add {req.name} {req.type.value} {val}"
                commit_res = self._commit_unlocked(CommitRequest(message=msg, author=req.author), client_ip=client_ip)
                rev_id = commit_res.revision.rev_id
                committed = True

            return RecordMutationResponse(
                record=created_model,
                staged=not committed,
                committed=committed,
                synced_ptr_zone=synced_ptr_zone,
                created_cnames=created_cnames,
                pending_changes=0 if committed else len(ops),
                revision_id=rev_id,
            )

    def update_record(
        self, record_id: str, req: RecordUpdateRequest, *, client_ip: Optional[str] = None
    ) -> RecordMutationResponse:
        with self._exclusive_lock():
            ops = self._load_draft_ops()
            _, current = self._render_draft_zones(ops)

            found: Optional[ParsedRecord] = None
            for z, content in current.items():
                for p in parse_zone_records(z, content):
                    if p.id == record_id:
                        found = p
                        break
                if found:
                    break
            if found is None:
                raise RecordNotFoundError(f"Record '{record_id}' not found.")

            new_name = req.name if req.name is not None else found.name
            new_val = self._validate_record_value(found.type, req.value) if req.value is not None else found.value
            new_ttl = req.ttl if req.ttl is not None else found.ttl
            new_prio = req.priority if req.priority is not None else found.priority
            new_comment = req.comment if req.comment is not None else found.comment

            now_iso = datetime.now(timezone.utc).isoformat()
            before_dict = {
                "zone": found.zone,
                "name": found.name,
                "type": found.type.value,
                "value": found.value,
                "ttl": found.ttl,
                "priority": found.priority,
                "comment": found.comment,
            }
            after_dict = {
                "zone": found.zone,
                "name": new_name,
                "type": found.type.value,
                "value": new_val,
                "ttl": new_ttl,
                "priority": new_prio,
                "comment": new_comment,
            }
            ops.append(
                {
                    "change_id": secrets.token_hex(6),
                    "action": ChangeAction.UPDATE.value,
                    "zone": found.zone,
                    "target_id": found.id,
                    "summary": f"UPDATE {found.name} {found.type.value}: {found.value} -> {new_val}",
                    "created_at": now_iso,
                    "before": before_dict,
                    "after": after_dict,
                }
            )

            synced_ptr_zone: Optional[str] = None
            if req.sync_ptr and found.type == RecordType.A and (new_val != found.value or new_name != found.name):
                old_rev, old_oct = self._reverse_zone_for_ip(found.value)
                if old_rev and old_oct and old_rev.zone in current:
                    old_ptr = next(
                        (
                            p
                            for p in parse_zone_records(old_rev.zone, current[old_rev.zone])
                            if p.type == RecordType.PTR and p.name == old_oct
                        ),
                        None,
                    )
                    if old_ptr:
                        ops.append(
                            {
                                "change_id": secrets.token_hex(6),
                                "action": ChangeAction.DELETE.value,
                                "zone": old_rev.zone,
                                "target_id": old_ptr.id,
                                "summary": f"DELETE old PTR {old_oct} ({old_rev.zone})",
                                "created_at": now_iso,
                                "before": {"zone": old_rev.zone, "name": old_oct, "type": "PTR", "value": old_ptr.value},
                            }
                        )
                new_rev, new_oct = self._reverse_zone_for_ip(new_val)
                if new_rev and new_oct and new_rev.zone in current:
                    fqdn = self._fqdn_for_host(new_name)
                    ops.append(
                        {
                            "change_id": secrets.token_hex(6),
                            "action": ChangeAction.ADD.value,
                            "zone": new_rev.zone,
                            "summary": f"ADD PTR {new_oct} -> {fqdn} ({new_rev.zone})",
                            "created_at": now_iso,
                            "after": {"zone": new_rev.zone, "name": new_oct, "type": "PTR", "value": fqdn, "comment": new_comment},
                        }
                    )
                    synced_ptr_zone = new_rev.zone

            self._save_draft_ops(ops)
            _, updated = self._render_draft_zones(ops)
            ptr_idx = self._ptr_index(updated)
            updated_parsed = next(
                p
                for p in parse_zone_records(found.zone, updated[found.zone])
                if p.type == found.type and p.name.lower() == new_name.lower() and p.value == new_val
            )
            model = self._to_dns_record(updated_parsed, ptr_idx, draft_state=None if req.auto_commit else "MODIFIED")

            rev_id: Optional[str] = None
            committed = False
            if req.auto_commit:
                msg = req.commit_message or f"Update {new_name} {found.type.value} -> {new_val}"
                commit_res = self._commit_unlocked(CommitRequest(message=msg, author=req.author), client_ip=client_ip)
                rev_id = commit_res.revision.rev_id
                committed = True

            return RecordMutationResponse(
                record=model,
                staged=not committed,
                committed=committed,
                synced_ptr_zone=synced_ptr_zone,
                pending_changes=0 if committed else len(ops),
                revision_id=rev_id,
            )

    def delete_record(
        self,
        record_id: str,
        *,
        sync_ptr: bool = True,
        auto_commit: bool = False,
        commit_message: Optional[str] = None,
        author: str = "api",
        client_ip: Optional[str] = None,
    ) -> RecordMutationResponse:
        with self._exclusive_lock():
            ops = self._load_draft_ops()
            _, current = self._render_draft_zones(ops)

            found: Optional[ParsedRecord] = None
            for z, content in current.items():
                for p in parse_zone_records(z, content):
                    if p.id == record_id:
                        found = p
                        break
                if found:
                    break
            if found is None:
                raise RecordNotFoundError(f"Record '{record_id}' not found.")

            ptr_idx = self._ptr_index(current)
            deleted_model = self._to_dns_record(found, ptr_idx, draft_state="DELETED")
            now_iso = datetime.now(timezone.utc).isoformat()

            ops.append(
                {
                    "change_id": secrets.token_hex(6),
                    "action": ChangeAction.DELETE.value,
                    "zone": found.zone,
                    "target_id": found.id,
                    "summary": f"DELETE {found.name} {found.type.value} {found.value} ({found.zone})",
                    "created_at": now_iso,
                    "before": {
                        "zone": found.zone,
                        "name": found.name,
                        "type": found.type.value,
                        "value": found.value,
                    },
                }
            )

            synced_ptr_zone: Optional[str] = None
            if sync_ptr and found.type == RecordType.A:
                rev_zdef, octet = self._reverse_zone_for_ip(found.value)
                if rev_zdef and octet and rev_zdef.zone in current:
                    expected_fqdn = self._fqdn_for_host(found.name)
                    ptr_rec = next(
                        (
                            p
                            for p in parse_zone_records(rev_zdef.zone, current[rev_zdef.zone])
                            if p.type == RecordType.PTR
                            and p.name == octet
                            and p.value.rstrip(".").lower() == expected_fqdn.rstrip(".").lower()
                        ),
                        None,
                    )
                    if ptr_rec:
                        ops.append(
                            {
                                "change_id": secrets.token_hex(6),
                                "action": ChangeAction.DELETE.value,
                                "zone": rev_zdef.zone,
                                "target_id": ptr_rec.id,
                                "summary": f"DELETE PTR {octet} -> {ptr_rec.value} ({rev_zdef.zone})",
                                "created_at": now_iso,
                                "before": {
                                    "zone": rev_zdef.zone,
                                    "name": octet,
                                    "type": "PTR",
                                    "value": ptr_rec.value,
                                },
                            }
                        )
                        synced_ptr_zone = rev_zdef.zone

            self._save_draft_ops(ops)

            rev_id: Optional[str] = None
            committed = False
            if auto_commit:
                msg = commit_message or f"Delete {found.name} {found.type.value} {found.value}"
                commit_res = self._commit_unlocked(CommitRequest(message=msg, author=author), client_ip=client_ip)
                rev_id = commit_res.revision.rev_id
                committed = True

            return RecordMutationResponse(
                record=deleted_model,
                staged=not committed,
                committed=committed,
                synced_ptr_zone=synced_ptr_zone,
                pending_changes=0 if committed else len(ops),
                revision_id=rev_id,
            )

    # ------------------------------------------------------------------
    # Staging, Diff, Validate, Commit, Discard
    # ------------------------------------------------------------------
    def get_pending_changes(self) -> PendingChangesResponse:
        ops = self._load_draft_ops()
        live, draft = self._render_draft_zones(ops)
        diffs = self._compute_diffs(live, draft)
        affected = sorted({o["zone"] for o in ops})
        items = [
            PendingChangeItem(
                change_id=o["change_id"],
                action=ChangeAction(o["action"]),
                zone=o["zone"],
                summary=o["summary"],
                created_at=datetime.fromisoformat(o["created_at"]),
            )
            for o in ops
        ]
        return PendingChangesResponse(total=len(items), affected_zones=affected, changes=items, diffs=diffs)

    def _validate_contents(self, contents: Dict[str, str]) -> ValidateResponse:
        conf_ok, conf_out = self.backend.check_conf()
        zone_results: Dict[str, str] = {}
        errors: List[str] = []
        if not conf_ok:
            errors.append(f"named-checkconf failed: {conf_out}")

        with tempfile.TemporaryDirectory(prefix="lps-dns-check-") as tmp:
            tmp_dir = Path(tmp)
            for zdef in self.settings.managed_zones:
                if zdef.zone not in contents:
                    continue
                tmp_file = tmp_dir / zdef.filename
                tmp_file.write_text(contents[zdef.zone], encoding="utf-8")
                ok, out = self.backend.check_zone(zdef.zone, tmp_file)
                zone_results[zdef.zone] = out or ("OK" if ok else "ERROR")
                if not ok:
                    errors.append(f"{zdef.zone}: {out}")

        return ValidateResponse(
            valid=conf_ok and len(errors) == 0,
            named_checkconf_ok=conf_ok,
            zone_results=zone_results,
            errors=errors,
        )

    def validate_draft(self) -> ValidateResponse:
        _, draft = self._render_draft_zones()
        return self._validate_contents(draft)

    def _commit_unlocked(
        self,
        req: CommitRequest,
        *,
        client_ip: Optional[str] = None,
        override_contents: Optional[Dict[str, str]] = None,
        rolled_back_from: Optional[str] = None,
    ) -> CommitResponse:
        ops = self._load_draft_ops()
        if override_contents is None and not ops:
            raise EmptyDraftError("There are no pending DNS changes in the draft to commit.")

        live = self._read_live_zones()
        if override_contents is not None:
            candidate = dict(override_contents)
        else:
            _, candidate = self._render_draft_zones(ops)

        # Bump SOA serial on every modified zone
        serials_after: Dict[str, str] = {}
        affected_zones: List[str] = []
        for zdef in self.settings.managed_zones:
            z = zdef.zone
            if z in candidate and (z not in live or candidate[z] != live[z]):
                bumped, new_serial = bump_soa_serial(candidate[z])
                candidate[z] = bumped
                serials_after[z] = new_serial
                affected_zones.append(z)
            elif z in candidate:
                serials_after[z] = extract_soa_serial(candidate[z])

        if not affected_zones:
            raise EmptyDraftError("Draft produced no effective differences against live zone files.")

        # 1. Dry-run named-checkzone on candidate zones BEFORE writing production files
        val_res = self._validate_contents(candidate)
        if not val_res.valid:
            raise ZoneValidationError("; ".join(val_res.errors))

        # 2. Save immutable revision snapshot
        now = datetime.now(timezone.utc)
        rev_id = f"{now.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(3)}"
        rev_dir = Path(self.settings.revisions_dir) / rev_id
        before_dir = rev_dir / "before"
        after_dir = rev_dir / "after"
        before_dir.mkdir(parents=True, exist_ok=True)
        after_dir.mkdir(parents=True, exist_ok=True)

        for zdef in self.settings.managed_zones:
            if zdef.zone in live:
                (before_dir / zdef.filename).write_text(live[zdef.zone], encoding="utf-8")
            if zdef.zone in candidate:
                (after_dir / zdef.filename).write_text(candidate[zdef.zone], encoding="utf-8")

        diffs = self._compute_diffs(live, candidate)
        summary = RevisionSummary(
            rev_id=rev_id,
            timestamp=now,
            author=req.author,
            message=req.message,
            affected_zones=affected_zones,
            serials_after=serials_after,
            changes_count=len(ops) if override_contents is None else len(affected_zones),
            rolled_back_from=rolled_back_from,
        )
        meta = summary.model_dump(mode="json")
        meta["diffs"] = diffs
        (rev_dir / "metadata.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

        # 3. Atomically write production zone files & reload BIND9 (auto-rollback on error!)
        try:
            for zdef in self.settings.managed_zones:
                if zdef.zone in affected_zones:
                    atomic_write_zone(self._zone_path(zdef), candidate[zdef.zone])
            reloaded, reload_out = self.backend.reload_bind()
        except Exception as exc:
            # Automatic rollback to previous live content
            for zdef in self.settings.managed_zones:
                if zdef.zone in affected_zones and zdef.zone in live:
                    try:
                        atomic_write_zone(self._zone_path(zdef), live[zdef.zone])
                    except Exception:
                        pass
            try:
                self.backend.reload_bind()
            except Exception:
                pass
            shutil.rmtree(rev_dir, ignore_errors=True)
            emit_audit_log(
                "dns.commit",
                author=req.author,
                client_ip=client_ip,
                status="error",
                details={"error": str(exc), "rolled_back": True},
            )
            raise

        # 4. Clear draft on success
        self._save_draft_ops([])
        emit_audit_log(
            "dns.rollback" if rolled_back_from else "dns.commit",
            author=req.author,
            client_ip=client_ip,
            status="ok",
            details={
                "rev_id": rev_id,
                "affected_zones": affected_zones,
                "serials_after": serials_after,
                "message": req.message,
            },
        )
        return CommitResponse(revision=summary, reloaded=reloaded, reload_output=reload_out)

    def commit_draft(self, req: CommitRequest, *, client_ip: Optional[str] = None) -> CommitResponse:
        with self._exclusive_lock():
            return self._commit_unlocked(req, client_ip=client_ip)

    def discard_draft(self, *, client_ip: Optional[str] = None) -> DiscardResponse:
        with self._exclusive_lock():
            ops = self._load_draft_ops()
            count = len(ops)
            self._save_draft_ops([])
            emit_audit_log("dns.discard_draft", client_ip=client_ip, details={"discarded_count": count})
            return DiscardResponse(discarded_count=count)

    # ------------------------------------------------------------------
    # Revisions & Rollback
    # ------------------------------------------------------------------
    def list_revisions(self) -> RevisionListResponse:
        root = Path(self.settings.revisions_dir)
        if not root.is_dir():
            return RevisionListResponse(total=0, revisions=[])
        revs: List[RevisionSummary] = []
        for rev_dir in sorted(root.iterdir(), reverse=True):
            meta_file = rev_dir / "metadata.json"
            if meta_file.is_file():
                data = json.loads(meta_file.read_text(encoding="utf-8"))
                revs.append(RevisionSummary.model_validate(data))
        return RevisionListResponse(total=len(revs), revisions=revs)

    def get_revision(self, rev_id: str) -> RevisionDetailResponse:
        meta_file = Path(self.settings.revisions_dir) / rev_id / "metadata.json"
        if not meta_file.is_file():
            raise RevisionNotFoundError(f"Revision '{rev_id}' not found.")
        return RevisionDetailResponse.model_validate(json.loads(meta_file.read_text(encoding="utf-8")))

    def rollback_revision(
        self, rev_id: str, *, author: str = "admin", client_ip: Optional[str] = None
    ) -> CommitResponse:
        with self._exclusive_lock():
            rev_dir = Path(self.settings.revisions_dir) / rev_id
            before_dir = rev_dir / "before"
            if not before_dir.is_dir():
                raise RevisionNotFoundError(f"Revision '{rev_id}' snapshot not found.")

            restored: Dict[str, str] = {}
            for zdef in self.settings.managed_zones:
                snap = before_dir / zdef.filename
                if snap.is_file():
                    restored[zdef.zone] = snap.read_text(encoding="utf-8")

            return self._commit_unlocked(
                CommitRequest(message=f"Rollback to state before revision {rev_id}", author=author),
                client_ip=client_ip,
                override_contents=restored,
                rolled_back_from=rev_id,
            )

    # ------------------------------------------------------------------
    # IPAM (16x16 Subnet Grids)
    # ------------------------------------------------------------------
    def _build_subnet_ipam(self, zdef: ZoneDef, contents: Dict[str, str]) -> SubnetIpamResponse:
        assert zdef.subnet and zdef.prefix
        fwd_zone = self.settings.domain_name
        fwd_recs = parse_zone_records(fwd_zone, contents.get(fwd_zone, ""))
        ptr_idx = self._ptr_index(contents)

        hosts_by_ip: Dict[str, List[str]] = {}
        comments_by_ip: Dict[str, List[str]] = {}
        for p in fwd_recs:
            if p.type == RecordType.A and p.value.startswith(zdef.prefix):
                hosts_by_ip.setdefault(p.value, []).append(p.name)
                if p.comment:
                    comments_by_ip.setdefault(p.value, []).append(p.comment)

        slots: List[IpSlot] = []
        used = 0
        free = 0
        conflicts = 0
        next_free: Optional[str] = None

        for octet in range(256):
            ip = f"{zdef.prefix}{octet}"
            hosts = hosts_by_ip.get(ip, [])
            comments = comments_by_ip.get(ip, [])
            ptr_info = ptr_idx.get(ip)
            ptr_target = ptr_info[0] if ptr_info else None
            ptr_ok = True

            if ptr_info and not ptr_info[2]:
                ptr_ok = False
            elif hosts and not ptr_info:
                ptr_ok = False
            elif ptr_info and hosts:
                expected_fqdns = {self._fqdn_for_host(h).lower() for h in hosts}
                if ptr_info[0].lower() not in expected_fqdns:
                    ptr_ok = False

            if hosts or ptr_target:
                status = "CONFLICT" if not ptr_ok else "USED"
                used += 1
                if status == "CONFLICT":
                    conflicts += 1
            elif octet in (0, 255):
                status = "RESERVED"
            else:
                status = "FREE"
                free += 1
                if next_free is None and octet >= 10:
                    next_free = ip

            slots.append(
                IpSlot(
                    octet=octet,
                    ip=ip,
                    status=status,
                    hostnames=hosts,
                    ptr_target=ptr_target,
                    ptr_ok=ptr_ok,
                    comments=comments,
                )
            )

        return SubnetIpamResponse(
            cidr=zdef.subnet,
            reverse_zone=zdef.zone,
            total_ips=256,
            used_count=used,
            free_count=free,
            conflict_count=conflicts,
            next_free_ip=next_free,
            slots=slots,
        )

    def list_subnets(self, *, include_draft: bool = True) -> SubnetListResponse:
        live, draft = self._render_draft_zones()
        source = draft if include_draft else live
        summaries: List[SubnetSummary] = []
        for zdef in self.settings.managed_zones:
            if zdef.kind == "reverse" and zdef.subnet:
                ipam = self._build_subnet_ipam(zdef, source)
                summaries.append(SubnetSummary.model_validate(ipam.model_dump(exclude={"slots"})))
        return SubnetListResponse(total=len(summaries), subnets=summaries)

    def get_subnet_ipam(self, cidr: str, *, include_draft: bool = True) -> SubnetIpamResponse:
        norm = cidr.strip()
        zdef = next((z for z in self.settings.managed_zones if z.subnet == norm or z.zone == norm), None)
        if zdef is None:
            raise ZoneNotFoundError(f"Managed subnet '{cidr}' not found.")
        live, draft = self._render_draft_zones()
        return self._build_subnet_ipam(zdef, draft if include_draft else live)

    # ------------------------------------------------------------------
    # Audit & Lookup
    # ------------------------------------------------------------------
    def audit(self, *, include_draft: bool = False) -> AuditResponse:
        live, draft = self._render_draft_zones()
        source = draft if include_draft else live

        val = self._validate_contents(source)
        zone_checks = {z: not any(err.startswith(f"{z}:") for err in val.errors) for z in val.zone_results}
        findings: List[AuditFinding] = []

        for err in val.errors:
            findings.append(
                AuditFinding(
                    severity=AuditSeverity.ERROR,
                    code="SYNTAX_ERROR",
                    zone="global",
                    target="named",
                    message=err,
                )
            )

        fwd_zone = self.settings.domain_name
        fwd_recs = parse_zone_records(fwd_zone, source.get(fwd_zone, ""))
        ptr_idx = self._ptr_index(source)

        a_by_ip: Dict[str, List[ParsedRecord]] = {}
        for p in fwd_recs:
            if p.type == RecordType.A:
                a_by_ip.setdefault(p.value, []).append(p)
                rev_zdef, _ = self._reverse_zone_for_ip(p.value)
                if rev_zdef is not None and not p.name.startswith("*") and p.name != "@":
                    if p.value not in ptr_idx:
                        findings.append(
                            AuditFinding(
                                severity=AuditSeverity.WARNING,
                                code="A_WITHOUT_PTR",
                                zone=fwd_zone,
                                target=f"{p.name} ({p.value})",
                                message=f"Forward A record '{p.name}' ({p.value}) has no matching PTR in {rev_zdef.zone}.",
                            )
                        )

        # Check all PTR records for missing trailing dot or orphan PTRs
        for zdef in self.settings.managed_zones:
            if zdef.kind != "reverse" or not zdef.prefix or zdef.zone not in source:
                continue
            for p in parse_zone_records(zdef.zone, source[zdef.zone]):
                if p.type != RecordType.PTR:
                    continue
                if not p.value.endswith("."):
                    findings.append(
                        AuditFinding(
                            severity=AuditSeverity.ERROR,
                            code="PTR_MISSING_TRAILING_DOT",
                            zone=zdef.zone,
                            target=f"{p.name} -> {p.value}",
                            message=f"PTR target '{p.value}' is missing trailing dot '.' (BIND appends {zdef.zone}).",
                        )
                    )
                if p.name.isdigit():
                    ip = f"{zdef.prefix}{p.name}"
                    if ip not in a_by_ip:
                        findings.append(
                            AuditFinding(
                                severity=AuditSeverity.WARNING,
                                code="ORPHAN_PTR",
                                zone=zdef.zone,
                                target=f"{ip} -> {p.value}",
                                message=f"PTR for {ip} ({p.value}) has no matching A record in {fwd_zone}.",
                            )
                        )

        has_errors = any(f.severity == AuditSeverity.ERROR for f in findings)
        return AuditResponse(
            ok=val.valid and not has_errors,
            named_checkconf_ok=val.named_checkconf_ok,
            zone_checks=zone_checks,
            findings_total=len(findings),
            findings=findings,
        )

    def lookup(self, query: str, record_type: str = "A") -> LookupResponse:
        status, answers, ms = self.backend.lookup(query, record_type)
        return LookupResponse(
            query=query,
            record_type=record_type.upper(),
            status=status,
            answers=answers,
            query_time_ms=ms,
        )
