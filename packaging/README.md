# Build RoboStore Intake for macOS

Use a macOS runner with Xcode command-line tools, Python 3.13 and network access to PyPI. The app bundles Python, the QR generator, local dashboard, G1 helper, both Linux installers and their checksums. The receiving Mac needs no Python or Homebrew installation.

From the repository root, prepare the two Linux payloads once using the pinned requirements. Repeat this step whenever their source changes.

```sh
envdir="$(mktemp -d)"
python3 -m venv "$envdir"
"$envdir/bin/python" -m pip install -r requirements.txt
"$envdir/bin/python" build.py
"$envdir/bin/python" build.py --offline
```

Run the following command on each Mac architecture. GitHub Actions can run the same command after setting up Python 3.13 and building or restoring the two payloads and checksums.

```sh
bash packaging/build-macos.sh
```

The script creates a temporary virtual environment, embeds the app icon, ad hoc signs the app, and makes a compressed disk image with an Applications shortcut. It tests the staged app and the app on the read-only mounted image. Checks cover the code signature, target architecture, embedded resources, self-test, an isolated local dashboard and MCP initialization over standard input and output. The checks run headlessly with a new empty queue, without opening the browser or contacting robots.

The output is in `dist`. Ship the DMG matching the receiving Mac together with its SHA-256 file. The robot's processor architecture is selected independently on intake.

| Receiving Mac | Disk image |
|---|---|
| Apple silicon | `RoboStore-Intake-macOS-arm64.dmg` |
| Intel | `RoboStore-Intake-macOS-x86_64.dmg` |

Set `PYTHON` to select a specific interpreter. Its architecture determines the build. With `DMG_ONLY=1`, a second build leaves the previous standalone `RoboStore Intake.app` in place. Optional `INTAKE_VERSION` and `INTAKE_BUILD` set the app's numeric version and build number.

The ad hoc signature checks integrity locally. Apple has not notarized these builds, and Gatekeeper may block downloads. Use a Developer ID signature and [Apple's notarization service](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) before distributing a broadly trusted release. The build does not request signing credentials, change security settings or publish anything.
