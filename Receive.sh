#!/bin/sh
# Run on the approved Linux developer computer or companion, never a motion controller.
# Use --g1-d for G1-D, no options for G1 EDU/H2 Plus, or --profile ROLE --model MODEL.
set -eu
cd -P -- "$(dirname -- "$0")"
case ${1:-} in
    -h|--help) exec /usr/bin/python3 -I ./receive_auto.py --help ;;
esac
if [ "$(id -u)" -eq 0 ]; then
    exec /usr/bin/python3 -I ./receive_auto.py --save-card "$@"
fi
exec /usr/bin/sudo -- /usr/bin/python3 -I "$PWD/receive_auto.py" --save-card "$@"
