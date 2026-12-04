@echo off
cd /d "%~dp0"
py -m pip install -r requirements.txt
py swarm_controller_v12.py
pause
