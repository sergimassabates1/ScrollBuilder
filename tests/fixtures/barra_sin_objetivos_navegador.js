/* Sin Objetivos no hay barra sencilla: ni post que la ofrezca, ni se aplica aunque se hubiera dicho que sí. */
const { chromium } = require(process.argv[2]);

(async () => {
  const url = process.argv[3];
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 375, height: 667 } });
  const errores = [];
  p.on("pageerror", (e) => errores.push(String(e)));
  const mirar = async () => {
    await p.waitForSelector('.bbar [data-view="chat"]', { timeout: 10000 });
    await p.waitForSelector(".cj-feed", { timeout: 10000 });
    await new Promise((r) => setTimeout(r, 800));
    return {
      barra: await p.locator(".bbar [data-view]").evaluateAll((n) => n.map((x) => x.dataset.view)),
      oferta: await p.locator(".sb-oferta").count(),
      mic: await p.locator(".bb-mic").count(),
    };
  };
  await p.goto(url);
  await p.fill('input[name="usuario"]', "ana");
  await p.fill('input[name="password"]', "una-contraseña-larga");
  await p.click("#form-login button[type=submit]");
  const out = { antes: await mirar() };
  await p.evaluate(async () => { await window.SBN.api("/api/barra", { metodo: "POST", cuerpo: { simple: true } }); });
  await p.reload();
  out.despues = await mirar();
  await p.click('.bbar [data-act="mas"]');
  await p.waitForSelector("#mas-host .mas-fila");
  out.interruptor = await p.locator("#mas-host .mas-sw").count();
  out.errores = errores;
  await b.close();
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
