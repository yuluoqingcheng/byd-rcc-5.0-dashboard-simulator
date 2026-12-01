@echo off
chcp 65001 >nul
cd /d "%~dp0"
python preview_cluster.py
pause
