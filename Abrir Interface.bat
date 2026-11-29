@echo off
title Drone Photogrammetry Studio - ODM
rem Guarda o PATH do Windows antes do ambiente do ODM substitui-lo (usado para iniciar o processamento).
set "STUDIO_PATH_ORIGINAL=%PATH%"
call "%~dp0app\win32env.bat"
echo.
echo  Interface: http://127.0.0.1:8765/
echo  Mantenha esta janela aberta enquanto usar a interface ou processar um voo.
echo.
python -X utf8 "%~dp0interface\servidor.py" %*
pause
