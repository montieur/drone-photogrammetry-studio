<#
.SYNOPSIS
  Processa um voo com o ODM nativo, com parâmetros ajustados para esta máquina
  (Ryzen 7 7735HS 8C/16T, 31 GB RAM, RTX 4050 6 GB).

.EXAMPLE
  .\processar.ps1 -Projeto voo_teste
  .\processar.ps1 -Projeto voo_teste -Perfil rapido
  .\processar.ps1 -Projeto voo_teste -Perfil alta -Extras '--gcp','C:\gcp_list.txt'

  As fotos devem estar em  ODM\projetos\<Projeto>\images\
  Os resultados saem em    ODM\projetos\<Projeto>\  (odm_orthophoto, odm_dem, odm_georeferencing, odm_texturing...)
#>
param(
  [Parameter(Mandatory)] [string] $Projeto,
  [ValidateSet('rapido', 'padrao', 'alta')] [string] $Perfil = 'padrao',
  [string] $PastaProjetos = (Join-Path $PSScriptRoot 'projetos'),
  [string[]] $Extras = @()
)

$ErrorActionPreference = 'Stop'
$odm = Join-Path $PSScriptRoot 'app\run.bat'
$dir = Join-Path $PastaProjetos $Projeto

if (-not (Test-Path (Join-Path $dir 'images'))) {
  throw "Coloque as fotos em: $(Join-Path $dir 'images')"
}

# 16 threads lógicas: deixa 2 livres para o Windows continuar usável.
$comum = @('--max-concurrency', '14', '--dsm', '--dtm', '--cog', '--build-overviews')

$perfis = @{
  # Prévia em campo: só ortomosaico, sem nuvem densa nem malha 3D.
  rapido = @('--fast-orthophoto', '--feature-quality', 'medium')
  # Uso geral: ortomosaico + MDS/MDT + nuvem de pontos + 3D.
  padrao = @('--feature-quality', 'high', '--pc-quality', 'medium')
  # Entrega final. Com 31 GB de RAM, acima de ~300 fotos use --split.
  alta   = @('--feature-quality', 'ultra', '--pc-quality', 'high', '--mesh-size', '300000')
}

$argumentos = @('--project-path', $PastaProjetos, $Projeto) + $comum + $perfis[$Perfil] + $Extras

$fotos = (Get-ChildItem (Join-Path $dir 'images') -File).Count
Write-Host "Projeto: $Projeto | perfil: $Perfil | fotos: $fotos"
Write-Host "ODM $($argumentos -join ' ')"

$inicio = Get-Date
$env:ODM_NONINTERACTIVE = '1'
# Os .bat do ODM chamam outros .bat da própria pasta pelo nome; com esta variável
# ligada (alguns terminais a definem) o cmd não procura na pasta atual.
Remove-Item Env:NoDefaultCurrentDirectoryInExePath -ErrorAction SilentlyContinue
& $odm @argumentos
$codigo = $LASTEXITCODE
Write-Host ("Terminou em {0:hh\:mm\:ss} (código {1})" -f ((Get-Date) - $inicio), $codigo)
exit $codigo
