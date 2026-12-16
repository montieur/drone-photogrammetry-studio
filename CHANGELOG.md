# Histórico de versões

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/); versões seguem [SemVer](https://semver.org/lang/pt-BR/).

## [Não lançado]

Alterações depois da 1.3.0 (a versão publicada continua sendo a 1.3.0; o 1.3.x ou 1.4.0 só sai depois do teste com voo RTK).

### Adicionado
- **True ortho (opcional)**, passo 6: refaz o ortomosaico escolhendo, para cada célula, a foto que a enxerga (z-buffer de
  visibilidade sobre o MDS, com bordas de edificação afiadas), em processo à parte sobre o projeto concluído, sem alterar
  os produtos do ODM. Vazios pequenos e finos são preenchidos pela vizinhança; vazios grandes ficam transparentes e viram
  polígonos de baixa confiança (`baixa_confianca.gpkg`).
  - Foto dominante da vizinhança (7 × 7) contra faixas de outra foto na borda dos telhados.
  - Suavização do serrilhado das bordas de edificação e equalização de exposição pelo ortomosaico do ODM.
  - Mapas de diagnóstico por célula: foto de origem (`fonte_foto.tif` e `.json`) e ângulo de visada (`angulo_foto.tif`).
  - Processar só uma janela do projeto (amostras), sem tocar no resultado completo.
  - Contorno retilíneo de edificações: experimental e **desligado** por padrão (não melhorou a retilinearidade medida).
  - **Modo híbrido de vegetação** (opcional, desligado): copas altas e verdes usam a textura do ortomosaico do ODM.
  - **Fachadas verticais transparentes** (opcional): deixa sem dado a faixa de paredes quase verticais; cria contornos
    transparentes ao longo dos telhados.
  - O EPSG vem da própria ortofoto (só aceita projetada em metros), e não do projeto.
- **Ortomosaico pela malha 3D completa** (`--use-3dmesh`), marcado como não recomendado após teste.
- **Memória virtual:** aviso antes de processar quando a memória virtual livre é baixa e diagnóstico de arquivo de
  paginação inativo.
- **Nuvens LAS 1.4** declaram a altura elipsoidal SIRGAS 2000.
- A interface não mostra mais o desenho que o ODM imprime ao terminar.

### Corrigido
- Importação de pontos RTX, nome do ponto pelo identificador, só pontos de checagem sem exigir controle e leitura do EXIF
  da Mavic 3E.
- Botão do relatório de checagem chamava a rota que registra marcação de ponto.
- O processamento sobrevive à morte do executor e avisa quando o disco enche; retomar refaz só os ajustes finais, com
  vigia do disco do sistema e registro de tempos.
- True ortho: resultado anterior aberto no QGIS não derruba mais o fim do processamento (o resultado completo fica
  gravado ao lado, com aviso).

### Medido
- Em um voo real (Mavic 3E, sem RTK), a retilinearidade de arestas de edificação do true ortho (mediana de 1,85 cm)
  não melhorou em relação à do ODM (1,20 cm). O ganho é visual: sem halo nas copas e sem telhado estourado.
- A validação do domínio da lente Brown, proposta por uma análise externa, afetou 0,0016% das células e foi descartada.
- Precisão do alinhamento em um voo real (628 fotos, sem RTK, 5 pontos RTX; só alinhamento, 2 pontos de
  checagem marcados à mão com cerca de 2 px de incerteza; indicativo, não formal):
  - Controles C1–C3, checagem C4 e C5: EMQ planimétrico 7,5 cm (CE90 8,9 cm); altura +0,93 e +0,80 m (EMQ 0,87 m).
    Sem pontos de controle o erro planimétrico era de cerca de 4,8 m.
  - Controles C2–C4, checagem C1 e C5: EMQ planimétrico 5,0 cm (CE90 6,1 cm); altura −0,86 e −0,57 m (EMQ 0,73 m).
  - O sinal do erro de altura inverteu quando os controles mudaram, nas duas configurações com os pontos de checagem
    fora do polígono dos controles: indica deformação vertical do modelo (cerca de 1 m a algumas centenas de metros dos
    controles), não deslocamento fixo da referência de altura. Marcar mais fotos em ângulos abertos (até 64°) não
    alterou o resultado. Recomendação: pontos de controle nas bordas da área; sem RTK, a altura só vale perto deles.

## [1.3.0] — 2026-11-29

Precisão posicional conforme as normas brasileiras e preparação para voos RTK.

### Adicionado
- **Relatório de pontos de checagem (PDF)**: gerado pelo próprio programa, no mesmo padrão do relatório de processamento. Traz o resumo e o método (com ou sem pontos de controle), os resultados por ponto e a classe PEC-PCD, uma ficha por ponto (coordenadas, RMS e solução do receptor, discrepância modelo menos campo e recortes das fotos com a marcação) e as observações e limitações. Só é gerado com a análise de precisão em dia.
- **Só alinhar e ajustar as câmeras** (passo 4): para na aerotriangulação, sem nuvem densa, ortomosaico, MDS nem MDT. É o suficiente para a análise de precisão e leva uma fração do tempo.
- **Análise de precisão posicional (ET-CQDG / PEC-PCD)** no passo 6 e no relatório: cada ponto marcado nas fotos é
  triangulado a partir das câmeras ajustadas (sem cliques no ortomosaico). Separa pontos de **checagem** (independentes,
  medem a exatidão do produto) de pontos de **controle** (resíduo do ajuste) e aplica:
  - classe PEC-PCD por escala e equidistância com os dois critérios (90% dos pontos até o PEC e EMQ até o EP);
  - teste de tendência (t de Student, 90%) por componente E, N e H;
  - discrepâncias anômalas (3 desvios-padrão, sem o próprio ponto) e classificação recalculada sem elas;
  - amostra mínima (20 pontos para classificação formal; abaixo disso, "indicativo");
  - distribuição dos pontos por quadrante, CE90 e LE90.
  Pontos de checagem podem ser marcados depois do processamento, sem processar de novo.
- **Geometria da marcação**: aviso quando um ponto foi marcado só em fotos vizinhas da mesma faixa (raios quase paralelos,
  altitude mal determinada). No voo de teste, dos dois pontos com 9–10° um ficou com 22 cm de resíduo vertical e o outro com 1,7 cm; os de 16–17° ficaram em até 3,3 cm.
- **Voos RTK (DJI)**: leitura de RtkFlag (fixo/flutuante/simples), precisão do receptor (RtkStdLon/Lat/Hgt) e tipo de
  altitude; resumo no passo 2 e opções no passo 4. Com 90%+ das fotos em solução fixa:
  - com pontos de controle, ajuste conjunto RTK + pontos (`--force-gps`; o OpenSfM estima o viés entre GPS e modelo);
  - sem pontos de controle, ondulação geoidal N opcional para converter altitude elipsoidal em ortométrica (`--gps-z-offset`).
- **Mover projeto para outro lugar** (outro disco, unidade externa) sem perder a referência: botão "Mover…" em cada
  projeto. No mesmo disco é instantâneo; entre discos copia em segundo plano, confere arquivo por arquivo e só então apaga a
  pasta antiga. O registro fica em `studio_projetos_externos.json` na pasta dos projetos (mantido em reinstalações) e os
  caminhos absolutos gravados pelo ODM são corrigidos (retomar processamento continua funcionando). Projeto com a unidade
  desconectada aparece como inacessível, com "Localizar…" e "Remover da lista" (nunca apaga em unidade sem Lixeira).
  "Abra a pasta do projeto" adiciona à lista um projeto que já está em outra pasta (ex.: cópia de um colega).
- **Onde criar o projeto**: campo no "Novo projeto" para criar direto em outra pasta ou disco (a última escolha fica salva),
  com espaço livre do local e checagem de espaço para as fotos; o projeto fica registrado como os movidos.
- **Produtos em SIRGAS 2000 / UTM** quando a referência vem de pontos em SIRGAS 2000 ou de RTK: ortomosaico, MDS, MDT e
  nuvens LAZ recebem o EPSG 319xx da zona. As coordenadas não mudam (o ODM converte SIRGAS 2000 → WGS 84 pela
  transformação nula); conferido pixel a pixel.

## [1.2.0] — 2026-10-15

Ajustes a partir de um processamento real de 412 fotos (Mavic 3E) que levou 16 h, 12 delas comparando fotos.

### Corrigido
- **Alinhamento muito mais rápido:** a comparação de fotos do OpenSfM passa a usar no máximo 4 tarefas paralelas
  (as demais etapas continuam com todas). No Windows essa etapa roda em threads de um só processo e, acima de 4,
  a vazão desaba (medido: 0,4 s por par com 4 tarefas; mais de 2 s por par com 6 ou 14).

### Alterado
- Versão pública do projeto: nome, logotipo e nomes de arquivos internos neutros (`studio_*.json`, `studio.json`, `Abrir Interface.bat`).
  Projetos criados por versões anteriores usam outro prefixo nos arquivos de estado e precisam ser renomeados para `studio_*`.

### Corrigido
- **Pontos anômalos na análise de precisão:** o critério de "3 desvios-padrão" acusava ponto bom em quase metade dos
  conjuntos de ~12 pontos (3 componentes x n pontos testes). Agora é um teste t de Student com correção de Bonferroni:
  a chance de alarme falso no conjunto todo é de 5%, e um erro grosseiro continua sendo apontado.
- **Unidade de rede desconectada:** um projeto guardado numa unidade que não responde deixava o programa esperando dezenas
  de segundos (a lista de projetos inteira travava). A verificação agora tem prazo de 3 s e o projeto aparece como inacessível.
- Arquivos `VERSION` abertos sem fechar e importações sem uso.

### Adicionado
- **Suíte de testes automatizados** (90 testes, `python -m unittest discover -s tests`) e integração contínua no GitHub
  (análise estática, sintaxe do JavaScript e testes a cada envio).
- **Nitidez das bordas do ortomosaico** (passo 4): corrige o "derretimento" de telhados e muros. O ODM desenha o ortomosaico
  sobre uma malha 2,5D limitada a 200 mil vértices e feita de uma nuvem densa cuja resolução é só uma fração do tamanho da
  foto (nas câmeras de mais de 42 MP, a metade). Teste com o Zenmuse L3 (20 fotos de 100 MP): malha de 1,5 milhão de vértices
  endireitou a textura; nuvem densa em "alta" (mapas de 11 cm no terreno em vez de 23 cm) endireitou a geometria do telhado.
  A opção calcula sozinha a malha e a qualidade da nuvem pelo tamanho do voo e do GSD, mostra o plano e avisa quando o custo é
  alto (Alta · Máxima · Padrão do ODM). Opção para não gerar o modelo 3D texturizado (que não influi no ortomosaico).
  Testada em 20 fotos de 100 MP; voos grandes (centenas de fotos) ainda não foram testados com malhas acima de 1,5 milhão.
- **MDT refeito com CSF (simulação de tecido)** no fim do processamento, com predefinição por tipo de terreno.
  Em área urbana densa o SMRF do ODM classificava 71% da nuvem como solo e deixava as quadras no MDT; com o CSF
  as edificações saem e o relevo fica. Mantém as classes de edificação e vegetação da IA do ODM, gera o
  `solo.laz` a partir do solo novo e guarda o MDT do ODM em `odm_dem/dtm_odm.tif`. Escolha no passo 4
  ("Método do MDT"); ~2 min a mais para 412 fotos.
- **Alerta de ponto de controle destoante** no passo 6 e no relatório: aponta o ponto que ficou longe de onde o
  modelo o coloca (ex.: coordenada de outro lugar ou alvo marcado errado), com os valores e o que fazer.

### Removido
- Opção "Retificar o solo": no Windows o ODM 3.6.2 falha nessa etapa (caminho com barras invertidas dentro de um
  JSON) e segue sem retificar; o MDT com CSF cobre o mesmo problema.

### Alterado
- Opção "SIFT na placa de vídeo" marcada como não recomendada: gera ~2,5× mais pontos por foto, deixa o alinhamento
  cerca de 3× mais lento e usa bem mais memória.
- Estimativa de tempo com os tempos reais medidos por etapa; o efeito da opção de GPU entra na previsão, e
  processamentos anteriores à correção não distorcem a calibração do alinhamento.

## [1.1.2] — 2026-10-14

### Corrigido
- Acentuação nas janelas do PowerShell (instalação do OpenDroneMap, processamento por linha de comando):
  os scripts `.ps1` agora são gravados em UTF-8 com BOM, que o PowerShell 5 do Windows exige.
- Notas das versões publicadas sem caracteres trocados.

## [1.1.1] — 2026-10-14

### Alterado
- Instaladores publicados no repositório público **montieur/studio-fotogrametria-instalador** (sem código nem prints);
  o código continua em repositório privado.
- O aviso de versão nova e os links de download apontam para o repositório público de instaladores.
- Exemplos e textos distribuídos com o programa usam nomes genéricos, sem dados de projetos de clientes.

### Adicionado
- `setup/publicar_versao.ps1`: compila e publica uma versão nos dois repositórios com um comando.

## [1.1.0] — 2026-10-14

### Adicionado
- **Instalador `STUDIO-Fotogrametria-Setup.exe`** (Inno Setup): assistente em português, instala por usuário sem pedir
  administrador, atalhos no menu Iniciar e na Área de Trabalho, registro em "Aplicativos" com desinstalador
  (remove programa e ODM, mantém os projetos), instalação silenciosa com `/PROJETOS=` e `/TASKS=`.
- **Pasta dos projetos escolhida na instalação** (sugere o disco com mais espaço livre; avisa espaço insuficiente e
  caminhos com espaços), gravada em `config.json`.
- **Instalação do OpenDroneMap integrada**: opção no assistente e, se faltar, oferta na primeira abertura do programa.
  `instalar_odm.ps1` baixa pelo BITS (com progresso), retoma download existente e mantém a janela aberta em caso de erro.
- **Ficha "Esta máquina"** no passo 1: OpenDroneMap, processador, memória, placa de vídeo e disco dos projetos.
- **Aviso de versão nova** no topo da interface (consulta as Releases do GitHub a cada 6 h).

## [1.0.1] — 2026-10-14

### Alterado
- Arrasto no visor de marcação: por padrão a vista segue o mouse (arrastar para a direita mostra o que está à direita);
  o botão ⇄ troca para "foto segue o mouse" e a escolha fica salva no navegador.
- README com prints novos em alta resolução de um voo real (2×, uma tela por seção) e detalhe do visor com cruzeta e minilupa.

### Adicionado
- Endereço da interface pode abrir uma tela direto: `?projeto=<nome>&passo=<1-6>&ponto=<ponto>`.
- `docs/capturar_prints.ps1` e `docs/preparar_prints.py` para refazer os prints da documentação.

## [1.0.0] — 2026-10-14

Primeira versão publicada.

### Adicionado
- Visor de marcação de pontos de controle em canvas: arrastar e zoom no cursor como num mapa, **cruzeta** acompanhando o cursor,
  **minilupa** com cruz central e coordenadas, ajuste fino com Shift + setas, atalhos F (foto inteira) e C (previsão).
- Cache das fotos abertas no servidor (recortes do visor em ~80 ms).
- Versão exibida no topo da interface (`VERSION`) e rota `/api/versao`.
- `instalar_odm.ps1`: instala o ODM 3.6.2 nativo conferindo SHA-256 e assinatura digital.
- README completo com telas, e este histórico.

### Corrigido
- Rotas de um projeto excluído/renomeado em outra janela passam a responder "projeto não existe" em vez de dados vazios.

## [0.7.0] — 2026-10-14

### Adicionado
- Resolução em cm/pixel por raster (ortomosaico, MDS, MDT), sugerida pelo GSD; reamostragem final do raster mais grosso.
- Classificação do solo (SMRF) com predefinições por tipo de terreno, retificação do solo e exportação de `solo.laz`.
- Conferência automática dos produtos ao final, com **alertas de qualidade** na interface e no relatório.
- Trava: não processa com menos de 3 pontos de controle marcados em 3 ou mais fotos.

### Corrigido
- Arquivos `._*` do macOS deixam de ser tratados como fotos.
- Relatório não trava mais com imagens gigantes do ODM.
- Mapa de fundo limitado ao nível 18 (sem quadros "Map data not yet available").

## [0.6.0] — 2026-10-14

### Adicionado
- Estimativa de tempo por etapa antes e durante o processamento, com calibração pelos tempos reais da máquina.
- Medidor da placa de vídeo no acompanhamento; opção de SIFT na GPU no alinhamento.
- Relatório com data, horário e duração do voo e tempo de execução.

## [0.5.0] — 2026-10-14

### Adicionado
- Importação de pontos de controle em vários formatos (TXT, CSV, TSV, XLSX, ODS, KML/KMZ, GeoJSON, GPX, SHP, GPKG, DXF, gcp_list).
- Desfazer/refazer, edição, criação e exclusão de pontos; exportação de gcp_list e CSV.
- Filtro de pontos e fotos pela área de interesse nos passos seguintes.
- Zoom até o nível 24 e ortomosaico em resolução total por tiles.
- Relatório PDF STUDIO com sobreposição, MDS/MDT, precisão e classificação PEC-PCD.
- Escolha de pasta/fotos/arquivo pela janela nativa do Windows.

## [0.4.0] — 2026-10-14

### Adicionado
- Gerenciamento de projetos: renomear, duplicar, adicionar fotos, limpar resultados, excluir para a Lixeira.
- Área de interesse desenhada no mapa (recorte dos produtos e seleção de fotos).
- Executor independente: o processamento sobrevive ao fechamento da interface; cancelar e retomar da etapa;
  impede a suspensão do computador; aviso de término na bandeja.

### Corrigido
- O ODM não iniciava quando o ambiente herdava `NoDefaultCurrentDirectoryInExePath`.
- Falhas eram exibidas como "concluído" (o `run.bat` do ODM sempre sai com código 0).

## [0.3.0] — 2026-10-14

### Adicionado
- Identidade visual STUDIO (logo e paleta #029cfe, #28b0e5, #6cd8b6, #90ec9e).
- `STUDIO Fotogrametria.exe`: lançador sem console, ícone na bandeja, instância única.

## [0.2.0] — 2026-10-14

### Adicionado
- Interface web em 6 passos sobre o ODM nativo.
- Marcação de pontos de controle com previsão da posição do alvo a partir do EXIF e correção do viés do GPS.

## [0.1.0] — 2026-10-14

### Adicionado
- ODM 3.6.2 nativo para Windows (sem Docker/VM) e `processar.ps1` com perfis ajustados à máquina.
