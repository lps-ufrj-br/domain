# SPEC_APP — LPS Domain REST API (`lps-domain-api`) & Client SDK

Especificação técnica para transformar o repositório `domain` (`ns.lps.ufrj.br` / `146.164.147.2`) em um serviço **FastAPI *headless*** — 100% simétrico ao `services/authenticator` e ao `services/openvpn` (`server/` + `api/`) — capaz de administrar as zonas **BIND9** de forma transacional (**Stage → Diff → Validate → Commit & Rollback**), segura e auditável.

> **Status:** Implementado (`v1.0.0`) — ver [`server/README.md`](server/README.md) e [`api/README.md`](api/README.md).
> **Alvo OS:** Debian GNU/Linux 13 (Trixie)
> **Porta Padrão:** `8082/tcp` (restrita via UFW à rede interna `146.164.147.0/24`)
> **Runtime:** Serviço `systemd` nativo (`lps-domain-api.service` em `/opt/lps-domain-api/.venv`, **sem Docker em produção**)
> **Interface Gráfica:** Desacoplada deste repositório — especificada no portal central em [`apps/membership/context/specs/SPEC_DNS.md`](../../apps/membership/context/specs/SPEC_DNS.md) (consumindo o pacote `lps-domain-api`).

---

## 1. Motivação e Zonas Gerenciadas

Hoje, qualquer adição, edição ou remoção de registro em `ns.lps.ufrj.br` exige editar manualmente arquivos de zona BIND9 (`/etc/bind/zones/db.*`), atualizar o serial SOA, lembrar de sincronizar o reverso `PTR`, rodar `named-checkzone` e recarregar o serviço via SSH.

### Zonas Atuais do LPS (`named.conf.local`)
| Zona | Arquivo em `/etc/bind/zones/` | Tipo | Rede / Uso |
| :--- | :--- | :--- | :--- |
| `lps.ufrj.br` | `db.lps.ufrj.br` | Forward | `A`, `CNAME`, `MX`, `TXT`, `NS`, `SRV`, wildcards (`*.dtsp`, `*.gdi`), comentários inline |
| `147.164.146.in-addr.arpa` | `db.147.164.146` | Reverse | PTR da rede pública/serviços `146.164.147.0/24` |
| `1.1.10.in-addr.arpa` | `db.1.1.10` | Reverse | PTR da rede privada HPC/SLURM `10.1.1.0/24` (`caloba10..78`, storage) |

### Por que *headless* + `systemd` nativo?
1. **Simetria com `authenticator` e `openvpn`:** todo serviço de infraestrutura em `services/` expõe apenas REST API (`server/` + `/docs`) e pacote cliente instalável + CLI (`api/`), mantendo a superfície mínima no servidor crítico de DNS.
2. **Acesso direto ao BIND9 nativo:** `bind9`/`named` roda nativamente na `ns.lps.ufrj.br`; o `lps-domain-api.service` lê/grava `/etc/bind/zones/` atomicamente e invoca `named-checkconf`, `named-checkzone`, `rndc reload` e `dig` sem Docker.
3. **Desacoplamento da UI:** a interface gráfica (autenticação, RBAC `ADMIN`, cofre de chaves Fernet e auditoria de quem clicou em Commit) fica centralizada em `apps/membership` ([`SPEC_DNS.md`](../../apps/membership/context/specs/SPEC_DNS.md)), sem impedir futuros consumidores (`datacenter_api`, scripts ou outro frontend).

---

## 2. Arquitetura e Fluxo Transacional (*Stage → Diff → Validate → Commit*)

```text
┌────────────────────────────────────────────────────────────────────────────┐
│  MODO 1: CLI Local na ns.lps.ufrj.br   │  MODO 2: Externo (membership/SDK) │
│  $ sudo domain-dns add node12 10.1.1.90│  DomainAPIClient("146.164.147.2") │
│        │                               │        │                          │
│        └──────────────────┬────────────┴────────┘                          │
│                           ▼  HTTP (:8082, UFW 146.164.147.0/24) + X-API-Key│
├────────────────────────────────────────────────────────────────────────────┤
│  lps-domain-api.service (FastAPI + Uvicorn :8082)                          │
│   ├─ Security     : X-API-Key / Bearer fail-closed (hmac.compare_digest)   │
│   ├─ Lock         : threading.Lock + fcntl.flock(/run/lps-domain-api.lock) │
│   ├─ ZoneEngine   : Parser/Writer preservando comentários, seções e SOA    │
│   ├─ StagingStore : Draft em JSON (/var/lib/lps-domain/draft.json)         │
│   ├─ RevisionStore: Snapshots imutáveis (/var/backups/lps-domain/revisions)│
│   └─ BindBackend  : named-checkconf, named-checkzone, rndc reload, dig     │
└────────────────────────────────────────────────────────────────────────────┘
```

