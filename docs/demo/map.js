"use strict";

function cityMap(canvas, move) {
  const ctx = canvas.getContext("2d"), tip = document.getElementById("tip");
  const colors = ["#79beff", "#ffca74"];
  let net, state, reveal, playable, connected, zoom = 1, offset = [0, 0], drag;
  let w, h, scale, xy, previousPosition;
  const point = id => xy.get(id);
  const circle = ([x,y], r, color, stroke = false) => {
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
    if (stroke) { ctx.strokeStyle = color; ctx.stroke(); }
    else { ctx.fillStyle = color; ctx.fill(); }
  };
  function line([x,y], [a,b], color, size = 1) {
    ctx.strokeStyle = color; ctx.lineWidth = size;
    ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(a,b); ctx.stroke();
  }
  function label([x,y], text, color, size = 11, halo = false) {
    ctx.font = '600 ' + size + 'px system-ui';
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    if (halo) {
      ctx.lineWidth = 4; ctx.strokeStyle = "#0b1520"; ctx.strokeText(text,x,y);
    }
    ctx.fillStyle = color; ctx.fillText(text,x,y);
  }

  function geometry(e) {
    if (!e || e.answer === undefined) return;
    const [x,y] = point(e.at), answer = e.answer;
    const color = "#6be4ce", shade = "#48ead51a";
    ctx.save();
    ctx.fillStyle = shade; ctx.lineWidth = 1.5;
    ctx.setLineDash([6,5]);
    if (e.type === "ask_radius") {
      const r = e.action.radius_m * scale;
      ctx.beginPath();
      if (!answer) ctx.rect(0,0,w,h);
      ctx.moveTo(x+r,y); ctx.arc(x,y,r,0,Math.PI*2); ctx.fill("evenodd");
      circle([x,y],r,color,true);
    } else if (e.type === "ask_direction") {
      const a = answer.includes("west") ? -w : answer.includes("east") ? w : 0;
      const b = answer.includes("north") ? -h : answer.includes("south") ? h : 0;
      ctx.fillRect(x,y,a,b);
      line([x,y],[x+a,y],color,1.5); line([x,y],[x,y+b],color,1.5);
    } else if (e.type === "ask_thermometer" || e.type === "ask_relative") {
      const isTemp = e.type === "ask_thermometer";
      const [first, last] = isTemp ? e.vector : [e.positions[0], e.positions[1] || net.starts[0]];
      const p = point(first), q = point(last);
      const dx = q[0]-p[0], dy = q[1]-p[1], len = Math.hypot(dx,dy);
      if (len) {
        ctx.translate(p[0],p[1]); ctx.rotate(Math.atan2(dy,dx));
        const far = (w+h)*zoom*3;
        line([len/2,-far],[len/2,far],color);
        if (!["equal","same"].includes(answer)) {
          ctx.fillStyle = shade;
          ctx.fillRect(len/2,-far,["warmer","seeker_1"].includes(answer) ? far : -far,far*2);
        }
        ctx.setLineDash([]);
        if (isTemp) {
          // Short hops may fit under the seeker pin. Extend the bearing arrow.
          const end = len+32;
          line([0,0],[end,0],color,3);
          for (const sign of [-1,1]) line([end,0],[end-8,sign*6],color,3);
          circle([0,0],5,color,true);
        } else {
          line([0,0],[len,0],color,1.5);
          if (state.solo) circle([len,0],7,color,true);
        }
      }
    }
    ctx.restore();
  }

  function paint() {
    if (!net || !canvas.clientWidth) return;
    tip.hidden = true;
    w = canvas.clientWidth; h = canvas.clientHeight;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = w*ratio; canvas.height = h*ratio;
    ctx.scale(ratio,ratio);
    const xs = net.stops.map(s => s.x), ys = net.stops.map(s => s.y);
    const west = Math.min(...xs), east = Math.max(...xs), south = Math.min(...ys), north = Math.max(...ys);
    scale = zoom*Math.min((w-54)/(east-west),(h-52)/(north-south));
    xy = new Map(net.stops.map(n => [n.id, [w/2+offset[0]+(n.x-(east+west)/2)*scale,
      h/2+offset[1]-(n.y-(north+south)/2)*scale]]));
    const grid = [25,50,100,200,500,1000,2000,5000].find(m => m*scale >= 45) || 5000;
    const gap = grid*scale;
    for (let i = (w/2+offset[0])%gap; i < w; i+=gap) line([i,0],[i,h],"#172532");
    for (let i = (h/2+offset[1])%gap; i < h; i+=gap) line([0,i],[w,i],"#172532");
    for (const n of net.stops) {
      for (const [id, edge] of n.links) {
        line(point(n.id),point(id),edge.transit ? "#37536a99" : "#20364a70",edge.transit ? 1.35 : 0.8);
      }
    }
    geometry(state.events.at(-1));
    const radius = Math.min(4, (w < 500 ? 1.35 : 1.9)*Math.sqrt(zoom));
    for (const n of net.stops) circle(point(n.id),radius*0.8,"#44576c");
    for (const id of state.candidates) {
      if (state.candidates.size < 30) circle(point(id),9,"#63ebc338");
      circle(point(id),state.candidates.size < 30 ? 4.5 : radius,"#63ebc3");
    }
    if (net.city === "auckland") {
      const places = ["Point Chevalier","Newmarket","Mission Bay","Panmure","Mt Albert","Ellerslie","Onehunga"];
      for (const place of places) {
        const n = net.stops.find(n => n.name.includes(place));
        if (!n || (w < 510 && ["Newmarket","Mt Albert","Ellerslie"].includes(place))) continue;
        const [x,y] = point(n.id);
        if (state.positions.some(id => Math.hypot(point(id)[0]-x,point(id)[1]-y) < 45)) continue;
        label([x,y-10],place,"#b9cdd9",w < 510 ? 9 : 11,true);
      }
    }
    for (const e of state.events) {
      if (!e.to) continue;
      if (e.mode === "walk") ctx.setLineDash([4,3]);
      line(point(e.at),point(e.to),colors[e.seeker],3);
      ctx.setLineDash([]);
    }
    if (playable) {
      for (const id of connected) {
        line(point(state.positions[0]),point(id),"#ffca74bb",1.7);
        circle(point(id),5,"#ffca74");
        ctx.lineWidth = 1.5; circle(point(id),5,"#392b20",true);
      }
    }
    if (reveal) {
      for (const e of state.trail || []) {
        if (!e.to) continue;
        if (e.mode === "walk") ctx.setLineDash([4,3]);
        line(point(e.from),point(e.to),"#ff8e9f",3);
        ctx.setLineDash([]);
      }
      const p = point(state.hiderPosition || state.target);
      circle(p,19,"#ff658338"); ctx.lineWidth = 2;
      circle(p,16,"#ff8e9f",true); circle(p,10,"#ff8e9f"); label(p,"H","#08111b",12);
    }
    if (!state.hiding) state.positions.forEach((id,i) => {
      let p = point(id);
      if (i && Math.hypot(p[0]-point(state.positions[0])[0],p[1]-point(state.positions[0])[1])<23) {
        const q = [p[0]+(p[0]>w/2?-24:24),p[1]];
        line(p,q,colors[i],2); p=q;
      }
      circle(p,18,colors[i]+"35"); circle(p,13,"#071522"); circle(p,11,colors[i]);
      label(p,String(i+1),"#061628",13);
    });
    label([24,20],"N","#d3e4f3");
    line([24,31],[24,48],"#d3e4f3",2);
    for (const dx of [-5,5]) line([24,30],[24+dx,39],"#d3e4f3",2);
    line([16,h-16],[16+gap,h-16],"#c0ced9",2);
    label([16+gap/2,h-28],grid>=1000 ? grid/1000+" km" : grid+" m","#c0ced9",10,true);
  }

  function resize(factor, x = w/2, y = h/2) {
    const next = Math.min(64,Math.max(1,zoom*factor));
    offset = [(offset[0]-x+w/2)*next/zoom+x-w/2,(offset[1]-y+h/2)*next/zoom+y-h/2];
    zoom = next;
    if (zoom === 1) offset = [0,0];
    paint();
  }
  function focus() {
    const p = point(state.positions[0]);
    const next = Math.min(64,Math.max(2,Math.min(w,h)/530/scale*zoom));
    offset = [(offset[0]-p[0]+w/2)*next/zoom,(offset[1]-p[1]+h/2)*next/zoom];
    zoom = next; paint();
  }
  document.getElementById("plus").onclick = () => resize(1.8);
  document.getElementById("minus").onclick = () => resize(1/1.8);
  document.getElementById("fit").onclick = () => resize(0);
  document.getElementById("locate").onclick = focus;
  function hit(e, ids) {
    let distance = 12, best;
    for (const id of ids) {
      const [x,y] = point(id), d = Math.hypot(e.offsetX-x,e.offsetY-y);
      if (d < distance) { distance=d; best=id; }
    }
    return best;
  }
  canvas.onpointerdown = e => {
    drag = {x:e.clientX,y:e.clientY,offset};
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = e => {
    if (drag) {
      const dx=e.clientX-drag.x, dy=e.clientY-drag.y;
      if (Math.hypot(dx,dy)>4) drag.moved=true;
      if (drag.moved) {offset=[drag.offset[0]+dx,drag.offset[1]+dy]; paint();}
      return;
    }
    const link = playable && hit(e,connected);
    const n = net.nodes.get(link || hit(e,net.nodes.keys()));
    canvas.style.cursor = link ? "pointer" : "grab";
    tip.hidden = !n;
    if (!n) return;
    tip.textContent = [n.name, n.area, n.routes.join(" · "), n.amenities.join(", "),
      link ? "Click to move" : ""].filter(Boolean).join("\n");
    tip.style.left = Math.max(0,Math.min(w-tip.offsetWidth,e.offsetX+12))+"px";
    tip.style.top = Math.max(0,Math.min(h-tip.offsetHeight,e.offsetY+12))+"px";
  };
  canvas.onpointerleave = () => tip.hidden = true;
  canvas.onpointercancel = () => drag = null;
  canvas.onpointerup = e => {
    const id = playable && drag && !drag.moved && hit(e,connected);
    drag = null;
    if (id) move(id);
  };
  new ResizeObserver(() => {
    if (canvas.clientWidth !== w || canvas.clientHeight !== h) {
      zoom = 1; offset = [0,0]; paint();
    }
  }).observe(canvas);
  return (graph, s, visible, links) => {
    const reset = net !== graph;
    const follow = !reset && links && zoom > 1 && previousPosition !== s.positions[0];
    previousPosition = s.positions[0];
    net = graph; state = s; playable = !!links; connected = links; reveal = visible;
    if (reset) {zoom=1; offset=[0,0];}
    paint();
    if (follow) focus();
  };
}
