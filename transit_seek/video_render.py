"""Supersampled map and score graphics. Pillow is only needed for export."""

import math
from functools import lru_cache

from PIL import Image, ImageColor, ImageDraw, ImageFont

from . import clues
from .video import FPS, clock, describe, smooth, span

WIDTH, HEIGHT = 1280, 720
MAP, TOP, BOTTOM = 800, 84, 594
S = 2
INK = "#091523"
PANEL = "#101f30"
LINE = "#2b4055"
WHITE = "#f4f8ff"
MUTED = "#adbed0"
DEFAULT = {"candidate": "#ffce61", "seeker": "#50ead8", "hider": "#ff8b7d"}


def compact(seconds):
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return " ".join(f"{n}{unit}" for n, unit in zip((hours, minutes, seconds), "hms") if n) or "0m"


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
        self.fit = min((MAP - 72) / max(1, max(xs) - min(xs)), 440 / max(1, max(ys) - min(ys)))
        center = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
        self.cameras = []
        camera = {"center_m": center, "zoom": 1} | config.get("camera", {})
        self.cameras.append(camera)
        self.escape_views = [camera]
        for j in range(1, len(replay.hiding)):
            change = config.get("escape_camera", {}).get(str(j), {})
            self.escape_views.append(self.escape_views[-1] | change)
        self.escape_views.append(camera)
        for turn in replay.turns:
            camera = camera | turn.options.get("camera", {})
            self.cameras.append(camera)
        self.cameras.append(camera | config.get("outro_camera", {}))
        for view in self.cameras + self.escape_views:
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
        self.start = replay.schedule.get("start_time_seconds", 0)
        self.seeker = config.get("seeker_name", "Seeker")
        self.hider = config.get("hider_name", "Hider")
        self.landmarks = config.get("landmarks", {})
        self.names = self.landmarks | config.get("stops", {})
        self.hub = replay.turns[0].before.positions[0]
        self.hunt_start = self.start + replay.hide_budget
        self.stop = self.landmarks.get(replay.target, "Hidden stop")

    def _project(self, i, u):
        if -len(self.r.hiding) <= i < 0:
            j = len(self.r.hiding) + i
            a, b = self.escape_views[j : j + 2]
        elif i < 0:
            a = b = self.cameras[0]
        else:
            a, b = self.cameras[i : i + 2]
        t = smooth(u / (0.23 if i == len(self.r.turns) else 0.48))

        # Interpolate screen positions so a stop in both views stays in frame.
        def origin(view):
            x, y = view["center_m"]
            scale = self.fit * view["zoom"]
            return MAP / 2 - x * scale, (TOP + BOTTOM) / 2 + y * scale

        self.scale = self.fit * (a["zoom"] + t * (b["zoom"] - a["zoom"]))
        self.origin = mix(origin(a), origin(b), t)
        key = (self.origin, self.scale)
        if key == self.base:
            return
        self.base = key
        self.points = {s: self.point(x, y) for s, (x, y) in self.xy.items()}
        self.background = Image.new("RGB", (WIDTH * S, HEIGHT * S), INK)
        c = Canvas(self.background)
        # The map uses only feed coordinates and direct stop-to-stop links.
        c.rect((0, TOP, MAP, BOTTOM), "#102337")
        step = self.scale * 500
        while step < 50:
            step *= 2
        while step > 170:
            step /= 2
        for ix in range(math.ceil(MAP / step)):
            x = self.origin[0] % step + ix * step
            c.line([(x, 0), (x, HEIGHT)], "#9ac4eb0e")
            for iy in range(math.ceil(HEIGHT / step)):
                y = self.origin[1] % step + iy * step
                if ix == 0:
                    c.line([(0, y), (MAP, y)], "#9ac4eb0e")
                c.dot((x, y), 1, "#314b62")
        for a, b in self.edges:
            c.line([self.points[a], self.points[b]], "#36536c", 1.5)
        for p in self.points.values():
            c.dot(p, 2.2, "#617e94", INK, 0.7)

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
        if kind in ("ask_thermometer", "ask_relative"):
            if kind == "ask_relative":
                if e["answer"] == "equal":
                    return
                closer = int(e["answer"][-1])
                refs = turn.before.positions + (self.hub,) if self.r.solo else turn.before.positions
                x, y = self.points[refs[closer]]
                px, py = self.points[refs[1 - closer]]
                c.line([(x, y), (px, py)], color + "aa", 1.5)
                if self.r.solo:
                    c.dot(self.points[self.hub], 8, INK, color, 2)
            else:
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
                sign = -1 if e["answer"] == "colder" else 1
                shape = half_plane(mid, (sign * dx, sign * dy))
                if len(shape) >= 3:
                    c.poly(shape, color + "22")
                c.line([(mid[0] + k * dy / n, mid[1] - k * dx / n) for k in (-1600, 1600)], color, 2)
                # The arrow points into the surviving half of the map.
                dx, dy = sign * dx / n, sign * dy / n
                # Offset the thermometer arrow from the trail it compares.
                if kind == "ask_thermometer":
                    x, y = x - 18 * dy, y + 18 * dx
                tip = (x + 56 * dx, y + 56 * dy)
                c.line([(x, y), tip], color, 4)
                c.poly(
                    [tip] + [(tip[0] - 12 * dx + k * dy, tip[1] - 12 * dy - k * dx) for k in (-8, 8)],
                    color,
                )

    def _labels(self, c, markers, visible, reveal, captured):
        """Reserve the players and map key before placing landmark leaders."""
        occupied = [
            (0, TOP, 175, TOP + 49),
            (0, BOTTOM - 46, 146, BOTTOM),
            (MAP - 363, BOTTOM - 35, MAP, BOTTOM),
        ]
        for x, y in markers:
            occupied.append((x - 17, y - 17, x + 17, y + 17))

        labels = []

        def place(point, name, color=None, left=False):
            x, y = point
            width = font(15, "Heavy").getlength(name) / S + 18
            if not (0 < x < MAP and TOP < y < BOTTOM):
                return
            for dy in (0, -31, 31, -55, 55):
                for side in (-1, 1) if left else (1, -1):
                    a = x + 24 if side == 1 else x - 24 - width
                    b, cy = a + width, y + dy
                    if not (9 < a and b < MAP - 9 and TOP + 18 < cy < BOTTOM - 18):
                        continue
                    if any(
                        a < r + 5 and b > l - 5 and cy - 17 < d and cy + 17 > t for l, t, r, d in occupied
                    ):
                        continue
                    # A second landmark's leader must not cross a label already drawn.
                    edge = a if side == 1 else b
                    leader = min(x, edge) - 4, min(y, cy) - 4, max(x, edge) + 4, max(y, cy) + 4
                    x0, y0, x1, y1 = leader
                    if not color and any(x0 < r and x1 > l and y0 < d and y1 > t for l, t, r, d in labels):
                        continue
                    box = (a, cy - 13, b, cy + 13)
                    labels.append(box)
                    occupied.extend([box, leader])
                    c.line([point, (edge, cy)], color or MUTED, 1.5)
                    if not color:
                        c.dot(point, 3.5, WHITE, INK)
                    c.rect((a, cy - 13, b, cy + 13), color or INK, 6, INK if color else LINE)
                    c.text(a + 9, cy, name, 15, INK if color else WHITE, "Heavy")
                    return

        target = self.points[self.r.target]
        if reveal:
            place(target, self.stop, self.gold if captured else self.red)
        if len(visible) == 3 and self.landmarks and not self.r.hiding:
            # Two adjacent platforms can occupy the same pixel at city scale.
            for name in dict.fromkeys(self.landmarks.get(s) for s in sorted(visible)):
                if name:
                    stops = [s for s in visible if self.landmarks.get(s) == name]
                    place(
                        self.points[min(stops)],
                        name + (f" ×{len(stops)}" if len(stops) > 1 else ""),
                        self.gold,
                    )
        shown = set()
        if 1 < len(visible) <= 60:
            for sid in visible:
                x, y = self.points[sid]
                occupied.append((x - 9, y - 9, x + 9, y + 9))
        for sid, name in self.landmarks.items():
            if name in shown or sid == self.r.target or (len(visible) == 3 and sid in visible):
                continue
            point = self.points[sid]
            if 1 < len(visible) <= 60 and any(math.dist(point, self.points[s]) < 35 for s in visible):
                continue
            if any(math.dist(point, p) < 22 for p in markers) and sid not in self.r.turns[0].before.positions:
                continue
            if TOP + 15 < point[1] < BOTTOM - 15 and 18 < point[0] < MAP - 18:
                place(point, name, left=point[0] > MAP * 0.65)
                shown.add(name)
                if len(shown) == 5:
                    break

    def _map(self, c, i, turn, u, progress, move, phase, captured, intro, outro):
        prelude = bool(self.r.hiding) and i < 0
        lock = turn.event["type"] == "lock_in"
        who = turn.event.get("seeker", 0)
        here = self.points[turn.before.positions[who]]
        if not intro and not outro and not prelude:
            self._geometry(c, turn, here, u, i)
        if prelude:
            # Reveal the reachable set together when the hiding window closes.
            visible = turn.before.candidates if lock and u >= 0.55 else frozenset()
        else:
            keep = turn.before.candidates if intro else turn.after.candidates
            old = sorted(turn.before.candidates - keep)
            visible = keep.union(old[round(progress * len(old)) :])
        count = len(visible)
        reveal = lock or (not prelude and (intro or count == 1))
        radius = 3.3 if count > 350 else 4.5 if count > 60 else 6 if count > 10 else 8

        def candidates():
            for s in sorted(visible):
                p = self.points[s]
                if count <= 60:
                    c.dot(p, radius + 5, self.gold + "38")
                c.dot(p, radius, self.gold, INK, 1.1)

        if count > 60:
            candidates()
        positions = [self.points[s] for s in turn.before.positions]
        path = self.r.hiding if prelude else self.r.turns
        last = i + len(path) if prelude else i
        trail = self.red if prelude else self.blue
        for j, t in enumerate(path[: last + 1]):
            if "mode" not in t.event:
                continue
            a, b = self.points[t.event["from"]], self.points[t.event["to"]]
            if j == last:
                positions[who] = b = mix(a, b, move)
            if math.dist(a, b) < 1:
                continue
            c.line([a, b], INK, 8)
            c.line([a, b], trail, 4.5)
            c.dot(a, 3.5, INK, trail, 1.5)
        if count <= 60:
            candidates()
        target = self.points[self.r.target]
        if lock:
            positions = [self.points[self.hub]] if count else []
        markers = positions + ([target] if reveal else [])
        self._labels(c, markers, visible, reveal, captured)

        def pulse(p, color):
            c.dot(p, 17 + phase * 13, None, color + f"{int(190 * (1 - phase)):02x}", 2)

        if reveal or (prelude and not lock):
            p = target if reveal else positions[0]
            color = self.gold if captured else self.red
            pulse(p, color)
            c.dot(p, 15, INK, color, 2)
            c.icon(*p, color, True)
        if not prelude or lock:
            focus = self.r.scenes[max(0, min(i, len(self.r.turns) - 1))][0]
            for j, p in enumerate(positions):
                if captured and j == who:
                    continue
                if math.dist(p, target) < 30 and reveal:
                    badge = (p[0] - 34, p[1] - 15)
                    c.line([p, badge], self.blue, 2)
                    c.dot(p, 3, self.blue)
                    p = badge
                if intro or j == self.r.turns[focus].event["seeker"]:
                    pulse(p, self.blue)
                c.dot(p, 15, self.blue, INK, 3)
                if self.r.solo:
                    c.dot(p, 5, INK)
                else:
                    c.text(*p, j + 1, 17, INK, "Black", "m")
        c.rect((16, 98, 169, 128), INK, 7)
        if prelude and not count:
            c.icon(33, 113, self.red, True)
            c.text(49, 113, self.hider + (" locked in" if lock else " · Hider"), 15, limit=111)
        elif count > 1:
            c.dot((32, 113), 5, self.gold)
            c.text(46, 113, "Candidate stop", 15)
        else:
            c.icon(33, 113, self.gold if captured else self.red, True)
            c.text(49, 113, "Captured" if captured else "Identified stop", 15)
        metres = 10 ** math.floor(math.log10(88 / self.scale))
        metres *= max(k for k in (1, 2, 5) if k * metres * self.scale <= 88)
        right = 54 + metres * self.scale
        c.rect((15, 544, right + 12, 584), INK + "ee", 6)
        c.poly([(34, 551), (26, 575), (34, 571), (42, 575)], WHITE)
        c.text(54, 557, f"{metres / 1000:g} km" if metres >= 1000 else f"{metres:g} m", 14)
        c.line([(54, 569), (54, 574), (right, 574), (right, 569)], WHITE, 2)
        if self.source:
            c.rect((MAP - 364, 562, MAP - 12, 586), INK + "ea", 5)
            c.text(MAP - 22, 574, self.source, 13, MUTED, "Bold", "r", 331)
        return count

    def _header(self, c, elapsed, count):
        r = self.r
        c.rect((0, 0, WIDTH, TOP), INK)
        c.line([(0, TOP), (WIDTH, TOP)], LINE)
        for x in (323, 910, 1091):
            c.line([(x, 18), (x, 66)], LINE)
        c.text(26, 29, r.city, 28, WHITE, "Black", limit=277)
        c.text(
            27,
            59,
            r.config.get("subtitle", f"{len(self.xy):,} " + ("GTFS stops" if r.schedule else "stops")),
            17,
            MUTED,
            limit=275,
        )
        for x, role, color in ((464, "seeker", self.blue), (763, "hider", self.red)):
            c.text(x, 28, role.upper(), 14, color, "Black", "m")
            c.text(x, 57, r.config.get(role, role.title()), 25, WHITE, "Black", "m", 231)
        c.text(614, 45, "vs.", 20, MUTED, "Heavy", "m")
        c.text(1000, 24, "LOCAL TIME" if r.schedule else "ELAPSED", 14, MUTED, "Black", "m")
        c.text(1000, 55, clock(self.start + elapsed), 28, WHITE, "Black", "m")
        c.text(1184, 24, "CANDIDATES", 14, self.gold, "Black", "m")
        c.text(1184, 55, f"{count:,}" if count else "—", 31, self.gold, "Black", "m")

    @staticmethod
    def _symbol(c, x, y, kind, color):
        def stroke(*points):
            c.line([(x + a, y + b) for a, b in points], color, 2)

        if kind == "environment":
            stroke((-9, 8), (-9, -4), (-2, -4), (-2, -9), (7, -9), (7, 8), (-9, 8))
            stroke((-3, 8), (-3, 2), (1, 2), (1, 8))
        elif kind == "thermometer":
            c.dot((x, y + 5), 4, None, color, 2)
            stroke((-2, 2), (-2, -7), (0, -9), (2, -7), (2, 2))
            stroke((5, -4), (9, -4))
        elif kind == "match":
            for offset in (-4, 4):
                c.dot((x + offset, y), 6, None, color, 2)
        elif kind == "relative":
            stroke((-10, 0), (10, 0))
            for sign in (-1, 1):
                stroke((sign * 5, -5), (sign * 10, 0), (sign * 5, 5))
            stroke((0, -8), (0, 8))
        elif kind == "radius":
            c.dot((x, y), 9, None, color, 2)
            c.dot((x, y), 2.5, color)
            stroke((0, 0), (6, -6))
        elif kind == "direction":
            stroke((-7, 1), (8, -8), (0, 8), (-1, 2), (-7, 1))
        elif kind == "supply":
            stroke((-8, 0), (8, 0))
            stroke((0, -8), (0, 8))
        elif kind == "recon":
            stroke((-10, 0), (-5, -5), (0, -6), (5, -5), (10, 0), (5, 5), (0, 6), (-5, 5), (-10, 0))
            c.dot((x, y), 3, color)
        elif kind == "detour":
            stroke((-7, 9), (-7, -2), (6, -2), (6, -8))
            stroke((1, -4), (6, -9), (11, -4))
        elif kind == "interference":
            stroke((-10, 0), (-5, 0), (-2, -8), (2, 8), (5, 0), (10, 0))
        elif kind == "congestion":
            for a in (-6, 0, 6):
                stroke((-9, a), (9, a))
        elif kind == "ward":
            stroke((0, -9), (-8, -6), (-7, 3), (0, 10), (7, 3), (8, -6), (0, -9))

    def _hud(self, c, i, turn, intro, captured):
        c.rect((MAP, TOP + 1, WIDTH, HEIGHT), PANEL)
        c.line([(MAP, TOP), (MAP, HEIGHT)], LINE)
        first, end = self.r.scenes[max(0, i)]
        scene = self.r.turns[first:end]
        state = turn.before if intro else turn.after
        c.text(824, 117, "Question categories", 24, WHITE, "Black")
        c.text(1256, 117, "Clock cost", 16, MUTED, "Bold", "r")
        question = None if intro else next((t for t in scene if "answer" in t.event), None)
        for j, kind in enumerate(("environment", "thermometer", "match", "relative", "radius", "direction")):
            x, y = 824 + 221 * (j % 2), 169 + 56 * (j // 2)
            key = "ask_" + kind
            cost = clues.cost(key, self.r.rules.question_cost_seconds)
            active = question and question.event["type"] == key
            disabled = self.r.solo and not self.r.hiding and kind == "relative"
            cooling = key in turn.before.cooldowns and not active
            dim = disabled or cooling
            fg = INK if active else "#72869a" if dim else WHITE
            accent = fg if dim or active else self.blue
            bg = self.blue if active else INK if dim else "#1a3043"
            c.rect((x, y - 23, x + 211, y + 23), bg, 8, None if active else LINE)
            self._symbol(c, x + 20, y, kind, accent)
            label = (
                "Area match"
                if active and question.event["action"].get("attribute") == "area"
                else kind.capitalize()
            )
            c.text(x + 39, y, label, 17, fg, "Heavy", limit=115)
            c.text(x + 200, y, "—" if disabled else f"{cost / 60:g}m", 16, accent, "Black", "r", 43)
        if captured:
            hint = f"Search complete   ·   {state.questions} questions asked"
        elif intro:
            hint = (
                "Six clue categories. Each question costs time."
                if self.r.hiding
                else "Every clue costs time on the game clock."
            )
        elif turn.before.cooldowns:
            hint = "Dimmed questions are cooling down."
        elif len(state.candidates) == 1:
            deadline = clock(self.hunt_start + self.r.rules.time_budget_seconds)[:5]
            hint = f"One stop left. Reach it by {deadline}."
        else:
            hint = (
                "1 question asked so far"
                if state.questions == 1
                else f"{state.questions} questions asked so far"
            )
        c.text(
            825,
            327,
            "Relative requires two seekers." if self.r.solo and intro and not self.r.hiding else hint,
            16,
            MUTED,
        )
        c.line([(824, 352), (1256, 352)], LINE)
        c.text(824, 384, f"{self.hider}’s hand", 24, WHITE, "Black", limit=228)
        resources = state.resources
        c.text(
            1256, 384, f"{resources} resource" + ("" if resources == 1 else "s"), 18, self.red, "Heavy", "r"
        )
        played = (
            None
            if intro
            else next((t for t in self.r.turns[first : i + 1] if "card" in t.event["hider_action"]), None)
        )
        card = played.event["hider_action"]["card"] if played else None
        draws = () if intro else tuple(d for t in self.r.turns[first : i + 1] for d in t.draws)
        for j, name in enumerate(("supply", "recon", "detour", "interference", "congestion", "ward")):
            x, y = 824 + 221 * (j % 2), 434 + 50 * (j // 2)
            n = state.hand.count(name)
            new = name in draws
            fg = WHITE if n else "#8296aa"
            accent = self.red if n or card == name else fg
            fill = "#472e38" if new else "#2b2b3b" if n else INK
            c.rect((x, y - 20, x + 211, y + 20), fill, 7, self.red if new else LINE)
            self._symbol(c, x + 20, y, name, accent)
            c.text(x + 39, y, name.capitalize(), 17, fg, "Heavy", limit=117)
            c.text(x + 199, y, f"×{n}" if n else "–", 17, accent, "Black", "r")
        line = (
            "Each clue earns cards and permanent bonus time."
            if self.r.hiding
            else "Questions earn cards and resources."
        )
        if draws:
            line = "Drew " + " + ".join(d.capitalize() for d in draws)
        elif question and not intro:
            line = "Hand full   ·   No room to draw"
        elif not intro:
            line = f"{len(state.hand)} of 4 cards held"
        if self.r.solo:
            c.text(824, 572, line, 16, self.red if draws else MUTED, "Bold", limit=430)
            extra = question.event["reserve_seconds"] if question else 0
            label = "Permanent bonus" + (f"   +{extra // 60}m" if extra else "")
            c.text(824, 600, label, 18, self.gold, "Heavy")
            c.text(1256, 600, f"+{state.bonus // 60}m banked", 19, self.gold, "Black", "r")
        else:
            c.text(824, 580, line, 17, self.red if draws else MUTED, "Bold", limit=430)
        if captured and self.r.hiding:
            message = f"{self.hider} played {self.r.stats['cards_played']} cards during the hunt."
        elif played:
            supply = (
                played.after.resources
                - played.before.resources
                - played.event.get("hider_resources_earned", 0)
            )
            effect = {
                "supply": f"+{supply} resources",
                "detour": "+3 min on next move",
                "interference": "+3 min on next clue",
                "congestion": "+90s on next two moves",
                "ward": "Blocks one curse clear",
                "recon": f"Drew {len(played.draws)} card" + ("" if len(played.draws) == 1 else "s"),
            }[card]
            if played.event.get("hider_effect") == "fizzled":
                effect = "No curse left to protect"
            effect = played.options.get("hider", effect)
            message = f"Played {card.capitalize()}   ·   {effect}"
        elif intro:
            message = "Spend resources to play cards and slow the search."
        elif question:
            earned = question.event["hider_resources_earned"]
            message = f"Question reward   ·   +{earned} resource" + ("" if earned == 1 else "s")
        elif resources == 0 and "supply" not in state.hand:
            message = f"{self.hider} has no resources left to play a card."
        else:
            message = f"{self.hider} passes without spending resources."
        y = 642 if self.r.solo else 624
        c.rect((822, y - 21, 1258, y + 22), "#422c37" if card else "#1c3043", 7)
        c.text(835, y, message, 18, self.red if card else WHITE, "Heavy", limit=409)
        effects = []
        for number, curses in enumerate(state.curses, 1):
            if curses:
                label = "" if self.r.solo else f"#{number}  "
                effects.append(label + " + ".join(k.capitalize() for k in curses))
        if state.congestion:
            effects.append(f"Congestion ×{state.congestion}")
        c.text(824, 688, "Active curses", 17, MUTED)
        c.text(
            1256,
            688,
            "   ·   ".join(effects) or "None",
            17,
            self.red if effects else WHITE,
            "Heavy",
            "r",
            305,
        )

    def _caption(self, c, tag, title, detail, accent):
        c.rect((0, BOTTOM, MAP, HEIGHT), INK)
        c.line([(0, BOTTOM), (MAP, BOTTOM)], LINE)
        c.rect((27, 615, 31, 699), accent, 2)
        if self.r.hiding:
            width = min(720, font(14, "Black").getlength(tag) / S + 24)
            c.rect((48, 607, 48 + width, 633), accent + "22", 12)
            c.text(60, 620, tag, 14, accent, "Black", limit=696)
        else:
            c.text(49, 622, tag, 15, accent, "Black", limit=727)
        c.text(48, 656, title, 30, WHITE, "Black", limit=727)
        c.text(49, 692, detail, 20, MUTED, "Bold", limit=727)

    def _escape_tag(self):
        return f"PHASE 1  ·  HIDER ESCAPE  ({clock(self.start)[:5]}–{clock(self.hunt_start)[:5]})"

    def _escape(self, c, turn):
        e = turn.event
        if e["type"] == "lock_in":
            title = f"{self.hider} locks in at {self.stop}"
            detail = (
                f"{clock(self.start + turn.before.seconds)[:5]}   ·   "
                f"{len(turn.before.candidates):,} reachable stops for {self.seeker} to search"
            )
        else:
            dest = self.names.get(e["to"], "the next stop")
            if e["mode"] == "walk":
                title = f"Walk to {dest}"
                if self.names.get(e["from"]) == dest:
                    title = f"Change stops at {dest}"
                detail = f"{span(e['seconds'])} on foot"
            else:
                nodes = self.r.net.nodes
                shared = set(nodes[e["from"]].get("routes", ())) & set(nodes[e["to"]].get("routes", ()))
                route = next(iter(shared)) if len(shared) == 1 else "Transit"
                title = f"{route} to {dest}"
                detail = (
                    f"{span(e['seconds'])} including wait"
                    if turn.wait
                    else f"{span(e['seconds'])} in transit"
                )
            detail += f"   ·   Arrival {clock(self.start + turn.after.seconds)}"
        self._caption(c, self._escape_tag(), title, detail, self.red)

    def _intro(self, c, u):
        deadline = clock(self.hunt_start + self.r.rules.time_budget_seconds)[:5]
        if self.r.hiding:
            if u < 0.48:
                self._caption(
                    c,
                    self._escape_tag(),
                    f"{self.hider} has {span(self.r.hide_budget)} to hide.",
                    f"Ride scheduled transit or walk from {self.names.get(self.hub, 'the hub')} to a secret stop.",
                    self.red,
                )
            else:
                self._caption(
                    c,
                    f"PHASE 2  ·  THE HUNT  ({clock(self.hunt_start)[:5]}–{deadline})",
                    f"{self.seeker} must catch {self.hider} by {deadline}.",
                    f"Use six clue types and scheduled transit. Each clue earns {self.hider} cards and bonus time.",
                    self.blue,
                )
            return
        if u < 0.48:
            self._caption(
                c,
                "HIDER",
                f"{self.hider} hides at one secret stop.",
                "Every question earns cards to delay the search.",
                self.red,
            )
        else:
            pieces = "one seeker" if self.r.solo else "two seekers"
            n = "five" if self.r.solo else "six"
            self._caption(
                c,
                f"{self.seeker.upper()} CONTROLS {pieces.upper()}",
                f"Find and reach {self.hider} by {deadline}.",
                f"Use {n} kinds of clues. Ride on the GTFS schedule or walk.",
                self.blue,
            )

    def _action(self, c, i, captured):
        first, end = self.r.scenes[i]
        t = self.r.turns[first]
        e = t.event
        role = self.seeker.upper()
        if not self.r.solo and ("answer" in e or first + 1 == end):
            role += f"    /    SEEKER {e['seeker'] + 1}"
        if self.r.hiding:
            role = "PHASE 2  ·  " + role
        if self.r.solo and e["type"] == "ask_relative" and "answer" in e:
            title = f"Is {self.hider} closer to {self.seeker} or the starting hub?"
            detail = {"seeker_0": self.seeker, "seeker_1": "The hub", "equal": "Equal"}[e["answer"]]
        else:
            title, detail = describe(t)
        if "answer" in e:
            kind = e["type"][4:].upper()
            if self.r.hiding:
                if e["type"] == "ask_thermometer":
                    detail = e["answer"].capitalize()
                if e["action"].get("attribute") == "area":
                    kind = "AREA MATCH"
                detail += f"   ·   {len(t.before.candidates):,} → {len(t.after.candidates):,} candidate stops"
            else:
                detail += f"   ·   {len(t.before.candidates) - len(t.after.candidates):,} stops ruled out"
            role += "    /    " + kind
        elif t.penalty:
            detail += "   ·   " + span(t.penalty) + " penalty"
        if captured:
            self._caption(c, "CAPTURE", f"{self.seeker} catches {self.hider}!", self.stop, self.gold)
        else:
            self._caption(c, role, t.options.get("title", title), t.options.get("callout", detail), self.blue)

    def _outro(self, c):
        r, s = self.r, self.r.stats
        c.rect((MAP, TOP + 1, WIDTH, HEIGHT), PANEL)
        captured = s["captured"]
        finish = clock(self.start + s["elapsed_s"])
        c.text(827, 135, "CAPTURE TIME" if captured else "SEARCH ENDED", 17, self.gold, "Black")
        c.text(824, 196, finish, 57, WHITE, "Black")

        def duration(seconds):
            if seconds is None or seconds < 3600:
                return span(seconds)
            return f"{seconds // 3600}h {seconds // 60 % 60:02}m {seconds % 60:02}s"

        if r.hiding:
            rides = sum(t.event.get("mode") == "transit" for t in r.hiding)
            walks = sum(t.event.get("mode") == "walk" for t in r.hiding)
            rows = [
                ("Hiding journey", compact(s["hide_s"])),
                ("Transit legs / walks", f"{rides} / {walks}"),
                ("Questions asked", s["questions"]),
                ("Cards played", s["cards_played"]),
                ("Hunt time", compact(s["seek_s"])),
                ("Permanent hiding bonus", "+" + compact(s["banked_s"])),
            ]
        else:
            rows = [
                ("Questions asked", s["questions"]),
                (f"Cards played by {self.hider}", sum("card" in t.event["hider_action"] for t in r.turns)),
                ("Time to identify the stop", duration(s["identified_s"])),
                (
                    "Travel after identification" if captured else "After identification",
                    duration(s.get("post_id_s")),
                ),
                ("Total game time", duration(s["elapsed_s"])),
            ]
            if r.solo:
                rows.append(("Hiding bonus", duration(s["banked_s"])))
        for j, (label, value) in enumerate(rows):
            y = 282 + j * 59
            c.line([(827, y - 30), (1253, y - 30)], LINE)
            c.text(827, y, label, 19, MUTED, limit=269)
            c.text(1253, y, value, 22, WHITE, "Heavy", "r", 155)
        left = r.rules.time_budget_seconds - s["elapsed_s"]
        if r.hiding:
            c.text(827, 662, "Effective survival", 24, self.blue, "Black")
            c.text(1253, 662, compact(s["survival_s"]), 32, self.blue, "Black", "r")
        else:
            c.text(
                827, 665, f"{duration(left)} to spare" if captured else "Search ended", 27, self.blue, "Black"
            )
        title = f"{self.seeker} catches {self.hider}" if captured else "The hider escapes"
        self._caption(c, "MATCH RESULT", title, self.stop, self.gold)

    def poster(self):
        if self.r.hiding:
            return self.frame(self.r.cuts[0] - 1)
        return self.frame(round(self.r.intro * 0.75))

    def frame(self, frame):
        r = self.r
        i, u = r.locate(frame)
        intro, outro = i < -len(r.hiding), i == len(r.turns)
        escape = i < 0 and not intro
        turn = r.hiding[i] if escape else r.turns[max(0, min(i, len(r.turns) - 1))]
        if intro or escape or outro:
            self._project(i, u)
        else:
            self._project(r.scenes[i][0], r.scene(frame, i)[1])
        c = Canvas(self.background.copy())
        t = 0 if intro else 1 if outro else u
        if r.hiding and turn.event.get("captured"):
            t = min(1, t / 0.68)
        elapsed, move = turn.progress(t)
        if intro:
            elapsed = 0
        progress = smooth((t - 0.12) / 0.43) if "answer" in turn.event else float(move == 1)
        captured = turn.event.get("captured") and move >= 1
        count = self._map(c, i, turn, u, progress, move, (frame / (FPS * 1.6)) % 1, captured, intro, outro)
        self._header(c, elapsed, count)
        if outro:
            self._outro(c)
        else:
            self._hud(c, i, turn, intro or escape, captured)
            if escape:
                self._escape(c, turn)
            elif intro:
                self._intro(c, u)
            else:
                self._action(c, i, captured)
        return c.image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
