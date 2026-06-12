#!/bin/zsh
cd -- "$(dirname -- "$0")"
python3 playlist_probe.py
status=$?
printf '\nPress Return to close this window.'
read
exit $status
