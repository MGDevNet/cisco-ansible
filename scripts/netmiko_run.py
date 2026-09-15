#!/usr/bin/env python3
# =============================================================
#  netmiko_run.py — Universal Cisco IOS executor
#  Called by all Ansible playbooks via the script module.
#
#  Environment variables:
#    DEVICE_HOST    — device IP
#    DEVICE_USER    — SSH username
#    DEVICE_PASS    — SSH password
#    DEVICE_SECRET  — enable secret
#    DEVICE_TYPE    — netmiko device type (cisco_ios)
#    MODE           — "show" | "config" | "save"
#    COMMANDS       — newline-separated commands to run
#    OUTPUT_FILE    — (optional) file path to write output to
# =============================================================
import os, sys
from netmiko import ConnectHandler
from netmiko.exceptions import NetmikoAuthenticationException, NetmikoTimeoutException

def get_env(key, required=True):
    val = os.environ.get(key, "").strip()
    if required and not val:
        print(f"ERROR: missing required env var {key}", file=sys.stderr)
        sys.exit(1)
    return val

device = {
    "device_type": get_env("DEVICE_TYPE"),
    "host":        get_env("DEVICE_HOST"),
    "username":    get_env("DEVICE_USER"),
    "password":    get_env("DEVICE_PASS"),
    "secret":      get_env("DEVICE_SECRET"),
    "timeout":     30,
}

mode        = get_env("MODE")
commands    = [c for c in get_env("COMMANDS").split("\n") if c.strip()]
output_file = get_env("OUTPUT_FILE", required=False)

try:
    conn = ConnectHandler(**device)
    conn.enable()
    output = ""

    if mode == "show":
        for cmd in commands:
            result = conn.send_command(cmd.strip(), read_timeout=30)
            output += f"\n! ===== {cmd.strip()} =====\n{result}\n"

    elif mode == "config":
        result = conn.send_config_set(commands)
        output = result
        conn.save_config()
        output += "\n! Configuration saved to NVRAM."

    elif mode == "save":
        conn.save_config()
        output = "! write memory OK"

    else:
        print(f"ERROR: unknown MODE '{mode}'. Use: show | config | save", file=sys.stderr)
        conn.disconnect()
        sys.exit(1)

    conn.disconnect()

    if output_file:
        os.makedirs(os.path.dirname(output_file), exist_ok=True)
        with open(output_file, "w") as f:
            f.write(output)
        print(f"OK: {len(output)} bytes written to {output_file}")
    else:
        print(output)

    sys.exit(0)

except NetmikoAuthenticationException as e:
    print(f"AUTH ERROR on {device['host']}: {e}", file=sys.stderr)
    sys.exit(1)
except NetmikoTimeoutException as e:
    print(f"TIMEOUT on {device['host']}: {e}", file=sys.stderr)
    sys.exit(1)
except Exception as e:
    print(f"ERROR on {device['host']}: {e}", file=sys.stderr)
    sys.exit(1)
