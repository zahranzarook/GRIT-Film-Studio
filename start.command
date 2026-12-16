#!/bin/bash
# Double-click to open GRIT Film Studio.
cd "$(dirname "$0")"
PY=$(command -v python3 || echo /usr/bin/python3)
if curl -s -o /dev/null http://127.0.0.1:8795/api/state; then open http://127.0.0.1:8795/; exit 0; fi
exec "$PY" app.py
