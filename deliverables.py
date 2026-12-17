"""Render credential-free setup documents from a small, explicit set of probe fields."""
import hashlib
import re

import station
from receive_g1 import MODEL_PRESETS, canonical_model, validate_profile
from release import VERSION

FILES = {"guide": "setup-guide.txt", "report": "intake-report.txt"}
MODELS = {row["model"] for row in MODEL_PRESETS}
INVALID = "Refresh the connected computer and select a current document."
FAILED = "Document transfer was not confirmed. Check the computer and destination."


def _model(job):
    # Never echo arbitrary labels, hardware strings or data supplied by the target.
    raw, profile = job.get("model"), job.get("profile")
    if not isinstance(raw, str):
        return "Development computer"
    if profile is not None:
        try:
            validate_profile(profile, raw)
        except ValueError:
            return "Development computer"
    model = canonical_model(raw)
    if model not in MODELS:
        return "Development computer"
    if profile is None:
        return model
    # The A2 label appears under both manufacturers. Keep the verified brand.
    brand = "AgiBot" if profile.startswith("agibot-") else "Unitree"
    return f"{brand} {model}"


def _version(value):
    if isinstance(value, str) and re.fullmatch(r"v?[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}", value):
        return value.removeprefix("v")
    return "unknown"


def _flag(value):
    return "yes" if value is True else "no" if value is False else "unknown"


def _meets_minimum(value, minimum):
    version = _version(value)
    if version == "unknown":
        return None
    return tuple(map(int, version.split(".")[:2])) >= minimum


def _handoff(info):
    """A staged service alone proves neither a working hotspot nor customer enrollment."""
    if info.get("configured") is not False:
        return "hold", "Confirm ownership. Preserve any existing machine configuration."
    if info.get("has_viam") is False:
        return "hold", "Viam setup has not been staged. Request a fresh guide after installation."
    if info.get("has_viam") is not True or info.get("agent_version") != VERSION:
        return "hold", "Have the receiving team verify the installed Viam Agent."
    if info.get("agent_state") != "inactive":
        return "hold", "Have the receiving team check the Viam service before enrollment."
    modes = [info.get(key) for key in ("guarded", "agent_only", "staged_hotspot")]
    if not all(type(flag) is bool for flag in modes) or sum(modes) != 1:
        return "hold", "The setup method is unclear. Ask the receiving team to check the installation."
    if modes[0] or modes[1]:
        return "network", "Use the existing network. The agent waits for machine credentials."
    if info.get("customer_staged") is True and info.get("customer_ready") is not True:
        return "hold", "The customer hotspot test is incomplete. Have the receiving team verify the handoff."
    if (not _meets_minimum(info.get("nm_version"), (1, 30))
            or not _meets_minimum(info.get("python_version"), (3, 10))
            or info.get("hotspot_port_busy") is not False):
        return "hold", "Hotspot compatibility needs review. Leave vendor services in place."
    return "card", "Use the private setup card. Verify the hotspot separately on the next eligible boot."


def _guide(model, info):
    header = f"{model} — Viam setup\n\nKeep the robot parked. "
    route, summary = _handoff(info)
    if route == "hold":
        return header + "Pause setup before entering any credentials.\n" + summary + "\n"
    if route == "network":
        steps = """
Use the existing network
The agent waits for your machine credentials. No Viam setup hotspot or QR card is needed.

1. Connect the approved computer to the internet through its usual vendor network settings.
   Leave the vendor’s network and update services in place.
2. At https://app.viam.com/ create a new, empty machine in your own organization and location.
3. On a device you control, obtain that machine’s private viam.json file.
   See “Download the machine’s credentials file” at https://docs.viam.com/set-up-a-machine/with-cli/.
4. Have your authorized administrator confirm that the computer is unclaimed and Viam network
   management is disabled. Install the file at /etc/viam.json as root with mode 0600.
   Never replace an existing configuration. Then start the installed viam-agent service once.
   Copying the file alone does not start the service.
"""
        if info.get("agent_only") is True:
            steps = steps[:steps.index("3. On a device")] + """
3. On the approved computer, open a terminal. Find the 12-character device ID in your intake report.
   Replace YOUR_ID in the following command with that ID.
   sudo /usr/bin/python3 -I /var/lib/robostore-viam/claim_local.py --device-id YOUR_ID
4. Once prompted, copy Machine cloud credentials from the part status menu in Viam.
   Paste them at the hidden prompt and finish with a blank line. Clear the clipboard.
   The helper writes /etc/viam.json as root with mode 0600 and starts the agent.
   If setup stops, preserve existing files. Never send credentials to staff.
"""
    else:
        steps = """
Use the private setup card
The QR code joins the setup network. Keep the matching card with your robot.

1. While online, create a new, empty machine at https://app.viam.com/.
   On the same phone or laptop, copy Machine cloud credentials from the part status menu.
2. At the next startup away from the receiving network, allow a few minutes for the hotspot.
   Scan the card and check the network name. Stay connected if you see “No internet”.
3. Open http://viam.setup/ if the page does not appear. Choose your Wi-Fi if prompted.
   Paste the machine credentials into Device Config when shown and choose Save.
   Never enter your Viam account password on this page. Reconnect to your usual Wi-Fi.
   If the hotspot returns, rejoin it and check your Wi-Fi details.
"""
    return header + "Use your own Viam account.\n" + steps + """
Allow a few minutes for the server download. Check Machines in Viam for Live.
If the machine stays offline, contact support. Never send anyone your credentials.
"""


