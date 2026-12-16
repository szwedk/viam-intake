#!/bin/bash
# Run locally on an authorized H2 Plus PC2, including via a supervised DWService session.
set -euo pipefail
cd "$(dirname "$0")"
if [[ $EUID -ne 0 ]]; then echo 'Run with sudo on the H2 Plus PC2.' >&2; exit 1; fi
kit=RoboStore-Viam-offline.pyz
if [[ ! -f "$kit" ]]; then kit=RoboStore-Viam.pyz; fi
sha256sum --check "$kit.sha256"
probe=$(python3 -I "$kit" probe)
echo "$probe" | python3 -I -m json.tool
read -r device iface < <(python3 -I -c '
import json,sys
info=json.load(sys.stdin)
eligible=[w["interface"] for w in info["wifi"] if w["ap"] and w["state"] in ("connected","disconnected")]
if len(eligible)!=1 or info["hostname"].lower().split(".")[0]!="unitree-h2-pc2" or "i7-" not in info["cpu"].lower():
    sys.exit("Expected the H2 Plus i7 PC2 with exactly one eligible Wi-Fi adapter. Review the probe before continuing.")
print(info["device_id"], eligible[0])' <<<"$probe")
read -r -p "Verified H2 Plus PC2 and approved Wi-Fi adapter $iface? Scan the unit serial to stage, or Enter to cancel: " serial
[[ -n "$serial" ]] || exit 0
exec python3 -I "$kit" install --profile h2-plus-pc2 --model 'H2 Plus' --serial "$serial" --interface "$iface" --device-id "$device"
