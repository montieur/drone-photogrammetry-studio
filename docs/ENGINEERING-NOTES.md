# Engineering notes

What real flights taught this project, with the measurements behind each decision. Hardware used for all timings: Ryzen 7 7735HS (8 cores / 16 threads),
31 GB RAM, RTX 4050 Laptop 6 GB, Windows 11, ODM 3.6.2. Flights: a 412-photo urban survey with a 20 MP camera (called *flight A* below) and a 20-photo
excerpt from a 100 MP camera with RTK (*flight B*). Where a result is partial, the text says so.

## 1. Feature matching collapses above four threads on Windows

**Symptom.** Flight A took 16 h 20 min. Twelve of them were OpenSfM's `match_features`: 4,222 pairs at 10.4 s per pair, CPU at ~25%, 14 workers configured.

**Measurement.** The same pairs, replayed outside ODM with `match_images_with_pairs` and a stack sampler:

| Threads | 150 pairs | Per pair |
|---|---|---|
| 1 | 146.9 s | 0.98 s |
| 2 | 84.6 s | 0.56 s |
| 4 | 61.0 s | **0.41 s** |
| 6, 8, 14 | not finished after 300 s | > 2 s |

A micro-benchmark of OpenCV's FLANN search alone shows the same shape (throughput in searches/s: 3.1 → 6.0 → **10.3** at 4 threads → 8.1 at 6 → 8.4 at 8). The sampler
showed the workers spending their time inside `cv2.flann` `knnSearch`. On Windows OpenSfM runs matching in threads of one process, so beyond ~4 threads they
contend instead of scaling. A second factor, not resolved: a 400-pair run with 4 threads slowed to 0.8 s/pair while the Python process grew to 7 GB and free memory fell to ~4 GB of 31 GB.

**Contributing choice.** "SIFT on GPU" (PopSift) extracted 17–39 thousand points per photo (median 26k), against exactly 10,000 for the default DSPSIFT. Matching cost grows
faster than linearly with points, and the bundle ended with 1.18 million points and 5.3 million observations. The GPU saved ~10 minutes of extraction and cost hours later, so the
UI now marks the option as not recommended.

**Fix.** `executor.LimiteComparacao` sets `processes: 4` in OpenSfM's `config.yaml` when feature extraction starts and restores the original value on the line
`Matching N image pairs`, so every other stage keeps full concurrency. Verified by replaying the real log through the class. A full re-run of flight A after the fix has not been
done; the projected matching time is 4,222 × 0.4–0.8 s ≈ 30–60 minutes. On flight B, where the limit was active, the whole alignment took 5.4 minutes.

## 2. Orthophoto edges: the mesh and the cloud both matter

**What ODM does.** The orthophoto is rendered over a *2.5D mesh* built from the filtered point cloud: a DSM raster is created from the cloud, smoothed, and turned into a
mesh with at most `--mesh-size` vertices (default 200,000, also for the "high quality" profile at 300,000). The cloud's own resolution comes from OpenMVS depth maps, whose
width ODM sets as `max_dim × {medium 0.125, high 0.25, ultra 0.5}`, times 0.5 above 42 MP (×2 below 6 MP):

| Flight | Image | Quality | Depth map | Ground size of a depth-map pixel |
|---|---|---|---|---|
| A | 5280 px | medium | 660 px | 28 cm |
| B | 12288 px | medium | 768 px | 23 cm |
| B | 12288 px | high | 1536 px | 11 cm |

**Experiment** (same flight B, only the later stages re-run on a copy):

| Variant | Mesh | Cloud | Time | Result |
|---|---|---|---|---|
| Original | 200 k vertices | 1.7 M points | 26 min (3D model included) | rounded roof ends, texture "dripping" onto the ground |
| V1 | 1.5 M | the same cloud | 12 min | straighter texture and edges; roof outline unchanged |
| V2 | 1.5 M | 6.9 M points (quality high) | 27 min | roof outlines become straight lines |

A local 10 cm DSM taken straight from each cloud made the point clear: V1's cloud is identical to the original's (same rounded outline), and only V2's geometry changed.
Conclusion: the mesh limit hides the problem partly; the cloud resolution is the root cause for high-resolution cameras.

