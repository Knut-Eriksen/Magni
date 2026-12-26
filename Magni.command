#!/bin/zsh
# Double-click to start Magni.
cd "${0:A:h}" || exit 1
if [[ ! -x .venv/bin/python ]]; then python3 -m venv .venv || { echo "Python 3.12 or newer is needed: https://www.python.org/downloads/"; exit 1 }; fi
.venv/bin/python -c 'import anthropic, garminconnect' 2>/dev/null || .venv/bin/python -m pip install -q -r requirements.txt || echo "Mimir or sending runs won't work yet: couldn't install their packages."
exec .venv/bin/python backend/magni.py "$@"
