"use strict";

// Stop IDs stay identical to the original events. Link indices join the two
// bundles so replay visitors never have to download the timetable.
function network(data, times = {}) {
  const nodes = new Map();
  data.nodes.forEach(([id, x, y, name, area, routes, amenities]) => {
    nodes.set(id, {id, x, y, name: name || "Stop " + id.slice(2, 8).toUpperCase(),
      area: data.areas[area], routes, amenities: amenities.map(i => data.amenities[i]),
      modes: new Set(), links: new Map()});
  });
  const stops = [...nodes.values()];
  data.links.forEach(([a, b, walk, transit], i) => {
    const from = stops[a], departures = times[i] || [];
    let t = 0;
    const trips = [];
    for (let k = 0; k < departures.length; k += 2) {
      t += departures[k];
      trips.push([t, t + departures[k + 1]]);
    }
    from.links.set(stops[b].id, {walk, trips, transit});
    if (transit) from.modes.add("transit");
    if (walk) from.modes.add("walk");
  });
  return {...data, nodes, stops};
}

// Departure and arrival times are monotone after removal of dominated trips.
function travelOption(edge, elapsed) {
  const {walk, trips} = edge;
  let lo = 0, hi = trips.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (trips[mid][0] < elapsed) lo = mid + 1;
    else hi = mid;
  }
  const trip = trips[lo];
  if (walk && (!trip || walk <= trip[1] - elapsed)) return {seconds: walk, mode: "walk", wait: 0};
  if (trip) return {seconds: trip[1] - elapsed, mode: "transit", wait: trip[0] - elapsed};
  return null;
}

// Time-dependent Dijkstra on the small city graph. Save the first hop for hints.
function route(net, start, target, elapsed) {
  const best = new Map([[start, 0]]), first = new Map(), open = new Set([start]);
  while (open.size) {
    let here, seconds = Infinity;
    for (const id of open) {
      if (best.get(id) < seconds) { here = id; seconds = best.get(id); }
    }
    if (here === target) return {seconds, hop: first.get(here)};
    open.delete(here);
    for (const [to, edge] of net.nodes.get(here).links) {
      const option = travelOption(edge, elapsed + seconds);
      if (!option) continue;
      const next = seconds + option.seconds;
      if (next >= (best.get(to) ?? Infinity)) continue;
      best.set(to, next);
      first.set(to, first.get(here) || to);
      open.add(to);
    }
  }
  return null;
}

const distance2 = (a, b) => (a.x - b.x) ** 2 + (a.y - b.y) ** 2;
const compare = (a, b, less, more, equal) => a < b ? less : a > b ? more : equal;

function answer(net, state, action, id) {
  const node = key => net.nodes.get(key);
  const target = node(id), here = node(state.positions[state.active]);
  const dist = key => distance2(node(key), target);
  switch (action.type) {
    case "ask_direction":
      return [compare(target.y, here.y, "south", "north", ""),
        compare(target.x, here.x, "west", "east", "")].filter(Boolean).join("-") || "here";
    case "ask_radius": return distance2(here, target) <= action.radius_m ** 2;
    case "ask_thermometer": {
      const [from, to] = state.moves[state.active];
      return compare(dist(to), dist(from), "warmer", "colder", "same");
    }
    case "ask_match":
      return action.attribute === "route" ? here.routes.some(r => target.routes.includes(r))
        : !!target.area && here.area === target.area;
    case "ask_relative":
      // Timed solo uses a fixed second reference at the starting hub.
      return compare(dist(state.positions[0]), dist(state.positions[1] || net.starts[0]),
        "seeker_0", "seeker_1", "equal");
    case "ask_environment":
      if (action.feature === "amenity") return target.amenities.includes(action.amenity);
      if (action.feature === "interchange") return new Set(target.routes).size >= 2;
      return target.modes.has(action.feature);
    default: throw Error("Unknown question");
  }
}

function options(net, s, type) {
  const here = net.nodes.get(s.positions[s.active]);
  switch (type) {
    case "ask_radius": return net.radii.map(radius_m => ({type, radius_m}));
    case "ask_thermometer": return s.moves[s.active] ? [{type}] : [];
    case "ask_relative": return s.solo && !s.timed ? [] : [{type}];
    case "ask_match": return ["route", "area"].filter(k => k === "route" ? here.routes.length : here.area)
      .map(attribute => ({type, attribute}));
    case "ask_environment": {
      const features = [...here.modes];
      if (new Set(here.routes).size >= 2) features.push("interchange");
      return [...features.map(feature => ({type, feature})),
        ...here.amenities.map(amenity => ({type, feature: "amenity", amenity}))];
    }
    default: return [{type}];
  }
}

function initial(net, replay = null) {
  const solo = !replay || !!replay.result.format;
  const timed = !replay || !!replay.result.hiding_events;
  const positions = replay?.result.start ? [replay.result.start] : net.starts.slice(0, solo ? 1 : 2);
  const candidates = new Set(!timed
    ? replay.result.prior || [...net.nodes.keys()].filter(id => !positions.includes(id))
    : net.reachable.map(i => net.stops[i].id));
  const target = replay?.result.target || [...candidates][Math.floor(Math.random() * candidates.size)];
  return {solo, timed, positions, candidates, target, active: 0, moves: positions.map(() => null),
    elapsed: replay ? replay.result.hide_budget_seconds || 0 : net.hiding, actions: 0, questions: 0, bits: 0, bonus: 0, resources: 0, hand: net.deck.slice(0, 3),
    drawn: 3, curses: positions.map(() => ({})), congestion: 0, cooldowns: {}, events: [],
    identified: null, oracle: replay?.oracle, budget: replay?.budget || net.budget + net.hiding,
    limit: replay?.limit || net.limit, reason: null};
}

