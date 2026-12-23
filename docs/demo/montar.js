// Compone lo grabado (`rec.json`) sobre `escenario.html` y lo codifica.
// Uso: node montar.js <carpeta-de-trabajo> <carpeta-de-salida> [hero]   (con PLAYWRIGHT_NODE)
// Con `hero` solo rehace la imagen principal.
const fs = require("fs");
const path = require("path");
const { spawn, execFileSync } = require("child_process");
const { pathToFileURL } = require("url");
const { chromium } = require(process.env.PLAYWRIGHT_NODE);

const [trabajo, salida] = process.argv.slice(2).map((p) => path.resolve(p));
const FPS = 30;
const rec = JSON.parse(fs.readFileSync(path.join(trabajo, "rec.json"), "utf8"));
const R = { rec, base: `${pathToFileURL(trabajo).href}/` };
const ffmpeg = (...a) => execFileSync("ffmpeg", ["-y", "-loglevel", "error", ...a]);

async function video(page, idioma, mp4) {
  const ff = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-i", "-",
    "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p", "-color_range", "tv", "-c:v", "libx264", "-preset", "slow", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4], { stdio: ["pipe", "inherit", "inherit"] });
  const fin = new Promise((ok, mal) => ff.on("close", (c) => (c ? mal(new Error(`ffmpeg ${c}`)) : ok())));
  const total = Math.round(rec.fin * FPS);
  for (let i = 0; i < total; i++) {
    await page.evaluate(([R, t, l]) => window.pintar(R, t, l), [R, i / FPS, idioma]);
    const jpg = await page.screenshot({ type: "jpeg", quality: 95 });
    if (!ff.stdin.write(jpg)) await new Promise((r) => ff.stdin.once("drain", r));
  }
  ff.stdin.end();
  await fin;
}

(async () => {
  const b = await chromium.launch({ args: ["--allow-file-access-from-files"] });
  const page = await b.newPage({ viewport: { width: 1920, height: 1080 } });
  await page.goto(pathToFileURL(path.join(__dirname, "escenario.html")).href);
  await page.evaluate(() => document.fonts.load("600 40px Inter").then(() => document.fonts.ready));

  await page.setViewportSize({ width: 1600, height: 900 });
  await page.evaluate((R) => window.heroe(R), R);
  await page.screenshot({ path: path.join(salida, "hero.png") });
  await page.goto(pathToFileURL(path.join(__dirname, "escenario.html")).href);
  await page.evaluate(() => document.fonts.load("600 40px Inter").then(() => document.fonts.ready));
  await page.setViewportSize({ width: 1920, height: 1080 });

  for (const [idioma, nombre] of process.argv[4] === "hero" ? [] : [["en", "demo"], ["es", "demo.es"]]) {
    const mp4 = path.join(salida, `${nombre}.mp4`);
    await video(page, idioma, mp4);
    ffmpeg("-i", mp4, "-vf", "fps=10,scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=160:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
      path.join(salida, `${nombre}.gif`));
    for (const f of [mp4, path.join(salida, `${nombre}.gif`)]) console.log(`${f} · ${(fs.statSync(f).size / 1e6).toFixed(2)} MB`);
  }
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
