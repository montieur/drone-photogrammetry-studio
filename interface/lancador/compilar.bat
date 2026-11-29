@echo off
rem Gera "Drone Photogrammetry Studio.exe" na pasta ODM usando o compilador C# que vem com o Windows.
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
"%CSC%" /nologo /target:winexe /optimize+ /codepage:65001 /win32icon:"%~dp0studio.ico" ^
  /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Web.Extensions.dll ^
  /out:"%~dp0..\..\Drone Photogrammetry Studio.exe" "%~dp0PhotogrammetryStudio.cs"
