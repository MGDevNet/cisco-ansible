# Cisco Home Lab — Ansible Automation (HOME LAB)

Ansible network automation for a Cisco home lab using **netmiko** as the SSH transport — required for IOS 15.x devices that only support legacy SSH algorithms.

## Lab Topology

```
Internet
    │
GL-iNet (WiFi client — condo WiFi)
    │ Ethernet
    │
[Gi0/0/0] ISR4331/R4331 [Gi0/0/1] ──── [Gi0/0] ISR1921/R1920 [Gi0/1 trunk]
  WAN/NAT                  10.0.0.0/30      Lab router                │
  OSPF DR                  OSPF link                            ┌──────┴──────┐
                                                           SW2960CX      SW2960L
                                                           10.0.50.2   10.0.50.3
                                                           (STP root)

Management network: VLAN 50 — 10.0.50.0/24
  10.0.50.1 — R1920  (Gi0/1.50)
  10.0.50.2 — SW2960CX (Vlan50 SVI)
  10.0.50.3 — SW2960L  (Vlan50 SVI)
  10.0.50.4 — R4331  (Gi0 — dedicated OOB mgmt port, VRF Mgmt-intf)
```

## Prerequisites

### Python packages
```bash
pip install -r requirements.txt
```

### Ansible collections
```bash
ansible-galaxy collection install -r requirements.yml
```

### WSL SSH config (required for IOS 15.x legacy SSH)
```bash
cat > ~/.ssh/config << 'SSHEOF'
Host 10.0.50.*
    KexAlgorithms +diffie-hellman-group14-sha1,diffie-hellman-group1-sha1,diffie-hellman-group-exchange-sha1
    HostKeyAlgorithms +ssh-rsa
    PubkeyAcceptedKeyTypes +ssh-rsa
    MACs +hmac-sha1,hmac-sha1-96
    PubkeyAuthentication no
    GSSAPIAuthentication no
    PreferredAuthentications keyboard-interactive,password
    StrictHostKeyChecking no
SSHEOF
chmod 600 ~/.ssh/config
```

## Quick Start

```bash
# Test connectivity to all devices
ansible-playbook playbooks/02_gather_facts.yml

# Backup all configs
ansible-playbook playbooks/01_backup_configs.yml

# Target a single device
ansible-playbook playbooks/02_gather_facts.yml --limit router-4331

# Full site deployment
ansible-playbook playbooks/00_site.yml
```

## Project Structure

```
cisco-ansible/
├── ansible.cfg                      # Ansible settings
├── requirements.yml                 # Galaxy collections
├── requirements.txt                 # Python pip packages
│
├── inventory/
│   └── hosts.yml                    # All devices + management IPs
│
├── group_vars/
│   ├── all/
│   │   ├── main.yml                 # Global vars
│   │   └── vault.yml                # Credentials (encrypt this!)
│   ├── switches.yml                 # Switch-specific vars
│   └── routers.yml                  # Router-specific vars
│
├── host_vars/
│   ├── router-1921.yml              # 1921 specific config
│   ├── router-4331.yml              # 4331 specific config
│   ├── sw-2960cx-01.yml             # 2960CX port layout
│   └── sw-2960l-01.yml              # 2960L port layout
│
├── scripts/
│   └── netmiko_run.py               # Universal SSH executor
│                                    # Modes: show | config | save
│
├── playbooks/
│   ├── 00_site.yml                  # Master — runs all playbooks
│   ├── 01_backup_configs.yml        # Backup all running configs
│   ├── 02_gather_facts.yml          # Show version/inventory/interfaces
│   ├── 03_configure_vlans.yml       # VLANs 11/50/1000 + STP
│   ├── 04_configure_interfaces.yml  # Port-channels, trunks, access ports
│   ├── 05_configure_router.yml      # 1921 — OSPF, DHCP, subinterfaces
│   ├── 06_harden_devices.yml        # Security baseline all devices
│   ├── 07_rolling_update.yml        # Ad-hoc config push (serial: 1)
│   ├── 09_check_connectivity.yml    # Health checks
│   ├── 10_cleanup_legacy.yml        # Decommission SW2960L Gi0/8
│   └── 11_configure_4331.yml        # 4331 — WAN, NAT, OSPF
│
└── backups/                         # Auto-created timestamped .cfg files
```

## Playbook Tags

```bash
ansible-playbook playbooks/00_site.yml --tags backup
ansible-playbook playbooks/00_site.yml --tags vlans
ansible-playbook playbooks/00_site.yml --tags interfaces
ansible-playbook playbooks/00_site.yml --tags router
ansible-playbook playbooks/00_site.yml --tags harden
ansible-playbook playbooks/00_site.yml --tags check
ansible-playbook playbooks/00_site.yml --tags router4331
```

## How netmiko_run.py works

Every playbook calls `scripts/netmiko_run.py` via Ansible's `script` module.
Pass commands via environment variables:

```yaml
- name: Example task
  script: ../scripts/netmiko_run.py
  args:
    executable: python3
  environment:
    DEVICE_HOST:   "{{ ansible_host }}"
    DEVICE_USER:   "netadmin"
    DEVICE_PASS:   "{{ device_pass }}"
    DEVICE_SECRET: "{{ device_secret }}"
    DEVICE_TYPE:   "cisco_ios"
    MODE:          "config"        # show | config | save
    COMMANDS: |
      interface GigabitEthernet0/0
       description WAN
       no shutdown
```

## CCNA Study — OSPF Lab

Both routers are configured with OSPF area 0:

```
R4331 (router-id 4.4.4.4) ←─ OSPF area 0 ─→ R1920 (router-id 1.1.1.1)
      Gi0/0/1: 10.0.0.1/30                    Gi0/0: 10.0.0.2/30
```

Verify neighbor adjacency:
```
R4331# show ip ospf neighbor
R1920# show ip ospf neighbor
```

## Credential Management

Credentials are currently stored as plaintext in `playbooks/` vars blocks for development. Before pushing to a shared/public repo:

```bash
# Move credentials to vault
ansible-vault encrypt group_vars/all/vault.yml

# Then update each playbook to use:
# device_pass: "{{ vault_device_password }}"
# device_secret: "{{ vault_enable_password }}"
# And add: --ask-vault-pass to all ansible-playbook commands
```