**Relations measured on four runs** (used by the planner and the estimator): the cloud has ≈ 0.2 points per depth-map pixel summed over all photos (1.71 M / 7.9 MP, 6.86 M / 31.5 MP, 25 M / 135 MP),
and dense reconstruction costs ≈ 25 s per megapixel of depth maps (flight A: 67 min / 135 MP; flight B high: 11.7 min / 31.5 MP).

**Planner** (`servidor.plano_bordas`): raise the cloud quality while the ground size of a depth-map pixel is above 12 cm *and* the predicted dense-cloud time is under 90 min; size
the mesh at 0.9 × the expected number of cloud points, capped at 2 M (4 M in the "maximum" mode). For flight A it can only enlarge the mesh (raising the cloud would take ~4 h).
**Estimator check:** dense-cloud time predicted/real — flight A 56 / 67 min, flight B medium 3.6 / 2.0 min, flight B high 13.4 / 11.7 min (the previous model, based on photo megapixels, predicted 16 min for B).
**Not validated:** meshes above 1.5 M vertices on flights of hundreds of photos (texturing memory).

## 3. DTM: ground filters in dense urban blocks

ODM classifies in two passes: a Simple Morphological Filter for ground, then OpenPointClass (a machine-learning model) for buildings and vegetation. On flight A the SMRF
labelled 17.7 M of 25.0 M points (71%) as ground, roofs of contiguous houses included. Widening the SMRF window from 35 m to 80 m and 150 m left the blocks in place.

A Cloth Simulation Filter (PDAL `filters.csf`) with a 2 m cloth and rigidity 3 (tried first on a cloud sampled to 25 cm, then on the whole cloud: 51 s, 4.2 GB of RAM) gave, on the whole cloud:

