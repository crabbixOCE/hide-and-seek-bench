"""Supersampled map and score graphics. Pillow is only needed for export."""

import math
from functools import lru_cache

from PIL import Image, ImageColor, ImageDraw, ImageFont

from .video import FPS, clock, describe, smooth, span

WIDTH, HEIGHT = 1280, 720
MAP = 784
S = 2
INK = "#0b1522"
PANEL = "#142334"
LINE = "#304356"
WHITE = "#f4f8ff"
MUTED = "#adbed0"
DEFAULT = {"candidate": "#ffdb72", "seeker": "#50ead8", "hider": "#ff8979"}


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def tint(a, b, t):
    return mix(ImageColor.getrgb(a), ImageColor.getrgb(b), t)


def scaled(values):
    return tuple(round(v * S) for v in values)


@lru_cache(maxsize=128)
def font(size, weight):
    try:
        return ImageFont.truetype(f"Lato-{weight}.ttf", size * S)
    except OSError:
        name = "DejaVuSans" if weight == "Regular" else "DejaVuSans-Bold"
        try:
            return ImageFont.truetype(name + ".ttf", size * S)
        except OSError:
            return ImageFont.load_default(size * S)


class Canvas:
    def __init__(self, image):
        self.image = image
        self.d = ImageDraw.Draw(image, "RGBA")

    def text(self, x, y, value, size=18, color=WHITE, weight="Bold", align="l", limit=None):
        value = str(value)
        face = font(size, weight)
        if limit and face.getlength(value) > S * limit:
            face = font(max(10, int(size * S * limit / face.getlength(value))), weight)
            if face.getlength(value) > S * limit:
                while value and face.getlength(value + "…") > S * limit:
                    value = value[:-1]
                value += "…"
        self.d.text(scaled((x, y)), value, font=face, fill=color, anchor=align + "m")

    def rect(self, box, fill, radius=0, border=None):
        self.d.rounded_rectangle(scaled(box), radius * S, fill, border, S)

    def dot(self, point, r, fill, border=None, width=1):
        x, y = point
        self.d.ellipse(scaled((x - r, y - r, x + r, y + r)), fill, border, round(width * S))

    def line(self, points, color, width=1):
        self.d.line([scaled(p) for p in points], color, round(width * S), joint="curve")

    def poly(self, points, color):
        self.d.polygon([scaled(p) for p in points], color)

    def icon(self, x, y, color, diamond=False):
        if diamond:
            self.poly([(x - 10, y), (x, y - 10), (x + 10, y), (x, y + 10)], color)
            self.dot((x, y), 3, INK)
        else:
            self.dot((x, y), 9, color)
            self.dot((x, y), 4, INK)


def half_plane(origin, delta):
    """Clip the viewport to the closer side of a perpendicular bisector."""
    x, y = origin
    dx, dy = delta
    corners = [(0, 0), (MAP, 0), (MAP, HEIGHT), (0, HEIGHT)]
    values = [(a - x) * dx + (b - y) * dy for a, b in corners]
    points = []
    for i, value in enumerate(values):
        prev = values[i - 1]
        if (prev < 0) != (value < 0):
            points.append(mix(corners[i - 1], corners[i], prev / (prev - value)))
        if value >= 0:
            points.append(corners[i])
    return points


