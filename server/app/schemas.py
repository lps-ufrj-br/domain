from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

HOSTNAME_REGEX = r"^(@|\*|(\*\.)?[a-z0-9]([a-z0-9._-]*[a-z0-9])?)\.?$"
IPV4_REGEX = r"^(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}$"


class RecordType(str, Enum):
    A = "A"
    AAAA = "AAAA"
    CNAME = "CNAME"
    PTR = "PTR"
    MX = "MX"
    TXT = "TXT"
    SPF = "SPF"
    NS = "NS"
    SRV = "SRV"


class ChangeAction(str, Enum):
    ADD = "ADD"
    UPDATE = "UPDATE"
    DELETE = "DELETE"


class AuditSeverity(str, Enum):
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


class ErrorResponse(BaseModel):
    error_code: str
    detail: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ZoneSummary(BaseModel):
    zone: str = Field(..., examples=["lps.ufrj.br"])
    filename: str = Field(..., examples=["db.lps.ufrj.br"])
    kind: str = Field(..., description="`forward` or `reverse`")
    subnet: Optional[str] = Field(None, examples=["146.164.147.0/24"])
    serial: str = Field(..., examples=["2026111000"])
    records_count: int = Field(..., ge=0)
    syntax_ok: bool = True
    pending_changes: int = Field(0, ge=0)


class ZoneListResponse(BaseModel):
    total: int = Field(..., ge=0)
    zones: List[ZoneSummary] = Field(default_factory=list)


class ZoneRawResponse(BaseModel):
    zone: str
    filename: str
    view: str = Field("live", description="`live` or `draft`")
    serial: str
    content: str


class HealthResponse(BaseModel):
    status: str = Field(..., examples=["ok"])
    bind_running: bool
    named_checkconf_ok: bool
    zones_total: int = Field(..., ge=0)
    records_total: int = Field(..., ge=0)
    pending_changes: int = Field(0, ge=0)
    zones: List[ZoneSummary] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DnsRecord(BaseModel):
    id: str = Field(..., description="Deterministic record identifier.")
    zone: str = Field(..., examples=["lps.ufrj.br"])
    name: str = Field(..., examples=["auth-server"])
    ttl: Optional[str] = Field(None, examples=["4w"])
    record_class: str = Field("IN")
    type: RecordType
    value: str = Field(..., examples=["146.164.147.3"])
    priority: Optional[int] = Field(None, ge=0, le=65535)
    comment: Optional[str] = Field(None, examples=["kerberos and ldap"])
    section: Optional[str] = Field(None, examples=["hosted into service 01"])
    line_number: Optional[int] = None
    ptr_status: Optional[str] = Field(None, description="`OK`, `MISSING`, `MISMATCH`, `MISSING_DOT`, or `N/A`")
    draft_state: Optional[str] = Field(None, description="`ADDED`, `MODIFIED`, `DELETED`, or `null`")


class RecordListResponse(BaseModel):
    total: int = Field(..., ge=0)
    pending_changes: int = Field(0, ge=0)
    records: List[DnsRecord] = Field(default_factory=list)


class RecordCreateRequest(BaseModel):
    zone: str = Field("lps.ufrj.br")
    name: str = Field(..., min_length=1, max_length=253, pattern=HOSTNAME_REGEX)
    type: RecordType = RecordType.A
    value: str = Field(..., min_length=1, max_length=512)
    ttl: Optional[str] = Field(None, max_length=16)
    priority: Optional[int] = Field(None, ge=0, le=65535)
    comment: Optional[str] = Field(None, max_length=200)
    section: Optional[str] = Field(None, max_length=120)
    sync_ptr: bool = Field(True)
    cname_aliases: List[str] = Field(default_factory=list)
    auto_commit: bool = Field(False)
    commit_message: Optional[str] = Field(None, max_length=200)
    author: str = Field("api", min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("value")
    @classmethod
    def validate_value_no_newlines(cls, v: str) -> str:
        if "\n" in v or "\r" in v:
            raise ValueError("Record value must not contain newlines.")
        return v.strip()


class RecordUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=253, pattern=HOSTNAME_REGEX)
    value: Optional[str] = Field(None, min_length=1, max_length=512)
    ttl: Optional[str] = Field(None, max_length=16)
    priority: Optional[int] = Field(None, ge=0, le=65535)
    comment: Optional[str] = Field(None, max_length=200)
    sync_ptr: bool = Field(True)
    auto_commit: bool = Field(False)
    commit_message: Optional[str] = Field(None, max_length=200)
    author: str = Field("api", min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, v: Optional[str]) -> Optional[str]:
        return v.strip().lower() if v is not None else None


