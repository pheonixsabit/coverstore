@echo off
cd /d "%~dp0"
echo Starting CoverStore Preorder Tracker at http://127.0.0.1:8000 ...
start "" http://127.0.0.1:8000
python -m uvicorn preorder_tracker.app:app --host 127.0.0.1 --port 8000
pause
