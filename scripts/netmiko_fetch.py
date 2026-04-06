#!/usr/bin/env python3
import os, sys
from netmiko import ConnectHandler

device = {
    "device_type": os.environ["DEVICE_TYPE"],
    "host":        os.environ["DEVICE_HOST"],
    "username":    os.environ["DEVICE_USER"],
    "password":    os.environ["DEVICE_PASS"],
    "secret":      os.environ["DEVICE_SECRET"],
}

try:
    conn = ConnectHandler(**device)
    conn.enable()
    output = conn.send_command("show running-config")
    conn.disconnect()

    out_file = os.environ["OUTPUT_FILE"]
    os.makedirs(os.path.dirname(out_file), exist_ok=True)
    with open(out_file, "w") as f:
        f.write(output)

    print(f"OK: wrote {len(output)} bytes to {out_file}")
    sys.exit(0)

except Exception as e:
    print(f"ERROR: {e}", file=sys.stderr)
    sys.exit(1)
