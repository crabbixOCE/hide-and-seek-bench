"""Street photos looked up as players need them. Nothing is prepared per place.

KartaView covers much of the world, needs no key, blurs faces and plates, and licenses
its images CC BY-SA 4.0. Every lookup and image is cached, so a game can be read back offline.
"""
import base64, hashlib, io, json, re, time, urllib.error, urllib.request
from pathlib import Path

CREDIT = "KartaView contributors, CC BY-SA 4.0"
API = "https://api.kartaview.org/2.0/photo/?lat={:.6f}&lng={:.6f}&radius={:d}&itemsPerPage=40"

RADIUS_MAX = 500


class Unavailable(ValueError):
    pass


def copies(row):
    """Other places to find a picture. Many links point at storage servers that have gone, but the files were moved."""
    link, out = row.get("fileurlLTh") or "", []
    for server in (row.get("storage"), "storage12", "storage2"):       # the last two hold what the dead ones did
        moved = re.sub(r"//storage\d+\.", f"//{server}.", link)
        if server and moved != link and moved not in out:
            out.append(moved)
    return ["https://cdn.kartaview.org/pr:sharp/"+base64.urlsafe_b64encode(u.encode()).decode().rstrip("=") for u in out]


class KartaView:
    def __init__(self, cache):
        self.cache = Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.dead = set()               # listed by the service, but the picture never loads

    def _get(self, url, suffix, tries=4):
        path = self.cache / (hashlib.sha256(url.encode()).hexdigest()[:24]+suffix)
        if path.exists():
            return path.read_bytes()
        for attempt in range(tries):
            try:
                raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20).read()
                break
            except (urllib.error.URLError, OSError) as exc:
                if isinstance(exc, urllib.error.HTTPError) and exc.code == 400:
                    raise RuntimeError(f"bad photo request: {url}") from exc
                if attempt == tries-1:
                    raise Unavailable("the photo service did not answer; try again") from exc
                time.sleep(1+attempt)
        part = path.with_suffix(".part")
        part.write_bytes(raw)
        part.replace(path)
        return raw

    def near(self, lat, lon, metres):
        if metres > RADIUS_MAX:
            raise ValueError(f"the photo service searches {RADIUS_MAX} m at most")
        rows = json.loads(self._get(API.format(lat, lon, int(metres)), ".json"))["result"]["data"] or []
        return [{"id": f"K{r['id']}", "lat": float(r["lat"]), "lon": float(r["lng"]), "url": r["imageLthUrl"], "copies": copies(r),
                 "faces": None if r["heading"] is None else round(float(r["heading"])) % 360, "taken": (r["shotDate"] or "")[:4]}
                for r in rows if r["autoImgProcessingResult"] == "BLURRED" and r["visibility"] == "public"
                and r["projection"] == "PLANE" and r["imageLthUrl"] and f"K{r['id']}" not in self.dead]

    def image(self, photo):
        links = [photo["url"], *photo.get("copies", ())]
        for n, url in enumerate(links, 1):
            try:
                return self._get(url, ".jpg", tries=1)
            except Unavailable:
                if n == len(links):               # every copy refused
                    self.dead.add(photo["id"])
                    raise


def sheet(raws, labels, across=4, size=(320, 214)):
    """Small pictures side by side, each with its name on it."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    out = Image.new("RGB", (across*size[0], -(-len(raws)//across)*size[1]), "white")
    font = ImageFont.load_default(16)
    for n, (raw, label) in enumerate(zip(raws, labels)):
        im = ImageOps.pad(Image.open(io.BytesIO(raw)).convert("RGB"), (size[0]-4, size[1]-4), color="white")
        d = ImageDraw.Draw(im)
        d.rectangle(d.textbbox((3, 2), label, font=font), fill="white")
        d.text((3, 2), label, fill="black", font=font)
        out.paste(im, (n % across*size[0]+2, n//across*size[1]+2))
    raw = io.BytesIO()
    out.save(raw, "JPEG", quality=80)
    return raw.getvalue()


def picture(raw, size, crop=None):
    """A plain JPEG with no metadata. crop is left, top, right, bottom in percent."""
    from PIL import Image
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    if crop:
        im = im.crop([round(v/100*(im.width if i % 2 == 0 else im.height)) for i, v in enumerate(crop)])
    scale = size/max(im.size)
    im = im.resize((max(1, round(im.width*scale)), max(1, round(im.height*scale))))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return out.getvalue()
