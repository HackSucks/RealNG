# RealNG

RealNG is a fork of [BeamNG.Earth](https://github.com/TecnaGamer/BeamNG.Earth) that fixes
real-world road, building, streaming and engine-patch problems found in play.

- Upstream: `TecnaGamer/BeamNG.Earth`, base `1.11.3-beta` (`main`, commit `56840f1e4`).
- This fork: `HackSucks/RealNG`, working branch `realng` (the default branch).
- `upstream` is the original repository; `origin` is this fork.
- The upstream contributor rules still apply: deterministic output, complete cache keys,
  Rust for new server kernels, no per-frame mod work, no location-specific code.

## Issue log

### 1. Buildings are in the right place but not detailed

**Finding:** the source is Overture Maps, not OSM alone. Overture's buildings theme already
merges OSM footprints with Microsoft ML Buildings, Google Open Buildings, Esri and others.
A place with only ML footprints still gets procedural roofs, windows and a regional style;
the data source is not what makes a box plain. The plain-box path is the LOD chain:
near tiles switch to the lite mesh around `BLD_LOD_PX = 2700` px, far tiles are the lite mesh
to ~1.6 km, packs past ~1 km draw sky-style walls, and the skyline past ~4.8 km is plain
`SKY_WALL` boxes. Buildings are not a "new provider" problem first; they are a far-LOD
detail problem.

**Next:** add a measurable far-building detail path (skyline windows and simple roofs, and a
setting for the detailed pack style), then check it at the reported place. A screenshot or
the in-game building-distance/object-detail settings are needed to choose the right LOD.

### 2. Sulaymaniah Heights (Sulaymaniyah, Iraq) missing or misplaced

**Finding:** the server sees the development. An audit at `35.6109, 45.4627`:

- owner cell `14/10261/6455`: 22 roads (primary/service/track), 54 buildings (all Microsoft ML),
  two `landuse=construction` polygons named **Sulaimani Heights**;
- neighbouring cell `14/10260/6455`, only **115 m** away and inside the 640 m road-streaming
  radius: 392 roads (144 residential, 49 service), 90 buildings, including the `C1-C10`,
  `E33-E107`, `H476-H510` residential grid and the `D1`/`A` 22-storey OSM buildings.

A road tile built at `35.6047, 45.4653` reports 42 ground lines, 2,072 m of road, 4 junctions
and no errors. So this is not missing Overture data. It is a streaming/render or cell-boundary
problem, or the coordinate used in game is not the one being audited. The audit tool below
prints exactly which cell owns a point and whether the development is in a streamed neighbour.

**Next:** reproduce with the player's server log (`~/.cache/beamng-earth/logs/server.log`) and
a screenshot. A cell-boundary streaming regression test is the likely fix.

### 3. Road geometry clips and destroys low-suspension cars

**Finding:** reproduced. At the reported Câmpulung bridge (`45.283144, 25.060636`, upstream
#1642) the offline probe reports a clearance blocker of **0.1 m** where a service road crosses
under a trunk deck, a 0.34 m spike and a 3.5 m steep-deck reading. The trunk is a
`bridge=yes, layer=1` span over the canal; the service road is a ground road at the same
level in the plan. The deck/ground clearance solver sees the deficit but only logs it; the
default (non-experimental) pipeline has no final pass that lowers the ground road or raises
the deck for this case.

**Next:** add the clearance deficit to the drivability regression set, then fix the
junction-at-deck / short-span case so a deck over a ground road either clears it or ends at
it at grade. This is the same class as upstream #1642, #1304 and #1687.

### 4. Underpasses do not look like the real thing

**Finding:** an underpass is currently a cosine trough in the lower road's profile
(`grading._lower_underpasses` + `native/earthfast/src/underpass.rs`): no retaining walls, no
portals, no walls derived from the cut, and the clearance is guessed for unmeasured bridges.
`LEVEL_SPACING` (real per-class clearance) is off by default. Long/multi-part viaducts are
skipped by design unless chained.

**Next:** start with correct clearance and a visible cut/retaining wall at the dip, then add
portal geometry. Validate on the 65-site drivability gate.

### 5. Roads are unrecognizable because immersive pieces are missing

**Finding:** most pieces are on by default **if the server is started through `start.py` or
the launcher** (trees, buildings, gas stations, airports, sea, detailed near ground). A direct
`python server/earthd.py` run starts with trees/buildings/off, `near-visual=mesh`, and none of
the default-on experimental switches. Signage is also geo-gated: ordinary road signs only in
UA/CZ/PL/DE (+NL/SE switches), direction boards in BG/CZ/DE/PL/SE/UA, guide/exit signs only
US/FR/German Autobahn, town entry signs mostly Europe (not the US or Iraq). **Street-name
signs are not implemented at all.** Mapped zebra/stop-line paint, gates/bollards, traffic
calming and railway signals are env-only and off.

**Next (in order):** street-name blades at junctions (the single biggest recognisability
win), expose the env-only furniture in settings, then widen the sign-country coverage /
add a generic international fallback.

### 6. `texfast` (texkeep/terfast) does not apply on Linux native 0.40.1

**Finding:** there is no `texfast`; the patches are **texkeep** ("faster ground texture
updates") and **terfast** ("faster terrain block swaps"). Both are located by whole-function
byte signatures generated from **BeamNG.drive 0.40.6** (build id
`1ec1c227b48210ede9094f925c42793bffe35aef`); the pre-2026-11-22 code targeted 0.40.4. 0.40.1
predates both and was never validated. A single changed byte in any required function makes
the locator fail and the status read `not applied: another game build (...)`.

**Next:** run the new scan tool against the player's binary, then add a 0.40.1 signature set
(or a structural locator) keyed by the ELF build id. The scan tool prints the failing function
and its match count, which is exactly what a new signature set needs.

## Diagnostics added in RealNG

```sh
# what the server sees around a coordinate, and which cell it is in
.venv/bin/python tools/place_audit.py --lat 35.6109 --lon 45.4627 --query Sulaimani

# do the Linux engine patches match this game binary? (build id + every locator)
python3 tools/gcpatch/scan.py
```

Both are read-only and use the same cache / Overture release as the server.

## Working rules for this fork

1. One issue per commit; keep the upstream contract tests green.
2. Every change that alters cached output bumps the matching `FORMAT`/`LAYER_VERSIONS` and
   updates the goldens.
3. New generator rules must generalise (no coordinates, road names or OSM ids in the code).
4. The mod stays Lua; new server algorithms go in `native/earthfast`.
5. Report what was actually tested; "not tested in game" is a valid line.