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


def verified(job, links, seen, bundle, *, wired_only=False):
    """Match MACs to transport hints, then verify host key and on-device ID independently."""
    import intake
    confirmed, options = {}, {}
    for mac, kind in links.items():
        if wired_only and kind != "ethernet":
            continue
        for host in seen.get(mac, []):
            if (host == job["host"] or kind not in options
                    or (options[kind] != job["host"] and station.link_local(options[kind]) and not station.link_local(host))):
                options[kind] = host
    if not options:
        return None
    for kind, host in options.items():
        target = station.validate(dict(job, host=host))
        try:
            info = (station.run_remote(target, bundle, probe=True, wired=True) if wired_only else
                    station.run_remote(target, bundle, probe=True))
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


def customer_state(root, match):
    """A handoff can interrupt Wi-Fi. Only offer it over the paired Ethernet adapter."""
    import intake
    from release import VERSION
    job, info, transport, _ = match

    def blocked(detail):
        return dict(enabled=False, status='blocked', detail=detail, hotspot_test=None)

    if info.get('configured') is not False:
        return blocked('Existing or unknown machine configuration. Customer handoff is locked.')
    if info.get('server_process') is not False:
        return blocked('Viam Server is running or its status could not be verified.')
    if info.get('agent_state') != 'inactive':
        return blocked('Check the existing Viam service before preparing this computer.')
    staged = (info.get('has_viam') is True and info.get('staged_hotspot') is True
              and info.get('agent_version') == VERSION and info.get('customer_staged') is True)
    if info.get('has_viam') is not False and not staged:
        return blocked('An existing installation is protected. Only a matching customer handoff can be retried.')
    if staged and info.get('agent_enabled') is not True:
        return blocked('The staged agent is no longer enabled for the next boot.')
    if not staged and (info.get('customer_ready') or info.get('customer_staged')):
        return blocked('An earlier handoff needs review on the computer.')
    try:
        adapter = intake.validate(job, info)
    except (ValueError, TypeError, KeyError):
        return blocked('Verify the approved hardware, AP-capable Wi-Fi and NetworkManager 1.30+.')
    driver = adapter.get('driver')
    if not isinstance(driver, str) or driver in ('', '--') or '8852bu' in driver.lower():
        return blocked('This Wi-Fi driver is unverified for automatic hotspot tests.')
    python = str(info.get('python_version', ''))
    if not re.fullmatch(r'\d+\.\d+(?:\.\d+)?', python) or tuple(map(int, python.split('.')[:2])) < (3, 10):
        return blocked('The native hotspot installer requires Python 3.10 or later.')
    if info.get('hotspot_port_busy') is not False:
        return blocked('Viam needs TCP port 80 for its setup page. Existing services are preserved.')
    try:
        if staged and station.confirmed_customer(root, job):
            if info.get('customer_ready') is not True:
                return blocked('The next-boot confirmation is missing on the computer. Review before shipping.')
            return dict(enabled=False, status='customer-ready', hotspot_test='passed', serial=job['serial'],
                        detail='Hotspot test passed. Ready for customer setup on next boot.')
    except (ValueError, TypeError, KeyError, OSError, station.Rejected):
        return blocked('The private setup card or its receipt changed. Review the local records.')
    if transport not in ('Ethernet', 'Ethernet + Wi-Fi'):
        return blocked('Connect this paired computer directly by Ethernet to test the hotspot.')
    try:
        station.cable_interface(job['host'])
    except station.Rejected:
        return blocked('Verify a direct Ethernet connection and refresh.')
    return dict(enabled=True, status='pending', hotspot_test=None,
                detail='Test the private hotspot over Ethernet and leave setup for the customer.')


def describe(root, match):
    import intake
    job, info, transport, host = match
    actions = {}
    if info.get("configured") is not False:
        detail = "Machine configuration detected. Changes are locked."
        if info.get("agent_state") == "active":
            detail += " Viam Agent active."
        if info.get("server_process") is True:
            detail += " Viam Server process detected."
    else:
        if info.get("has_viam") is True:
            if (info.get("guarded") or info.get("agent_only")) and info.get("agent_state") == "inactive":
                detail = "Viam installed. Waiting for customer credentials. Existing Wi-Fi settings preserved."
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
    customer = customer_state(root, match)
    if customer['status'] == 'customer-ready':
        detail = customer['detail']
    return dict(id=job["device_id"], model=job["model"], label=job["model"] + " · " + role,
                interface=job["interface"], host=host, transport=transport, verified=True,
                customer=customer,
                detail=detail, configured=info.get('configured') is True, nodes=software(job, info, actions),
                actions=[dict(id=k, label=v) for k, v in actions.items()])


