#!/usr/bin/env bash
# RealNG launch script: the world server and BeamNG.drive, with RealNG's fixes on.
#
#   ./run_realng.sh                 start the world server and the game
#   ./run_realng.sh server          only the world server (start the game yourself)
#   ./run_realng.sh --no-game       the same, through launcher.py
#   ./run_realng.sh -- --verbose    after --: options for server/earthd.py
#
# RealNG's own switches (mapped gates, street-name signs, detailed far buildings, underpass
# walls) are set below unless you already set them; start.py and launcher.py set the same ones.
# The map cache and user folder are the same ones RealNG used (the installer found them).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PY="$HERE/.venv/bin/python"

if [ ! -x "$PY" ]; then
    echo "RealNG's server is not installed yet; running the installer first..."
    (cd "$HERE" && python3 install.py) || exit 1
fi

# RealNG's defaults. A value you set yourself wins, so each can be turned off:
#   BNE_ROAD_BARRIERS=off       no mapped gates/bollards
#   BNE_NODE_MARKINGS=off       no mapped stop / give-way / zebra paint
#   BNE_FARPACK_STYLE=sky       the upstream flat far-building packs (faster)
#   BNE_STREET_NAMES=off        no street-name blades
#   BNE_BLD_LOD_PX=2700         the upstream near-building LOD distance
#   BNE_UNDER_WALLS=off         plain underpass troughs
#   BNE_STREET_LOOKS=off        no Mapillary facade photos / wall colours
#   BNE_CALMING=off             no mapped speed humps / tables / cushions in the road profile
#   BNE_COMMUNITY_GATES=off     no inferred boom gates at gated areas (on = tagged only, closed = boom down)
#   BNE_GRADE_GUARD=off         no last-pass grade/crest guard on roads
#   BNE_ROAD_FOLLOW=off         roads as the upstream default grades them
#   BNE_FAST_DECK_ENDS=off      (also BNE_FAST_GAP, BNE_FAST_DECK_GROUND, BNE_FOOT_CLEAR) the upstream deck solver
export BNE_ROAD_BARRIERS="${BNE_ROAD_BARRIERS:-on}"
export BNE_NODE_MARKINGS="${BNE_NODE_MARKINGS:-on}"
export BNE_FARPACK_STYLE="${BNE_FARPACK_STYLE:-lite}"
export BNE_STREET_NAMES="${BNE_STREET_NAMES:-on}"
export BNE_BLD_LOD_PX="${BNE_BLD_LOD_PX:-1200}"
export BNE_UNDER_WALLS="${BNE_UNDER_WALLS:-on}"
export BNE_COMMUNITY_GATES="${BNE_COMMUNITY_GATES:-names}"
export BNE_STREET_LOOKS="${BNE_STREET_LOOKS:-on}"     # needs MAPILLARY_TOKEN or ~/.config/realng/mapillary_token
export BNE_CALMING="${BNE_CALMING:-on}"
for v in BNE_GRADE_GUARD BNE_ROAD_FOLLOW BNE_FAST_DECK_ENDS BNE_FAST_GAP BNE_FAST_DECK_GROUND BNE_FOOT_CLEAR; do
    [ -n "${!v+x}" ] || export "$v=on"
done

if [ "${1:-}" = "server" ]; then
    shift
    exec "$PY" "$HERE/start.py" --keep-mod "$@"
fi
exec "$PY" "$HERE/launcher.py" --keep-mod "$@"
