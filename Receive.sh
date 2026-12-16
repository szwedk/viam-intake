#!/bin/sh
# Launch only on an approved H2 Plus, G1 EDU or G1-D development PC2.
set -eu
cd -P -- "$(dirname -- "$0")"
if [ "$(id -u)" -eq 0 ]; then
    exec /usr/bin/python3 -I ./receive_auto.py --save-card "$@"
fi
exec /usr/bin/sudo -- /usr/bin/python3 -I "$PWD/receive_auto.py" --save-card "$@"
