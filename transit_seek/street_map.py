"""A plain street map of anywhere, drawn from the open street data on request."""
import io, math, unicodedata

SIZE = 900
WIDE = {"trunk": 5, "primary": 5, "secondary": 4, "tertiary": 3, "residential": 2, "unclassified": 2, "living_street": 2}


def draw(world, cx, cy, width, me):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (SIZE, SIZE), "#f7f5f0")
    d, font, small = ImageDraw.Draw(im), ImageFont.load_default(13), ImageFont.load_default(11)
    k = SIZE/width
    at = lambda x, y: ((x-cx)*k+SIZE/2, SIZE/2-(y-cy)*k)
    half, nodes, used = width/2, world.streets.data["nodes"], []

    def label(p, text, fill, f):
        text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()      # the built-in font has no macrons
        box = d.textbbox(p, text, font=f)
        box = box[0]-2, box[1]-1, box[2]+2, box[3]+1
        if box[0] < 0 or box[1] < 0 or box[2] > SIZE or box[3] > SIZE-14 or any(
                box[0] < u[2] and u[0] < box[2] and box[1] < u[3] and u[1] < box[3] for u in used):
            return
        used.append(box)
        d.rectangle(box, fill="#ffffff")
        d.text(p, text, fill=fill, font=f)

    names = {}
    for name, kind, refs in world.streets.data["ways"]:
        road = WIDE.get(kind.replace("_link", ""), 1)
        if road == 1 and width > 3000 or road < 3 and width > 9000:
            continue
        pts = [nodes[r] for r in refs]
        if not any(abs(x-cx) < half*1.1 and abs(y-cy) < half*1.1 for x, y in pts):
            continue
        d.line([at(*p) for p in pts], fill="#b9b2a5" if road > 1 else "#d8d0c2", width=road)
        if name:
            for a, b in zip(pts, pts[1:]):
                mid = (a[0]+b[0])/2, (a[1]+b[1])/2
                if abs(mid[0]-cx) < half*.9 and abs(mid[1]-cy) < half*.9:
                    names[name] = max(names.get(name, (0, 0, None)), (road, math.dist(a, b), mid))
    x, y = at(*me)
    d.ellipse((x-7, y-7, x+7, y+7), fill="#d33", outline="white", width=2)
    label((x+9, y-7), "you", "#d33", font)
    if width <= 2500:
        for i, s in enumerate(world.city.stops):
            if abs(s["x"]-cx) < half and abs(s["y"]-cy) < half:
                x, y = at(s["x"], s["y"])
                d.rectangle((x-3, y-3, x+3, y+3), fill="#1c6dd0")
                label((x+5, y-6), f"S{i}", "#1c6dd0", small)
    for name, (_, _, mid) in sorted(names.items(), key=lambda n: n[1][:2], reverse=True):
        label(at(*mid), name, "#4a4438", font)
    if width <= 1500:
        for name, kind, px, py in world.places:
            if kind != "street" and abs(px-cx) < half and abs(py-cy) < half:
                x, y = at(px, py)
                d.ellipse((x-2, y-2, x+2, y+2), fill="#2d8a4e")
                label((x+4, y-6), name[:28], "#2d8a4e", small)
    step = next(s for s in (50, 100, 200, 500, 1000, 2000, 5000) if width/s <= 10)
    for i in range(math.ceil((cx-half)/step), math.floor((cx+half)/step)+1):
        x = at(i*step, 0)[0]
        d.line((x, SIZE-14, x, SIZE-9), fill="black"); d.text((x+2, SIZE-14), str(i*step), fill="black", font=small)
    for i in range(math.ceil((cy-half)/step), math.floor((cy+half)/step)+1):
        y = at(0, i*step)[1]
        d.line((0, y, 5, y), fill="black"); d.text((7, y-6), str(i*step), fill="black", font=small)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80)
    return out.getvalue()
