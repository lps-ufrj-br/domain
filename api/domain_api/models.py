from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class ZoneSummary(BaseModel):
    zone: str
    filename: str
    kind: str
    subnet: Optional[str] = None
    serial: str
    records_count: int = 0
    syntax_ok: bool = True
    pending_changes: int = 0


class ZoneListResponse(BaseModel):
    total: int
    zones: List[ZoneSummary] = Field(default_factory=list)


class ZoneRawResponse(BaseModel):
    zone: str
    filename: str
    view: str = "live"
    serial: str
    content: str


class HealthResponse(BaseModel):
    status: str
    bind_running: bool
    named_checkconf_ok: bool
    zones_total: int = 0
    records_total: int = 0
    pending_changes: int = 0
    zones: List[ZoneSummary] = Field(default_factory=list)
    checked_at: Optional[datetime] = None


class DnsRecord(BaseModel):
    id: str
    zone: str
    name: str
    ttl: Optional[str] = None
    record_class: str = "IN"
    type: str
    value: str
    priority: Optional[int] = None
    comment: Optional[str] = None
    section: Optional[str] = None
    line_number: Optional[int] = None
    ptr_status: Optional[str] = None
    draft_state: Optional[str] = None


class RecordListResponse(BaseModel):
    total: int
    pending_changes: int = 0
    records: List[DnsRecord] = Field(default_factory=list)


class RecordMutationResponse(BaseModel):
    record: DnsRecord
    staged: bool
    committed: bool
    synced_ptr_zone: Optional[str] = None
    created_cnames: List[str] = Field(default_factory=list)
    pending_changes: int = 0
    revision_id: Optional[str] = None


class PendingChangeItem(BaseModel):
    change_id: str
    action: str
    zone: str
    summary: str
    created_at: Optional[datetime] = None


class PendingChangesResponse(BaseModel):
    total: int
    affected_zones: List[str] = Field(default_factory=list)
    changes: List[PendingChangeItem] = Field(default_factory=list)
    diffs: Dict[str, str] = Field(default_factory=dict)


class ValidateResponse(BaseModel):
    valid: bool
    named_checkconf_ok: bool
    zone_results: Dict[str, str] = Field(default_factory=dict)
    errors: List[str] = Field(default_factory=list)


class RevisionSummary(BaseModel):
    rev_id: str
    timestamp: Optional[datetime] = None
    author: str
    message: str
    affected_zones: List[str] = Field(default_factory=list)
    serials_after: Dict[str, str] = Field(default_factory=dict)
    changes_count: int = 0
    rolled_back_from: Optional[str] = None


class RevisionDetailResponse(RevisionSummary):
    diffs: Dict[str, str] = Field(default_factory=dict)


class RevisionListResponse(BaseModel):
    total: int
    revisions: List[RevisionSummary] = Field(default_factory=list)


class CommitResponse(BaseModel):
    revision: RevisionSummary
    reloaded: bool
    reload_output: str = ""


class DiscardResponse(BaseModel):
    discarded_count: int


class IpSlot(BaseModel):
    octet: int
    ip: str
    status: str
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
    total: int
    subnets: List[SubnetSummary] = Field(default_factory=list)


class SubnetIpamResponse(SubnetSummary):
    slots: List[IpSlot] = Field(default_factory=list)


class AuditFinding(BaseModel):
    severity: str
    code: str
    zone: str
    target: str
    message: str


class AuditResponse(BaseModel):
    ok: bool
    named_checkconf_ok: bool
    zone_checks: Dict[str, bool] = Field(default_factory=dict)
    findings_total: int = 0
    findings: List[AuditFinding] = Field(default_factory=list)
    checked_at: Optional[datetime] = None


class LookupResponse(BaseModel):
    query: str
    record_type: str
    server: str = "127.0.0.1"
    status: str
    answers: List[str] = Field(default_factory=list)
    query_time_ms: Optional[float] = None
