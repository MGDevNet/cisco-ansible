# Cisco Home Lab — Ansible Automation

Ansible-based network automation for a Cisco home lab consisting of:
- **2× Catalyst 2960CX** access switches
- **1× Catalyst 2960L** access switch  
- **1× Cisco 1921 ISR** router  
*(placeholder for 4th switch in `inventory/hosts.yml`)*

---

## Prerequisites

| Requirement | Version |
|---|---|
| Python | ≥ 3.9 |
| Ansible | ≥ 2.14 |
| cisco.ios collection | ≥ 6.0.0 |

### 1. Install Ansible

```bash
pip install ansible
```

### 2. Install required collections

```bash
ansible-galaxy collection install -r requirements.yml
```

### 3. Enable SSH on each Cisco device

Run these commands on every device via console before first use:

```
conf t
 hostname <device-name>
 ip domain-name homelab.local
 crypto key generate rsa modulus 2048
 ip ssh version 2
 username admin privilege 15 secret <your-password>
 enable secret <your-enable-password>
 line vty 0 4
  transport input ssh
  login local
end
write memory
```

---

## Quick Start

### Step 1 — Update IPs in inventory

Edit `inventory/hosts.yml` and set `ansible_host` to each device's real IP.

### Step 2 — Set credentials

Edit `group_vars/all/vault.yml` with your passwords, then encrypt it:

```bash
ansible-vault encrypt group_vars/all/vault.yml
```

You'll be prompted for a vault password. Store it somewhere safe (e.g., a password manager).

### Step 3 — Test connectivity

```bash
ansible all -m ping --ask-vault-pass
```

### Step 4 — Run your first playbook

```bash
# Backup all configs
ansible-playbook playbooks/01_backup_configs.yml --ask-vault-pass

# Show device facts
ansible-playbook playbooks/02_gather_facts.yml --ask-vault-pass

# Full site deployment
ansible-playbook playbooks/00_site.yml --ask-vault-pass
```

---

## Project Structure

```
cisco-ansible/
├── ansible.cfg                     # Ansible settings
├── requirements.yml                # Galaxy collections
├── README.md
│
├── inventory/
│   └── hosts.yml                   # Device inventory (IPs, groups)
│
├── group_vars/
│   ├── all/
│   │   ├── main.yml                # Vars for every device
│   │   └── vault.yml               # Encrypted credentials ← ENCRYPT THIS
│   ├── switches.yml                # VLAN list, STP settings
│   └── routers.yml                 # Router-specific vars
│
├── host_vars/
│   ├── sw-2960cx-01.yml            # Per-port config for 2960CX #1
│   ├── sw-2960cx-02.yml            # Per-port config for 2960CX #2
│   ├── sw-2960l-01.yml             # Per-port config for 2960L
│   └── router-1921.yml             # Interface & route config for 1921
│
├── playbooks/
│   ├── 00_site.yml                 # Master — imports all playbooks
│   ├── 01_backup_configs.yml       # Backup running-config from all devices
│   ├── 02_gather_facts.yml         # Display model, IOS version, uptime
│   ├── 03_configure_vlans.yml      # Provision VLANs + STP on switches
│   ├── 04_configure_interfaces.yml # Access/trunk port config on switches
│   ├── 05_configure_router.yml     # Interface, DNS, static routes on 1921
│   ├── 06_harden_devices.yml       # Security baseline (NTP, SSH-only, banner)
│   ├── 07_rolling_update.yml       # Push ad-hoc config change (one at a time)
│   ├── 08_configure_mgmt_svi.yml   # Management VLAN SVI on switches
│   └── 09_check_connectivity.yml   # Health/connectivity checks
│
└── backups/                        # Auto-created; timestamped .cfg files
```

---

## Common Commands

```bash
# Run against a single device
ansible-playbook playbooks/03_configure_vlans.yml --limit sw-2960cx-01 --ask-vault-pass

# Dry-run (check mode — no changes applied)
ansible-playbook playbooks/06_harden_devices.yml --check --ask-vault-pass

# Run only tasks with a specific tag
ansible-playbook playbooks/00_site.yml --tags backup --ask-vault-pass

# Push an ad-hoc config line to all switches
ansible-playbook playbooks/07_rolling_update.yml \
  -e "target_hosts=switches" \
  -e "config_lines='ntp server 216.239.35.0'" \
  --ask-vault-pass

# Show inventory
ansible-inventory --list --yaml

# Test reachability without a playbook
ansible all -m cisco.ios.ios_command -a "commands='show version'" --ask-vault-pass
```

---

## Adding the 4th Switch

1. Uncomment the placeholder block in `inventory/hosts.yml`
2. Create `host_vars/<hostname>.yml` using an existing host_vars file as a template
3. Run: `ansible-playbook playbooks/00_site.yml --limit <new-hostname> --ask-vault-pass`

---

## Vault Cheatsheet

```bash
# Encrypt the vault file (first time)
ansible-vault encrypt group_vars/all/vault.yml

# Edit credentials later
ansible-vault edit group_vars/all/vault.yml

# Store vault password in a file (avoid typing it every run)
echo "myvaultpassword" > ~/.vault_pass
chmod 600 ~/.vault_pass
# Then use: --vault-password-file ~/.vault_pass  instead of --ask-vault-pass
```

---

## VLAN Reference

| VLAN | Name | Purpose |
|---|---|---|
| 10 | MGMT | Device management SVIs |
| 20 | SERVERS | Lab servers |
| 30 | WORKSTATIONS | End-user devices |
| 40 | WIRELESS | Access points |
| 99 | NATIVE_UNUSED | Native VLAN on trunks (unused) |

Modify the VLAN list in `group_vars/switches.yml`.
