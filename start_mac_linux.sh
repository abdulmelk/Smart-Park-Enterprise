#!/usr/bin/env bash
cd "$(dirname "$0")"
echo "===== SmartPark Enterprise ====="
command -v python3 >/dev/null || { echo "Install Python 3 first: https://www.python.org/downloads/"; exit 1; }
[ -d venv ] || { echo "[1/4] Creating environment (first time only)..."; python3 -m venv venv; }
echo "[2/4] Installing requirements..."
venv/bin/pip install -q -r requirements.txt
echo "[3/4] Preparing database..."
venv/bin/python manage.py migrate -v0
venv/bin/python manage.py seed_demo
echo "[4/4] Starting at http://127.0.0.1:8000  (login: admin / Demo@12345)  -- stop with Ctrl+C"
(sleep 2; (open http://127.0.0.1:8000 || xdg-open http://127.0.0.1:8000) >/dev/null 2>&1) &
venv/bin/python manage.py runserver 127.0.0.1:8000
