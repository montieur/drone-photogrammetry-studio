# Arquitetura

Ferramenta local, de usuário único, feita de pequenos processos que cooperam. Tudo roda em `127.0.0.1`; o estado fica em arquivos JSON simples dentro de
cada projeto, então qualquer parte pode ser reiniciada sem perder trabalho.

## Componentes

| Componente | Arquivo | Responsabilidade |
|---|---|---|
| Lançador na bandeja | `interface/lancador/PhotogrammetryStudio.cs` | C# (.NET Framework 4, compilado com o `csc.exe` que vem no Windows). Inicia o servidor com o Python do ODM sem janela de console, abre o navegador, mantém o ícone na bandeja, garante instância única, avisa quando um processamento termina e oferece instalar o ODM na primeira execução |
| Servidor HTTP | `interface/servidor.py` | `ThreadingHTTPServer` em `127.0.0.1:8765`. Interface estática, API JSON, estado do projeto, leitura de EXIF, importação de pontos de controle e previsão dos alvos, geometria da área de interesse, planejamento de parâmetros, blocos (tiles) do ortomosaico |
| Executor | `interface/executor.py` | Roda o ODM desvinculado do servidor, interpreta a saída em tempos por etapa, trata o cancelamento e depois executa os pós-processamentos (MDT por simulação de tecido, reamostragem, rótulo SIRGAS) |
| Modelo de tempo | `interface/estimativa.py` | Modelo de tempo por etapa, calibrado com os tempos reais de cada processamento concluído, e previsão ao vivo que corrige as etapas restantes a partir das já feitas |
| Precisão | `interface/precisao.py` | Triangula os pontos marcados a partir das câmeras ajustadas e os avalia (PEC-PCD, tendência, anômalos, cobertura). Roda como subprocesso porque carrega a reconstrução inteira |
| Relatório | `interface/relatorio.py` | Relatório PDF com fpdf2 e matplotlib |
| Interface | `interface/web/` | Uma página HTML, JavaScript puro (sem etapa de build), Leaflet nos mapas; visor em canvas para marcar pontos de controle |
| Instalador | `setup/` | Script Inno Setup (por usuário, sem direitos de administrador) e script de publicação |

## Por que o executor é um processo separado

Fechar a interface mata a árvore de processos do servidor, e um processamento pode levar horas. Por isso o servidor apenas **grava um pedido**
(`studio_execucao.json`) e inicia `executor.py --lancar`, que cria imediatamente uma cópia de si mesmo com `--rodar` e sai. A cópia é criada fora do
objeto de trabalho (job object) do processo pai (`CREATE_BREAKAWAY_FROM_JOB`, com grupo de processos novo como alternativa), então sobrevive ao servidor.
Enquanto roda, mantém o computador acordado com `SetThreadExecutionState`.

```mermaid
sequenceDiagram
  participant UI as Navegador
  participant S as Servidor
  participant X as Executor (desvinculado)
  participant O as ODM (run.bat)
  UI->>S: POST /api/projeto/x/processar
  S->>S: valida (≥3 pontos de controle, um processamento por vez), planeja os argumentos
  S->>X: grava studio_execucao.json, inicia o executor --lancar
  X->>O: inicia o run.bat com ambiente limpo
  loop a cada poucos segundos
    O-->>X: linhas do log ("Running <etapa> stage")
    X-->>X: atualiza studio_status.json e processamento.log
    UI->>S: GET /api/projeto/x/progresso
    S-->>UI: etapa, % (por tempo), restante, CPU/GPU/RAM/disco
  end
  O-->>X: "ODM app finished"
  X->>X: pós-processamento, registra os tempos reais para o estimador
```

**Identidade, não só PID.** O `studio_status.json` guarda o PID do executor *e* o instante de criação do processo; assim, um PID reaproveitado depois de uma
reinicialização não é confundido com um processamento vivo. Um estado "em andamento" cujo processo não existe mais é reescrito como *interrompido*, e o
processamento pode ser retomado da etapa em que parou. **Cancelar** é um arquivo (`studio_cancelar`) que o executor consulta a cada segundo antes de
encerrar a árvore de processos do ODM. **Sucesso** não é o código de saída do ODM (o `run.bat` sempre devolve 0), e sim a presença da última linha do log.