### Ciclo de Vida Seguro de uma Alteração DNS

1. **Stage (Draft):**
   - Operações `POST`/`PATCH`/`DELETE /api/v1/records` (com `auto_commit=false`) acumulam mudanças no **Draft** sem tocar em `/etc/bind/zones/`.
   - Ao adicionar/editar/remover um registro `A` em `146.164.147.0/24` ou `10.1.1.0/24` com `sync_ptr=true` (padrão), o engine gera automaticamente a operação correspondente no arquivo reverso (`db.147.164.146` ou `db.1.1.10`) com ponto final (`.`) garantido.
2. **Preview & Diff (`GET /api/v1/changes`):**
   - Renderiza em memória os arquivos `db.*` resultantes (preservando cabeçalhos SOA, comentários `; ...` e linhas originais não alteradas) e retorna o **diff unificado (`-` / `+`)** por zona.
3. **Dry-Run Validation (`POST /api/v1/changes/validate`):**
   - Escreve as zonas renderizadas em diretório temporário e executa `named-checkzone` em cada zona afetada antes de tocar em produção.
4. **Commit Atômico (`POST /api/v1/changes/commit`):**
   - Adquire lock exclusivo (`fcntl.flock`).
   - Roda `named-checkzone` nas zonas temporárias; se falhar, aborta com `422 ZONE_VALIDATION_ERROR` sem modificar nada.
   - Incrementa automaticamente o **SOA Serial (`YYYYMMDDNN`)** em cada zona modificada.
   - Salva snapshot imutável em `/var/backups/lps-domain/revisions/<rev_id>/` contendo cópia exata das zonas anteriores e novas + `metadata.json` (`id`, `timestamp`, `author`, `message`, `diff`, `serials_before`, `serials_after`).
   - Substitui `/etc/bind/zones/db.*` atomicamente (`tmp` + `os.replace`, `root:bind 0644`).
   - Executa `named-checkconf` + `rndc reload` (fallback `systemctl reload bind9`).
   - Se `rndc reload` falhar → **rollback automático imediato** restaurando o snapshot anterior e recarregando o BIND9.
   - Limpa o draft e emite log de auditoria JSON no `journald`.
5. **Rollback em 1 Clique (`POST /api/v1/revisions/{rev_id}/rollback`):**
   - Restaura os arquivos `db.*` da revisão alvo, gera novo serial SOA maior (para propagação DNS correta), valida, recarrega o BIND9 e grava uma revisão de rollback no histórico.
6. **Sincronização Opcional com o Git:**
   - O serviço nunca executa `git push` automático. A CLI oferece `sudo domain-dns export-repo --dest ./files/bind/zones` para copiar as zonas em produção de volta para o repositório quando o admin quiser commitar no Git.
7. **Modo Rápido (`auto_commit=true`):**
   - A CLI `domain-dns add` / `remove` usa `auto_commit=true` por padrão (ou `--stage` para apenas colocar no draft e revisar/commitar depois pela CLI ou pela aba DNS do `membership`).

---

## 3. Estrutura de Diretórios Proposta

