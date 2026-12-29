#!/bin/sh
cd "$(dirname "$0")" || exit 1
if [ "$#" -eq 0 ]; then
  exec python3 project_update.py menu
else
  exec python3 project_update.py apply "$1"
fi