| | Ground | Unclassified | Vegetation | Building |
|---|---|---|---|---|
| ODM (SMRF) | 17,747,718 | 134,530 | 1,009,527 | 6,149,455 |
| CSF 2 m (ODM's building/vegetation classes kept) | 11,894,579 | 6,073,284 | 996,872 | 6,076,495 |

At seven surveyed points the DTM-minus-reference RMS was 0.33 m before and after, so the improvement is the removal of buildings, not a change in terrain height. The DTM is
built by Delaunay triangulation of the ground points, lightly smoothed (1 px Gaussian that respects empty cells) and cut to the project outline; the original is kept as `dtm_odm.tif`.
Presets by terrain type set the cloth size (1 m open, 2 m urban, 3 m dense/warehouses) and rigidity (1 slopes … 3 flat). ODM's own `--pc-rectify` fails on Windows
(it builds a JSON string with an unescaped backslash path in `ground_rectification/io/las_io.py`) and is no longer requested.

## 4. Positional accuracy as the Brazilian standard asks

**Triangulation.** A control or check point marked in ≥ 2 photos is intersected (least squares, closest point to all rays) using the cameras *as adjusted*, in OpenSfM's topocentric
frame — the UTM-converted `reconstruction.json` that ODM writes drifts by up to 0.2 m, so it is not used. Residuals reproduce ODM's own to within a millimetre.

**Evaluation (ET-CQDG / Decree 89,817).** A class needs **both** 90% of the errors within the PEC **and** an RMS within the EP. The limits are in millimetres at map scale for planimetry
(A 0.28/0.17, B 0.5/0.3, C 0.8/0.5, D 1.0/0.6) and fractions of the contour interval for altimetry (A 0.27/0.17 … D 0.75/0.5). Only points that were *not* used in the adjustment count as an
independent assessment; fewer than 20 points is labelled indicative; the bias test is a two-sided Student-t at 90%; coverage is counted per quadrant.

**A bug the tests found.** The first outlier rule flagged points beyond 3 standard deviations of the others, per component. With three components times n points, false alarms were frequent. Simulating
1,000 sets of normally distributed errors:

| Points | Old rule: sets with a false alarm | New rule (Student-t, Bonferroni) |
|---|---|---|
| 8 | 51% | 1.8% |
| 12 | 48% | 4.2% |
| 20 | 44% | 4.4% |

The new rule compares each point with the others, `t = (x − mean) / (sd · √(1 + 1/(n−1)))` against the `t` quantile at `α / (2·3n)`, with a 1 cm floor on the spread. In the seven-point control
set of flight A it flags the single mistyped coordinate (2.1 m off, the others within 0.23 m) and nothing else.

**Geometry of the marks.** Three consecutive photos of one strip give rays only 9–10° apart, which leaves height poorly determined. Of the two points marked that way in flight A, one ended with a 22 cm vertical
residual and the other with 1.7 cm; the four points with 16–17° all stayed within 3.3 cm. A small sample, consistent with the theory. The UI warns below 15°.

**An experiment that did not work.** Changing OpenSfM's GCP weights (horizontal/vertical σ 1 cm/10 cm, global weight 0.01) was tried on a 10% subsample of the tie points to save time. It produced
errors of metres even at the control points: the subsampled problem let OpenSfM's focal-length prior from EXIF (0.667) dominate the calibrated value (0.704). The result was discarded and the defaults kept.

## 5. RTK and the `.MRK` file

- DJI writes `RtkFlag` (50 fixed, 34 float, 16 single), `RtkStdLon/Lat/Hgt` and `AltitudeType` (`RtkAlt` = ellipsoidal) in each photo. The app summarises them and only trusts the RTK as reference when ≥ 90% of the photos are fixed.
- The optional `.MRK` sidecar repeats the position (agreement with the EXIF within 3 mm on 20 photos) and adds **per-photo antenna-to-camera offsets**: −0.68…−0.42 m north, +0.23…+0.32 m east, +0.01…+0.56 m vertical. Because
  EXIF and MRK positions are equal, it cannot be told from them alone whether the offsets are already applied. They are **not** applied; settling it needs a GNSS-surveyed check point flown with and without.
- The receiver precision reported by the drone (a few millimetres) is orders of magnitude smaller than the offsets, so a wrong assumption would dominate the RTK error budget.
- The camera of flight B is two cameras exposing in pairs; ODM treats them as one model although their factory calibrations differ (focal length 10225 vs 10219 px; principal point offsets 6 vs 24 px). The adjusted focal length (10223 px) matches the factory value; the adjusted distortion
  and principal point diverge from it by up to 32 px at the corner. Using the factory calibration as the starting point is a candidate improvement, not implemented.

**SIRGAS 2000.** ODM always labels outputs "WGS84 UTM". For Brazilian work the official datum is SIRGAS 2000, and PROJ's SIRGAS 2000 → WGS 84 transformation is the null transform, so the app relabels the
rasters and point clouds (EPSG 3198x) without touching values. Checked on a DSM: geotransform and pixel arrays are identical and it stays a valid cloud-optimised GeoTIFF.

## 6. Windows and ODM plumbing

- `run.bat` returns exit code 0 even on failure: success is the final log line `ODM app finished`, which an early version missed ("completed" runs with no products).
- An inherited `NoDefaultCurrentDirectoryInExePath` makes ODM's nested batch files unfindable. Python upper-cases environment keys on Windows, so the variable has to be removed by comparing upper-cased names.
- PowerShell 5 reads UTF-8 scripts as ANSI unless they carry a BOM (accents were corrupted in the installer's console).
- A GCP file with a single point makes ODM "succeed" while collapsing the whole model onto that point (an orthophoto 0.2% valid, 171 m off). The app now requires three well-marked points and checks the products afterwards.
- `os.path.isdir` on a disconnected network drive blocks for tens of seconds (found by a test pointing at a mapped drive that was offline); checks of external project folders have a 3 s deadline and the result is cached for 5 s.
- Large images in ODM's output (hundreds of megapixels) crash Pillow's decompression-bomb guard; the report skips them instead of lowering the limit.

## 7. Time estimation

Per stage, `seconds = per-unit cost × photos × (megapixels | depth-map megapixels | profile factor) × concurrency factor + fixed cost`, then multiplied by the median real/model ratio of the last ten finished runs on that
machine for that stage. During a run, the ratio of the stages already finished corrects the ones still to come. The dense cloud uses depth-map megapixels (section 2), which fixed the large error on high-resolution cameras;
runs recorded before the matching-thread fix are excluded from the alignment calibration, because they were an order of magnitude slower.

## Next

1. Re-run flight A end to end with the thread limit and the edge plan to confirm the projected times and measure texturing memory at 2 M mesh vertices.
2. Test the `.MRK` offsets against a GNSS check point, and the factory camera calibration as a starting point, on an RTK flight with surveyed points.
3. Triangulated check points need ≥ 20 well-distributed points for a formal PEC-PCD class; collect them on the next job.
