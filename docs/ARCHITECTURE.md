# Architecture

A local, single-user desktop tool made of small cooperating processes. Everything runs on `127.0.0.1`; state is plain JSON
files inside each project folder, so any part can be restarted without losing work.

## Components

| Component | File | Responsibility |
|---|---|---|
| Tray launcher | `interface/lancador/PhotogrammetryStudio.cs` | C# (.NET Framework 4, compiled with the `csc.exe` that ships with Windows). Starts the server with ODM's Python without a console window, opens the browser, keeps a tray icon, enforces a single instance, shows a notification when a processing ends, offers to install ODM on first run |
| HTTP server | `interface/servidor.py` | `ThreadingHTTPServer` on `127.0.0.1:8765`. Static UI, JSON API, project state, EXIF reading, control-point import and target prediction, area-of-interest geometry, parameter planning, tiles of the orthophoto |
| Executor | `interface/executor.py` | Runs ODM detached from the server, parses its output into stage timings, handles cancellation, then runs the post-processing steps (cloth-simulation DTM, resampling, SIRGAS label) |
| Time model | `interface/estimativa.py` | Per-stage time model, calibrated with the real times of each finished run, and a live forecast that corrects the remaining stages from the ones already done |
| Accuracy | `interface/precisao.py` | Triangulates marked points from the adjusted cameras and evaluates them (PEC-PCD, bias, outliers, coverage). Runs as a subprocess because it loads the whole reconstruction |
| Report | `interface/relatorio.py` | PDF report with fpdf2 and matplotlib |
| UI | `interface/web/` | One HTML page, vanilla JavaScript (no build step), Leaflet for maps; a canvas viewer for marking control points |
| Installer | `setup/` | Inno Setup script (per-user, no admin rights) and the release script |

## Why the executor is a separate process

Closing the interface kills the server's process tree, and a processing can take hours. The server therefore only **writes a request**
(`studio_execucao.json`) and starts `executor.py --lancar`, which immediately spawns a copy of itself with `--rodar` and exits. The copy is created
outside the parent's job object (`CREATE_BREAKAWAY_FROM_JOB`, falling back to a new process group), so it survives the server. It holds the
computer awake with `SetThreadExecutionState` while it runs.

```mermaid
sequenceDiagram
  participant UI as Browser
  participant S as Server
  participant X as Executor (detached)
  participant O as ODM (run.bat)
  UI->>S: POST /api/projeto/x/processar
  S->>S: validate (≥3 control points, one run at a time), plan arguments
  S->>X: write studio_execucao.json, start executor --lancar
  X->>O: spawn run.bat with a cleaned environment
  loop every few seconds
    O-->>X: log lines ("Running <stage> stage")
    X-->>X: update studio_status.json, processamento.log
    UI->>S: GET /api/projeto/x/progresso
    S-->>UI: stage, % (time-based), remaining, CPU/GPU/RAM/disk
  end
  O-->>X: "ODM app finished"
  X->>X: post-processing, record real times for the estimator
```

**Identity, not just a PID.** `studio_status.json` stores the executor's PID *and* its creation time, so a reused PID after a reboot is not
mistaken for a live run; a status that says "running" but whose process is gone is rewritten as *interrupted*, and the run can be resumed from
the stage where it stopped. **Cancel** is a file (`studio_cancelar`) that the executor polls every second before killing ODM's process tree.
**Success** is not ODM's exit code (`run.bat` always returns 0) but the presence of its final line.

## Files in a project

| File | Written by | Content |
|---|---|---|
| `studio.json` | server | state: control points, marks, area of interest, parameters, checks |
| `studio_fotos.json` | server | cached EXIF/XMP of every photo (position, height, gimbal, RTK) |
| `studio_execucao.json` | server | the request for the executor (ODM arguments, photos to exclude, post-processing plan) |
| `studio_status.json` | executor | state, stage timings, PIDs, last log line |
| `studio_historico.json` | executor | one summary per run |
| `studio_desfazer.json` | server | undo/redo stack of the control-point edits |
| `studio_precisao.json` | accuracy subprocess | last accuracy analysis, with a key that detects stale results |
| `processamento.log`, `gcp_list.txt`, `odm_*` | ODM | ODM's own output and inputs |

## Where projects live

By default under one projects folder. A project can live anywhere: `studio_projetos_externos.json` (kept in the projects folder, which the uninstaller keeps) maps
a project name to its folder, and `servidor.pasta(projeto, ...)` is the single place that resolves a path. ODM is always given the *parent folder + name*, so moved
projects need no special case. Moving across disks copies, verifies every file by size, switches the reference, and only then deletes the old folder; absolute paths that
ODM wrote into small text files are rewritten. Availability checks of external folders have a 3-second deadline, because a disconnected network drive can block
`os.path.isdir` for a long time.

## API in brief

JSON over HTTP, all under `/api`. Global: `projetos` (list/create), `projetos/vincular`, `escolher` (native Windows file dialogs), `maquina`, `sistema`, `espaco`,
`versao`, `atualizacao`, `processamentos`. Per project, `/api/projeto/<name>/…`: state, `parametros`, `estimativa`, `processar`, `cancelar`, `progresso`, `log`,
`resultados`, `precisao`, `relatorio`, `gcp/*` (import, mark, role, export, clear), `roi`, `candidatos`, `foto`/`miniatura`, `orto/tiles/z/x/y.png`,
`checagem`, and the management actions `renomear`, `duplicar`, `mover`, `localizar`, `limpar`, `excluir`, `adicionar_fotos`, `abrir`.

## Safety notes

- The server binds to `127.0.0.1` and has no authentication: it is a single-user desktop tool. Project names are validated by a strict regular expression, and
  opening a file from the UI resolves the real path and refuses anything outside the project folder.
- Deleting a project sends the folder to the Recycle Bin. For a project stored on a removable or network drive (which has no Recycle Bin) the app never deletes the
  files: it only removes the project from its list and tells the user where the folder remains.
- Downloads (ODM) are checked against the SHA-256 published by GitHub and the publisher's code signature before being run.

## Packaging and releases

`setup/PhotogrammetryStudio.iss` builds a per-user installer (Brazilian Portuguese wizard, projects folder suggested on the disk with the most free space, ODM
installation as an optional task, uninstaller that keeps the projects). `setup/publicar_versao.ps1` compiles the launcher and the installer, commits and tags, and
creates the releases. The app checks this repository's latest GitHub release for a newer version at most every six hours.

## Tests

`tests/` uses `unittest` with synthetic data. `tests/ambiente.py` points the server at a temporary projects folder for each test. `tests/test_http.py` starts the
real `ThreadingHTTPServer` on a free port. The same suite runs in GitHub Actions on Windows.