function autoCard(net, s) {
  const c = s.curses[0];
  const attacks = ["interference", "detour"];
  if (s.candidates.size === 1) attacks.reverse();
  return ["supply", ...attacks, "congestion", "ward", "recon"].find(card =>
    s.hand.includes(card) && s.resources >= net.costs[card] && !c[card] &&
    (card !== "ward" || c.detour || c.interference) && (card !== "congestion" || !s.congestion));
}

function price(net, s, a) {
  const c = s.curses[s.active];
  if (a.type === "move") {
    const edge = net.nodes.get(s.positions[s.active]).links.get(a.to);
    const trip = travelOption(edge, s.elapsed);
    if (!trip) return null;
    return {...trip, seconds: trip.seconds + (c.detour ? 180 : 0) + (s.congestion ? 90 : 0)};
  }
  if (a.type in net.questions) return {seconds: net.questions[a.type][0] + (c.interference ? 180 : 0)};
  if (a.type === "clear_curse") return {seconds: 90};
  return {seconds: a.seconds || Math.min(60, s.budget - s.elapsed)};
}

// Replays supply the recorded price and both players' choices. The rest of
// the state transition is shared with play, including simultaneous card timing.
function step(net, s, action, recorded = null) {
  if (s.reason) throw Error("Match is over");
  const {type} = action, seeker = s.active, effects = s.curses[seeker];
  const cost = recorded || price(net, s, action);
  const card = recorded ? recorded.hider_action.card : autoCard(net, s);
  const recipient = recorded?.hider_action.seeker ?? 0;
  const e = {type, seeker, action, card, recipient, seconds: cost.seconds, at: s.positions[seeker]};
  function draw(n) {
    while (n-- && s.hand.length < 4) s.hand.push(net.deck[s.drawn++ % net.deck.length]);
  }
  if (card) {
    s.hand.splice(s.hand.indexOf(card), 1);
    s.resources -= net.costs[card];
    if (card === "supply") s.resources = Math.min(6, s.resources + 2);
    if (card === "recon") draw(2);
  }
  if (cost.denied || s.elapsed + cost.seconds > s.budget) {
    Object.assign(e, {denied: true, seconds: 0, required: cost.required_seconds ?? cost.seconds});
    s.reason = "time_budget";
  } else {
    s.elapsed += cost.seconds;
    s.actions++;
    for (const k in s.cooldowns) s.cooldowns[k] = Math.max(0, s.cooldowns[k] - 1);
    if (type === "move") {
      Object.assign(e, {mode: cost.mode, wait: cost.wait, to: action.to});
      s.positions[seeker] = action.to;
      s.moves[seeker] = [e.at, action.to];
      effects.detour = false;
      if (s.congestion) s.congestion--;
      if (action.to === s.target) {
        s.candidates = new Set([action.to]);
        s.reason = "capture";
      } else s.candidates.delete(action.to);
    } else if (type in net.questions) {
      e.answer = answer(net, s, action, s.target);
      e.before = s.candidates.size;
      e.vector = s.moves[seeker];
      e.positions = [...s.positions];
      for (const id of s.candidates) if (answer(net, s, action, id) !== e.answer) s.candidates.delete(id);
      e.after = s.candidates.size;
      s.bits += Math.log2(e.before / e.after);
      s.questions++;
      s.cooldowns[type] = net.questions[type][1];
      effects.interference = false;
      const payout = s.solo ? net.questions[type][2] : 1;
      draw(payout);
      s.resources = Math.min(6, s.resources + payout);
      if (s.solo) s.bonus += e.reserve = recorded?.reserve_seconds ?? payout * 180;
    } else if (type === "clear_curse") {
      if (action.curse === "congestion") {
        s.congestion = 0;
        e.cleared = "congestion";
      } else {
        e.cleared = effects.ward ? "ward" : action.curse;
        effects[e.cleared] = false;
      }
    }
    if (!effects.detour && !effects.interference) effects.ward = false;
    s.active = (seeker + 1) % s.positions.length;
    if (!s.reason && s.actions >= s.limit) s.reason = "action_limit";
    if (!s.reason && s.elapsed >= s.budget) s.reason = "time_budget";
    if (!s.reason && s.candidates.size === 1 && s.identified === null) {
      s.identified = s.elapsed;
      if (!recorded) s.oracle = route(net, s.positions[0], s.target, s.elapsed)?.seconds;
    }
  }
  if (card === "congestion") s.congestion = 2;
  if (["detour", "ward", "interference"].includes(card)) {
    const c = s.curses[recipient];
    if (card !== "ward" || c.detour || c.interference) c[card] = true;
    else e.fizzled = true;
  }
  e.clock = s.elapsed;
  s.events.push(e);
  return e;
}

if (typeof module !== "undefined") module.exports = {network, initial, step, options, answer, travelOption, route};