## Arquivos de um projeto

| Arquivo | Gravado por | Conteúdo |
|---|---|---|
| `studio.json` | servidor | estado: pontos de controle, marcações, área de interesse, parâmetros, checagens |
| `studio_fotos.json` | servidor | EXIF/XMP em cache de todas as fotos (posição, altura, gimbal, RTK) |
| `studio_execucao.json` | servidor | o pedido para o executor (argumentos do ODM, fotos a excluir, plano de pós-processamento) |
| `studio_status.json` | executor | estado, tempos por etapa, PIDs, última linha do log |
| `studio_historico.json` | executor | um resumo por processamento |
| `studio_desfazer.json` | servidor | pilha de desfazer/refazer das edições de pontos de controle |
| `studio_precisao.json` | subprocesso de precisão | última análise de precisão, com chave que detecta resultado desatualizado |
| `processamento.log`, `gcp_list.txt`, `odm_*` | ODM | saída e entradas do próprio ODM |

## Onde ficam os projetos

Por padrão, numa única pasta de projetos. Um projeto pode ficar em qualquer lugar: o `studio_projetos_externos.json` (guardado na pasta de projetos, que o
desinstalador preserva) liga o nome do projeto à sua pasta, e `servidor.pasta(projeto, ...)` é o único lugar que resolve um caminho. O ODM sempre recebe
*pasta-mãe + nome*, então projetos movidos não exigem caso especial. Mover entre discos copia, confere cada arquivo pelo tamanho, troca a referência e só
então apaga a pasta antiga; caminhos absolutos que o ODM gravou em arquivos de texto pequenos são reescritos. A verificação de disponibilidade de pastas
externas tem prazo de 3 segundos, porque uma unidade de rede desconectada pode bloquear o `os.path.isdir` por muito tempo.

## API em resumo

JSON sobre HTTP, tudo sob `/api`. Globais: `projetos` (listar/criar), `projetos/vincular`, `escolher` (diálogos nativos de arquivo do Windows), `maquina`,
`sistema`, `espaco`, `versao`, `atualizacao`, `processamentos`. Por projeto, `/api/projeto/<nome>/…`: estado, `parametros`, `estimativa`, `processar`,
`cancelar`, `progresso`, `log`, `resultados`, `precisao`, `relatorio`, `gcp/*` (importar, marcar, papel, exportar, limpar), `roi`, `candidatos`,
`foto`/`miniatura`, `orto/tiles/z/x/y.png`, `checagem`, e as ações de gerenciamento `renomear`, `duplicar`, `mover`, `localizar`, `limpar`, `excluir`,
`adicionar_fotos`, `abrir`.

## Notas de segurança

- O servidor escuta em `127.0.0.1` e não tem autenticação: é uma ferramenta de uso individual no computador. Os nomes de projeto são validados por uma
  expressão regular estrita, e abrir um arquivo pela interface resolve o caminho real e recusa qualquer coisa fora da pasta do projeto.
- Excluir um projeto envia a pasta para a Lixeira. Para um projeto em unidade removível ou de rede (que não tem Lixeira), o programa nunca apaga os
  arquivos: só tira o projeto da lista e informa onde a pasta permanece.
- Os downloads (ODM) são conferidos com o SHA-256 publicado pelo GitHub e com a assinatura de código do editor antes de serem executados.

## Empacotamento e versões

`setup/PhotogrammetryStudio.iss` gera um instalador por usuário (assistente em português do Brasil, pasta de projetos sugerida no disco com mais espaço livre,
instalação do ODM como tarefa opcional, desinstalador que preserva os projetos). `setup/publicar_versao.ps1` compila o lançador e o instalador, cria o
commit e a etiqueta e publica a versão. O programa consulta a última versão publicada neste repositório no GitHub, no máximo a cada seis horas.

## Testes

A pasta `tests/` usa `unittest` com dados sintéticos. `tests/ambiente.py` aponta o servidor para uma pasta de projetos temporária a cada teste. O
`tests/test_http.py` sobe o `ThreadingHTTPServer` real numa porta livre. A mesma suíte roda no GitHub Actions, no Windows.
