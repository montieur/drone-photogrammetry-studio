<div align="center">

<img src="interface/web/logo.png" alt="Drone Photogrammetry Studio" height="60">

# Drone Photogrammetry Studio

**A Windows-native, step-by-step web interface for [OpenDroneMap](https://github.com/OpenDroneMap/ODM) — ground control, RTK, orthophoto edge quality and Brazilian map-accuracy reporting (ET-CQDG / PEC-PCD).**

[![tests](https://github.com/montieur/drone-photogrammetry-studio/actions/workflows/tests.yml/badge.svg)](https://github.com/montieur/drone-photogrammetry-studio/actions/workflows/tests.yml)
![License](https://img.shields.io/badge/license-MIT-029cfe)
![Python](https://img.shields.io/badge/Python-3.12-28b0e5)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-6cd8b6)
![OpenDroneMap](https://img.shields.io/badge/OpenDroneMap-3.6.2-90ec9e)

<img src="docs/img/capa.jpg" alt="Dense point cloud of an urban survey processed with the app" width="100%">

<sub>Dense point cloud (25 million points) of a real urban survey — DJI Mavic 3 Enterprise, 412 photos, 7 ground control points.</sub>

</div>

> The interface is in Brazilian Portuguese (it grew out of surveying work in Brazil). A Portuguese manual lives in
> [`docs/MANUAL.pt-BR.md`](docs/MANUAL.pt-BR.md) · [Resumo em português](README.pt-BR.md).

## What it is

OpenDroneMap (ODM) is a great photogrammetry engine, but it is driven from a command line or a Docker-based web UI. This project
wraps the **native Windows build of ODM** (no Docker, no WSL, no virtual machine) in a local web app that walks a surveyor through
the whole job — photos → ground control → processing → orthophoto / DSM / DTM / point cloud → accuracy report — and fixes several
things that hurt on real projects: slow alignment, "melting" roof edges, DTMs that keep whole city blocks, and accuracy reports that
do not follow Brazilian mapping standards.

It is a small system with a real process model: a tray launcher (C#), a local HTTP server, a detached executor that survives closing the
browser, a time estimator that learns from the machine, an accuracy analysis, a PDF report generator and an installer.

## Highlights

| | |
|---|---|
| **Guided workflow** | Six steps: project → photos & area of interest → control points → parameters → processing → results |
| **Ground control** | Imports TXT/CSV/XLSX/ODS/KML/KMZ/GeoJSON/GPX/SHP/GPKG/DXF and ODM's `gcp_list`; detects the CRS; predicts where each target appears in every photo; mark-up viewer with crosshair and magnifier; undo/redo |
| **Area of interest** | Draw it on the map: products are cropped, only the photos that see it are processed |
| **RTK aware** | Reads DJI RTK status and receiver precision per photo; joint RTK + GCP adjustment; geoid undulation for ellipsoidal heights; products labelled SIRGAS 2000 / UTM |
| **Orthophoto edge quality** | Plans the 2.5D mesh and the dense-cloud resolution from the flight, so roof edges stay straight (see below) |
| **DTM that removes buildings** | Cloth-simulation ground filter per terrain type instead of ODM's morphological filter in dense urban blocks |
| **Accuracy by Brazilian standards** | Check points are triangulated from the adjusted cameras; PEC-PCD class by scale and contour interval, bias test, outlier test, sample-size and coverage checks |
| **Independent processing** | Closing the browser or the tray app does not stop it; cancel, resume from a stage, sleep prevention, per-stage progress |
| **Learns the machine** | Per-stage time model calibrated by the real times of every finished run |
| **Projects anywhere** | Create on any disk, move without losing the reference, survive a disconnected network drive |
| **Installer** | Per-user Inno Setup installer that also fetches and verifies ODM (SHA-256 + code signature) |

## Screens

<table>
<tr>
<td width="50%"><a href="docs/img/tela_01_projeto.jpg"><img src="docs/img/tela_01_projeto.jpg" alt="Step 1 — projects"></a><br><b>1 · Projects</b></td>
<td width="50%"><a href="docs/img/tela_02_fotos_area.jpg"><img src="docs/img/tela_02_fotos_area.jpg" alt="Step 2 — photos and area of interest"></a><br><b>2 · Photos and area of interest</b></td>
</tr>
<tr>
<td><a href="docs/img/tela_03_pontos_de_controle.jpg"><img src="docs/img/tela_03_pontos_de_controle.jpg" alt="Step 3 — control points"></a><br><b>3 · Control points</b></td>
<td><a href="docs/img/tela_03b_visor_cruzeta_lupa.jpg"><img src="docs/img/tela_03b_visor_cruzeta_lupa.jpg" alt="Mark-up viewer with crosshair and magnifier"></a><br><b>Mark-up viewer</b> — crosshair, magnifier, fine adjustment</td>
</tr>
<tr>
<td><a href="docs/img/tela_04_parametros.png"><img src="docs/img/tela_04_parametros.png" alt="Step 4 — parameters and time estimate"></a><br><b>4 · Parameters and time estimate</b> (demo project with synthetic metadata)</td>
<td><a href="docs/img/05_processamento.png"><img src="docs/img/05_processamento.png" alt="Step 5 — processing"></a><br><b>5 · Processing</b> — stages, forecast, machine load</td>
</tr>
</table>

### Products

<table>
<tr>
<td width="50%"><img src="docs/img/orto.jpg" alt="Orthophoto"><br><b>Orthophoto</b> — cloud-optimised GeoTIFF with the control points</td>
<td width="50%"><img src="docs/img/nuvem_classes.jpg" alt="Classified point cloud"><br><b>Classified point cloud</b> — ground, building, vegetation (LAZ 1.4)</td>
</tr>
<tr>
<td><img src="docs/img/mds.jpg" alt="Digital surface model"><br><b>DSM</b></td>
<td><img src="docs/img/mdt.jpg" alt="Digital terrain model"><br><b>DTM</b> — bare earth, buildings removed by the cloth-simulation filter</td>
</tr>
</table>

<div align="center"><img src="docs/img/orto_detalhe.jpg" alt="Orthophoto detail at full resolution" width="100%"><br><sub>Orthophoto at full resolution (5 cm/pixel).</sub></div>

## Engineering notes

The interesting part of this project is what the real flights revealed. Each item below was measured, not assumed; the full
write-ups, with numbers and method, are in [`docs/ENGINEERING-NOTES.md`](docs/ENGINEERING-NOTES.md).

**1. Alignment was ~10× slower than it should be.** A 412-photo flight spent 12 h 18 min in feature matching (10.4 s per image pair) while
the CPU sat at 25%. Benchmarking the same pairs with different thread counts showed that on Windows OpenSfM's threaded matcher
collapses above 4 threads (about 0.4 s/pair with 4, over 2 s with 6 or more). The executor now rewrites the stage's `processes` setting
only for the matching command and restores it afterwards. The screen below is the run that exposed it.

<a href="docs/img/05_processamento.png"><img src="docs/img/05_processamento.png" alt="Processing screen during the slow alignment" width="70%"></a>

**2. "Melting" roof edges in the orthophoto.** ODM draws the orthophoto over a 2.5D mesh capped at 200,000 vertices, built from a dense
cloud whose resolution is a fraction of the photo size (halved for cameras above 42 MP). On a 100 MP camera each depth-map pixel covered
19 cm on the ground. Three variants of the same flight showed that a bigger mesh straightens the *texture*, while only a denser cloud
straightens the *geometry*. The app now plans both from the flight: vertices ≈ 0.9 × the expected cloud size, and the cloud quality is
raised until the depth-map pixel reaches ~12 cm on the ground, when the time budget allows. The same relation (≈ 0.2 points per depth-map
pixel, ≈ 25 s per megapixel) fixed the time estimator for high-resolution cameras.

**3. A terrain model that still had the city blocks.** ODM's morphological ground filter classified 71% of an urban cloud as ground,
keeping roofs in the DTM, and no window size (35, 80 or 150 m) fixed it. A 2 m cloth simulation removed the buildings while keeping
embankments and canals; ODM's building and vegetation classes are preserved and the original DTM is kept for comparison.

**4. Accuracy reporting that follows the standard.** Check points are triangulated from the adjusted cameras (reproducing ODM's own residuals
to the millimetre), then evaluated with both PEC-PCD criteria, a bias test, an outlier test and sample/coverage checks. Writing the
unit tests exposed a flaw: the "3 σ" outlier rule accused a good point in 48% of simulated 12-point samples. It is now a Student-t test with a
Bonferroni correction (4.2% false alarms in the same simulation; a real outlier is still caught).

**5. RTK data that the photo alone does not tell.** The app reads DJI's `RtkFlag`/`RtkStd*` tags, and compared the optional `.MRK` file with
the EXIF: positions agree to 3 mm, but the MRK carries per-photo antenna-to-camera offsets of 0.2–0.7 m that the photo does not.
Whether they must be applied is not validated yet (it needs an independent GNSS check point), so the app does not apply them.

**6. Windows plumbing.** ODM's `run.bat` always exits 0 (success is the final "ODM app finished" line), an inherited
`NoDefaultCurrentDirectoryInExePath` variable breaks ODM's nested batch files (and Python upper-cases environment keys on Windows),
PowerShell 5 needs a BOM to read UTF-8 scripts, and `os.path.isdir` on a disconnected network drive can block for tens of seconds
(now bounded by a 3 s deadline). Each one has a regression test or a guard in the code.

## Architecture

```mermaid
flowchart LR
  L["Tray launcher (C#)"] -->|starts| S["Local HTTP server (Python)"]
  B["Browser UI (vanilla JS + Leaflet)"] <-->|JSON| S
  S -->|request file| E["Detached executor"]
  E -->|spawns| O["OpenDroneMap (run.bat)"]
  E -->|status + log files| P[("Project folder")]
  S -->|reads| P
  S --> A["Accuracy analysis (subprocess)"]
  S --> R["PDF report (fpdf2 + matplotlib)"]
```

The server never runs ODM itself: it writes a request file and starts the executor detached, so closing the interface (which kills its
process tree) cannot reach the processing. State lives in plain JSON files inside each project, which is what the UI polls. More in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

**Stack:** Python 3.12 (standard-library HTTP server, no web framework), vanilla JavaScript, Leaflet, C# / .NET Framework 4 (tray launcher), Inno Setup,
PowerShell, GDAL / PDAL / OpenSfM / OpenMVS through ODM, NumPy / SciPy / Shapely / pyproj / rasterio, fpdf2 and matplotlib, GitHub Actions.

## Getting started

**Installer (Windows 10/11, 64-bit).** No prebuilt release is published yet. Build one with Inno Setup 6 (`setup\compilar_setup.bat`): it creates a per-user installer that also offers to download and verify OpenDroneMap (~234 MB). Minimum: 16 GB RAM and 30–100 GB of disk per flight; an NVIDIA GPU is optional and speeds up the dense cloud.

**From source.** The app runs on the Python that ships inside ODM, which already has every dependency:

```powershell
powershell -ExecutionPolicy Bypass -File .\instalar_odm.ps1     # installs ODM 3.6.2 into .\app
.\"Abrir Interface.bat"                                    # opens http://127.0.0.1:8765
```

## Tests

90 tests using only the standard library's `unittest` and synthetic data (no photos, no client data):

```powershell
python -m pip install -r requirements-dev.txt        # only outside ODM's Python, which already has them
python -W error::ResourceWarning -m unittest discover -s tests -v
```

They cover the time model, the accuracy statistics, project registry/move/locate/create, the edge plan, RTK parsing and control-point
files, and start the real HTTP server to query its routes. CI runs them (plus `pyflakes` and a JavaScript syntax check) on Windows for
every push. I checked that they can fail: breaking the path-rewriting step or the project registry on purpose makes them go red.

## Repository layout

```
interface/   servidor.py (HTTP server + domain logic), executor.py, estimativa.py, precisao.py, relatorio.py,
             web/ (index.html, app.js, estilo.css), lancador/ (C# tray launcher)
tests/       unittest suite
setup/       Inno Setup installer and the release script
docs/        manual, architecture, engineering notes, screenshots (+ scripts to regenerate them)
```

## Limitations and next steps

- Windows only (it drives the native Windows build of ODM and uses Windows APIs for the tray, recycle bin and sleep prevention).
- The edge plan was validated on a 20-photo, 100 MP flight; meshes above 1.5 million vertices on flights of hundreds of photos are not tested yet.
- Whether the RTK antenna offsets in the `.MRK` file must be applied is still open (needs an independent check point).
- Control-point weights are ODM/OpenSfM's defaults; a first attempt to tune them was inconclusive and was not shipped.
- The server listens on `127.0.0.1` only and has no authentication, by design (single-user desktop tool).

## Credits and licence

MIT — see [`LICENSE`](LICENSE). OpenDroneMap (AGPL-3.0) is a separate program that is downloaded and installed apart from this repository; this
project only runs it. Maps use Leaflet with Esri World Imagery and OpenStreetMap under their own terms. The sample images come from a real flight
by the author, processed with this tool.

Built by [montieur](https://github.com/montieur) from real surveying work in Brazil.
