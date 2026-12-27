// Capture a film page frame by frame and pipe it to ffmpeg. Needs Node 22, Chromium and ffmpeg, but no packages.
// node scripts/film_frames.mjs page.html chrome out.mp4 [poster.png poster-seconds]
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const [page, chrome, out, poster, posterAt] = process.argv.slice(2), FPS = 30, profile = mkdtempSync(join(tmpdir(), "film-"));
const browser = spawn(chrome, ["--headless", "--no-sandbox", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const address = await new Promise((done) => browser.stderr.on("data", (d) => { const m = String(d).match(/ws:\/\/\S+/); if (m) done(m[0]); }));
const target = await (await fetch(`http://${new URL(address).host}/json/new?${encodeURI("file://" + resolve(page) + "#capture")}`, { method: "PUT" })).json();
const ws = new WebSocket(target.webSocketDebuggerUrl), waiting = new Map();
await new Promise((done) => (ws.onopen = done));
ws.onmessage = (m) => { const d = JSON.parse(m.data); waiting.get(d.id)?.(d); waiting.delete(d.id); };
let id = 0;
const run = async (expression) => {
  const d = await new Promise((done) => { waiting.set(++id, done); ws.send(JSON.stringify({ id, method: "Runtime.evaluate", params: { expression, awaitPromise: true, returnByValue: true } })); });
  if (d.error || d.result.exceptionDetails) throw new Error(JSON.stringify(d.error || d.result.exceptionDetails));
  return d.result.result.value;
};
const shot = async (t, type) => Buffer.from((await run(`frame(${t}); document.getElementById("c").toDataURL("${type}", 0.95)`)).split(",")[1], "base64");
try {
  while (!(await run(`typeof ready == "object" && document.readyState == "complete"`))) await new Promise((r) => setTimeout(r, 100));
  await run("ready.then(() => 1)");
  const total = await run("TOTAL");
  if (poster) writeFileSync(poster, await shot(+posterAt, "image/png"));
  const ff = spawn("ffmpeg", ["-v", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-r", FPS, "-i", "-", "-an", "-c:v", "libx264", "-crf", "26", "-preset", "veryslow", "-tune", "animation", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], { stdio: ["pipe", "inherit", "inherit"] });
  const ended = new Promise((done) => ff.on("close", done));
  for (let n = 0; n < total * FPS; n++) if (!ff.stdin.write(await shot(n / FPS, "image/jpeg"))) await new Promise((r) => ff.stdin.once("drain", r));
  ff.stdin.end();
  if (await ended) throw new Error("ffmpeg failed");
  console.log(`${total.toFixed(1)} seconds, ${out}`);
} finally {
  browser.kill();
  await new Promise((r) => setTimeout(r, 300));
  rmSync(profile, { recursive: true, force: true });
}
