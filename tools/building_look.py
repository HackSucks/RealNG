#!/usr/bin/env python3
"""Add a building (or a whole complex) look to building_looks.json so it resembles the real one.

    # a photo of the wall (crop to the wall, e.g. the middle of the facade) and of the roof/top, floors and height
    python3 tools/building_look.py add --name "my complex" --lat 35.6 --lon 45.45 --radius 60 \\
        --wall-photo wall.jpg --wall-crop 0.2,0.3,0.8,0.7 --floors 9 --material plaster --roof-shape flat
    python3 tools/building_look.py add --lat 35.6 --lon 45.45 --facade-color "#d8c3a5" --roof-color "#8a3b2e"
    python3 tools/building_look.py list
    python3 tools/building_look.py remove --name "my complex"

--lat/--lon: a point inside the building's footprint (one building), or with --radius the centre of the complex
(every building whose centre is within that many metres). The file is server/buildinglooks.py's: set
BNE_BUILDING_LOOKS=<path> to keep it elsewhere. Wall and roof colours from a photo are the most common colour of
the crop (4 bits per channel), skipping near-black and near-white pixels (windows' shadow, sky, glare); needs Pillow.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "server"))
import buildinglooks  # noqa: E402


def dominant_colour(photo, crop=None):
    """'#rrggbb' of the most common mid-tone colour in photo (crop: x0,y0,x1,y1 as fractions of the image)."""
    try:
        from PIL import Image
    except ImportError:
        sys.exit("reading colours from a photo needs Pillow (pip install pillow); or give --facade-color")
    import numpy as np
    img = Image.open(photo).convert("RGB")
    if crop:
        x0, y0, x1, y1 = crop
        w, h = img.size
        img = img.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))
    img.thumbnail((160, 160))
    px = np.asarray(img, np.int32).reshape(-1, 3)
    lum = px.mean(axis=1)
    keep = px[(lum > 40) & (lum < 235)]
    if len(keep) == 0:
        keep = px
    q = (keep >> 4)
    code = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    top = np.bincount(code).argmax()
    rgb = keep[code == top].mean(axis=0).round().astype(int)
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb)


def _crop(text):
    if not text:
        return None
    v = [float(t) for t in text.split(",")]
    if len(v) != 4 or not all(0 <= t <= 1 for t in v) or v[0] >= v[2] or v[1] >= v[3]:
        sys.exit("--*-crop is x0,y0,x1,y1 as fractions of the image, e.g. 0.2,0.3,0.8,0.7")
    return v


def read(path):
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {"looks": doc}
    return {"looks": []}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("add", "list", "remove"))
    ap.add_argument("--file", default=buildinglooks.path() or buildinglooks.DEFAULT_PATH)
    ap.add_argument("--name", default="")
    ap.add_argument("--lat", type=float)
    ap.add_argument("--lon", type=float)
    ap.add_argument("--radius", type=float, default=0.0, help="m: a whole complex around the point")
    ap.add_argument("--id", help="the feature's id instead of a point")
    ap.add_argument("--facade-color")
    ap.add_argument("--roof-color")
    ap.add_argument("--wall-photo")
    ap.add_argument("--wall-crop")
    ap.add_argument("--roof-photo")
    ap.add_argument("--roof-crop")
    ap.add_argument("--material", help="facade material: plaster, brick, concrete, glass, stone ...")
    ap.add_argument("--roof-material")
    ap.add_argument("--roof-shape", help="flat, gabled, hipped, dome ...")
    ap.add_argument("--floors", type=float)
    ap.add_argument("--height", type=float, help="m")
    a = ap.parse_args(argv)
    doc = read(a.file)
    looks = doc.setdefault("looks", [])
    if a.cmd == "list":
        for i, e in enumerate(looks):
            print(i, e.get("name", ""), e.get("lat"), e.get("lon"), e.get("radius_m", 0), e.get("id", ""), e.get("set"))
        return 0
    if a.cmd == "remove":
        if not a.name:
            ap.error("remove needs --name")
        keep = [e for e in looks if e.get("name") != a.name]
        print("removed %d" % (len(looks) - len(keep)))
        doc["looks"] = keep
    else:
        if a.id is None and (a.lat is None or a.lon is None):
            ap.error("add needs --lat and --lon (a point in the building) or --id")
        sets = {}
        fc = a.facade_color or (dominant_colour(a.wall_photo, _crop(a.wall_crop)) if a.wall_photo else None)
        rc = a.roof_color or (dominant_colour(a.roof_photo, _crop(a.roof_crop)) if a.roof_photo else None)
        for k, v in (("facade_color", fc), ("roof_color", rc), ("facade_material", a.material),
                     ("roof_material", a.roof_material), ("roof_shape", a.roof_shape), ("num_floors", a.floors),
                     ("height", a.height)):
            if v is not None:
                sets[k] = v
        if not sets:
            ap.error("nothing to set: give a colour, photo, material, shape, floors or height")
        entry = {"name": a.name, "set": sets}
        if a.id:
            entry["id"] = a.id
        else:
            entry.update(lat=a.lat, lon=a.lon, radius_m=a.radius)
        if buildinglooks._clean(entry) is None:
            ap.error("invalid look")
        doc["looks"] = [e for e in looks if not (a.name and e.get("name") == a.name)] + [entry]
        print("added:", json.dumps(entry))
    with open(a.file, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print("wrote", a.file, "- restart the server; tiles with buildings rebuild once")
    return 0


if __name__ == "__main__":
    sys.exit(main())
