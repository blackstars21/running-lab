@echo off
title Running Lab
python "%~dp0serve.py"
if errorlevel 1 pause
