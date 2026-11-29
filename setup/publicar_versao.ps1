<#
.SYNOPSIS
  Compila e publica uma versão do Drone Photogrammetry Studio.

.DESCRIPTION
  1. Lê a versão de VERSION e as notas da seção correspondente do CHANGELOG.md
  2. Fecha o programa e a interface (um processamento em andamento continua: o executor é independente)
  3. Ajusta a versão do lançador, compila o .exe, o instalador e o pacote .zip (em dist\)
  4. Commit + tag no repositório de código (privado) e push
  5. Release no repositório, com o instalador e o pacote portátil
  6. Reabre o programa

.EXAMPLE
  .\setup\publicar_versao.ps1 -Mensagem "fix: corrige X"
#>
param(
  [Parameter(Mandatory)] [string] $Mensagem,
  [string] $RepoCodigo = 'montieur/drone-photogrammetry-studio'
)
$ErrorActionPreference = 'Stop'
$raiz = Split-Path $PSScriptRoot -Parent
$gh = 'C:\Program Files\GitHub CLI\gh.exe'
$versao = (Get-Content (Join-Path $raiz 'VERSION') -Raw).Trim()
$tag = "v$versao"
Set-Location $raiz

# notas: seção da versão no CHANGELOG
$chg = Get-Content (Join-Path $raiz 'CHANGELOG.md') -Raw -Encoding UTF8
$m = [regex]::Match($chg, "(?ms)^## \[$([regex]::Escape($versao))\][^\n]*\n(.*?)(?=^## \[|\z)")
if (-not $m.Success) { throw "CHANGELOG.md não tem a seção [$versao]." }
$notas = $m.Groups[1].Value.Trim()
if ((git tag -l $tag)) { throw "A tag $tag já existe. Aumente a versão em VERSION." }

Write-Host "== Publicando $tag" -ForegroundColor Cyan

# fecha o programa e a interface (não o executor de processamento)
Get-Process 'Drone Photogrammetry Studio' -ErrorAction SilentlyContinue | Stop-Process -Force
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*interface\servidor.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep 1

# versão do lançador
$cs = Join-Path $raiz 'interface\lancador\PhotogrammetryStudio.cs'
$t = [IO.File]::ReadAllText($cs, [Text.Encoding]::UTF8)
$t = [regex]::Replace($t, 'AssemblyVersion\("[\d.]+"\)', "AssemblyVersion(`"$versao.0`")")
$t = [regex]::Replace($t, 'AssemblyFileVersion\("[\d.]+"\)', "AssemblyFileVersion(`"$versao.0`")")
$t = [regex]::Replace($t, 'AssemblyInformationalVersion\("[\d.]+"\)', "AssemblyInformationalVersion(`"$versao`")")
[IO.File]::WriteAllText($cs, $t, (New-Object Text.UTF8Encoding $true))

cmd /c "`"$raiz\interface\lancador\compilar.bat`""; if ($LASTEXITCODE) { throw 'Falha ao compilar o lançador.' }
cmd /c "`"$raiz\setup\compilar_setup.bat`""; if ($LASTEXITCODE) { throw 'Falha ao compilar o instalador.' }

# pacote portátil
$base = Join-Path $env:TEMP ('studio_pacote_' + [guid]::NewGuid().ToString('N'))
$tmp = Join-Path $base 'Drone-Photogrammetry-Studio'
New-Item -ItemType Directory -Force (Join-Path $tmp 'interface\web'), (Join-Path $tmp 'interface\lancador') | Out-Null
foreach ($f in 'Drone Photogrammetry Studio.exe', 'Abrir Interface.bat', 'instalar_odm.ps1', 'processar.ps1', 'README.md', 'CHANGELOG.md', 'VERSION') { Copy-Item (Join-Path $raiz $f) $tmp }
foreach ($f in 'servidor.py', 'executor.py', 'estimativa.py', 'relatorio.py') { Copy-Item (Join-Path $raiz "interface\$f") (Join-Path $tmp 'interface') }
Get-ChildItem (Join-Path $raiz 'interface\web') -File | ForEach-Object { Copy-Item $_.FullName (Join-Path $tmp 'interface\web') }
foreach ($f in 'PhotogrammetryStudio.cs', 'compilar.bat', 'studio.ico') { Copy-Item (Join-Path $raiz "interface\lancador\$f") (Join-Path $tmp 'interface\lancador') }
$zip = Join-Path $raiz "dist\Drone-Photogrammetry-Studio-$tag.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $tmp -DestinationPath $zip
$setup = Join-Path $raiz "dist\Drone-Photogrammetry-Studio-Setup-$versao.exe"
$hs = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
$hz = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()

# código: commit, tag, push (avisos do git vão para stderr: não devem interromper, só o código de saída conta)
function Git-Ok { $ErrorActionPreference = 'Continue'; & git @args 2>&1 | Where-Object { $_ -notmatch 'LF will be replaced' } | Out-Host; if ($LASTEXITCODE) { throw "git $($args -join ' ') falhou." } }
Git-Ok add -A
Git-Ok commit -q -m "$Mensagem`n`nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
Git-Ok tag -a $tag -m "Drone Photogrammetry Studio $versao"
Git-Ok push -q origin main
Git-Ok push -q origin $tag

$tabela = "| Arquivo | SHA-256 |`n|---|---|`n| ``$(Split-Path $setup -Leaf)`` | ``$hs`` |`n| ``$(Split-Path $zip -Leaf)`` (portátil) | ``$hz`` |"
$instalar = "**Instalar ou atualizar:** baixe ``$(Split-Path $setup -Leaf)`` e dê dois cliques (atualizar por cima mantém projetos, configuração e OpenDroneMap)."
$arqNotas = Join-Path $env:TEMP "studio_notas_$versao.md"
[IO.File]::WriteAllText($arqNotas, "## Drone Photogrammetry Studio $versao`n`n$instalar`n`n$notas`n`n$tabela`n`n🤖 Generated with [Claude Code](https://claude.com/claude-code)", (New-Object Text.UTF8Encoding $false))

& $gh release create $tag $setup $zip --repo $RepoCodigo --title "Drone Photogrammetry Studio $versao" --notes-file $arqNotas --latest

Start-Process (Join-Path $raiz 'Drone Photogrammetry Studio.exe')
Write-Host "== $tag publicada" -ForegroundColor Green
Write-Host "   código:      https://github.com/$RepoCodigo/releases/tag/$tag"