def _report(model, info):
    python = _version(info.get("python_version"))
    nm = _version(info.get("nm_version"))
    agent = info.get("agent_version")
    verified = f"{VERSION} (official SHA-256 matched)" if agent == VERSION else "official SHA-256 match unconfirmed"
    state = info.get("agent_state")
    if state not in ("active", "inactive", "failed", "activating", "deactivating", "reloading"):
        state = "unknown"
    route, summary = _handoff(info)
    lines = [f"{model} — Intake report", f"Device ID (hash)  {info['device_id']}",
             "", ("Review required. " if route == "hold" else "") + summary, "",
             f"Python  {python}", f"NetworkManager  {nm}", f"Viam Agent  {verified}",
             f"Agent service  {state}"]
    # Both installation types wait for credentials. The legacy guard is a distinct drop-in.
    guarded, only = info.get("guarded"), info.get("agent_only")
    guard = True if guarded is True or only is True else False if guarded is False and only is False else None
    lines.append(f"Credential startup guard  {_flag(guard)}")
    for key, label in (("guarded", "Legacy PC2 guard"), ("agent_only", "Agent only"),
                       ("staged_hotspot", "Hotspot staged"), ("configured", "Machine configuration present"),
                       ("hotspot_port_busy", "Hotspot port busy")):
        lines.append(f"{label}  {_flag(info.get(key))}")
    levels = {True: "meets minimum", False: "below minimum", None: "unknown"}
    lines += ["", "Native hotspot checks",
              "Python 3.10 or later for installer  " + levels[_meets_minimum(python, (3, 10))],
              "NetworkManager 1.30 or later  " + levels[_meets_minimum(nm, (1, 30))]]
    if info.get("hotspot_port_busy") is True:
        lines.append("TCP port 80 is occupied or its availability could not be verified. Preserve existing services.")
    lines.append("Snapshot only. Verify enrollment, connectivity and vendor services separately.")
    return "\n".join(lines) + "\n"


def send(job, info, selected):
    """Send one deterministic document after a fresh identity check."""
    if (not isinstance(selected, str) or selected not in FILES
            or not isinstance(job, dict) or not isinstance(info, dict)
            or job.get("identity_source") not in ("machine-id", "jetson-serial")
            or job["identity_source"] != info.get("identity_source")
            or not isinstance(job.get("device_id"), str)
            or not re.fullmatch(r"[0-9a-f]{12}", job["device_id"])
            or job["device_id"] != info.get("device_id")):
        raise station.Rejected(INVALID)
    basename = FILES[selected]
    render = _guide if selected == "guide" else _report
    data = render(_model(job), info).encode("utf-8")
    if not 0 < len(data) <= 32768:
        raise station.Rejected(INVALID)
    digest = hashlib.sha256(data).hexdigest()
    try:
        result = station.send_document(job, data, basename, digest)
    except (station.Offline, OSError, ValueError, TypeError, KeyError):
        raise station.Rejected(FAILED) from None
    if result not in ("installed", "already-installed"):
        raise station.Rejected(FAILED)
    status = "Saved" if result == "installed" else "Already saved"
    if selected == "guide" and _handoff(info)[0] == "hold":
        status = "Setup on hold. " + status
    return f"{status} at ~/RoboStore/{digest[:12]}/{basename}"
