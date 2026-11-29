# Notas de engenharia

O que os voos reais ensinaram a este projeto, com as medições por trás de cada decisão. Equipamento usado em todos os tempos: Ryzen 7 7735HS (8 núcleos / 16 threads),
31 GB de RAM, RTX 4050 Laptop de 6 GB, Windows 11, ODM 3.6.2. Voos: um levantamento urbano de 412 fotos com câmera de 20 MP (chamado de *voo A* abaixo) e um
trecho de 20 fotos de uma câmera de 100 MP com RTK (*voo B*). Onde um resultado é parcial, o texto diz.

## 1. A comparação de feições desaba acima de quatro threads no Windows

**Sintoma.** O voo A levou 16 h 20 min. Doze horas foram do `match_features` do OpenSfM: 4.222 pares a 10,4 s por par, processador a ~25%, 14 tarefas configuradas.

**Medição.** Os mesmos pares, reexecutados fora do ODM com `match_images_with_pairs` e um amostrador de pilha:

| Threads | 150 pares | Por par |
|---|---|---|
| 1 | 146,9 s | 0,98 s |
| 2 | 84,6 s | 0,56 s |
| 4 | 61,0 s | **0,41 s** |
| 6, 8, 14 | não terminou em 300 s | > 2 s |

Um microteste só da busca FLANN do OpenCV mostra o mesmo formato (vazão em buscas/s: 3,1 → 6,0 → **10,3** com 4 threads → 8,1 com 6 → 8,4 com 8). O amostrador
mostrou as tarefas gastando o tempo dentro de `cv2.flann` `knnSearch`. No Windows o OpenSfM faz a comparação em threads de um único processo, então acima de ~4
threads elas disputam recursos em vez de escalar. Um segundo fator, não resolvido: uma execução de 400 pares com 4 threads caiu para 0,8 s por par enquanto o
processo Python crescia até 7 GB e a memória livre caía para ~4 GB de 31 GB.

**Escolha que contribuiu.** O "SIFT na GPU" (PopSift) extraiu 17 a 39 mil pontos por foto (mediana de 26 mil), contra exatamente 10.000 do DSPSIFT padrão. O custo da
comparação cresce mais que linearmente com os pontos, e o bloco terminou com 1,18 milhão de pontos e 5,3 milhões de observações. A GPU economizou ~10 minutos de extração e
custou horas depois, então a interface agora marca a opção como não recomendada.

**Correção.** `executor.LimiteComparacao` define `processes: 4` no `config.yaml` do OpenSfM quando a extração de feições começa e restaura o valor original na linha
`Matching N image pairs`, de modo que todas as outras etapas mantêm a concorrência total. Verificado reexecutando o log real pela classe. Uma nova execução completa do
voo A depois da correção não foi feita; o tempo de comparação projetado é 4.222 × 0,4 a 0,8 s ≈ 30 a 60 minutos. No voo B, onde o limite estava ativo, o alinhamento inteiro levou 5,4 minutos.

## 2. Bordas do ortomosaico: a malha e a nuvem importam

**O que o ODM faz.** O ortomosaico é desenhado sobre uma *malha 2,5D* construída a partir da nuvem filtrada: cria-se um raster de MDS a partir da nuvem, ele é suavizado e
transformado em malha com no máximo `--mesh-size` vértices (padrão 200.000, e 300.000 no perfil "alta qualidade"). A resolução da própria nuvem vem dos mapas de profundidade
do OpenMVS, cuja largura o ODM define como `max_dim × {medium 0,125, high 0,25, ultra 0,5}`, vezes 0,5 acima de 42 MP (×2 abaixo de 6 MP):

| Voo | Imagem | Qualidade | Mapa de profundidade | Tamanho no terreno de um pixel do mapa |
|---|---|---|---|---|
| A | 5280 px | medium | 660 px | 28 cm |
| B | 12288 px | medium | 768 px | 23 cm |
| B | 12288 px | high | 1536 px | 11 cm |

