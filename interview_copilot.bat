@echo off
rem Startet den Interview-Copilot. Richtet beim ersten Mal alles ein.
cd /d "%~dp0"
set VENV=.venv-interview
if exist %VENV%\fertig.txt goto start
py -3 -m venv %VENV%
if errorlevel 1 goto python
%VENV%\Scripts\python -m pip install -r interview_copilot\requirements.txt
if errorlevel 1 goto fehler
echo ok> %VENV%\fertig.txt
:start
%VENV%\Scripts\python -m interview_copilot %*
if errorlevel 1 pause
exit /b
:python
echo Python fehlt. Bitte Python 3.11 oder neuer von python.org installieren.
pause
exit /b 1
:fehler
echo Die Installation hat nicht geklappt. Meldung siehe oben.
pause
exit /b 1
