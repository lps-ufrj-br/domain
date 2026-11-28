# LPS Domain DNS Server (BIND9)

This repository provides an automated, modular, and robust installation of the authoritative BIND9 Domain Name Server (`ns.lps.ufrj.br`) for the LPS / Caloba computing cluster. It manages both the forward lookup zone (`lps.ufrj.br`) and reverse lookup zones (`147.164.146.in-addr.arpa`, `1.1.10.in-addr.arpa`).

Target Operating System: **Debian GNU/Linux 13 (Trixie)**

---

## Architecture and Features

- **Standardized Modular Architecture**: Follows the cluster standard (`config.env`, `Makefile`, `scripts/01` to `05`).
- **Modern BIND 9.18+ / 9.20+ Options**: ACL-based recursion restricted to trusted subnets, forwarders configured for resilience (`1.1.1.1`, `8.8.8.8`).
- **Automated Syntax Checking**: Integrates `named-checkconf` and `named-checkzone` into deployments to prevent downtime from malformed records.
- **Dedicated Management CLI (`domain-dns`)**:
  - Developed with **Python 3, Typer, and Rich**.
  - Supports `-h` and `--help` for all commands.
  - Automatically calculates and increments SOA serial numbers (`YYYYMMDDNN`).
  - Atomically manages forward `A` records and reverse `PTR` records.

---

## Directory Structure

```
domain/
├── config.env                       # Network parameters, IP, domain name, upstream forwarders
├── Makefile                         # Unified targets (make install, make test, make check, etc.)
├── README.md                        # Documentation and manual step-by-step installation guide
├── scripts/                         # Numbered installation steps
│   ├── 01_setup_network.sh          # Static IP, resolvconf, and kernel panic parameters
│   ├── 02_install_base.sh           # Base utilities, dnsutils, and Python dependencies
│   ├── 03_install_bind.sh           # BIND9 package installation and directory layout
│   ├── 04_configure_zones.sh        # Deployment and syntax validation of forward/reverse zones
│   └── 05_configure_security.sh     # UFW firewall (port 53 TCP/UDP) and domain-dns CLI setup
├── files/
│   ├── 00-main-message              # MOTD login banner for domain name server
│   ├── bind/                        # named.conf, named.conf.options, named.conf.local
│   ├── bind/zones/                  # Forward and reverse zone database files
│   └── tools/
│       └── domain-dns               # Management CLI installed to /usr/local/sbin/domain-dns
└── tests/
    └── test_in_docker.sh            # Automated verification in Debian 13 Docker
```

---

## Quick Installation

Clone this repository on the designated DNS server (`146.164.147.2`):

```bash
git clone https://github.com/lps-ufrj-br/domain.git
cd domain
```

### 1. Interactive Configuration

Review or adjust default parameters:

```bash
make configure-env
```

### 2. Full Automated Installation

Run the complete setup as root or with sudo:

```bash
sudo make install
```

---

## Manual Step-by-Step Installation

If you prefer to inspect and execute each step manually:

### Step 1: Network Configuration
Configures the static network interface, hostname (`ns.lps.ufrj.br`), and kernel panic recovery:
```bash
sudo bash scripts/01_setup_network.sh
```

### Step 2: Base System Utilities
Installs essential networking tools, Python 3, Typer, and Rich:
```bash
sudo bash scripts/02_install_base.sh
```

### Step 3: Install BIND9 Daemon
Installs BIND9 packages and deploys standard options:
```bash
sudo bash scripts/03_install_bind.sh
```

### Step 4: Configure Zones and Verify Syntax
Deploys zone files and verifies syntax integrity:
```bash
sudo bash scripts/04_configure_zones.sh
```

### Step 5: Security and CLI Tooling
Installs `/usr/local/sbin/domain-dns` and configures firewall rules:
```bash
sudo bash scripts/05_configure_security.sh
```

---

## Using the `domain-dns` Management CLI

The repository includes a dedicated management tool installed at `/usr/local/sbin/domain-dns`.

```
Usage: domain-dns [OPTIONS] COMMAND [ARGS]...

Options:
  -h, --help  Show this message and exit.

Commands:
  list    List all registered hosts and their corresponding IP addresses.
  check   Verify BIND9 configuration and zone file syntax.
  reload  Reload BIND9 daemon without restarting or dropping active connections.
  add     Add a new A record and corresponding PTR reverse record.
  remove  Remove a hostname from the forward zone and its corresponding reverse record.
```

### Examples:

1. **List all registered records or filter by query:**
   ```bash
   domain-dns list
   domain-dns list --filter worknode
   ```

2. **Add a new cluster node or workstation:**
   ```bash
   # Automatically adds A record to db.lps.ufrj.br and PTR record to db.147.164.146,
   # updates the SOA serial number, and reloads BIND:
   sudo domain-dns add worknode12 146.164.147.112
   ```

3. **Add a host with an alias (CNAME):**
   ```bash
   sudo domain-dns add gpu-master 146.164.147.50 --cname ai-server
   ```

4. **Remove a host:**
   ```bash
   sudo domain-dns remove old-node
   ```

5. **Validate all configurations and zones:**
   ```bash
   domain-dns check
   ```

6. **Reload BIND configuration:**
   ```bash
   sudo domain-dns reload
   ```

---

## Testing

To run the full end-to-end test suite inside a clean Debian 13 (Trixie) container:

```bash
make test
```
