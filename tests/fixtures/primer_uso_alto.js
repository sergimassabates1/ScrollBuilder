// Primer uso en el móvil: la guía entera cabe sobre la barra inferior con cualquier paso abierto y, en GitHub,
// con cualquiera de sus requisitos como el que toca. Uso: node primer_uso_alto.js <playwright> <url> <capturas>.
const { chromium } = require(process.argv[2]);
const [base, carpeta] = process.argv.slice(3);
const REQUISITOS = [
  ["git", "git instalado", []],
  ["gh", "GitHub CLI (`gh`) instalado", []],
  ["sesion", "Sesión de GitHub iniciada", ["gh auth login --hostname github.com --git-protocol https --web"]],
  ["subir", "git tiene acceso configurado para GitHub", ["gh auth setup-git"]],
  ["firma", "Nombre y correo para tus commits", ['git config --global user.name "Tu nombre"', 'git config --global user.email "tu@correo"']],
];
const github = (toca) => ({ listo: false, pasos: REQUISITOS.map(([id, titulo, ordenes], i) => ({ id, titulo, ok: i < toca, ordenes: i < toca ? [] : ordenes })) });

(async () => {
  const b = await chromium.launch();
  const out = { pasos: [], fuera: [], errores: [], sencillas: [] };
  for (const [width, height] of [[390, 844], [375, 667]]) {
    for (let toca = 0; toca < REQUISITOS.length; toca++) {
      const p = await (await b.newContext({ viewport: { width, height }, hasTouch: true, isMobile: true })).newPage();
      p.setDefaultTimeout(15000);
      p.on("pageerror", (e) => out.errores.push(e.message));
      await p.route("**/api/github", (r) => r.fulfill({ json: github(toca) }));
      // El peor «Añade un proyecto»: tres carpetas y la búsqueda cortada antes de mirar todo.
      await p.route("**/api/proyectos/candidatos", async (r) => r.fulfill({ json: { ...(await (await r.fetch()).json()), incompleto: true } }));
      // La bienvenida va antes que la guía: aquí ya se saltó (se prueba en `bienvenida_navegador.js`).
      await p.addInitScript(() => localStorage.setItem("sb.bienvenida", '{"fin":"saltada"}'));
      await p.goto(base);
      await p.fill('input[name="usuario"]', "ana");
      await p.fill('input[name="password"]', "una-contraseña-larga");
      await p.click("#form-login button[type=submit]");
      await p.waitForSelector(".pu .proy-fila", { state: "attached" });
      await p.waitForSelector(".pu-req", { state: "attached" });
      await p.locator(".pu-n").nth(4).waitFor();
      await p.evaluate(() => document.fonts.ready);
      // Los demás pasos no cambian con el requisito: se miden una vez por tamaño.
      await p.waitForTimeout(400); // las filas de las herramientas llegan después
      const titulos = toca ? ["Conecta GitHub"] : await p.locator(".pu-t").allTextContents();
      for (const titulo of titulos) {
        const cab = p.locator(".pu .pu-cab", { hasText: titulo });
        if ((await cab.getAttribute("aria-expanded")) !== "true") await cab.click();
        await p.waitForTimeout(250);
        const medida = await p.evaluate(() => {
          // Lo que la guía no puede pisar: la barra y, con la sencilla, el botón del micrófono, que sobresale de ella.
          const tope = Math.min(...[...document.querySelectorAll(".bbar,.bb-mic")].filter((n) => n.getClientRects().length).map((n) => n.getBoundingClientRect().top));
          return { sobra: Math.round(document.querySelector(".pu").getBoundingClientRect().bottom - tope) };
        });
        const nombre = titulo === "Conecta GitHub" ? `${titulo} (${REQUISITOS[toca][0]})` : titulo;
        out.pasos.push({ tam: `${width}x${height}`, paso: nombre, sobra: medida.sobra });
        await p.screenshot({ path: `${carpeta}/alto-${width}-${titulos.indexOf(titulo)}-${toca}.png` });
      }
      out.sencillas.push((await p.locator(".app.simple").count()) > 0);
      await p.context().close();
    }
  }
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
