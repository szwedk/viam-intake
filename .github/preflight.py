"""Check release inputs before packaging. Report categories without logging private data."""
import ast
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = re.compile(
    r"(?:^|/)(?:private|\.ssh|\.robostore-viam|inbox|cards|done|held|paired|catalog|validation|dist)(?:/|$)"
    r"|(?:^|/)(?:\.env(?:\..*)?|known_hosts|id_(?:rsa|ed25519)|(?:operator|dashboard|receipt|"
    r"viam|viam-defaults)\.json|setup\.html|customer-card\.html|[^/]*-private-setup\.html)$"
    r"|\.(?:pem|key|p12|pfx|log|pyz|dmg|zip)$", re.I)
SENSITIVE = {
    "local home directory": rb"(?:/(?:Users|home)/|[A-Za-z]:\\Users\\)[\w.-]+[/\\]",
    "private key": rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    "SSH identity": rb"ssh-(?:ed25519|rsa) [A-Za-z0-9+/]{45,}",
    "access token": rb"(?:gh[pousr]_|github_pat_|sk-|xox[baprs]-)[\w-]{24,}|AKIA[A-Z0-9]{16}",
    "credential literal": rb"""(?i)(?<![\w-])(?:hotspot_password|viam_api_key|api[_-]?key|access_token|password)\b["']?\s*[:=]\s*["'][a-z0-9_!@#$%+./=-]{10,}["']""",
    "authenticated URL": rb"https?://[^\s/:@]+:[^\s/@]+@",
}


def check(path):
    if PRIVATE.search(path.as_posix()) or (ROOT / path).is_symlink():
        return "private path, generated package or link"
    data = (ROOT / path).read_bytes()
    return next((label for label, pattern in SENSITIVE.items() if re.search(pattern, data)), None)


def main():
    names = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT)
    failures = []
    for name in names.decode("utf-8", "surrogateescape").split("\0"):
        if name:
            issue = check(Path(name))
            if issue:
                failures.append(issue)
    if failures:
        sys.exit(f"Privacy review needed for {len(failures)} files. Found " + ", ".join(sorted(set(failures))))
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    versions = [node.value for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in node.targets)]
    if len(versions) != 1 or not isinstance(versions[0], ast.Constant) or not isinstance(
            versions[0].value, str) or not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", versions[0].value):
        sys.exit("Expected one numeric X.Y.Z version in app.py.")
    print(versions[0].value)


if __name__ == "__main__":
    main()