**Experimento** (mesmo voo B, só as etapas finais refeitas numa cópia):

| Variante | Malha | Nuvem | Tempo | Resultado |
|---|---|---|---|---|
| Original | 200 mil vértices | 1,7 M de pontos | 26 min (com modelo 3D) | pontas de telhado arredondadas, textura "escorrendo" para o chão |
| V1 | 1,5 M | a mesma nuvem | 12 min | textura e bordas mais retas; contorno do telhado inalterado |
| V2 | 1,5 M | 6,9 M de pontos (qualidade high) | 27 min | contornos de telhado viram linhas retas |

Um MDS local de 10 cm tirado direto de cada nuvem deixou o ponto claro: a nuvem da V1 é idêntica à original (mesmo contorno arredondado), e só a geometria da V2 mudou.
Conclusão: o limite da malha esconde o problema em parte; a resolução da nuvem é a causa de fundo em câmeras de alta resolução.

**Relações medidas em quatro processamentos** (usadas pelo planejador e pelo estimador): a nuvem tem ≈ 0,2 ponto por pixel de mapa de profundidade somado em todas as fotos
(1,71 M / 7,9 MP; 6,86 M / 31,5 MP; 25 M / 135 MP), e a reconstrução densa custa ≈ 25 s por megapixel de mapas de profundidade (voo A: 67 min / 135 MP; voo B high: 11,7 min / 31,5 MP).

**Planejador** (`servidor.plano_bordas`): sobe a qualidade da nuvem enquanto o tamanho no terreno de um pixel do mapa de profundidade estiver acima de 12 cm *e* o tempo previsto da nuvem
densa estiver abaixo de 90 min; dimensiona a malha em 0,9 × o número esperado de pontos da nuvem, limitada a 2 M (4 M no modo "máxima"). Para o voo A só consegue aumentar a malha
(subir a nuvem levaria ~4 h).
**Conferência do estimador:** tempo da nuvem densa previsto/real: voo A 56 / 67 min; voo B medium 3,6 / 2,0 min; voo B high 13,4 / 11,7 min (o modelo anterior, baseado nos
megapixels das fotos, previa 16 min para o B).
**Não validado:** malhas acima de 1,5 M de vértices em voos de centenas de fotos (memória da texturização).

## 3. MDT: filtros de solo em quadras urbanas densas

O ODM classifica em duas passagens: um Simple Morphological Filter para o solo e depois o OpenPointClass (modelo de aprendizado de máquina) para edificações e vegetação. No voo A o SMRF
rotulou 17,7 M de 25,0 M de pontos (71%) como solo, incluindo telhados de casas geminadas. Aumentar a janela do SMRF de 35 m para 80 m e 150 m deixou as quadras no lugar.

Um Cloth Simulation Filter (`filters.csf` do PDAL) com tecido de 2 m e rigidez 3 (testado primeiro numa nuvem amostrada a 25 cm e depois na nuvem inteira: 51 s, 4,2 GB de RAM) deu, na nuvem inteira:

| | Solo | Não classificado | Vegetação | Edificação |
|---|---|---|---|---|
| ODM (SMRF) | 17.747.718 | 134.530 | 1.009.527 | 6.149.455 |
| CSF 2 m (classes de edificação/vegetação do ODM mantidas) | 11.894.579 | 6.073.284 | 996.872 | 6.076.495 |

Em sete pontos levantados, o EMQ do MDT menos a referência foi 0,33 m antes e depois, então a melhora é a remoção das edificações, não uma mudança na altura do terreno. O MDT é
construído por triangulação de Delaunay dos pontos de solo, levemente suavizado (gaussiana de 1 px que respeita células vazias) e recortado pelo contorno do projeto; o original fica guardado como `dtm_odm.tif`.
Predefinições por tipo de terreno ajustam o tamanho do tecido (1 m aberto, 2 m urbano, 3 m denso/galpões) e a rigidez (1 declives … 3 plano). O `--pc-rectify` do próprio ODM falha no Windows
(monta uma cadeia JSON com caminho de barras invertidas sem escape em `ground_rectification/io/las_io.py`) e deixou de ser solicitado.

