<#
.SYNOPSIS
  Gera os prints da documentação em alta resolução (2x) com o Edge sem janela.

.DESCRIPTION
  A interface precisa estar aberta (Drone Photogrammetry Studio.exe). Os prints só leem dados:
  não alteram o projeto nem interferem num processamento em andamento.

.EXAMPLE
  .\docs\capturar_prints.ps1 -Projeto meu_voo -Ponto P5
#>
param(
  [Parameter(Mandatory)] [string] $Projeto,
  [string] $Ponto = '',
  [string[]] $Telas = @('1', '2', '3', 'visor', '4', '5', '6'),
  [string] $Saida = (Join-Path $PSScriptRoot 'img')
)
$ErrorActionPreference = 'Stop'
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") |
  Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { throw 'Microsoft Edge não encontrado.' }
New-Item -ItemType Directory -Force $Saida | Out-Null
$base = 'http://127.0.0.1:8765/'

# nome do arquivo, endereço, tamanho da janela (CSS px; a imagem sai com o dobro), tempo de espera (ms)
$telasDef = @{
  '1'     = @('01_projeto.png', "?projeto=$Projeto&passo=1", '1600,900', 5000)
  '2'     = @('02_fotos_area.png', "?projeto=$Projeto&passo=2", '1600,1150', 12000)
  '3'     = @('03_pontos_de_controle.png', "?projeto=$Projeto&passo=3&ponto=$Ponto&foto=marcada", '1600,1350', 14000)
  'visor' = @('03_visor_cruzeta_lupa.png', "?projeto=$Projeto&passo=3&ponto=$Ponto&foto=marcada&mira=0", '1600,1350', 16000)
  '4'     = @('04_parametros_estimativa.png', "?projeto=$Projeto&passo=4", '1600,1500', 8000)
  '5'     = @('05_processamento.png', "?projeto=$Projeto&passo=5", '1600,1450', 8000)
  '6'     = @('06_resultados.png', "?projeto=$Projeto&passo=6", '1600,1250', 14000)
}
foreach ($t in $Telas) {
  $nome, $url, $tam, $espera = $telasDef[$t]
  $arq = Join-Path $Saida $nome
  $perfil = Join-Path $env:TEMP ('studio_print_' + [guid]::NewGuid().ToString('N'))  # perfil limpo a cada print
  Start-Process $edge -ArgumentList '--headless=new', '--disable-gpu', '--hide-scrollbars', '--force-device-scale-factor=2',
    "--window-size=$tam", "--virtual-time-budget=$espera", "--user-data-dir=$perfil", "--screenshot=$arq", ($base + $url) -Wait -WindowStyle Hidden
  Write-Output ("{0,-34} {1,6} KB" -f $nome, [int]((Get-Item $arq).Length / 1KB))
}
