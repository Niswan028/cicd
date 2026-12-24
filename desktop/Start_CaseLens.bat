@echo off
title CaseLens — Offline Cybercrime Investigation Desktop
cd /d "%~dp0.."
echo Starting CaseLens (100%% offline local PostgreSQL + loopback API + desktop UI)...
python desktop\launch_caselens.py
pause