## 4. Precisão posicional como a norma brasileira pede

**Triangulação.** Um ponto de controle ou de checagem marcado em ≥ 2 fotos é intersectado (mínimos quadrados, ponto mais próximo de todos os raios) usando as câmeras *como ajustadas*, no
referencial topocêntrico do OpenSfM; o `reconstruction.json` convertido para UTM que o ODM grava deriva até 0,2 m, por isso não é usado. Os resíduos reproduzem os do próprio ODM com diferença de milímetro.

**Avaliação (ET-CQDG / Decreto 89.817).** Uma classe exige **os dois**: 90% dos erros dentro do PEC **e** EMQ dentro do EP. Os limites são em milímetros na escala do mapa para a planimetria
(A 0,28/0,17, B 0,5/0,3, C 0,8/0,5, D 1,0/0,6) e frações da equidistância das curvas para a altimetria (A 0,27/0,17 … D 0,75/0,5). Só os pontos que *não* entraram no ajuste contam como avaliação
independente; menos de 20 pontos é rotulado como indicativo; o teste de tendência é um t de Student bilateral a 90%; a cobertura é contada por quadrante.

**Um defeito que os testes acharam.** A primeira regra de anômalos marcava pontos além de 3 desvios-padrão dos demais, por componente. Com três componentes vezes n pontos, os falsos alarmes eram frequentes. Simulando
1.000 conjuntos de erros normalmente distribuídos:

| Pontos | Regra antiga: conjuntos com falso alarme | Regra nova (t de Student, Bonferroni) |
|---|---|---|
| 8 | 51% | 1,8% |
| 12 | 48% | 4,2% |
| 20 | 44% | 4,4% |

A regra nova compara cada ponto com os outros, `t = (x − média) / (dp · √(1 + 1/(n−1)))`, contra o quantil de `t` em `α / (2·3n)`, com piso de 1 cm na dispersão. No conjunto de controle de sete pontos do
voo A ela aponta a única coordenada digitada errada (2,1 m fora, as demais dentro de 0,23 m) e mais nada.

**Geometria das marcações.** Três fotos consecutivas de uma mesma faixa dão raios com apenas 9 a 10° entre si, o que deixa a altura mal determinada. Dos dois pontos marcados assim no voo A, um terminou com
resíduo vertical de 22 cm e o outro com 1,7 cm; os quatro pontos com 16 a 17° ficaram todos dentro de 3,3 cm. Amostra pequena, coerente com a teoria. A interface avisa abaixo de 15°.

**Um experimento que não funcionou.** Alterar os pesos de GCP do OpenSfM (σ horizontal/vertical 1 cm/10 cm, peso global 0,01) foi testado numa subamostra de 10% dos pontos de ligação para economizar tempo. Resultou em
erros de metros até nos pontos de controle: o problema subamostrado deixou o valor a priori da distância focal do EXIF (0,667) dominar o valor calibrado (0,704). O resultado foi descartado e os padrões mantidos.

## 5. RTK e o arquivo `.MRK`

- A DJI grava `RtkFlag` (50 fixo, 34 flutuante, 16 simples), `RtkStdLon/Lat/Hgt` e `AltitudeType` (`RtkAlt` = elipsoidal) em cada foto. O programa os resume e só confia no RTK como referência quando ≥ 90% das fotos são fixas.
- O arquivo auxiliar opcional `.MRK` repete a posição (concordância com o EXIF dentro de 3 mm em 20 fotos) e acrescenta **deslocamentos antena→câmera por foto**: −0,68…−0,42 m ao norte, +0,23…+0,32 m a leste, +0,01…+0,56 m na vertical. Como
  as posições do EXIF e do MRK são iguais, não dá para saber só por elas se os deslocamentos já foram aplicados. Eles **não** são aplicados; resolver exige um ponto de checagem levantado por GNSS, voado com e sem.
