@echo off
rem Starts the game and the companion together. No browser is opened; a new companion is chosen in the game.
python "%~dp0tools\companion.py" --play
if errorlevel 1 pause
