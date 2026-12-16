"""Recognize explicitly paired development computers from local Ethernet and Wi-Fi neighbors."""
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import re
import subprocess
import sys

import catalog
import station

MAC = r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}"


def neighbors():
    """Read the OS neighbor cache. Do not send discovery traffic or try arbitrary hosts."""
    def output(*args):
        try:
            return subprocess.run(args, text=True, capture_output=True, timeout=3, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
    rows = []
    if sys.platform == "darwin":
        rows.extend(re.findall(r"\(([\d.]+)\) at ([0-9a-f:]+) on (en\d+)", output("/usr/sbin/arp", "-an")))
        rows.extend(re.findall(r"(?m)^(fe80:[0-9a-f:]+%en\d+)\s+([0-9a-f:]+)\s+(en\d+)\s+(?!permanent)",
                               output("/usr/sbin/ndp", "-an")))
    elif sys.platform == "linux":
        for ip, dev, mac in re.findall(r"(?m)^([a-f0-9.:]+) dev (\w+) lladdr ([a-f0-9:]+) (?!FAILED)",
                                      output("ip", "neigh", "show")):
            rows.append((ip + "%" + dev if ip.startswith("fe80:") else ip, mac, dev))
    result = {}
    for host, raw, dev in rows:
        mac = ":".join(octet.zfill(2) for octet in raw.split(":"))
        if not re.fullmatch(MAC, mac):
            continue
        if not station.link_local(host):
            try:
                ip = ipaddress.IPv4Address(host)
            except ValueError:
                continue
            if not ip.is_private or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
                continue
        result.setdefault(mac, []).append(host)
    return result


def remember(root, job, info):
    import intake
    station.validate(job)
    intake.validate_hardware(job, info)
    if info.get("configured") is not False:
        raise station.Rejected("Customer configuration present or unknown. Pairing stopped.")
    links = {l["mac"]: l["kind"] for l in info.get("links", [])
             if l.get("kind") in ("ethernet", "wifi") and re.fullmatch(MAC, l.get("mac", ""))}
    if not links or len(links) > 16:
        raise station.Rejected("Unable to identify this computer’s network adapters.")
    folder = root / "paired"
    folder.mkdir(mode=0o700, exist_ok=True)
    station.private(folder, directory=True)
    path = folder / (job["device_id"] + ".json")
    if path.exists():
        station.private(path)
        old = json.loads(path.read_bytes())["job"]
        if any(old[k] != job[k] for k in ("model", "profile", "device_id", "host_key", "identity", "user")):
            raise station.Rejected("This computer already has a different pairing. Review the local record.")
        return
    station.publish(path, json.dumps(dict(job=job, links=links)) + "\n")


def records(root):
    folder = root / "paired"
    if not folder.exists():
        return
    station.private(folder, directory=True)
    for path in sorted(folder.glob("*.json")):
        station.private(path)
        if path.stat().st_size > 16384:
            raise station.Rejected("Review oversized pairing records on this station.")
        record = json.loads(path.read_bytes())
        job = station.validate(record["job"])
        if path.stem != job["device_id"]:
            raise station.Rejected("Pairing ID mismatch. Review local pairings.")
        yield job, record["links"]


def verified(job, links, seen, bundle):
    """Match MACs to transport hints, then verify host key and on-device ID independently."""
    import intake
    confirmed, options = {}, {}
    for mac, kind in links.items():
        for host in seen.get(mac, []):
            if (host == job["host"] or kind not in options
                    or (options[kind] != job["host"] and station.link_local(options[kind]) and not station.link_local(host))):
                options[kind] = host
    if not options:
        return None
    for kind, host in options.items():
        target = station.validate(dict(job, host=host))
        try:
            info = station.run_remote(target, bundle, probe=True)
            intake.validate_hardware(target, info)
            if not any(links.get(l["mac"]) == l["kind"] == kind and host in seen.get(l["mac"], [])
                       for l in info.get("links", [])):
                continue
            confirmed[kind] = target, info
        except (station.Offline, station.Rejected, OSError, ValueError, KeyError, TypeError):
            continue
    if not confirmed:
        return None
    target, info = confirmed.get("ethernet") or confirmed["wifi"]
    for _, snapshot in confirmed.values():
        if any(snapshot.get(field) != info.get(field) for field in
               ("device_id", "configured", "has_viam", "arch", "identity_source")):
            return None  # Configuration changed while observing two routes. Retry next refresh.
    names = {"ethernet": "Ethernet", "wifi": "Wi-Fi"}
    transport = " + ".join(names[k] for k in names if k in confirmed)
    display = (confirmed.get("wifi") or confirmed["ethernet"])[0]["host"]
    return target, info, transport, display


def describe(root, match):
    import intake
    job, info, transport, host = match
    actions = {}
    if info.get("configured") is not False:
        detail = "Customer configuration detected. Changes are locked."
    else:
        if info.get("has_viam") is True:
            if info.get("guarded") and info.get("agent_state") == "inactive":
                detail = "Viam installed. Waiting for customer credentials. Unitree manages Wi-Fi."
            else:
                detail = "Existing Viam installation. Check the local service before making changes."
        else:
            detail = "Ready for intake."
            try:
                intake.validate(job, info)
                if info.get("has_viam") is False:
                    actions["viam"] = "Install Viam + hotspot"
            except ValueError as error:
                detail = str(error)
        if re.fullmatch(r"\d+\.\d+(?:\.\d+)?", info.get("nm_version", "")) and tuple(
                map(int, info["nm_version"].split(".")[:2])) < (1, 30):
            detail += " Native hotspot unavailable on NetworkManager " + info["nm_version"] + "."
        if job["user"] != "root" and info.get("identity_source") in ("machine-id", "jetson-serial"):
            actions.update(catalog.available(root, info["arch"]))
    actions["check"] = "Run intake check"
    role = "PC2" if info.get("pc2_ethernet") or job["profile"] == "h2-plus-pc2" else "Linux"
    return dict(id=job["device_id"], model=job["model"], label=job["model"] + " · " + role,
                interface=job["interface"], host=host, transport=transport, verified=True,
                detail=detail, actions=[dict(id=k, label=v) for k, v in actions.items()])


def find(root, bundle, selected=None):
    paired = [(j, links) for j, links in records(root) if selected is None or selected == j["device_id"]]
    seen = neighbors()
    with ThreadPoolExecutor(max_workers=4) as pool:
        return [m for m in pool.map(lambda p: verified(*p, seen, bundle), paired) if m]


def dashboard(root, bundle):
    rows = [describe(root, match) for match in find(root, bundle)]
    return dict(devices=rows, note="" if rows else
                "Connect a paired robot by Ethernet or Wi-Fi. For a new computer, use Pair only or Receive by cable.")


def act(console, fields, token):
    if set(fields) != {"id", "action"} or not re.fullmatch(r"[0-9a-f]{12}", fields["id"]):
        raise station.Rejected("Choose a connected robot.")
    matches = find(console.root, console.online, fields["id"])
    if len(matches) != 1:
        raise station.Rejected("Computer no longer verified. Reconnect and refresh.")
    current = describe(console.root, matches[0])
    action = fields["action"]
    if action not in {item["id"] for item in current["actions"]}:
        raise station.Rejected("This action is unavailable. Refresh the connected computer.")
    job, info = matches[0][:2]
    with console.accounts.lock:
        console.accounts.authorize(token)
        if action == "check":
            hardware = "Orin NX" if info.get("pc2_ethernet") else info["arch"]
            radio = next((w for w in info["wifi"] if w.get("interface") == job["interface"]), {})
            status = "Wi-Fi connected" if radio.get("state") == "connected" else "Check Wi-Fi"
            message = (f"{current['label']} · {hardware} · ID {job['device_id'].upper()} · "
                       f"{current['transport']} verified · {status} · Python {info.get('python_version', '?')} · "
                       f"Viam service {info.get('agent_state', 'unknown')}. {current['detail']}")
        elif action == "viam":
            console.import_jobs({"jobs": [job]}, token)
            message = "Queued Viam and hotspot setup for " + job["serial"] + "."
        else:
            message = catalog.install(console.root, dict(job, identity_source=info["identity_source"]),
                                      info["arch"], action)
    return {"message": message}
