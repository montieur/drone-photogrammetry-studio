<div align="center">

<img src="interface/web/logo.png" alt="Drone Photogrammetry Studio" height="60">

# Drone Photogrammetry Studio

**Interface web passo a passo, nativa no Windows, para o [OpenDroneMap](https://github.com/OpenDroneMap/ODM): pontos de controle, RTK, nitidez das bordas do ortomosaico e relatório de precisão pelas normas brasileiras (ET-CQDG / PEC-PCD).**

[![tests](https://github.com/montieur/drone-photogrammetry-studio/actions/workflows/tests.yml/badge.svg)](https://github.com/montieur/drone-photogrammetry-studio/actions/workflows/tests.yml)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-029cfe)
![Python](https://img.shields.io/badge/Python-3.12-28b0e5)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-6cd8b6)
![OpenDroneMap](https://img.shields.io/badge/OpenDroneMap-3.6.2-90ec9e)

<img src="docs/img/capa.jpg" alt="Nuvem de pontos densa de um levantamento urbano processado pelo programa" width="100%">

<sub>Nuvem de pontos densa (25 milhões de pontos) de um levantamento urbano real: DJI Mavic 3 Enterprise, 412 fotos, 7 pontos de controle.</sub>

</div>

[Manual completo](docs/MANUAL.pt-BR.md) · [Arquitetura](docs/ARCHITECTURE.md) · [Notas de engenharia](docs/ENGINEERING-NOTES.md) · [Histórico de versões](CHANGELOG.md)

## O que é

O OpenDroneMap (ODM) é um ótimo motor de fotogrametria, mas é usado por linha de comando ou por uma interface web que depende de Docker. Este projeto
roda o **ODM nativo do Windows** (sem Docker, sem WSL, sem máquina virtual) por trás de um aplicativo web local que conduz o levantamento inteiro:
fotos → pontos de controle → processamento → ortomosaico, MDS, MDT e nuvem de pontos → relatório de precisão. Ele resolve problemas que aparecem em
projetos reais: alinhamento lento, bordas de telhado "derretidas", MDT que ainda tem quarteirões inteiros e relatórios de precisão que não seguem
as normas cartográficas brasileiras.

É um sistema pequeno, mas com um modelo de processos de verdade: lançador na bandeja (C#), servidor HTTP local, executor desvinculado que sobrevive ao
fechamento do navegador, estimador de tempo que aprende com a máquina, análise de precisão, gerador de relatório em PDF e instalador.

## Destaques

| | |
|---|---|
| **Fluxo guiado** | Seis passos: projeto → fotos e área de interesse → pontos de controle → parâmetros → processamento → resultados |
| **Pontos de controle** | Importa TXT/CSV/XLSX/ODS/KML/KMZ/GeoJSON/GPX/SHP/GPKG/DXF e o `gcp_list` do ODM; detecta o sistema de coordenadas; prevê onde cada alvo aparece em cada foto; visor de marcação com cruzeta e minilupa; desfazer/refazer |
| **Área de interesse** | Desenhada no mapa: os produtos são recortados e só as fotos que a enxergam são processadas |
| **Entende RTK** | Lê o status e a precisão do receptor em cada foto DJI; ajuste conjunto de RTK e pontos de controle; ondulação geoidal para altitudes elipsoidais; produtos em SIRGAS 2000 / UTM |
| **Nitidez das bordas do ortomosaico** | Planeja a malha 2,5D e a resolução da nuvem densa pelo voo, para que as bordas dos telhados fiquem retas (veja abaixo) |
| **MDT sem edificações** | Filtro de simulação de tecido (CSF) por tipo de terreno, no lugar do filtro morfológico do ODM em quadras urbanas densas |
| **Precisão pelas normas brasileiras** | Pontos de checagem triangulados a partir das câmeras ajustadas; classe PEC-PCD por escala e equidistância, teste de tendência, teste de anômalos, verificação de tamanho da amostra e de cobertura |
| **Processamento independente** | Fechar o navegador ou o programa não interrompe; cancelar, retomar de uma etapa, bloqueio de suspensão, progresso por etapa |
| **Aprende com a máquina** | Modelo de tempo por etapa, calibrado com os tempos reais de cada processamento concluído |
| **Projetos em qualquer lugar** | Criar em qualquer disco, mover sem perder a referência, tolerar unidade de rede desconectada |
| **Instalador** | Instalador por usuário (Inno Setup) que também baixa e confere o ODM (SHA-256 e assinatura) |

## Telas

<table>
<tr>
<td width="50%"><a href="docs/img/tela_01_projeto.jpg"><img src="docs/img/tela_01_projeto.jpg" alt="Passo 1 — projetos"></a><br><b>1 · Projeto</b></td>
<td width="50%"><a href="docs/img/tela_02_fotos_area.jpg"><img src="docs/img/tela_02_fotos_area.jpg" alt="Passo 2 — fotos e área de interesse"></a><br><b>2 · Fotos e área de interesse</b></td>
</tr>
<tr>
<td><a href="docs/img/tela_03_pontos_de_controle.jpg"><img src="docs/img/tela_03_pontos_de_controle.jpg" alt="Passo 3 — pontos de controle"></a><br><b>3 · Pontos de controle</b></td>
<td><a href="docs/img/tela_03b_visor_cruzeta_lupa.jpg"><img src="docs/img/tela_03b_visor_cruzeta_lupa.jpg" alt="Visor de marcação com cruzeta e lupa"></a><br><b>Visor de marcação</b>: cruzeta, lupa e ajuste fino</td>
</tr>
<tr>
<td><a href="docs/img/tela_04_parametros.png"><img src="docs/img/tela_04_parametros.png" alt="Passo 4 — parâmetros e estimativa de tempo"></a><br><b>4 · Parâmetros e estimativa de tempo</b> (projeto de demonstração com metadados sintéticos)</td>
<td><a href="docs/img/05_processamento.png"><img src="docs/img/05_processamento.png" alt="Passo 5 — processamento"></a><br><b>5 · Processamento</b>: etapas, previsão e carga da máquina</td>
</tr>
</table>

### Produtos

<table>
<tr>
<td width="50%"><img src="docs/img/orto.jpg" alt="Ortomosaico"><br><b>Ortomosaico</b>: GeoTIFF otimizado para nuvem, com os pontos de controle</td>
<td width="50%"><img src="docs/img/nuvem_classes.jpg" alt="Nuvem de pontos classificada"><br><b>Nuvem de pontos classificada</b>: solo, edificação, vegetação (LAZ 1.4)</td>
</tr>
<tr>
<td><img src="docs/img/mds.jpg" alt="Modelo digital de superfície"><br><b>MDS</b></td>
<td><img src="docs/img/mdt.jpg" alt="Modelo digital de terreno"><br><b>MDT</b>: terreno nu, edificações removidas pelo filtro de simulação de tecido</td>
</tr>
</table>

<div align="center"><img src="docs/img/orto_detalhe.jpg" alt="Detalhe do ortomosaico em resolução total" width="100%"><br><sub>Ortomosaico em resolução total (5 cm/pixel).</sub></div>

## Notas de engenharia

O mais interessante deste projeto é o que os voos reais revelaram. Cada item abaixo foi medido, não presumido; os textos completos, com números e
método, estão em [`docs/ENGINEERING-NOTES.md`](docs/ENGINEERING-NOTES.md).

**1. O alinhamento era cerca de 10× mais lento do que deveria.** Um voo de 412 fotos gastou 12 h 18 min na comparação de feições (10,4 s por par de
imagens) com o processador a 25%. Medindo os mesmos pares com números de threads diferentes, vi que, no Windows, a comparação em threads do OpenSfM
desaba acima de 4 threads (cerca de 0,4 s por par com 4; mais de 2 s com 6 ou mais). O executor agora reescreve o ajuste `processes` da etapa só
durante o comando de comparação e o restaura depois. A tela abaixo é a do processamento que expôs o problema.

<a href="docs/img/05_processamento.png"><img src="docs/img/05_processamento.png" alt="Tela de processamento durante o alinhamento lento" width="70%"></a>

**2. Bordas de telhado "derretidas" no ortomosaico.** O ODM desenha o ortomosaico sobre uma malha 2,5D limitada a 200 mil vértices, feita a partir de uma
nuvem densa cuja resolução é uma fração do tamanho da foto (a metade em câmeras acima de 42 MP). Numa câmera de 100 MP, cada pixel do mapa de
profundidade cobria 19 cm no terreno. Três variantes do mesmo voo mostraram que uma malha maior endireita a *textura*, mas só uma nuvem mais densa
endireita a *geometria*. O programa agora planeja as duas pelo voo: vértices ≈ 0,9 × o tamanho esperado da nuvem, e a qualidade da nuvem sobe até o
pixel do mapa de profundidade chegar a cerca de 12 cm no terreno, quando o tempo permite. A mesma relação (≈ 0,2 ponto por pixel do mapa de
profundidade, ≈ 25 s por megapixel) corrigiu o estimador de tempo para câmeras de alta resolução.

**3. Um modelo de terreno que ainda tinha os quarteirões.** O filtro morfológico de solo do ODM classificou 71% de uma nuvem urbana como solo,
mantendo telhados no MDT, e nenhum tamanho de janela (35, 80 ou 150 m) resolveu. Uma simulação de tecido de 2 m removeu as edificações e manteve
aterros e canais; as classes de edificação e vegetação do ODM são preservadas e o MDT original fica guardado para comparação.

**4. Relatório de precisão que segue a norma.** Os pontos de checagem são triangulados a partir das câmeras ajustadas (reproduzindo os resíduos do
próprio ODM até o milímetro) e avaliados com os dois critérios do PEC-PCD, teste de tendência, teste de anômalos e verificações de amostra e
cobertura. Ao escrever os testes unitários, apareceu uma falha: a regra de "3 σ" para anômalos acusava um ponto bom em 48% das amostras simuladas de
12 pontos. Agora é um teste t de Student com correção de Bonferroni (4,2% de falsos alarmes na mesma simulação; um anômalo de verdade continua sendo pego).

**5. Dados de RTK que a foto sozinha não conta.** O programa lê as marcas `RtkFlag`/`RtkStd*` da DJI e comparou o arquivo `.MRK` opcional com o EXIF:
as posições concordam em 3 mm, mas o MRK traz, por foto, deslocamentos antena→câmera de 0,2 a 0,7 m que a foto não traz. Se eles devem ser aplicados
ainda não está validado (falta um ponto de checagem GNSS independente), então o programa não os aplica.

**6. Encanamento do Windows.** O `run.bat` do ODM sempre sai com código 0 (o sucesso é a linha final "ODM app finished"); uma variável herdada
`NoDefaultCurrentDirectoryInExePath` quebra os arquivos em lote aninhados do ODM (e o Python coloca em maiúsculas as chaves do ambiente no Windows);
o PowerShell 5 precisa de BOM para ler scripts UTF-8; e `os.path.isdir` numa unidade de rede desconectada pode travar por dezenas de segundos (agora
limitado por um prazo de 3 s). Cada um tem teste de regressão ou proteção no código.

## Arquitetura

```mermaid
flowchart LR
  L["Lançador na bandeja (C#)"] -->|inicia| S["Servidor HTTP local (Python)"]
  B["Interface no navegador (JS puro + Leaflet)"] <-->|JSON| S
  S -->|arquivo de pedido| E["Executor desvinculado"]
  E -->|inicia| O["OpenDroneMap (run.bat)"]
  E -->|arquivos de estado e log| P[("Pasta do projeto")]
  S -->|lê| P
  S --> A["Análise de precisão (subprocesso)"]
  S --> R["Relatório PDF (fpdf2 + matplotlib)"]
```

O servidor nunca roda o ODM diretamente: grava um arquivo de pedido e inicia o executor desvinculado, de modo que fechar a interface (que encerra a
árvore de processos dela) não alcança o processamento. O estado fica em arquivos JSON simples dentro de cada projeto, que é o que a interface consulta.
Mais em [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

**Tecnologias:** Python 3.12 (servidor HTTP da biblioteca padrão, sem framework web), JavaScript puro, Leaflet, C# / .NET Framework 4 (lançador na bandeja), Inno Setup,
PowerShell, GDAL / PDAL / OpenSfM / OpenMVS por meio do ODM, NumPy / SciPy / Shapely / pyproj / rasterio, fpdf2 e matplotlib, GitHub Actions.

## Como começar

**Instalador (Windows 10/11, 64 bits).** Ainda não há versão pronta publicada. Gere uma com o Inno Setup 6 (`setup\compilar_setup.bat`): ele cria um
instalador por usuário que também oferece baixar e conferir o OpenDroneMap (~234 MB). Mínimo: 16 GB de RAM e 30 a 100 GB de disco por voo; placa NVIDIA
é opcional e acelera a nuvem densa.

**A partir do código.** O programa roda no Python que já vem dentro do ODM, que tem todas as dependências:

```powershell
powershell -ExecutionPolicy Bypass -File .\instalar_odm.ps1     # instala o ODM 3.6.2 em .\app
.\"Abrir Interface.bat"                                    # abre http://127.0.0.1:8765
```

## Testes

90 testes usando só o `unittest` da biblioteca padrão e dados sintéticos (sem fotos, sem dados de clientes):

```powershell
python -m pip install -r requirements-dev.txt        # só fora do Python do ODM, que já os tem
python -W error::ResourceWarning -m unittest discover -s tests -v
```

Cobrem o modelo de tempo, as estatísticas de precisão, o registro/mover/localizar/criar projetos, o plano de bordas, a leitura de RTK e os arquivos de
pontos de controle, e sobem o servidor HTTP real para consultar as rotas. A integração contínua os roda (junto com `pyflakes` e uma checagem de sintaxe
do JavaScript) no Windows a cada envio. Conferi que eles podem falhar: quebrar de propósito a reescrita de caminhos ou o registro de projetos deixa os testes vermelhos.

## Estrutura do repositório

```
interface/   servidor.py (servidor HTTP e lógica de domínio), executor.py, estimativa.py, precisao.py, relatorio.py,
             web/ (index.html, app.js, estilo.css), lancador/ (lançador C# na bandeja)
tests/       testes unittest
setup/       instalador Inno Setup e script de publicação
docs/        manual, arquitetura, notas de engenharia, capturas de tela (e scripts para regenerá-las)
```

## Limitações e próximos passos

- Só Windows (usa o ODM nativo do Windows e APIs do sistema para a bandeja, a lixeira e o bloqueio de suspensão).
- O plano de bordas foi validado num voo de 20 fotos e 100 MP; malhas acima de 1,5 milhão de vértices em voos de centenas de fotos ainda não foram testadas.
- Se os deslocamentos da antena RTK no arquivo `.MRK` devem ser aplicados continua em aberto (falta um ponto de checagem independente).
- Sem RTK, a altitude só é confiável perto dos pontos de controle. Num voo real (Mavic 3E, só o alinhamento das câmeras), a planimetria dos pontos de checagem ficou entre 5 e 8 cm (EMQ), mas a altura errou entre 0,6 e 0,9 m e trocou de sinal quando mudou a escolha dos controles: o modelo se deforma na vertical fora do polígono formado por eles. Recomendação: distribuir os controles pelas bordas da área. São apenas 2 pontos de checagem por configuração, e a marcação manual tem cerca de 2 px de incerteza; é uma medida indicativa, não uma classificação.
- Os pesos dos pontos de controle são os padrões do ODM/OpenSfM; uma primeira tentativa de ajustá-los foi inconclusiva e não foi incluída.
- O servidor escuta apenas em `127.0.0.1` e não tem autenticação, de propósito (ferramenta de uso individual no computador).

## Créditos e licença

MIT; veja [`LICENSE`](LICENSE). O OpenDroneMap (AGPL-3.0) é um programa separado, baixado e instalado à parte deste repositório; este projeto apenas o
executa. Os mapas usam Leaflet com Esri World Imagery e OpenStreetMap, sob os termos próprios. As imagens de exemplo vêm de um voo real, processado com esta ferramenta.

Desenvolvido por [montieur](https://github.com/montieur) a partir de trabalho real de levantamento no Brasil.
