> Manual completo. Para uma visão geral do projeto, veja o [README](../README.md); as decisões técnicas estão em [Notas de engenharia](ENGINEERING-NOTES.md).

<div align="center">

<img src="../interface/web/logo.png" alt="Drone Photogrammetry Studio" height="64">

# Drone Photogrammetry Studio

**Processamento de voos de drone com OpenDroneMap nativo no Windows — passo a passo, sem Docker e sem máquina virtual.**

![versão](https://img.shields.io/badge/versão-1.3.0-029cfe)
![ODM](https://img.shields.io/badge/OpenDroneMap-3.6.2-28b0e5)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-6cd8b6)
![Python](https://img.shields.io/badge/Python-do%20ODM-90ec9e)

</div>

---

## Sumário

1. [O que é](#o-que-é)
2. [Telas](#telas)
3. [Funcionalidades](#funcionalidades)
4. [Requisitos](#requisitos)
5. [Instalação](#instalação)
6. [Como usar (os 6 passos)](#como-usar-os-6-passos)
7. [Pontos de controle: formatos aceitos](#pontos-de-controle-formatos-aceitos)
8. [Produtos gerados](#produtos-gerados)
9. [Relatório](#relatório-studio)
10. [Estimativa de tempo](#estimativa-de-tempo)
11. [Processamento independente da interface](#processamento-independente-da-interface)
12. [Linha de comando](#linha-de-comando)
13. [Arquitetura e estrutura do repositório](#arquitetura-e-estrutura-do-repositório)
14. [Solução de problemas e lições aprendidas](#solução-de-problemas-e-lições-aprendidas)
15. [Versões](#versões)
16. [Créditos e licenças de terceiros](#créditos-e-licenças-de-terceiros)

---

## O que é

O **Drone Photogrammetry Studio** é uma interface própria sobre o [OpenDroneMap (ODM)](https://github.com/OpenDroneMap/ODM),
o motor de fotogrametria de código aberto. Ele cobre o fluxo que antes era feito no ArcGIS Drone2Map:
fotos do drone → pontos de controle → ortomosaico, MDS, MDT, nuvem de pontos e modelo 3D → relatório técnico.

- Roda **direto no Windows** com o instalador nativo do ODM — sem Docker, WSL ou máquina virtual.
- A interface abre no navegador (endereço local `http://127.0.0.1:8765`), em português, com identidade visual própria.
- Um programa na bandeja do Windows (`Drone Photogrammetry Studio.exe`) liga e desliga tudo, sem janela preta.
- O processamento continua mesmo que o navegador ou o programa sejam fechados.

---

## Telas

Capturas de um voo real (DJI Mavic 3E, 412 fotos, 12 pontos de controle), em resolução dobrada. O passo 4 usa um projeto de
demonstração com metadados sintéticos.
Clique em uma imagem para vê-la em tamanho original.

### 1. Projeto

Lista de projetos com tamanho, data e situação, e ações de cada um. Um projeto novo é criado escolhendo a **pasta** ou as **fotos** numa janela do Windows.
O topo mostra a versão e, à direita, o processamento em andamento com o tempo restante — visível em qualquer passo.

<a href="img/tela_01_projeto.jpg"><img src="img/tela_01_projeto.jpg" alt="Passo 1 — Projeto" width="100%"></a>

### 2. Fotos do voo e área de interesse

Resumo lido das fotos (quantidade, câmera, altura, GSD, fotos oblíquas, horário) e o caminho do voo sobre imagem de satélite.
Em **Desenhar área** se delimita só o trecho a processar.

<a href="img/tela_02_fotos_area.jpg"><img src="img/tela_02_fotos_area.jpg" alt="Passo 2 — Fotos e área de interesse" width="100%"></a>

### 3. Pontos de controle

À esquerda, os pontos importados (coordenadas, precisão do GNSS, uso e número de marcações) e o mapa; à direita, as fotos que
enxergam o ponto selecionado — as já marcadas têm ✓ — e o visor de marcação.

<a href="img/tela_03_pontos_de_controle.jpg"><img src="img/tela_03_pontos_de_controle.jpg" alt="Passo 3 — Pontos de controle" width="100%"></a>

<table>
<tr>
<td width="55%"><a href="img/tela_03b_visor_cruzeta_lupa.jpg"><img src="img/tela_03b_visor_cruzeta_lupa.jpg" alt="Visor de marcação com cruzeta e minilupa"></a></td>
<td>

**Visor de marcação**

- **Cruzeta** atravessando a foto, seguindo o cursor
- **Minilupa** com cruz central, ampliação e coordenada em pixel
- Marcação salva em **verde** (não salva: vermelho)
- Círculo amarelo tracejado: **posição prevista** do alvo, calculada pelo GPS, altura e orientação do drone
- Arrastar percorre a foto (sentido ajustável em ⇄) · rodinha dá zoom no cursor · clique marca · `Shift`+setas ajusta 1 pixel

</td>
</tr>
</table>

### 4. Parâmetros

Perfil de qualidade, **resolução em cm de cada raster**, **classificação do solo** por tipo de terreno, uso dos pontos de controle,
área de interesse e placa de vídeo. Embaixo, o **tempo estimado** por etapa e os avisos de disco e memória.

<a href="img/tela_04_parametros.png"><img src="img/tela_04_parametros.png" alt="Passo 4 — Parâmetros e tempo estimado" width="100%"></a>

### 5. Processamento

Acompanhamento ao vivo: etapa atual, tempo decorrido e restante, término previsto, cada etapa com horário, duração real e prevista,
uso de processador, placa de vídeo, memória e disco, e o registro do ODM. Pode fechar o navegador — o processamento continua.

<a href="img/05_processamento.png"><img src="img/05_processamento.png" alt="Passo 5 — Processamento" width="100%"></a>

### 6. Resultados e relatório

Ortomosaico no mapa em resolução total, lista de produtos, **alertas de qualidade**, conferência de precisão nos alvos e
**relatório PDF**.

Figuras do relatório (exemplo com dados sintéticos):

| Sobreposição: fotos que enxergam cada ponto do terreno | Erros planimétricos e altimétricos nos pontos |
|---|---|
| <img src="img/relatorio_sobreposicao_exemplo.png" alt="Sobreposição"> | <img src="img/relatorio_residuos_exemplo.png" alt="Resíduos"> |

> Para refazer estas capturas: com a interface aberta, rode `docs\capturar_prints.ps1 -Projeto <nome> -Ponto <ponto>`
> e depois `docs\preparar_prints.py` (ver o cabeçalho de cada script).

---

## Funcionalidades

### Projetos
- Novo projeto escolhendo a **pasta** ou as **fotos** numa janela do Windows (ou colando o caminho).
- Fotos no mesmo disco entram como *hard links*: não ocupam espaço extra e as originais não são tocadas.
- Renomear, **duplicar** (útil para testar áreas de interesse diferentes), adicionar fotos, limpar resultados, excluir.
  Exclusões vão para a **Lixeira do Windows**.
- Arquivos `._*` criados pelo macOS em cartões de memória são ignorados automaticamente.
- **Em qualquer disco:** o campo *Onde criar o projeto* escolhe outro disco ou unidade externa, e **Mover…** muda um projeto
  de lugar sem perder a referência (no mesmo disco é instantâneo; entre discos copia, confere arquivo por arquivo e só
  então apaga a pasta antiga; caminhos absolutos gravados pelo ODM são corrigidos). Com a unidade desconectada o projeto
  aparece como inacessível, com *Localizar…*. *Abra a pasta do projeto* adiciona à lista um projeto que já está em outra pasta.

### Fotos e área de interesse (ROI)
- Leitura do EXIF/XMP: câmera, GPS, altura de voo, orientação do gimbal, GSD estimado, fotos oblíquas, horário.
- Mapa com os centros das fotos sobre imagem de satélite.
- **Área de interesse** desenhada no mapa (vértices arrastáveis, botão direito apaga vértice). Quando ativa:
  - os produtos são recortados nela (`--boundary`);
  - só entram as fotos cuja pegada no terreno enxerga a área (processa mais rápido);
  - os pontos de controle fora da área ficam esmaecidos e não são usados.

### Pontos de controle (GCP)
- Importa **vários formatos** (ver [abaixo](#pontos-de-controle-formatos-aceitos)), detecta o sistema de coordenadas pela posição das fotos
  e corrige colunas Norte/Leste invertidas.
- Pontos com solução GNSS "Simples"/"Float" ou precisão ruim são marcados como *ignorar* automaticamente.
- **Previsão da posição do alvo** em cada foto (modelo de câmera a partir do EXIF), que se corrige sozinha com o erro
  do GPS do drone a cada marcação salva.
- **Visor de marcação** com cruzeta, minilupa e ajuste fino de 1 pixel.
- **Desfazer / refazer** (Ctrl+Z / Ctrl+Y) de importação, marcação, edição e exclusão; adicionar, editar e excluir pontos.
- Exporta `gcp_list.txt` (ODM/WebODM) e a lista de pontos em CSV.

### Parâmetros
- Perfis **Rápido** (só ortomosaico), **Padrão** e **Alta qualidade**.
- **Resolução em cm/pixel** do ortomosaico, do MDS e do MDT, sugerida a partir do GSD (1×, 2× e 4×).
- **MDT com CSF (simulação de tecido)**: no fim do processamento o solo é reclassificado e o MDT refeito; em área
  urbana densa o SMRF do ODM deixava quadras inteiras de telhados no MDT. Predefinições por tipo de terreno (área aberta,
  urbana, urbana densa/galpões, acidentado, vegetação densa); o MDT do ODM fica em `odm_dem/dtm_odm.tif`; exportação de `solo.laz`.
- Opção de usar a placa de vídeo também no alinhamento (SIFT na GPU) — **não recomendada**: gera ~2,5× mais pontos
  por foto e deixa o alinhamento cerca de 3× mais lento.
- **Tempo estimado** antes de começar, com aviso de memória e disco.
- **Nitidez das bordas do ortomosaico** (Alta · Máxima · Padrão do ODM): o ortomosaico do ODM sai de uma malha 2,5D limitada
  a 200 mil vértices e de uma nuvem densa cuja resolução é só uma fração do tamanho da foto, o que "derrete" bordas de
  telhados. A opção calcula a malha e a qualidade da nuvem pelo voo, mostra o plano e o custo de tempo, e permite não gerar o
  modelo 3D texturizado (que não influi no ortomosaico).
- **Voo RTK (DJI):** lê `RtkFlag` (fixo/flutuante), a precisão do receptor e o tipo de altitude de cada foto; com pontos de
  controle usa RTK e pontos juntos no ajuste; sem eles, aceita a ondulação geoidal N para converter altitude elipsoidal em ortométrica.
- **Produtos em SIRGAS 2000 / UTM** quando a referência vem de pontos em SIRGAS 2000 ou de RTK (só o rótulo muda; as coordenadas
  e os valores dos pixels são os mesmos).

### Processamento
- Roda num **executor independente**: fechar o navegador ou o programa não interrompe; o computador não suspende.
- Acompanhamento ao vivo: etapa atual, horário e duração de cada etapa, **previsto × real**, tempo restante e término.
- **Cancelar** e **retomar da etapa em que parou**.
- Trava de segurança: não deixa processar com menos de 3 pontos de controle bem marcados.
- Aviso na bandeja do Windows quando termina.

### Resultados
- Ortomosaico no mapa com **zoom em resolução total** (tiles gerados na hora).
- **Alertas de qualidade** automáticos: ortomosaico vazio, fotos não alinhadas, blocos separados,
  erro grande em relação ao GPS, poucos pontos de controle.
- Conferência de precisão clicando no centro dos alvos no ortomosaico (ΔE, ΔN, ΔH, RMSE).
- **Relatório PDF** completo.
- **Precisão posicional (ET-CQDG / PEC-PCD):** cada ponto marcado nas fotos é triangulado a partir das câmeras ajustadas, sem
  clicar no ortomosaico. Pontos de **checagem** (fora do ajuste) medem a exatidão; pontos de **controle** mostram o resíduo do
  ajuste. Classe PEC-PCD por escala e equidistância (90% dos pontos no PEC **e** EMQ no EP), teste de tendência (t de Student),
  pontos anômalos (t de Student com correção de Bonferroni), amostra mínima, distribuição por quadrante, CE90 e LE90.
- **Geometria da marcação:** aviso quando um ponto foi marcado só em fotos vizinhas da mesma faixa (raios quase paralelos).

---

## Requisitos

| Item | Mínimo | Máquina de referência (testada) |
|---|---|---|
| Sistema | Windows 10/11 64 bits | Windows 11 Pro |
| Processador | 4 núcleos | AMD Ryzen 7 7735HS (8 núcleos / 16 threads) |
| Memória | 16 GB | 31 GB |
| Placa de vídeo | opcional | NVIDIA RTX 4050 Laptop 6 GB (CUDA 8.9) |
| Disco | ~3 GB para o ODM + ~10–30 GB por voo | SSD |
| Navegador | Chrome, Edge ou Firefox atualizado | — |

O ODM usa a placa NVIDIA **automaticamente** na nuvem de pontos densa (OpenMVS). No alinhamento ele usa o processador,
a menos que a opção "SIFT na GPU" seja ligada (não recomendado: ganha minutos na extração e perde horas na comparação).

---

## Instalação

> Este repositório ainda não tem versões publicadas: gere o instalador com a Opção C, ou rode direto do código. As opções A e B
> valem quando houver uma Release.

### Opção A — instalador (recomendado)

1. Baixe **`Drone-Photogrammetry-Studio-Setup-<versão>.exe`** da [última versão](https://github.com/montieur/drone-photogrammetry-studio/releases/latest) e dê dois cliques.
2. Siga o assistente (Avançar → Avançar → Instalar):
   - **pasta do programa**: por padrão em `%LOCALAPPDATA%\Programs\Drone-Photogrammetry-Studio`, **sem pedir administrador**;
   - **pasta dos projetos**: o instalador **sugere o disco com mais espaço livre** (cada voo ocupa de 30 a 100 GB) e avisa se o
     caminho tiver espaços ou pouco espaço;
   - **"Baixar e instalar o OpenDroneMap agora"** (marcado): baixa ~234 MB do GitHub oficial do ODM, confere SHA-256 e assinatura
     digital e instala — o Windows pede permissão de administrador só nesse momento;
   - atalho na Área de Trabalho (opcional). O menu Iniciar ganha o programa, a pasta dos projetos e o guia.
3. Ao concluir, o programa abre. Se o OpenDroneMap não tiver sido instalado no assistente, **o programa oferece instalar na primeira abertura**.

Na primeira tela, o quadro **"Esta máquina"** confere OpenDroneMap, processador, memória, placa de vídeo e espaço no disco dos projetos.
Quando sai uma versão nova no GitHub, o topo da interface mostra **"Versão X disponível — baixar"**; para atualizar, basta rodar o
instalador novo por cima (projetos, configuração e ODM são mantidos).

**Desinstalar**: *Configurações → Aplicativos → Drone Photogrammetry Studio*. Remove o programa e o OpenDroneMap; **a pasta dos projetos é mantida**.

**Instalação silenciosa** (TI, várias máquinas):

```bat
Drone-Photogrammetry-Studio-Setup-1.3.0.exe /VERYSILENT /PROJETOS="D:\Studio-Projetos" /TASKS="odm,atalho"
```

> O instalador não tem assinatura digital de código: na primeira execução o Windows SmartScreen pode mostrar
> "O Windows protegeu o computador" — clique em **Mais informações → Executar assim mesmo**.

O que é instalado: nenhuma biblioteca extra. A interface usa o **Python que vem dentro do OpenDroneMap** (com rasterio, pyproj,
shapely, fiona, Pillow, matplotlib e fpdf2) e o **.NET Framework 4** que já faz parte do Windows 10/11.

### Opção B — pacote portátil (.zip)

1. Baixe o `.zip` da [última versão](https://github.com/montieur/drone-photogrammetry-studio/releases/latest) e extraia, por exemplo, em `C:\Studio\Fotogrametria` (sem espaços).
2. Dê dois cliques em **`Drone Photogrammetry Studio.exe`** — na primeira abertura ele oferece instalar o OpenDroneMap.
   (Ou manualmente: `powershell -ExecutionPolicy Bypass -File .\instalar_odm.ps1`.)
3. Os projetos ficam em `projetos\` ao lado do programa; para outro disco, crie `config.json`:
   ```json
   { "pasta_projetos": "D:\\Studio-Projetos" }
   ```

### Opção C — a partir do código

1. Clone o repositório e rode `instalar_odm.ps1`.
2. Compile o lançador e, se quiser, o instalador:
   ```bat
   interface\lancador\compilar.bat
   setup\compilar_setup.bat
   ```
   (o instalador precisa do Inno Setup 6: `winget install JRSoftware.InnoSetup`)
3. Ou rode sem o executável: `Abrir Interface.bat`.

Estrutura instalada:

```
Drone-Photogrammetry-Studio\
├─ Drone Photogrammetry Studio.exe     ← abre a interface (ícone na bandeja)
├─ config.json                  ← pasta dos projetos (gravado pelo instalador)
├─ instalar_odm.ps1             ← instala o ODM nativo em .\app
├─ processar.ps1                ← processamento por linha de comando
├─ Abrir Interface.bat   ← alternativa com janela de console
├─ app\                         ← OpenDroneMap
└─ interface\                   ← servidor, executor, relatório e páginas web

Studio-Projetos\                ← um subdiretório por voo (no disco escolhido)
```

---

## Como usar (os 6 passos)

1. **Projeto** — *Escolher pasta…* ou *Escolher fotos…*, dar um nome e *Criar projeto*.
2. **Fotos e área** — conferir o resumo do voo (fotos, câmera, altura, GSD). Opcional: *Desenhar área* para processar só um trecho.
3. **Pontos de controle** — *Procurar…* o arquivo de coordenadas, conferir o sistema e *Importar*. Para cada ponto:
   clicar na linha da tabela, escolher a foto na galeria e **clicar no centro do alvo**; *Enter* salva e abre a próxima foto.
   Recomendado: **5 ou mais pontos bem distribuídos, cada um em 5 ou mais fotos** (mínimo 3 × 3).
4. **Parâmetros** — perfil, resoluções, tipo de terreno; conferir o tempo estimado.
5. **Processamento** — *Iniciar processamento*. Pode fechar tudo; ao abrir de novo o acompanhamento continua.
6. **Resultados** — conferir os alertas, clicar nos alvos para medir a precisão e *Gerar relatório*.

Atalhos do visor de marcação:

| Ação | Atalho |
|---|---|
| Mover a imagem | arrastar com o botão esquerdo · setas |
| Zoom no ponto do cursor | rodinha do mouse · `+` / `-` |
| Marcar | clique (sem arrastar) |
| Ajuste fino da marcação | `Shift` + setas (1 pixel da foto) |
| Salvar / desfazer marcação não salva | `Enter` / `Esc` |
| Foto inteira / ir à previsão | `F` / `C` |
| Desfazer / refazer (pontos e marcações) | `Ctrl+Z` / `Ctrl+Y` |

---

## Pontos de controle: formatos aceitos

| Formato | Detalhes |
|---|---|
| `.txt` `.csv` `.tsv` | qualquer separador (`;` `,` tab `\|` espaços), com ou sem cabeçalho, vírgula ou ponto decimal, separador de milhar |
| `.xlsx` `.ods` | primeira planilha |
| `.kml` `.kmz` `.gpx` | marcadores/waypoints (altitude costuma ser elipsoidal — conferir) |
| `.geojson` `.json` | feições do tipo ponto |
| `.shp` `.gpkg` `.dxf` `.gml` | pontos, com o sistema lido do próprio arquivo |
| `gcp_list.txt` | formato do ODM/WebODM — importa também as **marcações nas fotos** |

Coordenadas **UTM** ou **geográficas** (graus decimais ou G°M'S"). Geográficas são convertidas para SIRGAS 2000 / UTM da zona do voo.
Cabeçalhos reconhecidos incluem `Nome/Label/Ponto`, `E/Leste/Easting/X`, `N/Norte/Northing/Y`, `H/Cota/Altitude/Altura Geoidal/Z`,
`Lat/Latitude`, `Lon/Longitude`, colunas de precisão (`Accuracy_E`, `RMS da Longitude`, `VRMS`…) e `Solução`.

---

## Produtos gerados

Dentro de `projetos\<nome>\`:

| Produto | Arquivo |
|---|---|
| Ortomosaico (GeoTIFF otimizado para nuvem) | `odm_orthophoto/odm_orthophoto.tif` |
| MDS — modelo digital de superfície | `odm_dem/dsm.tif` |
| MDT — modelo digital de terreno (CSF) | `odm_dem/dtm.tif` |
| MDT gerado pelo ODM (SMRF), para comparação | `odm_dem/dtm_odm.tif` |
| Nuvem de pontos classificada (solo = classe 2) | `odm_georeferencing/odm_georeferenced_model.laz` |
| Nuvem só do solo | `odm_georeferencing/solo.laz` |
| Modelo 3D texturizado | `odm_texturing/odm_textured_model_geo.obj` |
| Relatório técnico do ODM | `odm_report/report.pdf` |
| **Relatório** | `relatorio_studio/Relatorio_<nome>.pdf` |
| Pontos de controle usados | `gcp_list.txt` |

---

## Relatório

PDF gerado no passo 6, com capa e identidade visual:

1. **Resumo** — voo (data, horário, duração, câmera, fotos, altura, GSD), processamento (início, fim, tempo de execução,
   perfil, fotos usadas e alinhadas, pontos de controle) e produtos (resoluções, área, sistema de coordenadas, classificação do solo).
   **Alertas de qualidade** em destaque, quando houver.
2. **Voo e cobertura** — mapa do voo com pontos de controle e área de interesse; **mapa de sobreposição** (quantas fotos veem cada
   ponto do terreno) com estatísticas.
3. **Produtos** — ortomosaico com pontos, MDS e MDT com relevo sombreado, escala e norte.
4. **Pontos de controle e precisão** — tabela de pontos, ajuste do ODM (erro médio, CE90, LE90), conferência ponto a ponto
   (ΔE, ΔN, ΔH, RMSE) e **classificação PEC-PCD (ET-CQDG)** por escala (1:500 a 1:10.000) e por equidistância de curvas.
5. **Processamento** — tempo por etapa, parâmetros do ODM, histórico de processamentos e computador usado.

### Relatório de pontos de checagem

Um segundo PDF, no mesmo padrão visual, dedicado só aos pontos de checagem (botão na caixa de precisão do passo 6). Traz o resumo e o método (com ou sem pontos de controle no ajuste), os resultados e a classe PEC-PCD, uma ficha por ponto (E, N e H medidos em campo, RMS e solução do receptor, discrepância modelo menos campo e recortes das fotos com a marcação) e as observações e limitações. Exige a análise de precisão calculada e pelo menos um ponto de checagem marcado em 2 ou mais fotos.


> Para uma avaliação de precisão independente, marque alguns pontos como **checagem**: eles ficam fora do ajuste e entram só na conferência.

---

## Estimativa de tempo

- Modelo por etapa em segundos por foto, ajustado por perfil, resolução das fotos, processadores, uso da GPU, MDS/MDT e MDT com CSF.
- **Aprende com a máquina**: cada processamento concluído grava os tempos reais em `interface/desempenho.json`; as próximas estimativas usam
  a razão real ÷ previsto de cada etapa.
- Durante o processamento, as etapas já concluídas corrigem a previsão das que faltam.

Referência medida na máquina de referência: alinhamento (DSPSIFT, CPU) ≈ 9 s por foto de 20 MP; voo urbano de 412 fotos
(perfil Padrão, MDS/MDT a 50 cm) ≈ 3 h no total.

---

## Processamento independente da interface

```mermaid
flowchart LR
  N[Navegador<br/>interface web] -- HTTP local --> S[servidor.py<br/>127.0.0.1:8765]
  B[Drone Photogrammetry Studio.exe<br/>bandeja do Windows] -- liga/desliga --> S
  S -- "pedido (studio_execucao.json)" --> E[executor.py<br/>processo desvinculado]
  E -- run.bat --> O[OpenDroneMap 3.6.2]
  E -- "studio_status.json<br/>processamento.log" --> P[(projetos/&lt;nome&gt;)]
  S -- lê status e registro --> P
```

- O servidor só escreve o pedido; o **executor** roda o ODM e grava o estado em arquivos dentro do projeto.
- Fechar o navegador, o servidor ou o programa da bandeja **não** interrompe o processamento.
- Se o computador desligar no meio, o estado vira *interrompido* e dá para **retomar da etapa** em que parou.
- Cancelar cria o arquivo `studio_cancelar`; o executor encerra a árvore de processos do ODM em até 1 s.
- Na comparação de fotos do OpenSfM o executor limita as tarefas paralelas a 4 (no Windows essa etapa roda em threads
  de um só processo e, acima de 4, a vazão desaba: 0,4 s por par com 4, mais de 2 s com 6 ou 14). As outras etapas usam todas.
- Ao final, o executor faz os **ajustes do programa**: solo e MDT refeitos com CSF, reamostragem do MDS/MDT para a resolução
  pedida e exportação de `solo.laz`.

---

## Linha de comando

Sem a interface, com parâmetros ajustados para a máquina de referência:

```powershell
.\processar.ps1 -Projeto nome_do_voo                  # padrão
.\processar.ps1 -Projeto nome_do_voo -Perfil rapido   # só ortomosaico
.\processar.ps1 -Projeto nome_do_voo -Perfil alta -Extras '--gcp','C:\gcp_list.txt'
```

As fotos devem estar em `projetos\<nome>\images\`.

---

## Arquitetura e estrutura do repositório

```
interface/
├─ servidor.py        servidor HTTP local: projetos, EXIF, ROI, pontos de controle, previsão de alvos,
│                     parâmetros, estimativa, acompanhamento, tiles, conferência e relatório
├─ executor.py        roda o ODM desvinculado da interface; status, cancelamento, ajustes finais
├─ estimativa.py      modelo de tempo por etapa com calibração pela máquina
├─ precisao.py        precisão posicional: triangulação dos pontos, PEC-PCD, tendência e anomalias
├─ relatorio.py       relatório PDF (fpdf2 + matplotlib), classificação PEC-PCD
├─ web/               index.html, app.js, estilo.css, logo.png
└─ lancador/          PhotogrammetryStudio.cs (programa da bandeja), compilar.bat, studio.ico
tests/                90 testes (unittest) e teste de fumaça do servidor HTTP; rodam na CI do GitHub
setup/                instalador (Inno Setup) e publicação: PhotogrammetryStudio.iss, compilar_setup.bat, publicar_versao.ps1
img/             prints desta documentação (refazer: docs/capturar_prints.ps1 + preparar_prints.py)
instalar_odm.ps1      instala o ODM nativo em .\app
processar.ps1         processamento por linha de comando
Abrir Interface.bat
VERSION · CHANGELOG.md
```

- O servidor e o executor rodam com o **Python embutido no ODM** (`app\venv`), que já traz `exifread`, `pyproj`, `rasterio`,
  `shapely`, `fiona`, `Pillow`, `matplotlib` e `fpdf2` — nada extra para instalar.
- O mapa usa [Leaflet](https://leafletjs.com/) com imagem Esri World Imagery e OpenStreetMap.

---

## Solução de problemas e lições aprendidas

| Situação | Causa | O que fazer |
|---|---|---|
| Ortomosaico "miniatura" / quase vazio, erro de centenas de metros | Georreferenciamento com **1 só ponto de controle** (o ODM não consegue escala e rotação e segue mesmo assim) | Use ≥ 3 pontos (ideal 5+) bem distribuídos; a interface agora bloqueia e alerta |
| "Map data not yet available" no mapa | A Esri não tem imagem nesse zoom na região | O mapa de fundo é ampliado a partir do nível 18; o ortomosaico tem zoom próprio |
| Foto `._DJI_…JPG` "corrompida" | Arquivo de metadados do macOS em cartão de memória | Ignorado e movido para `extras` automaticamente |
| Placa de vídeo parada no alinhamento | O método padrão (DSPSIFT) é só CPU | Normal; a GPU entra na nuvem densa |
| Alinhamento levando muitas horas | Comparação de fotos com tarefas paralelas demais e/ou "SIFT na GPU" (26 mil pontos por foto) | Tratado na 1.2.0 (limite de 4 tarefas); deixe "SIFT na GPU" desligado |
| MDT com quarteirões/edificações | O SMRF do ODM classifica telhados contíguos como solo | Use o método do MDT "Studio — CSF" (padrão desde a 1.2.0) |
| Bordas de telhados "derretidas" no ortomosaico | Malha 2,5D limitada a 200 mil vértices e nuvem densa pouco densa para o tamanho da foto | Nitidez das bordas em **Alta** (padrão desde a 1.3.0) |
| Projeto "inacessível" na lista | Unidade externa ou de rede desconectada, ou pasta movida por fora do programa | Reconecte a unidade ou use *Localizar…* |
| "Error rectifying ground … Invalid \escape" no registro | Defeito do ODM 3.6.2 no Windows na retificação do solo | A interface não usa mais `--pc-rectify`; o CSF cobre o caso |
| Alerta "ponto de controle … ficou a X m" | Coordenada de outro lugar ou alvo marcado errado | Confira croqui e marcação; se preciso, mude o papel do ponto para "checagem" ou "ignorar" |
| `winrun.bat não é reconhecido` | Variável `NoDefaultCurrentDirectoryInExePath` herdada | Tratado: o executor remove a variável do ambiente do ODM |
| Processamento "concluído" sem produtos | O `run.bat` do ODM sempre sai com código 0 | Tratado: sucesso só com a linha final do ODM + alertas de qualidade |
| Pouco espaço em disco | Voos grandes geram dezenas de GB | Use `-PastaProjetos` em outro disco (linha de comando) ou mova a pasta `projetos` |

---

## Testes

A suíte usa só a biblioteca padrão do Python (`unittest`) e dados sintéticos:

```powershell
python -m pip install -r requirements-dev.txt        # só fora do Python do ODM, que já traz tudo
python -W error::ResourceWarning -m unittest discover -s tests -v
```

Cobre a estimativa de tempo, a precisão posicional (PEC-PCD, tendência, anomalias), o registro de projetos
(mover, localizar, vincular, criar em outro local, unidade lenta), o plano das bordas, a leitura de RTK e de arquivos de
pontos, e sobe o servidor HTTP de verdade para consultar as rotas. A integração contínua roda isso e a análise estática
(`pyflakes`) a cada envio.

---

## Versões

Histórico completo em [CHANGELOG.md](../CHANGELOG.md). Versão atual: **1.3.0** (exibida no topo da interface).

---

## Créditos e licenças de terceiros

| Componente | Uso | Licença |
|---|---|---|
| [OpenDroneMap](https://github.com/OpenDroneMap/ODM) | motor de fotogrametria (instalado à parte) | AGPL-3.0 |
| [Leaflet](https://leafletjs.com/) | mapas na interface (CDN) | BSD-2-Clause |
| Esri World Imagery / OpenStreetMap | mapas de fundo | termos de uso Esri / ODbL |
| fpdf2, matplotlib, rasterio, pyproj, shapely, fiona, Pillow | relatório e geoprocessamento (via Python do ODM) | LGPL-3.0 / PSF / BSD / MIT |
| DejaVu Sans | fonte do relatório | Bitstream Vera / domínio público |

Desenvolvido por [montieur](https://github.com/montieur) a partir de trabalho real de levantamento no Brasil.
