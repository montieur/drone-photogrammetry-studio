@echo off
rem Gera dist\Drone-Photogrammetry-Studio-Setup-VERSAO.exe com o Inno Setup 6.
rem Antes: compile o lancador (interface\lancador\compilar.bat).
setlocal
set /p VERSAO=<"%~dp0..\VERSION"
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo Inno Setup 6 nao encontrado. Instale com: winget install JRSoftware.InnoSetup
  exit /b 1
)
"%ISCC%" /Q /DVersao=%VERSAO% "%~dp0PhotogrammetryStudio.iss"
