#!/bin/bash
# Build from the existing, digest-checked online and offline Linux installers.
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
name='RoboStore Intake'
python="${PYTHON:-python3}"
[[ "$(uname -s)" == Darwin ]] || { echo 'Build the DMG on a Mac.' >&2; exit 1; }
export INTAKE_ARCH
INTAKE_ARCH="$("$python" -c 'import platform; print(platform.machine())')"
case "$INTAKE_ARCH" in arm64|x86_64) ;; *) echo "Unsupported architecture: $INTAKE_ARCH" >&2; exit 1 ;; esac
base="RoboStore-Intake-macOS-$INTAKE_ARCH"
work="$(mktemp -d "${TMPDIR:-/tmp}/robostore-build.XXXXXXXX")"
work="$(cd "$work" && pwd -P)"
export INTAKE_ARTWORK="$work/art" PYINSTALLER_CONFIG_DIR="$work/cache"
mounted=0
detach_image() {
    # macOS may briefly hold the app executable after the test exits.
    local delay
    for delay in 1 2 3 5 8; do
        if hdiutil detach -quiet "$work/mount"; then mounted=0; return 0; fi
        sleep "$delay"
    done
    return 1
}
cleanup() {
    if [[ "$mounted" == 1 ]]; then
        detach_image || { echo "Unmount $work/mount to finish cleanup." >&2; return; }
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
export PYTHONDONTWRITEBYTECODE=1
"$python" -I packaging/verify.py
"$python" -m venv "$work/env"
py="$work/env/bin/python"
"$py" -m pip --disable-pip-version-check install --only-binary=:all: --quiet --no-input -r packaging/requirements-macos.txt
/usr/bin/swift packaging/artwork.swift "$INTAKE_ARTWORK"
/usr/bin/iconutil --convert icns --output "$INTAKE_ARTWORK/Intake.icns" "$INTAKE_ARTWORK/Intake.iconset"
"$py" -m PyInstaller --noconfirm --log-level WARN --distpath "$work/dist" --workpath "$work/build" packaging/intake.spec
app="$work/dist/$name.app"
# No identity, certificates or account access are needed for an ad hoc build.
/usr/bin/codesign --force --sign - --timestamp=none "$app"
"$py" -I packaging/verify.py "$app"
"$py" -m dmgbuild -s packaging/dmg.py -D "app=$app" -D "art=$INTAKE_ARTWORK" "$name" "$work/$base.dmg"
hdiutil verify -quiet "$work/$base.dmg"
mkdir "$work/mount"
hdiutil attach -quiet -readonly -nobrowse -mountpoint "$work/mount" "$work/$base.dmg"
mounted=1
[[ "$(readlink "$work/mount/Applications")" == /Applications ]]
"$py" -I packaging/verify.py "$work/mount/$name.app"
detach_image
(
    cd "$work"
    shasum -a 256 "$base.dmg" > "$base.dmg.sha256"
)
# An extra architecture can be built without replacing the host's runnable app.
if [[ "${DMG_ONLY:-0}" != 1 ]]; then
    out="$root/dist/$name.app"
    if [[ -e "$out" || -L "$out" ]]; then
        [[ ! -L "$out" && "$(/usr/bin/plutil -extract CFBundleIdentifier raw "$out/Contents/Info.plist")" == com.robostore.intake ]] ||
            { echo "Unexpected existing output: $out" >&2; exit 1; }
        mv "$out" "$work/previous.app"
    fi
    mv "$app" "$out"
fi
mv "$work/$base.dmg" "$work/$base.dmg.sha256" "$root/dist/"
(cd "$root/dist" && shasum -a 256 -c "$base.dmg.sha256")
echo "Built $root/dist/$base.dmg (ad hoc signature, no notarization)"
