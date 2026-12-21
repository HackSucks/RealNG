# RealNG

RealNG is a fork of [BeamNG.Earth](https://github.com/TecnaGamer/BeamNG.Earth) that fixes
real-world road, building, streaming and engine-patch problems found in play.

- Upstream: `TecnaGamer/BeamNG.Earth`, base `1.11.3-beta` (`main`, commit `56840f1e4`).
- This fork: `HackSucks/RealNG`, working branch `realng` (the default branch).
- `upstream` is the original repository; `origin` is this fork.
- The upstream contributor rules still apply: deterministic output, complete cache keys,
  Rust for new server kernels, no per-frame mod work, no location-specific code.

## Launch

```sh
./run_realng.sh              # world server + BeamNG.drive (the usual way)
./run_realng.sh server       # only the world server; start the game yourself
./run_realng.sh --no-game    # the server through launcher.py
```

The script makes the server's venv if it is missing, sets RealNG's switches unless you already
did, and keeps the mod copy in the game. `BNE_ROAD_BARRIERS=off ./run_realng.sh` (and the other
variables listed in the script) goes back to the upstream behaviour for one switch.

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

**Done in RealNG:** far packs use the lite mesh (`BNE_FARPACK_STYLE=lite`) and the near detailed
mesh is kept farther out (`BNE_BLD_LOD_PX=1200` instead of 2700). **Next:** add skyline windows
and simple roofs, then check it at the reported place. A screenshot or the in-game
building-distance/object-detail settings are still needed to tune the LOD.

### 2. Sulaymaniah Heights (Sulaymaniyah, Iraq) missing or misplaced

**Finding:** the server sees the development. There are three OSM polygons called "Sulaimani
Heights": the **residential/gated complex** `way/1189138511` at **`35.6069, 45.4518`**, and two
`landuse=construction` extensions around `35.6109, 45.4627`. The coordinates used in the report
were the construction extensions, not the complex. Audits:

- `35.6109, 45.4627` (the construction polygons): owner cell `14/10261/6455` has 22 roads and
  54 buildings, **all Microsoft ML** (the plain boxes seen there); the residential grid is in
  the neighbour `14/10260/6455`, 115 m away.
- **`35.6069, 45.4518` (the complex's centroid): owner cell `14/10260/6455` has 392 roads
  (144 residential, 49 service), 90 buildings (44 OSM + 46 ML), including the `C1-C10`,
  `E33-E107`, `H476-H510` grid and the `D1`/`A` 22-storey OSM buildings.**

A road tile built at `35.6047, 45.4653` reports 42 ground lines, 2,072 m of road, 4 junctions
and no errors. So this is not missing Overture data and not a projection bug: the complex is at
`35.6069, 45.4518`. The entrance is a `barrier=gate`/gated-community entrance, and mapped
gates/barriers were **off by default** (`BNE_ROAD_BARRIERS=off`), so even the correct complex
had no gate. RealNG now turns mapped barriers on for normal launcher/`start.py` runs.

**Next:** use the complex centroid `35.6069, 45.4518` (not the construction extensions), and
check the server log if the grid still fails to stream. The audit tool below prints exactly
which cell owns a point and whether the development is in a streamed neighbour.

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

**Done in RealNG:** an underpass dip now inherits the dip's full depth as its cutting-wall
height and is re-cut against the lowered profile (`BNE_UNDER_WALLS=on`), so the lower road
sits in a trench with retaining walls instead of a bare trough. **Next:** correct clearance
(`LEVEL_SPACING`) and portal geometry; validate on the 65-site drivability gate.

### 5. Roads are unrecognizable because immersive pieces are missing

**Finding:** most pieces are on by default **if the server is started through `start.py` or
the launcher** (trees, buildings, gas stations, airports, sea, detailed near ground). A direct
`python server/earthd.py` run starts with trees/buildings/off, `near-visual=mesh`, and none of
the default-on experimental switches. Signage is also geo-gated: ordinary road signs only in
UA/CZ/PL/DE (+NL/SE switches), direction boards in BG/CZ/DE/PL/SE/UA, guide/exit signs only
US/FR/German Autobahn, town entry signs mostly Europe (not the US or Iraq). **Street-name
signs are not implemented at all.** Mapped zebra/stop-line paint, gates/bollards, traffic
calming and railway signals are env-only and off.

**Done in RealNG:** street-name blades at junctions in every country (`server/streetnames.py`,
`BNE_STREET_NAMES=on`), and mapped gates/barriers, stop/give-way/zebra paint and traffic calming
(`BNE_CALMING=on`) on by default for launcher/`start.py` runs. **Next:** expose the remaining
env-only furniture in the settings page, then widen the sign-country coverage / add a generic
international fallback.

### 6. `texfast` (texkeep/terfast) does not apply on Linux native 0.40.1

**Finding:** there is no `texfast`; the patches are **texkeep** ("faster ground texture
updates") and **terfast** ("faster terrain block swaps"). Both are located by whole-function
byte signatures generated from **BeamNG.drive 0.40.6** (build id
`1ec1c227b48210ede9094f925c42793bffe35aef`); the pre-2026-11-22 code targeted 0.40.4. 0.40.1
predates both and was never validated. A single changed byte in any required function makes
the locator fail and the status read `not applied: another game build (...)`.

**Done in RealNG:** a 0.40.1 signature set (`tools/gcpatch/bngearth_sigs_0401.h`, generated by
`mksigs.py --build 0.40.1`) is tried when the 0.40.6 set does not match. On the player's
0.40.1 Linux build (id `cc4c5e66…`) the scan now finds texkeep's `createTexture`, pack loader,
`requestDeleteTexture` and `destroySelf`, with the three vtable slots; terfast already matched.
The `flip`/`dup` refusals still pass, and `test_gcpatch_sigs` checks both builds when their
binaries are present. A source build (`tools/gcpatch/build.sh`) includes the new set; rebuild
the library after updating, or use the RealNG app build.

### 7. Search a town or a specific place, not just cities

**Finding:** the search box asked only outside services (Photon while typing, Nominatim on
Enter, Wikipedia/Wikidata). Photon refuses the app on many days, and the map's own Overture data
was used only for labels and the status bar, so a village or a named place often did not appear.

**Done in RealNG:** `server/localsearch.py` searches the map data itself:

- Overture `divisions` towns/villages/hamlets (`placenames.PlaceNames.search`), with spelling
  variants such as "Sulaimani" for "Sulaymaniyah";
- Overture `places` POIs (restaurants, shops, services, landmarks) in the cells around the
  player;
- the results are merged into `geocode.search` and returned first when they match as well as an
  outside result; the best town is kept even when eight businesses share the prefix.

Typing reads only cells already on disk; Enter fetches the missing ones. The map credits now
name Overture Maps too. This is what makes "Bazyan", "Zoya Restaurant" or "White Plus"
findable without a working Photon.

### 8. Cities still need recognizable real-world buildings

**Finding:** generic procedural buildings (even with regional styles and mapped colours) are not
enough to make a city read as itself. The upstream landmark registry had only five models (Eiffel
Tower, Arc de Triomphe, Big Ben, Colosseum, Statue of Liberty).

**Done in RealNG:** added landmark models from published dimensions, driven by their OSM
`src_record` and footprint (`server/landmarks.py`): the Taj Mahal, Brandenburg Gate, Burj
Khalifa, Sydney Opera House and Sagrada Família, with near/lite meshes and collision shapes.
Existing building-part handling still draws structures that already have detailed Overture parts
(for example the Empire State Building).

**Next:** more real-world facade detail and mapped signage for ordinary buildings, plus more
landmarks as their OSM footprints allow.

### 9. Billboards exist only in southern California

**Finding:** Overture has no billboard class, so `server/billboardsource.py` reads a bundled OSM extract
(`server/data/billboards.npz`, 445 points, all southern California). Anywhere else there are none.

**Done in RealNG:** `tools/build_billboards.py` pulls `advertising=billboard` nodes and ways for any
bounding box from Overpass and merges them into the extract (deterministic, de-duplicated, sorted by
latitude as `billboardsource` expects; a way keeps its centre and a negative id). Offline use:
`--from-json` with a saved reply. Run it for the places you drive, then clear the tile cache so already
built tiles pick the boards up. **Next:** a poster/ad texture set (the one mesh is the drag-strip board).

### 10. No security gates at gated residential areas

**Finding:** gates are drawn only where a `barrier=gate` / `lift_gate` point is mapped
(`drivefeat.barrier_rows`). A gated complex is usually mapped as a residential polygon with
`access=private` and no gate node, so its entrance had none.

**Done in RealNG:** `server/communitygates.py` (`BNE_COMMUNITY_GATES`, default `names`) crosses driveable local
roads (residential, service, unclassified, living street, tertiary) with the boundary of residential polygons
tagged gated (`gated=yes`, `residential=gated_community`, `landuse=residential` + `access=private/permit/residents`;
`names` mode adds names such as compound, residence, heights, villas, towers) and hands a boom gate (`lift_gate`)
to the existing barrier code: raised by default, never blocking a driven road; `closed` lowers the boom on roads the
AI does not drive. Residential complexes often have vehicle boom barriers rather than double-leaf gates, so inferred
complex entrances use the cabinet-and-boom model; mapped `barrier=gate` / `swing_gate` points on residential/local
roads still get stone pillars (`dp_hpost`) with wrought-iron leaves (`dp_hgate`) swung along the edges, and ordinary
gates keep the field-gate leaf. The checkpoint/speedtable props were removed. Edges made by the map cell clip are
ignored, and a mapped gate within 20 m is kept as the only one. **Next:** a guard booth model and a check on real
cells (the unit tests use synthetic polygons).

### 11. A named building should look like itself

**Finding:** the procedural look comes from Overture's attributes; where they are absent or wrong a building is a
generic one.

**Done in RealNG:** `building_looks.json` (see `building_looks.example.json`; `server/buildinglooks.py`) sets
facade/roof colour and material, roof shape, floors and height for a building (a point inside its footprint), a whole
complex (a radius) or a feature id. `tools/building_look.py add --lat .. --lon .. --wall-photo wall.jpg` reads the wall
colour from a photo. Its content digest is in the buildings' cache keys. Photo facade textures from Mapillary are now
handled by issue 12; fully bespoke signs/balcony meshes for named buildings are still future work.

### 12. Wall colours should come from the real world, automatically

**Finding:** most buildings have no mapped facade colour (OSM's `building:colour` already comes from the prebuilt
shards, `osmcolours.py`), so they take a procedural regional colour.

**Done in RealNG:** `server/streetlooks.py` (`BNE_STREET_LOOKS`, default `on`) samples Mapillary street photos in
the background while tiles build: photos 8-60 m from a building and facing it. A 128 px facade crop and its image
key, creator, camera pose and capture year are kept in `<cache>/streetlooks` (cache format v2). The cached crops are
packed into a session `streetlooks_atlas.png` before near building tiles are built (including cache hits), and near
building meshes map the crop onto the wall facing that camera with a `bne_bld_photo_atlas` material (`bldPhoto` in
the tile JSON); other walls and the lite mesh keep their material. A photo colour also fills `facade_color` where
Overture/OSM have none and no `building_looks.json` entry exists. Needs a free token with read/write permissions:
`MAPILLARY_TOKEN` or the first line of `~/.config/realng/mapillary_token`; without one it uses cached samples but
does not fetch new ones, and logs why. Samples are frozen per server run so the building mesh and atlas slots stay
deterministic. Per-image creator names and links are written to `streetlooks_attribution.json` in the session
folder, and the in-game credits line points to that file. If the atlas file is missing the mod refuses to swap the
material and logs it. Unit tests cover the sampler, cache/atlas, attribution, wall UVs and Lua material loading, and
cached session tiles contain the atlas material; in-game visual confirmation is still the final check. Crops may
include a tree, car, nearby wall or lighting cast; camera-pose rectification and occlusion checks remain future
improvements.

### 13. Overpasses nearly touch the ground, and mountain ground blocks tunnels

**Finding:** the Sulaymaniyah interchange (`35.580-35.582, 45.445-45.448`) probe reported only **4.03 m** top
clearance under a road deck (its physical underside ~1.8 m high). The lower road's dip was capped to a 106 m piece
on coarse elevation, and its depth was applied from ground rather than the elevated plan height, while a nearby
dead-end service lane faded the dip deeper over the whole joined network. Separately, tunnel-portal height
conversion compared geodetic elevation with the anchor frame's ENU heights (~3 m apart 6 km from the anchor), so the
terrain over a low arch could rise into the bore and block the tunnel.

**Done in RealNG:** primary/secondary roads spread their underpass dip over the joined major-road network (local
dead-ends no longer cap it), requirement depths are measured from the plan height toward the target, and
`roads._block_arch_raise` converts the caller's geodetic height into the frame before raising it over tunnel
archives, then back. Regression tests cover both (`server/tests/test_grading.py`, `test_tunnels.py`). The bridge-area
probe now reports no clearance blockers/defects and a lowest crossing ~7.3 m top clearance. **Next:** verify the
tunnel mouths and overpasses in game.

### 14. No speedbumps, and glitchy/low-poly roads in some areas

**Finding:** mapped `traffic_calming` nodes were implemented (`calming.py`) but `BNE_CALMING` defaulted **off**, so
speed humps, tables and cushions never reached the graded road profile. The town probe also showed `BNE_ROAD_FOLLOW`
applying short (4-12 m sigma) smoothing on coarse 30 m global DEM, which rode the model's 1-3 m noise into bumps;
follow was intended for detailed/lidar elevation. Enabling the full upstream road revamp blindly made probe bridge
steps and spikes worse.

**Done in RealNG:** `BNE_CALMING=on` is now a RealNG default, and road-follow smoothing/median is used only where
the DEM is detailed (not `dem.coarse_at`), including provisional L0 road flattening; coarse areas keep the longer
smoothing. Tests cover the coarse gate. **Next:** check the remaining reported road areas against the probe and tune
bridge/deck smoothness with the existing `BNE_FAST_DECK_*`/`BNE_FOOT_CLEAR` switches rather than enabling the whole
revamp.

## RealNG defaults

The normal entry points (`start.py`, `launcher.py`) now set these before the server starts,
unless the player set them by hand:

| Variable | Value | Why |
|---|---|---|
| `BNE_ROAD_BARRIERS` | `on` | mapped gates, lift gates, bollards and gated-community boom gates |
| `BNE_NODE_MARKINGS` | `on` | mapped stop / give-way / zebra paint at the same OSM nodes |
| `BNE_CALMING` | `on` | mapped speed humps, tables, cushions, dips and kerbed calming in the road profile and mesh |
| `BNE_FARPACK_STYLE` | `lite` | far building packs use the lite mesh (windows, roofs, porches) instead of flat sky boxes |
| `BNE_STREET_NAMES` | `on` | street-name blades at junctions in every country (new, `server/streetnames.py`) |
| `BNE_BLD_LOD_PX` | `1200` | near building meshes keep windows/porches/roof detail farther out (upstream 2700) |
| `BNE_UNDER_WALLS` | `on` | an underpass dip is re-cut as a full-depth trench with retaining walls |
| `BNE_COMMUNITY_GATES` | `names` | open boom gates where a road enters a gated residential complex (`server/communitygates.py`) |
| `BNE_STREET_LOOKS` | `on` | Mapillary facade textures and fallback wall colours (needs `MAPILLARY_TOKEN`) |

Most are also exposed by the upstream settings page; the drive-feature switches (barriers,
markings, calming, community gates) are environment-only today. They are in the plan/tile
cache keys, so the first start after switching to RealNG rebuilds the affected tiles once.

### Road smoothness switches (set by `run_realng.sh` only)

These are settings-page switches (`expGradeGuard`, `expRoadFollow`, part of `expRoadRevamp`), so they
are not in `REALNG_ENV` (the launcher test pins the page's own defaults). `run_realng.sh` exports them
as `on` unless you already set them; start the server another way and use the settings page instead.

| Variable | Why |
|---|---|
| `BNE_GRADE_GUARD` | last pass over each tile's road plans: class grade ceilings and the crest/sag window rule |
| `BNE_ROAD_FOLLOW` | roads below trunk class follow the land on detailed/lidar DEM (`FOLLOW_MEDIAN_M`); coarse global DEM keeps the longer smoothing |
| `BNE_FAST_DECK_ENDS`, `BNE_FAST_GAP`, `BNE_FAST_DECK_GROUND` | the ski-ramp fixes: deck ends, range bookkeeping, deck-over-ground crests |
| `BNE_FOOT_CLEAR` | footways over roads keep their clearance |

## Diagnostics added in RealNG

```sh
# what the server sees around a coordinate, and which cell it is in
.venv/bin/python tools/place_audit.py --lat 35.6109 --lon 45.4627 --query Sulaimani

# do the Linux engine patches match this game binary? (build id + every locator)
python3 tools/gcpatch/scan.py

# road geometry around a reported spot: clearance, deck ends, spikes, underpasses
.venv/bin/python tools/roadcorpus/probe.py --server server --cache /tmp/realng-cache \
    --lat 45.283144 --lon 25.060636 --r 300 --json /tmp/realng-probe.json
```

The probe writes one JSON file: `summary.clearance` (blockers under 2.5 m),
`summary.end_step`, `summary.spikes`, `summary.humps`, `summary.tunnels`. A clipping report
with that file and the coordinates is directly actionable.

Both are read-only and use the same cache / Overture release as the server.

## Working rules for this fork

1. One issue per commit; keep the upstream contract tests green.
2. Every change that alters cached output bumps the matching `FORMAT`/`LAYER_VERSIONS` and
   updates the goldens.
3. New generator rules must generalise (no coordinates, road names or OSM ids in the code).
4. The mod stays Lua; new server algorithms go in `native/earthfast`.
5. Report what was actually tested; "not tested in game" is a valid line.