class Renderer:
    def __init__(self, replay):
        self.r = replay
        config = replay.config
        theme = DEFAULT | config.get("theme", {})
        self.gold, self.blue, self.red = (theme[k] for k in DEFAULT)
        self.xy = {s: (n["x_m"], n["y_m"]) for s, n in replay.net.nodes.items()}
        xs, ys = zip(*self.xy.values())
        self.fit = min((MAP - 136) / max(1, max(xs) - min(xs)), 508 / max(1, max(ys) - min(ys)))
        center = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
        self.cameras = []
        camera = {"center_m": center, "zoom": 1} | config.get("camera", {})
        self.cameras.append(camera)
        for turn in replay.turns:
            camera = camera | turn.options.get("camera", {})
            self.cameras.append(camera)
        self.cameras.append(camera | config.get("outro_camera", {}))
        for view in self.cameras:
            if not math.isfinite(view["zoom"]) or view["zoom"] <= 0:
                raise ValueError("camera zoom must be positive and finite")
        self.edges = sorted(
            {
                tuple(sorted((e["from"], e["to"])))
                for e in replay.net.data["edges"]
                if e.get("departures") or e["mode"] == "transit"
            }
        )
        self.source = config.get("credit", replay.net.data.get("metadata", {}).get("source", ""))
        self.base = None

    def _project(self, i, u):
        a, b = self.cameras[max(0, i)], self.cameras[i + 1]
        t = smooth(u / (0.23 if i == len(self.r.turns) else 0.48))
        cx, cy = mix(a["center_m"], b["center_m"], t)
        self.scale = self.fit * (a["zoom"] + t * (b["zoom"] - a["zoom"]))
        self.origin = (MAP / 2 - cx * self.scale, 370 + cy * self.scale)
        key = (self.origin, self.scale)
        if key == self.base:
            return
        self.base = key
        self.points = {s: self.point(x, y) for s, (x, y) in self.xy.items()}
        self.background = Image.new("RGB", (WIDTH * S, HEIGHT * S), INK)
        c = Canvas(self.background)
        # The map uses only feed coordinates and direct stop-to-stop links.
        for radius in range(495, 0, -12):
            c.dot((MAP / 2, 364), radius, tint(INK, "#162c41", 1 - radius / 495))
        step = self.scale * 500
        while step < 50:
            step *= 2
        while step > 170:
            step /= 2
        for ix in range(math.ceil(MAP / step)):
            x = self.origin[0] % step + ix * step
            c.line([(x, 0), (x, HEIGHT)], "#9ac4eb14")
            for iy in range(math.ceil(HEIGHT / step)):
                y = self.origin[1] % step + iy * step
                if ix == 0:
                    c.line([(0, y), (MAP, y)], "#9ac4eb14")
                c.dot((x, y), 1, "#496077")
        for a, b in self.edges:
            c.line([self.points[a], self.points[b]], "#466079", 1.5)
        for p in self.points.values():
            c.dot(p, 2.7, "#71869d", INK)

    def point(self, x, y):
        return self.origin[0] + x * self.scale, self.origin[1] - y * self.scale

    def _geometry(self, c, turn, here, u, i):
        e = turn.event
        kind = e["type"]
        color = self.blue
        x, y = here
        if "answer" not in e:
            return
        if kind == "ask_radius":
            radius = e["action"]["radius_m"] * self.scale
            c.dot(here, radius, color + "16", color, 2)
            c.dot(here, radius * smooth(u / 0.42), None, color + "70", 1.5)
        if kind == "ask_direction":
            direction = e["answer"]
            right = MAP if "east" in direction else 0 if "west" in direction else x
            top = 0 if "north" in direction else HEIGHT if "south" in direction else y
            c.rect((min(x, right), min(y, top), max(x, right), max(y, top)), color + "20")
            c.line([(right, y), here, (x, top)], color, 2)
        if kind == "ask_match" and e["action"]["attribute"] == "area":
            area = self.r.net.nodes[turn.before.positions[e["seeker"]]].get("area", "")
            if area.startswith("2 km grid "):
                left, bottom = (int(f.split("=")[1]) * 2000 for f in area[10:].split(","))
                c.rect(
                    (*self.point(left, bottom + 2000), *self.point(left + 2000, bottom)),
                    color + "20",
                    0,
                    color,
                )
        if kind == "ask_thermometer":
            prev = next(
                t
                for t in reversed(self.r.turns[:i])
                if t.event["seeker"] == e["seeker"] and "mode" in t.event
            )
            px, py = self.points[prev.event["from"]]
            dx, dy = x - px, y - py
            mid = ((x + px) / 2, (y + py) / 2)
            n = math.hypot(dx, dy)
            if n and e["answer"] != "same":
                sign = 1 if e["answer"] == "warmer" else -1
                shape = half_plane(mid, (sign * dx, sign * dy))
                if len(shape) >= 3:
                    c.poly(shape, color + "20")
                c.line([(mid[0] + k * dy / n, mid[1] - k * dx / n) for k in (-1600, 1600)], color, 2)

    def _marker(self, c, p, label, color, phase, diamond=False, above=False):
        x, y = p
        c.dot(p, 15 + 13 * phase, None, color + f"{int(170 * (1 - phase)):02x}", 2)
        c.dot(p, 13, INK, color, 1.5)
        c.icon(x, y, color, diamond)
        width = font(15, "Black").getlength(label) / S + 22
        left = max(10, min(MAP - width - 10, x - width / 2))
        sign = -1 if above and y > 145 or y > 598 else 1
        cy = y + sign * 39
        c.line([(x, y + sign * 13), (x, cy)], color, 1.5)
        c.rect((left, cy - 14, left + width, cy + 14), color, 6, INK)
        c.text(left + width / 2, cy, label, 15, INK, "Black", "m")

    def _map(self, c, i, u, turn, progress, move, phase, captured, outro, intro):
        e = turn.event
        target = self.points[self.r.target]
        who = e["seeker"]
        here = self.points[turn.before.positions[who]]
        if not intro and not outro:
            self._geometry(c, turn, here, u, i)
        keep = turn.after.candidates if not intro else turn.before.candidates
        radius = 4 if len(keep) > 60 else 5.5 if len(keep) > 10 else 7
        if progress < 1:
            for s in sorted(turn.before.candidates - keep):
                c.dot(self.points[s], 4 - progress * 1.5, tint(self.gold, "#71869d", progress), INK)
        for s in sorted(keep):
            p = self.points[s]
            if intro:
                # Light the eligible stops from south to north on the opening map.
                reveal = smooth(12 * u - 1.5 * (640 - p[1]) / 510)
                if reveal == 0:
                    continue
                radius = 4 * reveal
            if len(keep) <= 60:
                c.dot(p, radius + 4, self.gold + "35")
            c.dot(p, radius, self.gold, INK, 1.5)
        for number, t in enumerate(self.r.turns[: i + 1]):
            if "mode" not in t.event:
                continue
            start, end = self.points[t.event["from"]], self.points[t.event["to"]]
            if number == i:
                here = end = mix(start, end, move)
            c.line([start, end], INK, 9)
            c.line([start, end], self.blue, 5)
            c.dot(start, 4, INK, self.blue, 2)
        if captured:
            c.dot(target, 42 + phase * 48, None, self.gold + f"{int(200 * (1 - phase)):02x}", 2)
            for j in range(16):
                a = j * math.pi / 8
                c.line(
                    [
                        (target[0] + math.cos(a) * r, target[1] + math.sin(a) * r)
                        for r in (27 + phase * 18, 35 + phase * 22)
                    ],
                    self.gold,
                    2,
                )
            self._marker(c, target, "CAPTURE", self.gold, phase, above=True)
        else:
            known = len(turn.after.candidates if progress >= 1 else turn.before.candidates) == 1
            label = "TARGET IDENTIFIED" if known else "HIDER  /  SECRET"
            self._marker(c, target, label, self.red, phase, True, target[1] <= here[1])
            for j, position in enumerate(turn.before.positions):
                point = here if j == who else self.points[position]
                name = "SEEKER" if self.r.solo else f"SEEKER {j + 1}"
                self._marker(c, point, name, self.blue, phase, above=point[1] < target[1])
        # Frame the plot with a north arrow, scale and persistent key.
        c.rect((16, 91, 58, 160), INK + "ce", 6)
        c.text(37, 111, "N", 14, MUTED, "Black", "m")
        c.poly([(37, 125), (28, 148), (37, 143), (46, 148)], WHITE)
        c.poly([(37, 125), (37, 143), (46, 148)], MUTED)
        metres = 10 ** math.floor(math.log10(110 / self.scale))
        metres *= max(k for k in (1, 2, 5) if k * metres * self.scale <= 110)
        right = 29 + metres * self.scale
        c.rect((17, 592, right + 12, 644), INK + "db", 6)
        c.line([(29, 626), (29, 632), (right, 632), (right, 626)], WHITE, 2)
        c.text(29, 611, f"{metres:g} m", 15)
        if len(keep) == 1:
            return
        c.rect((MAP - 191, 96, MAP - 18, 134), INK, 8, LINE)
        c.dot((MAP - 171, 115), 5, self.gold)
        c.text(MAP - 156, 115, "Possible stop", 16)

    def _frame(self, c, elapsed, i, u):
        r = self.r
        c.rect((0, 0, WIDTH, 78), INK)
        c.line([(0, 78), (WIDTH, 78)], LINE)
        c.rect((MAP, 79, WIDTH, 658), PANEL)
        c.line([(MAP, 78), (MAP, 658)], LINE)
        path = [(33, 52), (46, 39), (61, 39), (74, 26)]
        c.line(path, self.blue, 5)
        for p in (path[0], path[-1]):
            c.dot(p, 7, INK, self.blue, 4)
        c.text(96, 38, "Transit Seek", 29, WHITE, "Black", limit=170)
        c.line([(281, 22), (281, 56)], LINE)
        c.text(306, 38, r.city, 27, WHITE, "Heavy", limit=185)
        c.rect((510, 22, 600, 55), "#223449", 6)
        c.text(555, 39, "SOLO V3" if r.solo else "DUO V2", 15, WHITE, "Black", "m")
        agents = r.config.get(
            "agents", "Seeker   ×   Automated hider" if r.solo else "Two seekers   ×   Hider"
        )
        c.text(623, 39, agents, 18, MUTED, limit=358)
        c.line([(1002, 22), (1002, 56)], LINE)
        c.text(1028, 38, clock(elapsed), 26, WHITE, "Black", limit=113)
        c.text(1250, 39, "/  " + clock(r.rules.time_budget_seconds), 18, MUTED, align="r", limit=101)
        c.rect((0, 658, WIDTH, HEIGHT), INK)
        c.line([(0, 658), (WIDTH, 658)], LINE)
        c.text(29, 689, self.source, 15, MUTED, limit=480)
        total = len(r.turns)
        number = min(i + 1, total)
        c.text(549, 689, f"TURN   {number:02}  /  {total:02}", 15, WHITE, "Black", limit=125)
        step = 545 / total
        for j in range(total):
            x = 703 + j * step
            width = max(0.5, step - min(4, step / 4))
            c.rect((x, 687, x + width, 692), self.blue if j < i else LINE, 2)
            if j == i and u:
                c.rect((x, 687, x + width * u, 692), self.blue, 2)

    def _intro(self, c):
        r = self.r
        subtitle = r.config.get(
            "subtitle",
            f"{len(r.net.nodes):,} stops   /   " + ("GTFS timetable" if r.schedule else "Transit graph"),
        )
        c.text(821, 127, subtitle, 19, self.gold, "Black", limit=425)
        c.text(819, 193, "One hidden stop.", 48, WHITE, "Black", limit=425)
        c.line([(821, 243), (1243, 243)], LINE)
        c.icon(833, 287, self.red, True)
        c.text(858, 287, "HIDER", 18, self.red, "Black")
        c.text(821, 333, "Pick a secret stop. Each question", 24, limit=424)
        c.text(
            821,
            366,
            "earns cards to delay the seeker" if r.solo else "earns cards to delay the seekers.",
            24,
            limit=424,
        )
        if r.solo:
            c.text(821, 399, "and a permanent time bonus.", 24, limit=424)
        for j, name in enumerate(r.turns[0].before.hand):
            x = 821 + j * 117
            c.rect((x, 423, x + 110, 455), "#312936", 6, self.red)
            c.text(x + 55, 439, name.capitalize(), 16, WHITE, "Bold", "m", 98)
        c.icon(833, 493, self.blue)
        c.text(858, 493, "SEEKER" if r.solo else "SEEKERS", 18, self.blue, "Black")
        c.text(821, 537, "Spend time on map and route clues.", 24, limit=424)
        c.text(821, 570, "Rule out stops. Catch a ride or walk", 24, limit=424)
        c.text(821, 603, "to the hidden stop for capture.", 24, limit=424)

    def _hud(self, c, turn, progress, u, captured):
        e = turn.event
        old, new = turn.before, turn.after
        before, after = len(old.candidates), len(new.candidates)
        count = round(before + (after - before) * progress)
        c.text(821, 118, "POSSIBLE STOPS", 16, MUTED, "Black")
        c.text(819, 172, count, 65, self.gold, "Black", limit=175)
        if count < before and count > 1 and not captured:
            msg = f"−{before - count} this turn"
        elif count == 1:
            msg = "Target identified" if not captured else "Target reached"
        else:
            msg = f"of {self.r.stats['initial']:,} at the start"
        c.text(1242, 173, msg, 23, WHITE, "Heavy", "r", 240)
        c.line([(821, 223), (1243, 223)], LINE)
        c.icon(831, 257, self.blue)
        role = "SEEKER" if self.r.solo else f"SEEKER {e['seeker'] + 1}"
        if "answer" in e:
            role += f"    /    CLUE {new.questions:02}"
        c.text(853, 257, role, 16, self.blue, "Black", limit=242)
        c.text(1243, 257, "+" + span(e["seconds"]), 18, MUTED, "Heavy", "r")
        title, detail = describe(turn)
        if "answer" in e:
            detail += f"   /   {before - after} ruled out"
        elif turn.penalty:
            detail += "   /   " + span(turn.penalty) + " penalty"
        c.text(
            820,
            304,
            "Captured!" if captured else turn.options.get("title", title),
            32,
            WHITE,
            "Black",
            limit=423,
        )
        c.text(821, 345, turn.options.get("callout", detail), 22, self.blue, limit=423)
        c.line([(821, 383), (1243, 383)], LINE)
        card = e["hider_action"].get("card")
        supply = new.resources - old.resources - e.get("hider_resources_earned", 0)
        effect = {
            "supply": f"Gain {supply} resource" + ("" if supply == 1 else "s"),
            "detour": "Add 3 min to the next move",
            "interference": "Add 3 min to the next question",
            "congestion": "Add 90s to each of two moves",
            "ward": "Block one attempt to clear a penalty",
            "recon": f"Refill the hand   /   {len(turn.draws)} drawn this turn",
            None: "No card played",
        }[card]
        if e.get("hider_effect") == "fizzled":
            effect = "No active Detour or Interference"
        c.icon(831, 416, self.red, True)
        c.text(853, 416, "HIDER    /    CARD PLAY" if card else "HIDER", 16, self.red, "Black")
        c.text(
            1243,
            416,
            f"{new.resources} resource" + ("" if new.resources == 1 else "s"),
            16,
            MUTED,
            align="r",
        )
        c.text(821, 459, card.capitalize() if card else "Pass", 30, WHITE, "Black")
        c.text(821, 496, turn.options.get("hider", effect), 21, self.red, limit=422)
        c.text(821, 536, "HAND", 14, MUTED, "Black")
        if turn.draws:
            c.text(1243, 536, f"+{len(turn.draws)} DRAWN", 14, self.red, "Black", "r")
        for j, name in enumerate(new.hand):
            x = 821 + j * 107
            drawn = j >= len(new.hand) - len(turn.draws)
            bg = tint(PANEL, self.red, 0.15 + 0.15 * (1 - smooth(u / 0.5))) if drawn else "#223448"
            c.rect((x, 554, x + 101, 587), bg, 6, self.red if drawn else LINE)
            c.text(x + 50, 570, name.capitalize(), 16, WHITE, "Bold", "m", 93)
        if self.r.solo:
            c.text(821, 621, "Permanent bonus", 19)
            if new.bonus != old.bonus:
                c.text(1036, 621, f"+{span(new.bonus - old.bonus)}", 18, self.red, "Black", "m")
            c.text(1243, 621, f"{span(new.bonus)} total", 20, self.gold, "Black", "r", 135)

    def _outro(self, c):
        r, s = self.r, self.r.stats
        c.text(821, 121, "MATCH RESULT", 16, self.gold, "Black")
        title = (
            "Captured" if s["captured"] else "Time limit" if r.reason == "time_budget" else "No capture"
        )
        c.text(819, 178, title, 50, WHITE, "Black", limit=238)
        c.text(1243, 179, span(s["elapsed_s"]), 32, self.gold, "Black", "r", 175)
        rows = [
            ("Questions", str(s["questions"])),
            ("Time to identify", span(s["identified_s"])),
            (
                "Travel after identification" if s["captured"] else "Elapsed after identification",
                span(s.get("post_id_s")),
            ),
            ("GTFS oracle" if r.schedule else "Fastest route", span(s.get("oracle_s"))),
        ]
        if r.solo:
            rows.extend(
                [
                    ("Permanent hiding bonus", "+" + span(s["banked_s"])),
                    ("Effective survival", span(s["survival_s"])),
                ]
            )
        for j, (name, value) in enumerate(rows):
            y = 252 + j * 51
            c.line([(821, y - 26), (1243, y - 26)], LINE)
            c.text(821, y, name, 20, MUTED if j < 5 else WHITE, limit=267)
            c.text(1243, y, value, 22, self.red if j >= 4 else WHITE, "Black", "r", 146)
        c.line([(821, 541), (1243, 541)], LINE)
        c.line([(823, 581), (829, 587), (840, 574)], self.blue, 3)
        c.text(855, 581, "Deterministic replay verified", 20, self.blue, "Heavy", limit=386)
        c.text(855, 615, r.config.get("verification", ""), 18, MUTED, limit=386)

    def poster(self):
        self._project(-1, 1)
        c = Canvas(self.background.copy())
        self._map(c, -1, 1, self.r.turns[0], 0, 0, 0.45, False, False, True)
        self._frame(c, 0, -1, 0)
        c.text(823, 153, "TRANSIT SEEK BENCH", 19, self.blue, "Black")
        c.text(820, 236, f"{len(self.xy):,} stops.", 70, WHITE, "Black", limit=422)
        c.text(820, 315, "One hider.", 70, self.gold, "Black", limit=422)
        subject = "the seeker" if self.r.solo else "the seekers"
        c.text(823, 402, f"Can {subject} reach the right", 26, limit=423)
        c.text(823, 439, "stop before time runs out?", 26, limit=423)
        c.rect((823, 503, 1173, 575), self.blue, 36)
        c.poly([(855, 527), (855, 551), (874, 539)], INK)
        c.text(894, 538, "Watch replay", 24, INK, "Black")
        c.text(
            1145,
            539,
            clock(round(self.r.frames / FPS))[3:]
            if self.r.frames < 3600 * FPS
            else clock(round(self.r.frames / FPS)),
            21,
            INK,
            "Heavy",
            "r",
        )
        return c.image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)

    def frame(self, frame):
        r = self.r
        i, u = r.locate(frame)
        intro, outro = i < 0, i == len(r.turns)
        turn = r.turns[max(0, min(i, len(r.turns) - 1))]
        self._project(i, u)
        c = Canvas(self.background.copy())
        t = 0 if intro else 1 if outro else u
        elapsed, move = turn.progress(t)
        progress = smooth((t - 0.12) / 0.43) if "answer" in turn.event else move
        captured = turn.event.get("captured") and move >= 1
        self._map(c, i, u, turn, progress, move, (frame / (FPS * 1.6)) % 1, captured, outro, intro)
        self._frame(c, elapsed, i, u)
        if intro:
            self._intro(c)
        elif outro:
            self._outro(c)
        else:
            self._hud(c, turn, progress, u, captured)
        return c.image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