class RecordMutationResponse(BaseModel):
    record: DnsRecord
    staged: bool
    committed: bool
    synced_ptr_zone: Optional[str] = None
    created_cnames: List[str] = Field(default_factory=list)
    pending_changes: int = Field(0, ge=0)
    revision_id: Optional[str] = None


class PendingChangeItem(BaseModel):
    change_id: str
    action: ChangeAction
    zone: str
    summary: str
    created_at: datetime
    record_before: Optional[DnsRecord] = None
    record_after: Optional[DnsRecord] = None


class PendingChangesResponse(BaseModel):
    total: int = Field(..., ge=0)
    affected_zones: List[str] = Field(default_factory=list)
    changes: List[PendingChangeItem] = Field(default_factory=list)
    diffs: Dict[str, str] = Field(default_factory=dict)


class ValidateResponse(BaseModel):
    valid: bool
    named_checkconf_ok: bool
    zone_results: Dict[str, str] = Field(default_factory=dict)
    errors: List[str] = Field(default_factory=list)


class CommitRequest(BaseModel):
    message: str = Field(..., min_length=3, max_length=200, examples=["Add worknode12 and update PTR"])
    author: str = Field("admin", min_length=1, max_length=64)


class RevisionSummary(BaseModel):
    rev_id: str
    timestamp: datetime
    author: str
    message: str
    affected_zones: List[str] = Field(default_factory=list)
    serials_after: Dict[str, str] = Field(default_factory=dict)
    changes_count: int = Field(..., ge=0)
    rolled_back_from: Optional[str] = None


class RevisionDetailResponse(RevisionSummary):
    diffs: Dict[str, str] = Field(default_factory=dict)


class RevisionListResponse(BaseModel):
    total: int = Field(..., ge=0)
    revisions: List[RevisionSummary] = Field(default_factory=list)


class CommitResponse(BaseModel):
    revision: RevisionSummary
    reloaded: bool
    reload_output: str = ""


class DiscardResponse(BaseModel):
    discarded_count: int = Field(..., ge=0)


class IpSlot(BaseModel):
    octet: int = Field(..., ge=0, le=255)
    ip: str
    status: str = Field(..., description="`FREE`, `USED`, `RESERVED`, or `CONFLICT`")
    hostnames: List[str] = Field(default_factory=list)
    ptr_target: Optional[str] = None
    ptr_ok: bool = True
    comments: List[str] = Field(default_factory=list)


class SubnetSummary(BaseModel):
    cidr: str
    reverse_zone: str
    total_ips: int = 256
    used_count: int
    free_count: int
    conflict_count: int
    next_free_ip: Optional[str] = None


class SubnetListResponse(BaseModel):
    total: int = Field(..., ge=0)
    subnets: List[SubnetSummary] = Field(default_factory=list)


class SubnetIpamResponse(SubnetSummary):
    slots: List[IpSlot] = Field(default_factory=list)


class AuditFinding(BaseModel):
    severity: AuditSeverity
    code: str
    zone: str
    target: str
    message: str


class AuditResponse(BaseModel):
    ok: bool
    named_checkconf_ok: bool
    zone_checks: Dict[str, bool] = Field(default_factory=dict)
    findings_total: int = Field(..., ge=0)
    findings: List[AuditFinding] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class LookupResponse(BaseModel):
    query: str
    record_type: str
    server: str = "127.0.0.1"
    status: str
    answers: List[str] = Field(default_factory=list)
    query_time_ms: Optional[float] = None