```text
services/domain/
├── SPEC_APP.md                     # Esta especificação
├── README.md                       # Instalação limpa, make update, manual da API e CLI
├── Makefile                        # install, update (seguro!), config, api-install, tools, status, logs, check, reload, test-unit, test
├── config.env                      # BIND9 + DOMAIN_API_BIND/PORT/KEY/ALLOWED_SUBNET
├── token.key                       # [gitignored, chmod 600] API key gerada para colar no membership
├── scripts/
│   ├── 00_configure_env.sh         # Assistente interativo + geração DOMAIN_API_KEY & token.key
│   ├── 01_setup_network.sh
│   ├── 02_install_base.sh          # Inclui python3-venv
│   ├── 03_install_bind.sh
│   ├── 04_configure_zones.sh       # Guarda contra sobrescrita de /etc/bind/zones/db.* existentes!
│   ├── 05_configure_security.sh    # UFW: 53/tcp+udp + 8082/tcp restrito à LAN 146.164.147.0/24
│   ├── 06_install_api_server.sh    # Deploy /opt/lps-domain-api + lps-domain-api.service
│   └── 07_setup_tools.sh           # Instala pacote lps-domain-api + /usr/local/sbin/domain-dns
├── server/                         # ── SERVIÇO REST FASTAPI HEADLESS (porta 8082) ──
│   ├── README.md
│   ├── requirements.txt            # Pinado: fastapi==0.165.1, opentelemetry-api==1.45.3, uvicorn==0.55.0, pydantic==2.14.4
│   ├── lps-domain-api.service      # Unit file systemd
│   ├── app/
│   │   ├── __init__.py
│   │   ├── config.py               # Settings via /etc/lps-domain/.env
│   │   ├── exceptions.py           # Exceções de domínio com HTTP status & error_code
│   │   ├── schemas.py              # Modelos Pydantic v2
│   │   ├── security.py             # X-API-Key / Bearer fail-closed + audit logger JSON
│   │   ├── zone_parser.py          # Parser/writer fiel de arquivos BIND9 (preserva comentários e SOA)
│   │   ├── backend.py              # Protocolo DnsBackend + SystemBindBackend (checkconf/checkzone/rndc/dig)
│   │   ├── service.py              # DomainService: CRUD, staging, diff, validate, commit, rollback, IPAM, audit
│   │   ├── routers/
│   │   │   ├── health.py           # GET /health
│   │   │   ├── zones.py            # /api/v1/zones/*
│   │   │   ├── records.py          # /api/v1/records/*
│   │   │   ├── subnets.py          # /api/v1/subnets/* (IPAM 16x16)
│   │   │   ├── changes.py          # /api/v1/changes/* (staging, diff, validate, commit, discard)
│   │   │   ├── revisions.py        # /api/v1/revisions/* (history + rollback)
│   │   │   └── tools.py            # /api/v1/audit, /api/v1/lookup
│   │   └── main.py                 # create_app() (telemetria nativa desativada)
│   └── tests/
│       ├── conftest.py             # FakeBindBackend + cópia das zonas reais em tmp_path
│       ├── test_zone_parser.py     # Parsing de db.lps.ufrj.br, wildcards, comentários, SOA serial, PTR
│       ├── test_records_and_commit.py # Staging, diff, validate, commit, rollback, auto_commit
│       ├── test_ipam_and_audit.py  # Ocupação 16x16, conflitos de IP, detecção PTR sem ponto final
│       └── test_security.py        # X-API-Key, validação de entrada, injeção
├── api/                            # ── PACOTE PORTÁVEL `lps-domain-api` + CLI `domain-dns` ──
│   ├── README.md
│   ├── pyproject.toml              # name = "lps-domain-api", script `domain-dns`
│   ├── domain_api/
│   │   ├── __init__.py
│   │   ├── client.py               # DomainAPIClient (httpx)
│   │   ├── models.py               # Modelos Pydantic v2
│   │   ├── exceptions.py           # DomainAPIError
│   │   └── cli.py                  # CLI Typer/Rich `domain-dns`
│   └── tests/
│       └── test_client_and_cli.py
└── files/                          # Templates originais bind/ + 00-main-message
```

---

## 4. Contrato Completo da REST API (v1)

- **Base URL:** `http://146.164.147.2:8082`
- **Autenticação:** obrigatória em **todos** os endpoints `/api/v1/*` via `X-API-Key: <DOMAIN_API_KEY>` ou `Authorization: Bearer <DOMAIN_API_KEY>`.
- **Públicos:** apenas `GET /health` e `/docs` / `/redoc` (controlável via `DOMAIN_API_ENABLE_DOCS=true|false`).

### 4.1 Tabela de Endpoints

