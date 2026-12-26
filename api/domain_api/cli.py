#!/usr/bin/env python3
"""
domain-dns: Typer + Rich CLI talking to the LPS Domain BIND9 REST API.
Supports Mode 1 (local loopback on ns.lps.ufrj.br) and Mode 2 (remote REST with --api-url/--api-key).
"""

from __future__ import annotations

import getpass
from pathlib import Path
from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table

from domain_api.client import DomainAPIClient
from domain_api.exceptions import DomainAPIError

app = typer.Typer(
    name="domain-dns",
    help="Manage BIND9 DNS records, IPAM subnets, staging diffs, commits & rollbacks via the LPS Domain REST API.",
    context_settings={"help_option_names": ["-h", "--help"]},
    add_completion=False,
)
console = Console()
err_console = Console(stderr=True)


def _make_client(api_url: Optional[str], api_key: Optional[str]) -> DomainAPIClient:
    return DomainAPIClient.from_env(api_url=api_url, api_key=api_key)


@app.command("health")
def health_cmd(
    as_json: bool = typer.Option(False, "--json", help="Print health response as JSON"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Check BIND9 service status, zone syntax, SOA serials, and pending draft count."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.health()
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)

    if as_json:
        print(res.model_dump_json(indent=2))
        return

    color = "green" if res.status == "ok" else "yellow"
    console.print(f"Status          : [bold {color}]{res.status.upper()}[/bold {color}]")
    console.print(f"BIND9 Daemon    : {'[green]ACTIVE[/green]' if res.bind_running else '[red]STOPPED[/red]'}")
    console.print(f"named-checkconf : {'[green]OK[/green]' if res.named_checkconf_ok else '[red]FAILED[/red]'}")
    console.print(f"Pending Draft   : {res.pending_changes} change(s)")
    for z in res.zones:
        st = "[green]OK[/green]" if z.syntax_ok else "[red]ERROR[/red]"
        console.print(f"  • {z.zone:<28} ({z.filename}) serial={z.serial} records={z.records_count} [{st}]")


@app.command("list")
def list_records(
    filter_query: Optional[str] = typer.Option(None, "-f", "--filter", help="Filter by hostname, IP, or comment"),
    zone: Optional[str] = typer.Option(None, "--zone", help="Filter by zone name (e.g. lps.ufrj.br)"),
    record_type: Optional[str] = typer.Option(None, "-t", "--type", help="Filter by record type (A, CNAME, PTR, MX, TXT)"),
    live_only: bool = typer.Option(False, "--live-only", help="Ignore pending draft changes"),
    as_json: bool = typer.Option(False, "--json", help="Output records as JSON"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """List registered DNS records across managed zones."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.list_records(
                zone=zone,
                record_type=record_type,
                search=filter_query,
                include_draft=not live_only,
            )
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)

    if as_json:
        print(res.model_dump_json(indent=2))
        return

    table = Table(title=f"LPS DNS Records ({res.total} shown | {res.pending_changes} pending in draft)")
    table.add_column("ID", style="dim", no_wrap=True)
    table.add_column("Zone", style="blue")
    table.add_column("Name", style="cyan bold")
    table.add_column("Type", style="yellow")
    table.add_column("Value / Target", style="green")
    table.add_column("PTR", style="bold")
    table.add_column("Comment", style="dim")

    for r in res.records:
        ptr = r.ptr_status or "-"
        if ptr == "OK":
            ptr_fmt = "[green]OK[/green]"
        elif ptr in ("MISSING", "MISMATCH", "MISSING_DOT"):
            ptr_fmt = f"[yellow]{ptr}[/yellow]"
        else:
            ptr_fmt = "[dim]-[/dim]"
        name_display = f"{r.name} [yellow](+{r.draft_state})[/yellow]" if r.draft_state else r.name
        table.add_row(r.id, r.zone, name_display, r.type, r.value, ptr_fmt, r.comment or "")
    console.print(table)


@app.command("add")
def add_record(
    hostname: str = typer.Argument(..., help="Hostname (e.g. worknode12 or *.app)"),
    value: str = typer.Argument(..., help="IPv4 address or target value"),
    record_type: str = typer.Option("A", "-t", "--type", help="Record type (A, CNAME, PTR, TXT, MX)"),
    zone: str = typer.Option("lps.ufrj.br", "--zone", help="Target zone"),
    cname: Optional[List[str]] = typer.Option(None, "-c", "--cname", help="Optional CNAME alias(es)"),
    comment: Optional[str] = typer.Option(None, "--comment", help="Inline comment"),
    no_ptr: bool = typer.Option(False, "--no-ptr", help="Skip automatic reverse PTR sync"),
    stage: bool = typer.Option(False, "--stage", help="Stage change in draft instead of committing immediately"),
    message: Optional[str] = typer.Option(None, "-m", "--message", help="Commit message (when not --stage)"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Add a DNS record (auto-commits and reloads BIND9 by default, or use --stage for draft)."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.create_record(
                zone=zone,
                name=hostname,
                record_type=record_type,
                value=value,
                comment=comment,
                sync_ptr=not no_ptr,
                cname_aliases=cname or [],
                auto_commit=not stage,
                commit_message=message,
                author=getpass.getuser(),
            )
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)

    if as_json:
        print(res.model_dump_json(indent=2))
        return

    mode_str = f"COMMITTED (rev={res.revision_id})" if res.committed else f"STAGED ({res.pending_changes} pending)"
    console.print(
        f"[bold green]✔[/bold green] {res.record.name} {res.record.type} {res.record.value} — [cyan]{mode_str}[/cyan]"
    )
    if res.synced_ptr_zone:
        console.print(f"  Reverse PTR synced in: {res.synced_ptr_zone}")


@app.command("remove")
def remove_record(
    target: str = typer.Argument(..., help="Record ID or hostname in lps.ufrj.br to remove"),
    zone: str = typer.Option("lps.ufrj.br", "--zone", help="Zone to search when removing by hostname"),
    no_ptr: bool = typer.Option(False, "--no-ptr", help="Keep reverse PTR record"),
    stage: bool = typer.Option(False, "--stage", help="Stage removal in draft instead of committing immediately"),
    message: Optional[str] = typer.Option(None, "-m", "--message", help="Commit message"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Remove a DNS record by ID or hostname (auto-commits by default, or --stage for draft)."""
    try:
        with _make_client(api_url, api_key) as client:
            rec_id = target
            # Allow convenient removal by hostname
            records = client.list_records(zone=zone, search=target).records
            exact_id = next((r for r in records if r.id == target), None)
            if exact_id is None:
                by_name = [r for r in records if r.name.lower() == target.strip().lower()]
                if len(by_name) == 1:
                    rec_id = by_name[0].id
                elif len(by_name) > 1:
                    err_console.print(
                        f"[bold yellow]Ambiguous hostname '{target}' ({len(by_name)} records). Pass exact record ID:[/bold yellow]"
                    )
                    for r in by_name:
                        err_console.print(f"  {r.id}  {r.name} {r.type} {r.value}")
                    raise typer.Exit(code=1)

            res = client.delete_record(
                rec_id,
                sync_ptr=not no_ptr,
                auto_commit=not stage,
                commit_message=message,
                author=getpass.getuser(),
            )
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)

    if as_json:
        print(res.model_dump_json(indent=2))
        return

    mode_str = f"COMMITTED (rev={res.revision_id})" if res.committed else f"STAGED ({res.pending_changes} pending)"
    console.print(f"[bold green]✔[/bold green] Removed {res.record.name} ({res.record.value}) — [cyan]{mode_str}[/cyan]")


@app.command("changes")
def show_changes(
    as_json: bool = typer.Option(False, "--json", help="Print pending changes and diffs as JSON"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Show staged draft changes and unified zone diffs."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.get_changes()
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)

    if as_json:
        print(res.model_dump_json(indent=2))
        return

    if res.total == 0:
        console.print("[green]No pending changes in draft.[/green]")
        return

    console.print(f"[bold yellow]{res.total} pending change(s)[/bold yellow] across {', '.join(res.affected_zones)}:")
    for item in res.changes:
        console.print(f"  • [{item.action}] {item.summary}")
    for fname, diff in res.diffs.items():
        console.print(f"\n[bold cyan]--- Diff: {fname} ---[/bold cyan]")
        print(diff)


@app.command("commit")
def commit_changes(
    message: str = typer.Option(..., "-m", "--message", help="Commit message describing the DNS change"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON output"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Validate draft, bump SOA serials, save snapshot, write zones, and reload BIND9."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.commit_changes(message=message, author=getpass.getuser())
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)

    if as_json:
        print(res.model_dump_json(indent=2))
        return

    console.print(f"[bold green]✔[/bold green] Committed revision [cyan]{res.revision.rev_id}[/cyan]")
    console.print(f"  Zones    : {', '.join(res.revision.affected_zones)}")
    console.print(f"  Reloaded : {res.reloaded} ({res.reload_output})")


@app.command("discard")
def discard_changes(
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Discard all pending staged changes."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.discard_changes()
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)
    console.print(f"[yellow]Discarded {res.discarded_count} pending change(s).[/yellow]")


@app.command("revisions")
def list_revisions(
    as_json: bool = typer.Option(False, "--json", help="Print revisions as JSON"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """List DNS commit history snapshots."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.list_revisions()
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)

    if as_json:
        print(res.model_dump_json(indent=2))
        return

    table = Table(title=f"DNS Commit Revisions ({res.total})")
    table.add_column("Revision ID", style="cyan bold")
    table.add_column("Author", style="magenta")
    table.add_column("Zones", style="blue")
    table.add_column("Message", style="white")
    for r in res.revisions:
        table.add_row(r.rev_id, r.author, ", ".join(r.affected_zones), r.message)
    console.print(table)


@app.command("rollback")
def rollback_cmd(
    rev_id: str = typer.Argument(..., help="Revision ID to roll back"),
    force: bool = typer.Option(False, "-f", "--force", help="Skip confirmation prompt"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Restore zones to the state before a revision and reload BIND9."""
    if not force and not typer.confirm(f"Rollback BIND9 zones to state before revision '{rev_id}'?"):
        raise typer.Exit(code=0)
    try:
        with _make_client(api_url, api_key) as client:
            res = client.rollback_revision(rev_id, author=getpass.getuser())
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)
    console.print(f"[bold green]✔[/bold green] Rolled back! New revision: [cyan]{res.revision.rev_id}[/cyan]")


@app.command("check")
@app.command("audit")
def audit_cmd(
    include_draft: bool = typer.Option(False, "--draft", help="Audit staged draft instead of live zones"),
    as_json: bool = typer.Option(False, "--json", help="Print audit report as JSON"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Run named-checkconf, named-checkzone, and A<->PTR consistency audit."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.audit(include_draft=include_draft)
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)

    if as_json:
        print(res.model_dump_json(indent=2))
        return

    console.print(f"named-checkconf : {'[green]OK[/green]' if res.named_checkconf_ok else '[red]FAILED[/red]'}")
    for z, ok in res.zone_checks.items():
        console.print(f"zone {z:<26} : {'[green]OK[/green]' if ok else '[red]FAILED[/red]'}")

    if not res.findings:
        console.print("[bold green]✔ Zero consistency findings![/bold green]")
        return

    table = Table(title=f"Audit Findings ({res.findings_total})")
    table.add_column("Severity", style="bold")
    table.add_column("Code", style="yellow")
    table.add_column("Zone", style="blue")
    table.add_column("Target", style="cyan")
    table.add_column("Message")
    for f in res.findings:
        sev = f"[red]{f.severity}[/red]" if f.severity == "ERROR" else f"[yellow]{f.severity}[/yellow]"
        table.add_row(sev, f.code, f.zone, f.target, f.message)
    console.print(table)


@app.command("ipam")
def ipam_cmd(
    cidr: str = typer.Argument("146.164.147.0/24", help="Managed subnet CIDR (146.164.147.0/24 or 10.1.1.0/24)"),
    as_json: bool = typer.Option(False, "--json", help="Print full 256-slot JSON"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Show IPAM occupancy summary and next free IP for a /24 subnet."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.get_subnet_ipam(cidr)
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)

    if as_json:
        print(res.model_dump_json(indent=2))
        return

    console.print(f"[bold cyan]{res.cidr}[/bold cyan] (reverse: {res.reverse_zone})")
    console.print(
        f"  Used: [green]{res.used_count}[/green] | Free: [cyan]{res.free_count}[/cyan] | "
        f"Conflicts: [red]{res.conflict_count}[/red] | Next free IP: [bold yellow]{res.next_free_ip}[/bold yellow]"
    )


@app.command("lookup")
def lookup_cmd(
    query: str = typer.Argument(..., help="Hostname, FQDN, or IPv4 address"),
    record_type: str = typer.Option("A", "-t", "--type", help="Record type (A, CNAME, PTR, MX, TXT)"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Run live dig lookup against BIND9."""
    try:
        with _make_client(api_url, api_key) as client:
            res = client.lookup(query, record_type=record_type)
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)
    console.print(f"[bold]{res.query}[/bold] ({res.record_type}) -> status=[cyan]{res.status}[/cyan] ({res.query_time_ms} ms)")
    for ans in res.answers:
        console.print(f"  {ans}")


@app.command("export-repo")
def export_repo_cmd(
    dest: Path = typer.Option(Path("files/bind/zones"), "-d", "--dest", help="Target directory to write live zone files"),
    api_url: Optional[str] = typer.Option(None, "--api-url", help="Override DOMAIN_API_URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="Override DOMAIN_API_KEY"),
) -> None:
    """Export live BIND9 zone files from the API into a local repository directory (for manual Git commit)."""
    try:
        with _make_client(api_url, api_key) as client:
            zones = client.list_zones().zones
            dest.mkdir(parents=True, exist_ok=True)
            for z in zones:
                raw = client.get_zone_raw(z.zone, view="live")
                out_file = dest / raw.filename
                out_file.write_text(raw.content, encoding="utf-8")
                console.print(f"[green]✔[/green] Exported {raw.zone} (serial {raw.serial}) -> [cyan]{out_file}[/cyan]")
    except DomainAPIError as exc:
        err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
