// Coast, parks, railway, roads and names under everything else. Shared by the replay page and the film.
      const makeBase = (B) => {
        const add = (path, pts, close) => { pts.forEach((p, i) => (i ? path.lineTo(...p) : path.moveTo(...p))); if (close) path.closePath(); };
        const areas = (list) => { const path = new Path2D(); for (const shape of list) for (const ring of shape) add(path, ring, true); return path; };
        const CELL = 2500, cells = new Map(), rail = new Path2D(), spans = [];
        for (const [size, name, pts] of B.roads) {
          const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]), key = [size, Math.floor(xs[0] / CELL), Math.floor(ys[0] / CELL)].join();
          if (!cells.has(key)) cells.set(key, { size, path: new Path2D(), box: [1e9, 1e9, -1e9, -1e9] });
          const c = cells.get(key);
          add(c.path, pts);
          c.box = [Math.min(c.box[0], ...xs), Math.min(c.box[1], ...ys), Math.max(c.box[2], ...xs), Math.max(c.box[3], ...ys)];
          if (!name) continue;
          let best = [0];                                                       // its straightest run is where the name goes
          pts.forEach((a, i) => { const b = pts[i + 1], d = b ? Math.hypot(b[0] - a[0], b[1] - a[1]) : 0; if (d > best[0]) best = [d, a, b]; });
          if (best[0] > 0) spans.push({ size, name, long: best[0], a: best[1], b: best[2] });
        }
        B.rail.forEach((pts) => add(rail, pts));
        spans.sort((a, b) => b.size - a.size || b.long - a.long);
        const rank = { city: 0, town: 1, suburb: 2 };
        return { water: areas(B.water), parks: areas(B.parks), rail, spans, cells: [...cells.values()].sort((a, b) => a.size - b.size), suburbs: [...B.suburbs].sort((a, b) => rank[a[3]] - rank[b[3]]) };
      };
      // cam is [middle x, middle y, pixels a metre]. r is the screen's pixel ratio.
      function drawBase(X, base, { cam: [cx, cy, z], w, h, r = 1, ink }) {
        X.save();
        X.fillStyle = ink.land;
        X.fillRect(0, 0, w, h);
        X.setTransform(r * z, 0, 0, -r * z, r * (w / 2 - cx * z), r * (h / 2 + cy * z));
        X.lineJoin = X.lineCap = "round";
        X.fillStyle = ink.park;
        X.fill(base.parks, "evenodd");
        X.fillStyle = ink.water;
        X.fill(base.water, "evenodd");
        const seen = base.cells.filter(({ size, box: b }) => (size > 2 || z > 0.055) && (b[2] - cx) * z > -w && (b[0] - cx) * z < w && (b[3] - cy) * z > -h && (b[1] - cy) * z < h);
        const wide = (size) => Math.max(size > 2 ? 1.1 : 0.7, size * Math.min(2.6, 0.32 + z * 7));
        if (z > 0.09) for (const c of seen) { X.strokeStyle = ink.edge; X.lineWidth = (wide(c.size) + 1.8) / z; X.stroke(c.path); }
        for (const c of seen) { X.strokeStyle = z > 0.09 ? ink.road : ink.edge; X.lineWidth = wide(c.size) / z; X.stroke(c.path); }
        X.strokeStyle = ink.rail;
        X.lineWidth = Math.min(4, 1.6 + z * 5) / z;
        X.stroke(base.rail);
        X.strokeStyle = ink.land;
        X.lineWidth = Math.min(2.2, 0.7 + z * 3) / z;
        X.setLineDash([7 / z, 7 / z]);
        X.stroke(base.rail);
        X.restore();
      }
      // Names that fit without touching each other when the map sits at cam.
      function baseNames(X, base, { cam: [cx, cy, z], w, h, family, avoid = [] }) {
        const out = [...avoid], P = (p) => [(p[0] - cx) * z + w / 2, h / 2 - (p[1] - cy) * z];
        const put = (label) => {
          const [x, y] = P(label.at), c = Math.abs(Math.cos(label.turn)), s = Math.abs(Math.sin(label.turn)), a = (label.wide * c + 16 * s) / 2 + 5, b = (label.wide * s + 16 * c) / 2 + 5;
          if (x - a < 0 || x + a > w || y - b < 0 || y + b > h || out.some((o) => Math.abs(o.x - x) < o.a + a && Math.abs(o.y - y) < o.b + b)) return;
          out.push({ ...label, x, y, a, b });
        };
        const near = z > 0.3;
        for (const [name, x, y] of base.suburbs) {
          const font = `700 ${near ? 17 : 14}px ${family}`;
          X.font = font;
          put({ text: name, at: [x, y], turn: 0, wide: X.measureText(name).width, font, suburb: true });
        }
        const used = new Set();
        if (z > 0.1) for (const s of base.spans) {
          if ((s.size < 3 && z < 0.3) || used.has(s.name)) continue;
          const font = `400 ${s.size > 2 ? 13 : 12}px ${family}`;
          X.font = font;
          const wide = X.measureText(s.name).width;
          if (s.long * z < wide * 0.8) continue;
          let turn = -Math.atan2(s.b[1] - s.a[1], s.b[0] - s.a[0]);
          if (turn > Math.PI / 2) turn -= Math.PI;
          if (turn < -Math.PI / 2) turn += Math.PI;
          const before = out.length;
          put({ text: s.name, at: [(s.a[0] + s.b[0]) / 2, (s.a[1] + s.b[1]) / 2], turn, wide, font });
          if (out.length > before) used.add(s.name);
        }
        return out.slice(avoid.length);
      }
      function writeNames(X, names, P, ink) {
        X.save();
        X.textAlign = "center";
        X.textBaseline = "middle";
        X.lineJoin = "round";
        for (const n of names) {
          X.save();
          X.translate(...P(n.at));
          X.rotate(n.turn);
          X.font = n.font;
          X.strokeStyle = ink.halo;
          X.lineWidth = 3.5;
          X.strokeText(n.text, 0, 0);
          X.fillStyle = n.suburb ? ink.suburb : ink.street;
          X.fillText(n.text, 0, 0);
          X.restore();
        }
        X.restore();
      }