def find(root, bundle, selected=None, *, wired_only=False):
    paired = [(j, links) for j, links in records(root) if selected is None or selected == j["device_id"]]
    seen = neighbors()
    with ThreadPoolExecutor(max_workers=4) as pool:
        return [m for m in pool.map(lambda p: verified(*p, seen, bundle, wired_only=wired_only), paired) if m]


def dashboard(root, bundle):
    rows = [describe(root, match) for match in find(root, bundle)]
    return dict(devices=rows, note="" if rows else
                "Connect a paired robot by Ethernet or Wi-Fi. For a new computer, use Pair only or Connect by cable.")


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


def software(job, info, actions):
    """Compute eligibility on both display and send. No commands come from the browser."""
    from release import VERSION
    def node(key, label, status, detail, enabled=False, requires=()):
        return dict(id=key, label=label, status=status, detail=detail, enabled=enabled, requires=list(requires))
    locked = info.get('configured') is not False
    fresh = not locked and info.get('has_viam') is False and info.get('agent_state') == 'inactive'
    current = info.get('agent_version') == VERSION
    version = VERSION + ' installed' if current else ('Available' if fresh else 'Review')
    agent = node('agent', 'Viam Agent', version,
                 'Binary matches the approved release.' if current else
                 ('Stage ' + VERSION + '. Select hotspot now if needed.' if fresh else 'Existing setup preserved.'),
                 fresh)
    python = info.get('python_version', '')
    compatible = bool(isinstance(python, str) and re.fullmatch(r'\d+\.\d+(?:\.\d+)?', python)
                      and tuple(map(int, python.split('.')[:2])) >= (3, 10))
    ready = fresh and compatible and 'viam' in actions and info.get('hotspot_port_busy') is False
    if locked:
        hotspot = node('hotspot', 'Viam hotspot', 'Locked', 'Existing machine configuration preserved.')
    elif info.get('staged_hotspot'):
        hotspot = node('hotspot', 'Viam hotspot', 'Staged', 'Check the protected hotspot away from the factory network.')
    elif ready:
        hotspot = node('hotspot', 'Viam hotspot', 'Available', 'Includes Agent and a private setup card.', True, ['agent'])
    else:
        requirements = []
        if not compatible:
            requirements.append('Python 3.10+')
        nm = str(info.get('nm_version', ''))
        if not re.fullmatch(r'\d+\.\d+(?:\.\d+)?', nm) or tuple(map(int, nm.split('.')[:2])) < (1, 30):
            requirements.append('NetworkManager 1.30+')
        elif 'viam' not in actions:
            requirements.append('an eligible new installation')
        if info.get('hotspot_port_busy') is not False:
            requirements.append('free TCP port 80')
        hotspot = node('hotspot', 'Viam hotspot', 'Blocked',
                       'Needs ' + ', '.join(requirements) + '.' if requirements else 'Review existing setup.')
    allowed = not locked and job['user'] != 'root' and info.get('identity_source') in ('machine-id', 'jetson-serial')
    status = 'Available' if allowed else 'Locked'
    items = [agent, hotspot,
             node('report', 'Intake report', status, 'Save current hardware and software checks on the robot.', allowed),
             node('guide', 'Setup guide', status, 'Send setup instructions without any credentials.', allowed)]
    for key, label in actions.items():
        if key.startswith('tool-') and allowed:
            items.append(node(key, label.removeprefix('Install '), 'Available', 'Install the approved local binary.', True))
    return items


