; Instalador do Drone Photogrammetry Studio (Inno Setup 6).
; Compilar: setup\compilar_setup.bat  (lê a versão do arquivo VERSION)
;
; - Instala por usuário, sem pedir administrador (o instalador do ODM pede, só quando roda).
; - Página própria para escolher a pasta dos projetos (sugere o disco com mais espaço livre).
; - Opção de já baixar e instalar o OpenDroneMap; se não marcar, o programa oferece na primeira abertura.
; - Desinstalar remove o programa e o ODM, mas mantém a pasta dos projetos.
; - Instalação silenciosa (TI): Setup.exe /VERYSILENT /PROJETOS="D:\Studio-Projetos" /TASKS="odm,atalho"

#ifndef Versao
  #define Versao "0.0.0"
#endif
#define Nome "Drone Photogrammetry Studio"
#define Exe "Drone Photogrammetry Studio.exe"

[Setup]
AppId={{C0A05613-F71C-46E2-AB5A-D7833A67D377}
AppName={#Nome}
AppVersion={#Versao}
AppVerName={#Nome} {#Versao}
AppPublisher=montieur
AppPublisherURL=https://github.com/montieur/drone-photogrammetry-studio
AppSupportURL=https://github.com/montieur/drone-photogrammetry-studio
VersionInfoVersion={#Versao}
VersionInfoCompany=montieur
VersionInfoDescription=Instalador do {#Nome}
; sem espaços no caminho: algumas ferramentas do ODM não lidam bem com eles
DefaultDirName={localappdata}\Programs\Drone-Photogrammetry-Studio
DefaultGroupName={#Nome}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=Drone-Photogrammetry-Studio-Setup-{#Versao}
SetupIconFile=..\interface\lancador\studio.ico
UninstallDisplayIcon={app}\{#Exe}
UninstallDisplayName={#Nome}
WizardStyle=modern
WizardSmallImageFile=logo_pequeno.bmp,logo_pequeno_2x.bmp
Compression=lzma2/ultra
SolidCompression=yes
CloseApplications=force

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "odm"; Description: "Baixar e instalar o OpenDroneMap agora (~234 MB; o Windows pedirá permissão de administrador)"; GroupDescription: "Motor de processamento:"
Name: "atalho"; Description: "Criar atalho na Área de Trabalho"; GroupDescription: "Atalhos:"

[Files]
Source: "..\{#Exe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\Abrir Interface.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\instalar_odm.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\processar.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CHANGELOG.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\VERSION"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\interface\servidor.py"; DestDir: "{app}\interface"; Flags: ignoreversion
Source: "..\interface\executor.py"; DestDir: "{app}\interface"; Flags: ignoreversion
Source: "..\interface\estimativa.py"; DestDir: "{app}\interface"; Flags: ignoreversion
Source: "..\interface\relatorio.py"; DestDir: "{app}\interface"; Flags: ignoreversion
Source: "..\interface\web\*"; DestDir: "{app}\interface\web"; Flags: ignoreversion
Source: "..\interface\lancador\PhotogrammetryStudio.cs"; DestDir: "{app}\interface\lancador"; Flags: ignoreversion
Source: "..\interface\lancador\compilar.bat"; DestDir: "{app}\interface\lancador"; Flags: ignoreversion
Source: "..\interface\lancador\studio.ico"; DestDir: "{app}\interface\lancador"; Flags: ignoreversion

[Icons]
Name: "{group}\{#Nome}"; Filename: "{app}\{#Exe}"; WorkingDir: "{app}"
Name: "{group}\Pasta dos projetos"; Filename: "{code:PastaProjetos}"
Name: "{group}\Guia de uso (README)"; Filename: "{app}\README.md"
Name: "{group}\Desinstalar {#Nome}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#Nome}"; Filename: "{app}\{#Exe}"; WorkingDir: "{app}"; Tasks: atalho

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\instalar_odm.ps1"" -Pausar"; \
  WorkingDir: "{app}"; StatusMsg: "Instalando o OpenDroneMap (acompanhe na janela azul)..."; Tasks: odm; Flags: waituntilterminated
Filename: "{app}\{#Exe}"; Description: "Abrir o {#Nome}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; fecha o programa, a interface e um processamento em andamento desta instalação
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; \
  Parameters: "-NoProfile -Command ""Get-CimInstance Win32_Process | Where-Object {{ $_.ExecutablePath -like '{app}\*' } | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force }"""; \
  Flags: runhidden; RunOnceId: "FecharProcessos"
; o ODM foi instalado pelo instalador dele dentro de {app}\app
Filename: "{app}\app\unins000.exe"; Parameters: "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"; \
  Flags: skipifdoesntexist waituntilterminated; RunOnceId: "DesinstalarODM"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\interface\__pycache__"
Type: filesandordirs; Name: "{app}\instalador"
Type: filesandordirs; Name: "{app}\app"
Type: files; Name: "{app}\config.json"
Type: files; Name: "{app}\interface\servidor.log"
Type: files; Name: "{app}\interface\desempenho.json"
Type: dirifempty; Name: "{app}"

[Code]
var
  PaginaProjetos: TInputDirWizardPage;

function GetDriveType(lpRootPathName: String): UINT;
  external 'GetDriveTypeW@kernel32.dll stdcall';

{ Disco fixo com mais espaço livre: os voos ocupam dezenas de GB }
function PastaSugerida(): String;
var

  Livre, Total, MelhorLivre, LivreC: Int64;
  Melhor, Raiz: String;
  I: Integer;
begin
  Melhor := ExpandConstant('{sd}');
  MelhorLivre := 0;
  LivreC := 0;
  if GetSpaceOnDisk64(Melhor + '\', LivreC, Total) then MelhorLivre := LivreC;
  for I := Ord('D') to Ord('Z') do
  begin
    Raiz := Chr(I) + ':\';
    if DirExists(Raiz) and (GetDriveType(Raiz) = 3) then
      if GetSpaceOnDisk64(Raiz, Livre, Total) then
        { troca de disco só se ganhar pelo menos 50 GB }
        if Livre > MelhorLivre + Int64(50) * 1024 * 1024 * 1024 then
        begin
          Melhor := Chr(I) + ':';
          MelhorLivre := Livre;
        end;
  end;
  if Melhor = ExpandConstant('{sd}') then
    Result := ExpandConstant('{userdocs}') + '\Studio-Projetos'
  else
    Result := Melhor + '\Studio-Projetos';
end;

procedure InitializeWizard();
begin
  PaginaProjetos := CreateInputDirPage(wpSelectDir,
    'Pasta dos projetos',
    'Onde os voos e os resultados serão guardados?',
    'Cada voo processado pode ocupar de 30 a 100 GB. Escolha um disco com bastante espaço livre ' +
    '(a sugestão abaixo é o disco com mais espaço). Evite caminhos com espaços.' + #13#10 +
    'Desinstalar o programa não apaga esta pasta.',
    False, '');
  PaginaProjetos.Add('Pasta dos projetos:');
  { /PROJETOS=pasta na linha de comando (instalação silenciosa); senão a da instalação anterior; senão a sugerida }
  PaginaProjetos.Values[0] := ExpandConstant('{param:PROJETOS|}');
  if PaginaProjetos.Values[0] = '' then
    PaginaProjetos.Values[0] := GetPreviousData('PastaProjetos', PastaSugerida());
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'PastaProjetos', PaginaProjetos.Values[0]);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Livre, Total: Int64;
  Raiz: String;
begin
  Result := True;
  if (CurPageID = wpSelectDir) and (Pos(' ', WizardDirValue) > 0) then
    Result := MsgBox('A pasta do programa tem espaços no caminho, o que pode atrapalhar o OpenDroneMap.' + #13#10 +
                     'Continuar mesmo assim?', mbConfirmation, MB_YESNO) = IDYES;
  if Result and (CurPageID = PaginaProjetos.ID) then
  begin
    if Pos(' ', PaginaProjetos.Values[0]) > 0 then
      Result := MsgBox('A pasta dos projetos tem espaços no caminho, o que pode atrapalhar o OpenDroneMap.' + #13#10 +
                       'Continuar mesmo assim?', mbConfirmation, MB_YESNO) = IDYES;
    Raiz := ExtractFileDrive(PaginaProjetos.Values[0]) + '\';
    if Result and GetSpaceOnDisk64(Raiz, Livre, Total) and (Livre < Int64(40) * 1024 * 1024 * 1024) then
      Result := MsgBox(Format('Há só %d GB livres em %s. Um voo pode precisar de 30 a 100 GB.' + #13#10 +
                       'Continuar mesmo assim?', [Integer(Livre div (1024 * 1024 * 1024)), Raiz]),
                       mbConfirmation, MB_YESNO) = IDYES;
  end;
end;

function PastaProjetos(Param: String): String;
begin
  Result := PaginaProjetos.Values[0];
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine +
            'Pasta dos projetos:' + NewLine + Space + PaginaProjetos.Values[0] + NewLine + NewLine +
            MemoTasksInfo;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Pasta: String;
begin
  if CurStep = ssPostInstall then
  begin
    Pasta := PaginaProjetos.Values[0];
    ForceDirectories(Pasta);
    StringChangeEx(Pasta, '\', '\\', True);
    StringChangeEx(Pasta, '"', '\"', True);
    SaveStringToFile(ExpandConstant('{app}\config.json'),
      '{' + #13#10 + '  "pasta_projetos": "' + Pasta + '",' + #13#10 +
      '  "repositorio": "montieur/drone-photogrammetry-studio"' + #13#10 + '}' + #13#10, False);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    MsgBox('O Drone Photogrammetry Studio foi removido. A pasta dos projetos não foi apagada.', mbInformation, MB_OK);
end;