| Grupo | Método | Rota | Descrição | Sucesso |
| :--- | :--- | :--- | :--- | :--- |
| **Health** | `GET` | `/health` | Estado do `named`, zonas carregadas, seriais SOA e contagem de pendências no draft | `200 OK` |
| **Zones** | `GET` | `/api/v1/zones` | Lista zonas gerenciadas com serial SOA, total de registros e status `named-checkzone` | `200 OK` |
| **Zones** | `GET` | `/api/v1/zones/{zone}/raw` | Texto raw do arquivo `db.*` (`?view=live\|draft`) | `200 OK` |
| **Records** | `GET` | `/api/v1/records` | Lista registros (`?zone=`, `?type=`, `?search=`, `?include_draft=true`) com status `ptr_status` | `200 OK` |
| **Records** | `POST` | `/api/v1/records` | Adiciona registro no draft (com `sync_ptr=true` e opcional `auto_commit=true` + `commit_message`) | `201 Created` |
| **Records** | `PATCH` | `/api/v1/records/{record_id}` | Atualiza valor/IP, TTL, comentário ou nome (sincroniza PTR se IP mudar) | `200 OK` |
| **Records** | `DELETE` | `/api/v1/records/{record_id}` | Remove registro (`?sync_ptr=true&auto_commit=false`) | `200 OK` |
| **IPAM** | `GET` | `/api/v1/subnets` | Lista sub-redes gerenciadas (`146.164.147.0/24`, `10.1.1.0/24`) com % de ocupação | `200 OK` |
| **IPAM** | `GET` | `/api/v1/subnets/{cidr}` | Grade completa dos 256 IPs (`.0`..`.255`): status (`FREE\|USED\|RESERVED\|CONFLICT`), hosts, PTR, comentário e próximo IP livre | `200 OK` |
| **Changes** | `GET` | `/api/v1/changes` | Lista operações pendentes no draft + diff unificado (`diffs`) por zona | `200 OK` |
| **Changes** | `POST` | `/api/v1/changes/validate` | Executa `named-checkzone` em dry-run sobre o draft atual | `200 OK` |
| **Changes** | `POST` | `/api/v1/changes/commit` | Commit atômico: snapshot → SOA serial → grava `/etc/bind/zones/` → `named-checkconf` → `rndc reload` | `200 OK` |
| **Changes** | `DELETE` | `/api/v1/changes` | Descarta todas as alterações pendentes no draft | `200 OK` |
| **Revisions** | `GET` | `/api/v1/revisions` | Histórico de commits/snapshots (mais recente primeiro) | `200 OK` |
| **Revisions** | `GET` | `/api/v1/revisions/{rev_id}` | Detalhe e diff completo de uma revisão | `200 OK` |
| **Revisions** | `POST` | `/api/v1/revisions/{rev_id}/rollback` | Restaura as zonas para a revisão informada (com novo SOA serial) e executa `rndc reload` | `200 OK` |
| **Audit** | `GET` | `/api/v1/audit` | Executa `named-checkconf`, `named-checkzone` e auditoria `A ↔ PTR` (PTR sem `.` final, A sem PTR, PTR órfão, conflito de IP) | `200 OK` |
| **Lookup** | `GET` | `/api/v1/lookup` | Consulta DNS ao vivo (`?q=caloba10&type=A` ou `?q=146.164.147.3&type=PTR`) contra `127.0.0.1` | `200 OK` |

### 4.2 Códigos de Erro Padronizados (`ErrorResponse`)

| HTTP | `error_code` | Quando ocorre |
| :--- | :--- | :--- |
| `400` | `INVALID_RECORD` / `EMPTY_DRAFT` | Registro malformado ou tentativa de commit sem alterações pendentes |
| `401` | `UNAUTHORIZED` | `X-API-Key` / `Bearer` ausente ou inválido |
| `404` | `ZONE_NOT_FOUND` / `RECORD_NOT_FOUND` / `REVISION_NOT_FOUND` | Recurso inexistente |
| `409` | `RECORD_ALREADY_EXISTS` / `IP_CONFLICT` | Registro duplicado ou conflito de IP em PTR |
| `422` | `VALIDATION_ERROR` / `ZONE_VALIDATION_ERROR` | Falha Pydantic ou erro retornado por `named-checkzone` / `named-checkconf` |
| `500` | `BIND_RELOAD_ERROR` / `ZONE_WRITE_ERROR` | Falha ao gravar zona ou recarregar `rndc` (com rollback automático já executado) |
| `503` | `API_KEY_NOT_CONFIGURED` / `BIND_UNAVAILABLE` | Chave não configurada (fail-closed) ou `named` indisponível |