def send(console, fields, token):
    import deliverables
    from release import VERSION
    if (not isinstance(fields, dict) or set(fields) != {'id', 'nodes'}
            or not isinstance(fields['id'], str) or not re.fullmatch('[a-f0-9]{12}', fields['id'])):
        raise station.Rejected('Choose a verified computer.')
    selected = fields['nodes']
    if (not isinstance(selected, list) or not 1 <= len(selected) <= 20
            or not all(isinstance(key, str) for key in selected) or len(set(selected)) != len(selected)):
        raise station.Rejected('Select each item once.')
    if 'customer-handoff' in selected:
        if selected != ['customer-handoff']:
            raise station.Rejected('Run customer handoff separately from other transfers.')
        console.accounts.authorize(token)
        matches = find(console.root, console.online, fields['id'], wired_only=True)
        if len(matches) != 1:
            raise station.Rejected('Reconnect the paired computer by Ethernet and refresh.')
        state = customer_state(console.root, matches[0])
        if not state['enabled']:
            raise station.Rejected(state['detail'])
        target, info = matches[0][:2]
        if console.stage_bundle(target, token, customer_info=info) != 'customer-ready':
            raise station.Rejected('Customer handoff was not confirmed.')
        message = 'Hotspot test passed. Private setup card saved. The customer connects their own account.'
        return dict(status='customer-ready', hotspot_test='passed', serial=target['serial'], message=message,
                    results=[dict(id='customer-handoff', status='verified', message=message)])
    matches = find(console.root, console.online, fields['id'])
    if len(matches) != 1:
        raise station.Rejected('Computer unavailable. Reconnect and refresh.')
    target, info = matches[0][:2]
    choices = {n['id']:n for n in describe(console.root, matches[0])['nodes']}
    if any(not choices.get(key, {}).get('enabled') or
           not set(choices[key]['requires']).issubset(selected) for key in selected):
        raise station.Rejected('Selection changed or unavailable. Review the device before sending.')
    results = []
    console.accounts.authorize(token)
    def record(key, status, message):
        results.append(dict(id=key, status=status, message=message))
    rechecked = True
    if 'agent' in selected:
        # Agent and hotspot form a single install, with one receipt and one private card.
        hotspot = 'hotspot' in selected
        if hotspot:
            console.stage_bundle(target, token)
            record('agent', 'staged', 'Agent installed. Private card saved in Activity.')
            record('hotspot', 'staged', 'Test the hotspot away from the receiving network before shipment.')
        else:
            report = station.run_remote(target, console.offline, agent_only=True)
            if (report.get('device_id') != target['device_id'] or report.get('agent') != VERSION
                    or report.get('status') != 'agent-staged'):
                raise station.Rejected('Agent staging was not confirmed. Review this unit.')
            record('agent', 'staged', 'Agent installed. Existing networking preserved.')
        try:
            import intake
            previous = info
            info = station.run_remote(target, console.online, probe=True)
            intake.validate_hardware(target, info)
            if (info.get('configured') is not False or info.get('agent_version') != VERSION
                    or info.get('agent_state') != 'inactive' or info.get('has_viam') is not True
                    or info.get('identity_source') != previous.get('identity_source')
                    or info.get('arch') != previous.get('arch')
                    or info.get('staged_hotspot' if hotspot else 'agent_only') is not True):
                raise station.Rejected('Check this computer before sending more items.')
        except (station.Offline, station.Rejected, OSError, ValueError, KeyError, TypeError):
            rechecked = False
            for key in selected:
                if key not in ('agent', 'hotspot'):
                    record(key, 'skipped', 'Recheck the installed agent and computer before sending more items.')
    for key in selected:
        if any(r['id'] == key for r in results):
            continue
        console.accounts.authorize(token)
        try:
            job = dict(target, identity_source=info['identity_source'])
            if key in ('guide', 'report'):
                message = deliverables.send(job, info, key)
            else:
                message = catalog.install(console.root, job, info['arch'], key)
            record(key, 'verified', message)
        except (station.Offline, station.Rejected, OSError, KeyError, ValueError, TypeError):
            record(key, 'failed', 'Transfer could not be verified. Check the connection and file permissions.')
    issue = not rechecked or any(r['status'] in ('failed', 'skipped') for r in results)
    return dict(results=results, message='Review incomplete items.' if issue else
                ('Staging verified. Customer activation is separate.' if 'agent' in selected else 'Delivery verified.'))
