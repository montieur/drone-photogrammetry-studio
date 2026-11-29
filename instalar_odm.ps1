<#
.SYNOPSIS
  Baixa e instala o OpenDroneMap nativo para Windows em .\app (sem Docker e sem máquina virtual).

.DESCRIPTION
  Usa a versão do ODM testada com esta interface (3.6.2), baixada da página oficial de versões
  do OpenDroneMap no GitHub. Confere o SHA-256 publicado pelo GitHub e a assinatura digital
  antes de instalar. O instalador do ODM pede permissão de administrador.
  O Drone Photogrammetry Studio.exe chama este script sozinho na primeira abertura, se o ODM faltar.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\instalar_odm.ps1
#>
param([string]$Versao = '3.6.2', [switch]$Pausar)

$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = 'Drone Photogrammetry Studio - instalando o OpenDroneMap'
$aqui = $PSScriptRoot
$destino = Join-Path $aqui 'app'

function Fim([int]$codigo) {
  if ($Pausar) { Write-Host ''; Read-Host 'Pressione Enter para fechar esta janela' | Out-Null }
  exit $codigo
}

try {
  if (Test-Path (Join-Path $destino 'run.bat')) { Write-Host "O ODM já está instalado em $destino."; Fim 0 }

  Write-Host ''
  Write-Host '  Drone Photogrammetry Studio - instalação do OpenDroneMap' -ForegroundColor Cyan
  Write-Host "  Versão $Versao, instalada em: $destino"
  Write-Host ''

  $ProgressPreference = 'SilentlyContinue'
  $rel = Invoke-RestMethod "https://api.github.com/repos/OpenDroneMap/ODM/releases/tags/v$Versao" -UseBasicParsing
  $asset = $rel.assets | Where-Object name -like 'ODM_Setup*.exe' | Select-Object -First 1
  if (-not $asset) { throw "Instalador do ODM $Versao não encontrado no GitHub." }

  $pastaInst = Join-Path $aqui 'instalador'
  New-Item -ItemType Directory -Force $pastaInst | Out-Null
  $exe = Join-Path $pastaInst $asset.name
  if (-not (Test-Path $exe) -or (Get-Item $exe).Length -ne $asset.size) {
    Write-Host "[1/3] Baixando $($asset.name) ($([int]($asset.size/1MB)) MB)..."
    $ProgressPreference = 'Continue'
    try {
      Start-BitsTransfer -Source $asset.browser_download_url -Destination $exe -DisplayName 'OpenDroneMap' -Description $asset.name
    } catch {
      Write-Host '      (BITS indisponível, baixando de outra forma...)'
      (New-Object Net.WebClient).DownloadFile($asset.browser_download_url, $exe)
    }
    $ProgressPreference = 'SilentlyContinue'
  } else {
    Write-Host '[1/3] Instalador já baixado.'
  }

  Write-Host '[2/3] Conferindo integridade e assinatura...'
  $hash = (Get-FileHash -Path $exe -Algorithm SHA256).Hash.ToLower()
  if ($asset.digest -and $asset.digest -ne "sha256:$hash") { Remove-Item $exe; throw "SHA-256 não confere ($hash). Baixe de novo." }
  $assinatura = Get-AuthenticodeSignature $exe
  if ($assinatura.Status -ne 'Valid' -or $assinatura.SignerCertificate.Subject -notlike '*OpenDroneMap*') {
    throw "Assinatura digital inválida: $($assinatura.Status) $($assinatura.SignerCertificate.Subject)"
  }
  Write-Host '      Hash e assinatura do OpenDroneMap conferidos.'

  Write-Host '[3/3] Instalando (aprove o pedido de administrador do Windows; leva alguns minutos)...'
  $p = Start-Process $exe -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/DIR=`"$destino`"" -Wait -PassThru
  if ($p.ExitCode -ne 0 -or -not (Test-Path (Join-Path $destino 'run.bat'))) { throw "O instalador do ODM terminou com código $($p.ExitCode)." }

  Write-Host ''
  Write-Host "  OpenDroneMap $Versao instalado." -ForegroundColor Green
  Fim 0
} catch {
  Write-Host ''
  Write-Host "  Não foi possível instalar o OpenDroneMap: $($_.Exception.Message)" -ForegroundColor Red
  Write-Host '  Verifique a internet e o espaço em disco e tente de novo.'
  Fim 1
}
