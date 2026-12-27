      // Shades everywhere the answers so far have ruled out, at any zoom. Shared by the replay page and the film.
      // Until the hider takes a spot, the shading is where the middle of the zone cannot be. After that, it is where the spot cannot be.
      // The seeker is never told that the hider has taken a spot. In their view an answer only counts against the middle of a zone they
      // had not yet walked into when they asked, and counts in full 500 m further out for one they had.
      const shadeCanvas = [document.createElement("canvas"), document.createElement("canvas")];
      function shadeRuledOut(X, { P, z, w, h, r, past, start, zone, menu, told, color }) {
        const [all, one] = shadeCanvas.map((c) => {
          if (c.width != w * r || c.height != h * r) { c.width = w * r; c.height = h * r; }
          const x = c.getContext("2d");
          x.setTransform(r, 0, 0, r, 0, 0);
          x.globalCompositeOperation = "source-over";
          x.clearRect(0, 0, w, h);
          x.fillStyle = x.strokeStyle = "#000";
          x.lineCap = x.lineJoin = "round";
          return x;
        });
        const disc = (x, p, m) => { if (m > 0) { x.beginPath(); x.arc(...P(p), m * z, 0, 7); x.fill(); } };
        const beyond = (x, p, m) => { x.beginPath(); x.rect(0, 0, w, h); x.moveTo(P(p)[0] + m * z, P(p)[1]); x.arc(...P(p), m * z, 0, 7); x.fill("evenodd"); };
        // What an answer rules out, or with slack only what lies that much further past the line.
        const answer = (x, e, slack) => {
          if (e.kind == "radar") return e.answer == "yes" ? beyond(x, e.xy, e.value + slack) : disc(x, e.xy, e.value - slack);
          const d = Math.hypot(e.xy[0] - e.mark[0], e.xy[1] - e.mark[1]), s = e.answer == "warmer" ? -1 : 1, far = 1e5;
          const n = [(s * (e.xy[0] - e.mark[0])) / d, (s * (e.xy[1] - e.mark[1])) / d];            // points at the side ruled out
          const m = [(e.xy[0] + e.mark[0]) / 2 + n[0] * slack, (e.xy[1] + e.mark[1]) / 2 + n[1] * slack], q = [-n[1], n[0]];
          x.beginPath();
          for (const [a, b] of [[0, -far], [0, far], [far, far], [far, -far]]) x.lineTo(...P([m[0] + n[0] * a + q[0] * b, m[1] + n[1] * a + q[1] * b]));
          x.fill();
        };
        const trail = (x, path, metres) => { x.lineWidth = metres * 2 * z; x.beginPath(); path.forEach((p) => x.lineTo(...P(p))); x.lineTo(...P(path.at(-1))); x.stroke(); };
        const asks = (list) => list.filter((e) => ["yes", "no", "warmer", "colder"].includes(e.answer));
        const walks = (list) => list.filter((e) => e.role == "seeker" && e.type == "walk" && !e.incomplete);
        const fixed = past.findIndex((e) => e.type == "take_spot");
        if (told == "seeker" || fixed < 0) disc(all, start, menu.start_m);
        if (told == "seeker") {
          for (const e of asks(past)) {
            answer(one, e, 0);
            one.globalCompositeOperation = "destination-out";
            for (const m of past.slice(0, past.indexOf(e))) if (m.role == "seeker" && m.path && !m.incomplete) trail(one, m.type == "walk" ? m.path : [m.path.at(-1)], menu.zone_m);
            one.globalCompositeOperation = "source-over";
            answer(one, e, menu.zone_m);
            all.save();
            all.setTransform(1, 0, 0, 1, 0, 0);
            all.drawImage(shadeCanvas[1], 0, 0);
            all.restore();
            one.clearRect(0, 0, w, h);
          }
          for (const e of walks(past)) trail(all, e.path, menu.catch_m);
        } else if (fixed < 0) for (const e of asks(past)) answer(all, e, 0);
        else {
          const since = past.slice(fixed);
          beyond(all, zone, menu.zone_m);
          for (const e of asks(since)) answer(all, e, 0);
          if (told == "all") for (const e of walks(since)) trail(all, e.path, menu.catch_m);
        }
        all.globalCompositeOperation = "source-in";
        all.fillStyle = color;
        all.fillRect(0, 0, w, h);
        X.drawImage(shadeCanvas[0], 0, 0, w, h);
        return told == "seeker" ? "Shaded: not the zone’s middle, or already walked" : fixed < 0 ? "Shaded: the middle of the zone can’t be here" : "";
      }