- A precisão do receptor informada pelo drone (poucos milímetros) é ordens de grandeza menor que os deslocamentos, então uma suposição errada dominaria o orçamento de erro do RTK.
- A câmera do voo B são duas câmeras que expõem em pares; o ODM as trata como um só modelo, embora as calibrações de fábrica difiram (distância focal 10225 vs 10219 px; deslocamentos do ponto principal 6 vs 24 px). A distância focal ajustada (10223 px) coincide com a de fábrica; a distorção ajustada
  e o ponto principal divergem dela em até 32 px no canto. Usar a calibração de fábrica como ponto de partida é uma melhoria candidata, não implementada.

**SIRGAS 2000.** O ODM sempre rotula as saídas como "WGS84 UTM". Para o trabalho brasileiro o datum oficial é o SIRGAS 2000, e a transformação SIRGAS 2000 → WGS 84 do PROJ é a transformação nula, então o programa rerrotula
os rasters e nuvens de pontos (EPSG 3198x) sem tocar nos valores. Conferido num MDS: a geotransformação e os pixels são idênticos e continua sendo um GeoTIFF otimizado para nuvem válido.

## 6. Encanamento do Windows e do ODM

- O `run.bat` devolve código 0 mesmo em falha: o sucesso é a última linha do log, `ODM app finished`, que uma versão inicial deixou passar (processamentos "concluídos" sem produtos).
- Uma variável herdada `NoDefaultCurrentDirectoryInExePath` faz os arquivos em lote aninhados do ODM não serem encontrados. O Python coloca as chaves do ambiente em maiúsculas no Windows, então a variável precisa ser removida comparando nomes em maiúsculas.
- O PowerShell 5 lê scripts UTF-8 como ANSI se não tiverem BOM (os acentos saíam corrompidos no console do instalador).
- Um arquivo de GCP com um único ponto faz o ODM "ter sucesso" colapsando o modelo inteiro sobre esse ponto (ortomosaico com 0,2% válido, 171 m deslocado). O programa agora exige três pontos bem marcados e confere os produtos depois.
- `os.path.isdir` numa unidade de rede desconectada bloqueia por dezenas de segundos (descoberto por um teste apontando para uma unidade mapeada fora do ar); a verificação de pastas externas de projeto tem prazo de 3 s e o resultado fica em cache por 5 s.
- Imagens grandes na saída do ODM (centenas de megapixels) estouram a proteção contra "bomba de descompressão" do Pillow; o relatório as pula em vez de baixar o limite.

## 7. Estimativa de tempo

Por etapa, `segundos = custo por unidade × fotos × (megapixels | megapixels de mapa de profundidade | fator do perfil) × fator de concorrência + custo fixo`, depois multiplicado pela razão mediana real/modelo dos dez últimos
processamentos concluídos naquela máquina para aquela etapa. Durante um processamento, a razão das etapas já concluídas corrige as que faltam. A nuvem densa usa megapixels de mapa de profundidade (seção 2), o que corrigiu o grande erro em câmeras de alta resolução;
os processamentos registrados antes da correção das threads de comparação ficam de fora da calibração do alinhamento, porque eram uma ordem de grandeza mais lentos.

## Próximos passos

1. Reexecutar o voo A de ponta a ponta com o limite de threads e o plano de bordas, para confirmar os tempos projetados e medir a memória da texturização com malha de 2 M de vértices.
2. Testar os deslocamentos do `.MRK` contra um ponto de checagem GNSS, e a calibração de fábrica da câmera como ponto de partida, num voo RTK com pontos levantados.
3. Pontos de checagem triangulados precisam de ≥ 20 pontos bem distribuídos para uma classe PEC-PCD formal; coletá-los no próximo trabalho.
