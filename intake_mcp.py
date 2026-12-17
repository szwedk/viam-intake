"""Read-only local intake tools over MCP stdio. No SSH or approval file reads."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
import sys

from receive_g1 import MODEL_PRESETS, validate_profile
from station import PROFILES, SERIAL

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
META = "io.modelcontextprotocol/"
INFO = {"name": "robostore-intake", "version": "1.5.0"}
CAPABILITIES = {"tools": {"listChanged": False}}
LIMIT = 65536
FOLDERS = {"inbox": ".json", "held": ".json", "done": ".json", "cards": ".html"}

INTAKE_PROFILES = {
    "presets": MODEL_PRESETS,
    "roles": {
        "unitree-dev": "Authorized Unitree development computer. For G1 EDU or G1-D verify the Orin NX PC2.",
        "h2-plus-pc2": "H2 Plus Intel i7 development PC2 only.",
        "agibot-dev": "Authorized AgiBot development computer with permission for a native Linux install.",
        "unitree-companion": "Separate approved Linux companion for a Unitree robot.",
        "agibot-companion": "Separate approved Linux companion for an AgiBot robot.",
    },
    "other_models": "Use a separately qualified Linux companion when the product family is unknown.",
    "checks": [
        "Park the robot. Match the physical label and the computer’s role. Never install on a motion controller.",
        "Use a trusted SSH key and direct Ethernet for the customer hotspot test.",
        "Confirm unclaimed 64-bit Linux, Python 3.10+, systemd, dnsmasq and NetworkManager 1.30+.",
        "Verify the Wi-Fi adapter supports access point mode and TCP port 80 is free.",
        "Keep the setup card private. The customer links their own Viam account.",
    ],
    "scope": "Model and role guidance only. No hardware was contacted or qualified.",
}

G1 = {
    "G1-D": "For onboard setup verify the Orin NX development PC2, Jetson serial and wired PC2 address. "
            "Hold incompatible legacy images. A separate approved Linux companion uses unitree-companion.",
    "G1 EDU": "Verify the authorized ARM64 Jetson Orin NX PC2, its local wired address and a dedicated AP-capable Wi-Fi "
              "adapter. Use profile unitree-dev and model G1 EDU. From the verified unzipped "
              "release on that Linux computer, an operator can run sudo /usr/bin/python3 -I receive_g1.py.",
    "G1": "For the base model use a separate approved Linux companion with profile unitree-companion.",
    "checks": [
        "Park the robot. Match the physical serial and computer independently. Never use the motion controller.",
        "Confirm 64-bit Linux, Python 3.10+, systemd, NetworkManager 1.30+, dnsmasq and AP support.",
        "Stop if Viam already exists or the computer role is unclear. Keep vendor networks and access intact.",
        "For station intake, verify the SSH host key independently and approve the unit in the receiving app.",
    ],
    "scope": "This is operator guidance. No hardware was contacted or qualified.",
}
NEXT = {
    "unknown": "No matching record. Verify the unit and its approved computer before local approval.",
    "pending": "An inbox record exists. Check the station locally and avoid a second approval.",
    "held": "Inspect the hold locally. Check the device and host identity before any retry.",
    "staged": "A staging receipt exists. Match the private card to the box and print it locally.",
    "receipt_only": "A receipt exists without a local card. Check prior packing or controlled recovery.",
    "review": "Records conflict or a card has no receipt. Reconcile locally before proceeding.",
    "unavailable": "Check station initialization, ownership and permissions locally. No status inferred.",
}
FIELDS = {
    "serial": {"type": "string", "pattern": f"^{SERIAL}$"},
    "model": {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9 ._+-]{0,39}$"},
    "profile": {"type": "string", "enum": list(PROFILES)},
    "interface": {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,14}$"},
    "device_id": {"type": "string", "pattern": r"^[0-9a-f]{12}$",
                  "description": "12-character ID from an authorized probe, never the raw machine ID."},
}


def tool(name, description, fields=()):
    return {
        "name": name, "description": description,
        "inputSchema": {"type": "object", "properties": {k: FIELDS[k] for k in fields},
                        "required": list(fields), "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
    }


TOOLS = {item["name"]: item for item in (
    tool("station_status", "Count private local queue records. Does not check the worker or contact robots."),
    tool("serial_status", "Check local queue and card presence for one unit ID.", ("serial",)),
    tool("intake_profiles", "List Unitree and AgiBot model presets, eligible computer roles and intake checks."),
    tool("g1_intake", "Explain G1 EDU, G1-D and base G1 computer requirements."),
    tool("validate_manifest", "Check the five non-secret install fields and local duplicates. "
         "Never send a host, key, path, or password. No approval or network access.", FIELDS),
    tool("operator_handoff", "Prepare the next operator steps for one unit without exposing its card.",
         ("serial",)),
)}


@contextmanager
def private_dir(name, parent=None):
    """Anchor every lookup in a checked directory, without following links."""
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        check_private(os.fstat(fd), stat.S_ISDIR)
        yield fd
    finally:
        os.close(fd)


def check_private(info, kind):
    if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError


def snapshot(root, serial=None):
    """Count directory entries only. Even a malicious job cannot choose a path to open."""
    counts = dict.fromkeys(FOLDERS, 0)
    with private_dir(root) as base:
        for folder, suffix in FOLDERS.items():
            with private_dir(folder, base) as directory, os.scandir(directory) as entries:
                for entry in entries:
                    if not entry.name.endswith(suffix):
                        continue
                    unit = entry.name[:-len(suffix)]
                    if serial is not None and unit.casefold() != serial.casefold():
                        continue
                    check_private(entry.stat(follow_symlinks=False), stat.S_ISREG)
                    counts[folder] += 1
    return counts


def lookup(root, serial):
    matches = snapshot(root, serial)
    state = {
        (): "unknown", ("inbox",): "pending", ("held",): "held",
        ("done", "cards"): "staged", ("done",): "receipt_only",
    }.get(tuple(k for k, n in matches.items() if n), "review")
    if any(n > 1 for n in matches.values()):
        state = "review"
    return {"state": state, "card_present": bool(matches["cards"]), "next_step": NEXT[state]}


def profile_issue(args):
    """Translate the shared installer policy for the dashboard and read-only MCP."""
    try:
        validate_profile(args["profile"], args["model"])
    except ValueError as issue:
        return str(issue)
    return None


def content(data, error=False):
    return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=True)}],
            "structuredContent": data, "isError": error}


def call(root, name, args):
    schema = TOOLS[name]["inputSchema"]["properties"]
    if not isinstance(args, dict) or args.keys() != schema.keys():
        return content({"error": "Use exactly the documented fields. Send no credentials or paths."}, True)
    for field, rule in schema.items():
        value = args[field]
        if (not isinstance(value, str) or
                ("pattern" in rule and not re.fullmatch(rule["pattern"], value)) or
                ("enum" in rule and value not in rule["enum"])):
            return content({"error": "Invalid field format.", "field": field}, True)
    if name == "intake_profiles":
        return content(INTAKE_PROFILES)
    if name == "g1_intake":
        return content(G1)
    if name == "validate_manifest":
        issue = profile_issue(args)
        if issue:
            return content({"valid": False, "reason": issue}, True)
    try:
        if name == "station_status":
            return content({"counts": snapshot(root), "scope": "Queue metadata only. Worker and hardware unverified."})
        data = lookup(root, args["serial"])
    except OSError:
        return content({"state": "unavailable", "next_step": NEXT["unavailable"]}, True)
    if name == "validate_manifest":
        data.update(valid=data["state"] == "unknown", scope="Field formats, profile rules and local records only.")
        if data["valid"]:
            data["next_step"] = "Have an operator verify the physical device, SSH identity and host pin locally."
        return content(data, not data["valid"])
    if name == "operator_handoff":
        data["handoff"] = [
            "Match the unit ID, approved development computer or companion, and private card before packing.",
            "Confirm the qualified radio and firmware passed a separate end-to-end customer pilot.",
            "Follow vendor procedures to retire warehouse access, Wi-Fi profiles and temporary support enrollment.",
            "Leave Viam unclaimed. The customer creates a machine, copies Machine cloud credentials, "
            "joins the card hotspot and pastes them into Device Config at http://viam.setup/.",
            "The customer reconnects to normal Wi-Fi and checks for Live. A receipt alone cannot certify shipment.",
        ]
    return content(data)


def error(request_id, code, message, data=None):
    detail = {"code": code, "message": message}
    if data is not None:
        detail["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": detail}


class Session:
    """Legacy initialize/initialized handshake and modern per-request discovery."""
    def __init__(self, root):
        self.root = root
        self.legacy = None
        self.ready = False

    def handle(self, request):
        if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                or not isinstance(request.get("method"), str)):
            return error(None, -32600, "Invalid request")
        method = request["method"]
        params = request.get("params", {})
        if "id" not in request:
            if method == "notifications/initialized" and self.legacy:
                self.ready = True
            return None
        rid = request["id"]
        if type(rid) not in (int, str):
            return error(None, -32600, "Invalid request ID")
        if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
            return error(rid, -32602, "Invalid parameters")
        meta = params.get("_meta", {})
        modern = META + "protocolVersion" in meta
        if modern:
            version = meta[META + "protocolVersion"]
            if not isinstance(version, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", version):
                return error(rid, -32602, "Invalid protocol version")
            if version != MODERN:
                return error(rid, -32022, "Unsupported protocol version", {"requested": version, "supported": [MODERN]})
            if not isinstance(meta.get(META + "clientCapabilities"), dict):
                return error(rid, -32602, "Missing client capabilities")
        if method == "initialize" and not modern:
            if self.legacy or not isinstance(params.get("protocolVersion"), str):
                return error(rid, -32602, "Invalid initialization")
            requested = params["protocolVersion"]
            self.legacy = requested if requested in LEGACY else LEGACY[0]
            result = {"protocolVersion": self.legacy, "serverInfo": INFO, "capabilities": CAPABILITIES}
        elif method == "server/discover" and modern:
            result = {"supportedVersions": [MODERN, *LEGACY], "capabilities": CAPABILITIES}
        elif method == "ping":
            result = {}
        elif method not in ("tools/list", "tools/call"):
            return error(rid, -32601, "Method not found")
        elif not modern and not self.ready:
            return error(rid, -32002, "Server not initialized")
        elif method == "tools/list":
            if params.get("cursor") is not None:
                return error(rid, -32602, "Invalid cursor")
            result = {"tools": list(TOOLS.values())}
        else:
            name = params.get("name")
            if not isinstance(name, str) or name not in TOOLS:
                return error(rid, -32602, "Unknown tool")
            result = call(self.root, name, params.get("arguments", {}))
            if not modern and self.legacy < "2025-06-18":
                result.pop("structuredContent")
        if modern:
            if method in ("server/discover", "tools/list"):
                result.update(cacheScope="private", ttlMs=0)
            result.update(resultType="complete", _meta={META + "serverInfo": INFO})
        return {"jsonrpc": "2.0", "id": rid, "result": result}


def serve(root: Path) -> int:
    """Serve newline-delimited JSON-RPC until stdin closes. Stdout is protocol only."""
    session = Session(root)
    source = sys.stdin.buffer
    while line := source.readline(LIMIT + 1):
        if len(line) > LIMIT:
            while line and not line.endswith(b"\n"):
                line = source.readline(LIMIT + 1)
            reply = error(None, -32600, "Request too large")
        else:
            try:
                request = json.loads(line.decode("utf-8"))
            except (ValueError, RecursionError):
                reply = error(None, -32700, "Parse error")
            else:
                reply = session.handle(request)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=True, separators=(",", ":")) + "\n")
            sys.stdout.flush()
    return 0
