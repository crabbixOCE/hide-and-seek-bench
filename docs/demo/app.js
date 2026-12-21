"use strict";
const $ = id => document.getElementById(id);
const set = (id, value) => $(id).textContent = value;
const make = (tag, text, cls) => {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (cls) el.className = cls;
  return el;
};
const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const clock = t => [Math.floor(t/3600),Math.floor(t/60)%60,t%60].map(x => String(x).padStart(2,"0")).join(":");
const duration = t => [t >= 60 ? Math.floor(t/60)+"m" : "", t%60 ? (t%60)+"s" : ""].filter(Boolean).join(" ") || "0s";
const minutes = t => t == null ? "—" : (t/60).toFixed(1)+"m";
const icons = {
  direction:"M12 2a10 10 0 1 0 .01 0M17 7l-3 7-7 3 3-7z",
  radius:"M12 2a10 10 0 1 0 .01 0M12 7a5 5 0 1 0 .01 0M12 12l8-8",
  thermometer:"M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0M12 9v9M18 6h3M18 10h2",
  match:"M9 5a7 7 0 1 0 .01 0M15 5a7 7 0 1 0 .01 0",
  relative:"M4 5v14M20 5v14M7 12h10M10 9l-3 3 3 3M14 9l3 3-3 3",
  environment:"M3 21V9h7v12M10 21V3h10v18M2 21h20M14 7h2M14 11h2M14 15h2M6 13h1",
  supply:"M3 7l9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4M12 11v10M8 5l9 4",
  detour:"M4 20v-5q0-3 3-3h10q3 0 3-3t-3-3H7M10 3L7 6l3 3",
  interference:"M13 2L4 14h7l-1 8 10-13h-8z",
  congestion:"M3 6h18M3 12h18M3 18h18M6 4v4M16 10v4M10 16v4",
  ward:"M12 2l8 3v7q0 6-8 10-8-4-8-10V5zM8 12l3 3 5-6",
  recon:"M2 12Q12-3 22 12 12 27 2 12M12 9a3 3 0 1 0 .01 0"
};
function icon(k) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 24 24");
  svg.setAttribute("aria-hidden","true");
  svg.innerHTML = '<path fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" d="'+icons[k]+'"/>';
  return svg;
}
let net, game, replay, timer, generation=0, hints=false;
let frame=0, huntStart=0;
const drawMap = cityMap($("map"), to => act({type:"move", to}));
const nameOf = id => net.nodes.get(id).name;
const selection = {};
const questionName = type => cap(type.slice(4));
function detail(a) {
  return a.amenity || a.feature || a.attribute || (a.radius_m && a.radius_m+" m");
}
function question(a) {
  const value = detail(a);
  return questionName(a.type) + (value ? " · "+value : "");
}
function response(value) {
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (value === "seeker_0") return game.solo ? "Closer to you" : "Closer to Seeker 1";
  if (value === "seeker_1") return game.solo ? "Closer to start" : "Closer to Seeker 2";
  return cap(value);
}
function describe(e) {
  if (e.denied) return "Time expired · "+duration(e.required)+" required";
  if (e.answer !== undefined) return question(e.action)+" → "+response(e.answer)+" · "+e.before+" → "+e.after+" stops";
  if (e.to) return cap(e.mode)+" to "+nameOf(e.to)+(e.wait ? " · "+duration(e.wait)+" wait" : "");
  if (e.cleared) return "Cleared "+cap(e.cleared);
  return cap(e.type);
}
function renderQuestions() {
  const last = game.events.at(-1);
  if (game.hiding) {
    set("asked","Hunt starts at "+clock(net.start+game.elapsed).slice(0,5));
    $("questions").replaceChildren();
    set("questionNote","Sol has an hour to hide. Astra can search any reachable stop outside the starting hub.");
    return;
  }
  $("questions").replaceChildren();
  const descriptions = {
    direction:"Compass bearing from your stop", radius:"Within the selected distance?",
    thermometer:"Did the last move bring you closer?", match:"Same route or grid cell?",
    relative:game.solo ? "Compare your stop with the start" : "Which seeker is closer?",
    environment:"Does the target have this feature?"
  };
  for (const type in net.questions) {
    const short = type.slice(4), active = last?.type === type;
    const tile = make("div",null,"question"+(active ? " active" : ""));
    const btn = make("button"), title = make("strong",questionName(type));
    title.prepend(icon(short));
    const actions = options(net,game,type), cooldown = game.cooldowns[type];
    const seconds = price(net,game,{type}).seconds;
    const note = make("small", duration(seconds)+" · ");
    const why = cooldown ? cooldown+" turn"+(cooldown===1 ? "" : "s") :
      !actions.length ? (type === "ask_relative" ? "Unavailable" : "Move first") : "Ready";
    note.append(make(why === "Ready" ? "span" : "em",why));
    btn.append(title,note);
    btn.title = descriptions[short]+" · Cooldown "+net.questions[type][1]+" turn(s)";
    btn.disabled = !!(replay || game.reason || cooldown || !actions.length);
    tile.append(btn);
    let index = Math.max(0, actions.findIndex(a => detail(a) === selection[type]));
    if (!replay && actions.length>1) {
      const select = make("select");
      select.setAttribute("aria-label",questionName(type)+" option");
      for (const a of actions) select.append(make("option",cap(detail(a))));
      select.selectedIndex=index;
      select.onchange=()=>{index=select.selectedIndex;selection[type]=detail(actions[index]);};
      tile.append(select);
    }
    btn.onclick = () => act(actions[index]);
    tile.onclick = e => { if (e.target === tile) btn.click(); };
    $("questions").append(tile);
  }
  set("asked",game.questions+" asked");
  const latest = last ? (game.solo ? "" : "S"+(last.seeker+1)+" · ")+describe(last)+" · "+duration(last.seconds) : null;
  set("questionNote",latest || (replay ? "Costs include active curses. Cooldowns count other completed turns." :
    "Choose a clue to ask. Relative compares your stop with the starting hub."));
}
function renderHand() {
  const resources = $("resources");
  resources.textContent = "Resources "+game.resources+"/6 ";
  for (let i=0;i<6;i++) resources.append(make("i",null,game.resources>i ? "full" : ""));
  $("hand").replaceChildren();
  for (const card of game.hand) {
    const el=make("div",cap(card),"card");
    el.title = "Costs "+net.costs[card]+" resources";
    el.prepend(icon(card)); $("hand").append(el);
  }
  if (!game.hand.length) set("hand","No cards held");
  const curses = [];
  game.curses.forEach((c,i) => {
    for (const k in c) if (c[k]) curses.push(cap(k)+(game.solo ? "" : " · S"+(i+1)));
  });
  if (game.congestion) curses.push("Congestion ×"+game.congestion);
  set("curses",curses.join(", ") || "None");
  const played = {};
  for (const e of game.events) if (e.card) played[e.card]=(played[e.card] || 0)+1;
  set("played",Object.entries(played).map(([c,n]) => cap(c)+(n>1 ? " ×"+n : "")).join(" · ") || "None yet");
  $("bankBox").hidden = !game.solo;
  set("bank","+"+duration(game.bonus)+" banked");
}
function renderFeed() {
  set("position",game.positions.map((id,i)=> (game.solo ? "" : (i+1)+" · ")+nameOf(id)).join("  /  "));
  const feed = $("feed");
  feed.replaceChildren();
  if (game.hiding) {
    const last=game.trail.at(-1);
    set("position",last?.type==="lock_in" ? "Sol locked in" : "Sol is escaping");
    feed.append(make("li",$("reveal").checked ? "Sol leaves the starting hub." : "Route hidden. Turn on Reveal hider to follow Sol."));
    if ($("reveal").checked) for (const e of game.trail) {
      const li=make("li");
      li.append(make("time",clock(net.start+(e.arrive_elapsed ?? e.hide_elapsed))),
        make("div",e.to ? cap(e.mode)+" to "+nameOf(e.to) : "Locked in at "+nameOf(e.stop)));
      feed.prepend(li);
    }
    feed.scrollTop=0;
    return;
  }
  if (!game.events.length) feed.append(make("li","The hider is in place. Highlighted stops are possible."));
  game.events.slice().reverse().forEach((e,i)=>{
    const li = make("li",null,e.seeker ? "other" : ""), body = make("div");
    const who = huntStart ? "Astra" : replay ? "Seeker "+(e.seeker+1) : "You";
    body.append(make("b",who+"  "),document.createTextNode(describe(e)));
    const notes = ["#"+(game.events.length-i),duration(e.seconds),nameOf(e.at)];
    if (e.card) {
      const target = !game.solo && ["ward","detour","interference"].includes(e.card) ? " on S"+(e.recipient+1) : "";
      notes.push("Hider played "+cap(e.card)+target+(e.fizzled ? " (fizzled)" : ""));
    }
    if (e.reserve) notes.push("+"+duration(e.reserve)+" banked");
    body.append(make("small",notes.join(" · ")));
    li.append(make("time",clock(net.start+e.clock)),body);
    feed.append(li);
  });
  feed.scrollTop=0;
}
function hint() {
  if ($("reveal").checked || game.candidates.size===1) {
    const path=route(net,game.positions[0],game.target,game.elapsed);
    if (!path) { set("hint","No remaining route on the timetable."); return; }
    set("hint","Fastest route without curses · "+duration(path.seconds)+". Next stop: "+nameOf(path.hop)+".");
    return path.hop;
  }
  let best=0, clue;
  for (const type in net.questions) {
    if (game.cooldowns[type]) continue;
    for (const a of options(net,game,type)) {
      const groups=new Map();
      for (const id of game.candidates) {
        const result=answer(net,game,a,id);
        groups.set(result,(groups.get(result)||0)+1);
      }
      let bits=0;
      for (const n of groups.values()) {
        const p=n/game.candidates.size;
        bits-=p*Math.log2(p);
      }
      const score=bits/price(net,game,a).seconds;
      if (score>best) {best=score;clue=a;}
    }
  }
  set("hint",clue ? "Try "+question(clue)+" for the highest expected information per second." :
    "Move to change the available clues and test a new location.");
}
function renderTravel() {
  const id=game.positions[0];
  set("here",nameOf(id)+" · Turn "+game.actions+"/"+game.limit);
  set("left",duration(game.budget-game.elapsed)+" left");
  $("hint").hidden = !hints || !!game.reason;
  $("hintButton").hidden = !!game.reason;
  $("instruction").hidden = !!game.reason;
  const hop = !$("hint").hidden && hint();
  const actions=$("actions"), moves=$("moves");
  actions.replaceChildren(); moves.replaceChildren();
  function add(a,label) {
    const b=make("button",label+" · "+duration(price(net,game,a).seconds));
    b.onclick=()=>act(a);
    actions.append(b);
  }
  for (const curse of ["detour","interference","congestion"]) {
    if (game.curses[0][curse] || (curse==="congestion" && game.congestion)) add({type:"clear_curse",curse},"Clear "+cap(curse));
  }
  for (const seconds of [60,300]) add({type:"wait",seconds},"Wait");
  add({type:"pass"},"Pass");
  const links=[];
  for (const to of net.nodes.get(id).links.keys()) {
    const a={type:"move",to}, trip=price(net,game,a);
    if (trip) links.push({...trip,a,to});
  }
  links.sort((a,b)=>Number(b.to===hop)-Number(a.to===hop) || a.seconds-b.seconds);
  for (const {a,to,mode,seconds,wait} of links) {
    const stop=net.nodes.get(to);
    const btn=make("button",stop.name+" · "+stop.id.slice(2,6),to===hop ? "suggestion" : "");
    btn.append(make("span",cap(mode)+" · "+duration(seconds)+(wait ? " ("+duration(wait)+" wait)" : "")));
    btn.title=stop.area+" · "+stop.routes.join(", ");
    btn.onclick=()=>act(a);
    moves.append(btn);
  }
  moves.scrollTop=0;
  return links.map(x=>x.to);
}
function render() {
  const n=frame;
  const last=game.trail?.at(-1);
  const elapsed=game.hiding ? last?.arrive_elapsed ?? last?.hide_elapsed ?? 0 : game.elapsed;
  set("clock",clock(net.start+elapsed));
  $("phase").hidden=!huntStart;
  if (huntStart) set("phase",game.hiding ? "Phase 1 · Hider Escape" : "Phase 2 · Solo Hunt");
  set("count",game.candidates.size.toLocaleString("en"));
  set("bits",game.questions ? (game.bits/game.questions).toFixed(3) : "—");
  set("oracle",game.identified===null ? "— / —" : minutes(game.elapsed-game.identified)+" / "+minutes(game.oracle));
  $("two").hidden=game.solo;
  $("secret").hidden=!$("reveal").checked;
  const location=game.hiderPosition || game.target;
  set("secret",$("secret").hidden ? "" : "Hider · "+nameOf(location)+" · "+net.nodes.get(location).area);
  $("outcome").hidden=!game.reason;
  if (game.reason) {
    const won=game.reason==="capture", hidden=replay?.result.hide_budget_seconds ?? (game.timed ? net.hiding : 0);
    set("outcome",(won ? "Captured at "+nameOf(game.target) : "Hider survived · "+(game.reason==="action_limit" ? "turn limit" : "time limit"))+
      " · "+clock(game.elapsed-hidden)+" elapsed"+(game.solo ? " · "+clock((won ? game.elapsed : game.budget)-hidden+game.bonus)+" effective survival" : ""));
  }
  if (replay) {
    $("scrub").value=n;
    const total=huntStart+replay.result.events.length;
    set("turn",(huntStart ? "Step " : "Turn ")+n+" / "+total);
    $("back").disabled=!n;
    $("next").disabled=n===total;
    $("jump").disabled=n===total;
  }
  $("travel").hidden=!!(replay || game.reason);
  $("locate").hidden=!!replay;
  renderQuestions(); renderHand(); renderFeed();
  const links = replay ? null : game.reason ? [] : renderTravel();
  if (!replay && game.reason) $("playTools").hidden=true;
  drawMap(net,game,$("reveal").checked,links);
}
function act(action) {
  if (replay || game.reason) return;
  step(net,game,action);
  render();
}
function pause() { clearInterval(timer); timer=null; set("start","▶ Play"); }
function seek(index) {
  frame=index;
  const turn=Math.max(0,index-huntStart);
  if (turn<game.events.length) game=initial(net,replay);
  if (huntStart) {
    game.hiding=index<huntStart;
    game.trail=replay.result.hiding_events.slice(0,index);
    const last=game.trail.at(-1);
    game.hiderPosition=last?.to || last?.stop || replay.result.start;
  }
  while (game.events.length<turn) {
    const e=replay.result.events[game.events.length];
    step(net,game,e.action,e);
  }
  if (turn>=replay.result.events.length) pause();
  render();
}
function run() {
  pause();
  if (game.reason) seek(0);
  set("start","Ⅱ Pause");
  timer=setInterval(()=>seek(frame+1),1200/parseInt($("speed").value,10));
}
async function load(key) {
  const token=++generation;
  pause();
  const playing=!key;
  const city=playing ? $("region").value : key==="smoke" ? "helsinki" : "auckland";
  $("board").hidden=true;
  $("loading").hidden=false;
  set("loading",playing ? "Loading scheduled departures…" : "Loading recorded turns…");
  $("playBox").hidden=!playing;
  $("matchBox").hidden=playing;
  $("play").setAttribute("aria-pressed",playing);
  $("replay").setAttribute("aria-pressed",!playing);
  async function read(file) {
    const r=await fetch("demo/data/"+file+".json");
    if (!r.ok) throw Error("Could not load "+file);
    return r.json();
  }
  try {
    const [data,extra]=await Promise.all([read(city),read(key || city+"-times")]);
    if (generation!==token) return;
    net=network(data,playing ? extra : {});
    replay=playing ? null : extra;
    game=initial(net,replay);
    frame=0;
    huntStart=replay?.result.hiding_events ? replay.result.hiding_events.length+1 : 0;
    set("city",city==="auckland" ? "Auckland Isthmus" : "Helsinki");
    const date=new Date(net.date+"T00:00:00Z").toLocaleDateString("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"UTC"});
    set("meta",date+"  ·  "+net.nodes.size.toLocaleString("en")+" stops  ·  "+(huntStart ? game.elapsed/3600+"h to hide · "+(game.budget-game.elapsed)/3600+"h to seek" : playing ? "1h to hide · 3h to seek" : game.budget/3600+" hours  ·  "+(game.solo ? "Solo seeker" : "Two alternating seekers")));
    $("reveal").checked=false;
    $("playTools").hidden=!playing;
    $("transport").hidden=playing;
    $("board").hidden=false;
    $("loading").hidden=true;
    if (replay) {
      const events=replay.result.events;
      $("scrub").max=huntStart+events.length;
      $("ticks").replaceChildren();
      events.forEach((e,i)=>{
        if (e.answer===undefined) return;
        const tick=make("i");
        tick.style.left=(100*(huntStart+i+1)/(huntStart+events.length))+"%";
        $("ticks").append(tick);
      });
      const first=events.findIndex(e=>e.type==="ask_direction");
      seek(huntStart || first<0 ? 0 : first+1);
    } else render();
  } catch (err) {
    if (token!==generation) return;
    $("loading").hidden=false;
    set("loading","Unable to open the game. Serve docs/ over HTTP and reload. "+err.message);
    console.error(err);
  }
}
$("start").onclick=()=>timer ? pause() : run();
$("speed").onchange=()=>{ if (timer) run(); };
$("scrub").oninput=e=>{ pause(); seek(Number(e.target.value)); };
$("back").onclick=()=>{ pause(); seek(frame-1); };
$("next").onclick=()=>{ pause(); seek(frame+1); };
$("jump").onclick=()=>{
  pause();
  const events=replay.result.events;
  const next=events.findIndex((e,i)=>i>=game.events.length && e.answer!==undefined);
  seek(huntStart+(next<0 ? events.length : next+1));
};
$("guide").onclick=()=>{ pause(); $("help").showModal(); };
$("reveal").onchange=render;
$("hintButton").onclick=()=>{
  hints=!hints;
  $("hintButton").setAttribute("aria-pressed",hints);
  set("hintButton",hints ? "Hide hint" : "Show hint");
  render();
};
$("match").onchange=()=>load($("match").value);
$("region").onchange=$("restart").onclick=()=>load(null);
$("play").onclick=()=>{ if ($("play").getAttribute("aria-pressed")==="false") { $("region").value=$("match").value==="smoke" ? "helsinki" : "auckland"; load(null); } };
$("replay").onclick=()=>{ if ($("replay").getAttribute("aria-pressed")==="false") load($("match").value); };
load($("match").value);