---

## 5. Schemas Pydantic v2 (`server/app/schemas.py`)

```python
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
    id: str = Field(..., description="Deterministic stable ID.")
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

    @field_validator("name")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        return v.strip().lower()


class RecordUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=253, pattern=HOSTNAME_REGEX)
    value: Optional[str] = Field(None, min_length=1, max_length=512)
    ttl: Optional[str] = Field(None, max_length=16)
    priority: Optional[int] = Field(None, ge=0, le=65535)
    comment: Optional[str] = Field(None, max_length=200)
    sync_ptr: bool = Field(True)
    auto_commit: bool = Field(False)
    commit_message: Optional[str] = Field(None, max_length=200)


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
    message: str = Field(..., min_length=3, max_length=200)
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


class CommitResponse(BaseModel):
    revision: RevisionSummary
    reloaded: bool
    reload_output: str = ""


class IpSlot(BaseModel):
    octet: int = Field(..., ge=0, le=255)
    ip: str
    status: str = Field(..., description="`FREE`, `USED`, `RESERVED`, or `CONFLICT`")
    hostnames: List[str] = Field(default_factory=list)
    ptr_target: Optional[str] = None
    ptr_ok: bool = True
    comments: List[str] = Field(default_factory=list)


class SubnetIpamResponse(BaseModel):
    cidr: str
    reverse_zone: str
    total_ips: int = 256
    used_count: int
    free_count: int
    conflict_count: int
    next_free_ip: Optional[str] = None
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
```

---

## 6. Segurança, Deploy, `make update` e Testes

1. **Fail-Closed & UFW:**
   - `DOMAIN_API_KEY` obrigatória (gerada em `scripts/00_configure_env.sh` + salva em `config.env`, `/etc/lps-domain/.env` `chmod 600` e `./token.key` `chmod 600` gitignored).
   - UFW restringe `8082/tcp` exclusivamente a `DOMAIN_API_ALLOWED_SUBNET` (padrão `146.164.147.0/24`), mantendo `53/tcp+udp` para o DNS.
2. **Guarda de Produção (`04_configure_zones.sh` + `sudo make update`):**
   - `04_configure_zones.sh` **nunca sobrescreve** arquivos existentes em `/etc/bind/zones/db.*` sem `--force`.
   - `sudo make update` executa apenas `00_configure_env.sh`, `05_configure_security.sh`, `06_install_api_server.sh` e `07_setup_tools.sh`, permitindo atualizar API + CLI na `ns.lps.ufrj.br` em produção com **zero risco às zonas ativas**.
3. **Dependências Pinadas (`server/requirements.txt`):**
   - `fastapi==0.165.1`, `opentelemetry-api==1.45.3`, `uvicorn==0.55.0`, `pydantic==2.14.4`, `httpx==0.28.1` + guarda `telemetry={"tracing": False, "metrics": False, "logs": False}`.
4. **Consumo pelo `apps/membership` e `datacenter_api` (*Single Source of Truth*):**
   ```text
   lps-domain-api @ git+https://github.com/lps-ufrj-br/domain.git@v1.0.0#subdirectory=api
   ```
5. **Testes (`make test-unit` e `make test`):**
   - `server/tests/`: testes reais do parser/writer sobre cópias das 3 zonas reais (`db.lps.ufrj.br`, `db.147.164.146`, `db.1.1.10`), incrementação SOA `YYYYMMDDNN`, sincronização `A ↔ PTR`, staging/diff/validate/commit/rollback automático, grade IPAM 16×16 e detecção de `PTR_MISSING_TRAILING_DOT`.
   - `api/tests/`: `httpx.MockTransport` + `typer.testing.CliRunner` para `DomainAPIClient` e `domain-dns`.
   - `tests/test_in_docker.sh`: teste E2E em Debian 13 com `bind9` + `lps-domain-api` reais.
