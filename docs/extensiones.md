# Extensiones y cómo hacerla tuya

[← README](../README.es.md) · [English](extensiones.en.md)

## Plugin o extensión

| | Plugin | Extensión |
|---|---|---|
| Qué es | Una vista en un fichero `index.html` y, si quiere, skills para el chat | Un paquete de Python |
| Para compartir | Sí: se publica y se instala desde Scroll Builder | A mano |
| Qué puede hacer | Lo que declara y la persona acepta; sin internet | Todo lo que puede tu usuario |

**Empieza por un plugin.** Solo necesitas una extensión para añadir rutas, trabajos programados o proveedores.

### Crear y publicar un plugin

```bash
scrollbuilder plugin nuevo gastos      # crea la carpeta con un ejemplo que ya funciona
scrollbuilder plugin comprobar gastos  # dice qué falta
scrollbuilder plugin publicar gastos   # público; con --privado, solo para ti
```

O en la web: «Más» → «Plugins» → «Crear uno», y se lo pides a Claude.

- El plugin aparece en «Más» y se puede fijar en la barra, como cualquier vista.
- `bandeja-plugin.json` dice el nombre, la licencia (MIT de serie) y los permisos: `tareas.leer` (ver tus
  tareas), `chat.proponer` (proponer un mensaje para el chat, que abres y envías tú), `chat.escuchar` (Claude le pasa
  lo que cuentes sobre lo suyo; el plugin no ve la conversación) y `gastos.leer` (tu plan de Claude y el gasto de tus
  integraciones). Guardar sus datos no pide permiso.
- **Skills:** con el permiso `chat.skills`, el plugin trae `skills/<nombre>/SKILL.md` (el formato de Claude Code) y Claude
  las usa en tus chats, con proyecto o sin él, cuando toca o cuando escribes «/». Antes de instalar lees cada una entera;
  vale la que aceptaste. No funcionan en las conversaciones con OpenCode.
- **Datos:** con `datos.ver`, Claude mira lo que guarda el plugin cuando preguntas por ello; con `datos.cambiar`, además lo
  cambia cuando se lo dices. Solo en chats sin proyecto y solo las listas que aceptaste. Con Codex, de momento, no: no recibe las reglas de los plugins ni las instrucciones del espacio.
- **Espacio:** un plugin puede cambiar el menú, la pantalla de inicio, los colores (`espacio.interfaz`) y cómo te trata Claude
  en los chats que abras dentro (`espacio.instrucciones`). Ver «Espacios».
- Dentro de la página tienes `bandeja.tareas()`, `bandeja.leer()`, `bandeja.guardar(datos)` y
  `bandeja.proponer(texto)`.
- Se publica en **tu cuenta de GitHub**, con [`gh`](https://cli.github.com/) y la sesión iniciada. Antes ves la lista de
  ficheros, y no se publica si hay claves, correos o rutas de tu equipo.

- Cada versión pública crea en GitHub una versión (`v1.0.0`) con un fichero pequeño, `bandeja-plugin-instalado.txt`: es
  el que cuenta las instalaciones. Sube `version` en el manifiesto cuando publiques cambios.

### Instalaciones y estrellas

- **Instalaciones:** al instalar un plugin por primera vez, Scroll Builder baja ese fichero y GitHub suma uno. Actualizar no
  suma. No se envía nada tuyo; quien publica solo ve el total. Es orientativo: cualquiera puede bajarlo a mano.
- **Estrellas:** suman en Scroll Builder y no hace falta cuenta de GitHub. Los que tienen la tuya salen primero. Al pulsarla se
  manda qué plugin es y una marca al azar, sin tu nombre; al quitarla, se borra. Sin conexión queda guardada y sale después. La
  de un plugin tuyo que no está publicado no sale de tu equipo. El total es orientativo. Más en [privacidad](privacidad.md#estrellas-de-los-plugins).

### Instalar el de otra persona

Arriba en «Plugins» salen los **recomendados de la semana**, que vienen con Scroll Builder. Un plugin no sale a internet: si
necesita que Claude trabaje por él, le propone un mensaje y Claude le deja el resultado con
`scrollbuilder plugin entregar <id> <fichero.json>`; el plugin lo lee con `bandeja.entregas()`.

«Más» → «Plugins»: busca en el catálogo (los repositorios públicos de GitHub que se llaman `bandeja-plugin-…` o llevan ese tema) o pega una dirección.
Ves lo que podrá hacer antes de instalar. **Nadie revisa los plugins:** su pantalla corre aislada y sin internet, pero
da permiso para leer tus tareas solo si te fías de su autor. Una **skill** es más delicada: son instrucciones para Claude,
que trabaja con los permisos de tu chat. Léela antes. Se queda la versión que viste hasta que tú la actualices.

### Espacios: que Scroll Builder sea tu herramienta

Un plugin con espacio convierte la app en otra: «Mi Negocio», que viene en los recomendados, la deja en una agenda con
citas, clientes y caja. Instalarlo no cambia nada; lo activas con **«Usar su espacio»**, y solo en ese dispositivo.

- **Volver:** «Volver a Scroll Builder», abajo en la barra. Todo queda como estaba, con tus otros plugins.
- **Si algo va mal:** abre la app añadiendo `/#normal` a la dirección. Si la pantalla del espacio se cuelga, la siguiente vez
  se abre ya sin él.
- **Desinstalarlo** también te devuelve a lo habitual. Sus datos se conservan salvo que marques borrarlos.
- **Qué no puede:** quitar vistas (siguen en «Más»), tapar el botón de volver, ni cambiar otros plugins o tus datos.
- **Sus instrucciones** son texto para Claude, que trabaja con los permisos de tu chat: léelas antes, como una skill. Solo
  valen en los chats que abras dentro; la etiqueta del chat las enseña y deja quitarlas. No funcionan con OpenCode.

## Extensiones

Una extensión añade cosas sin tocar el núcleo: rutas de la API, pestañas de la web, colecciones
que la web refresca, trabajos del planificador, proveedores (voz, imágenes…), reglas para el
prompt de cada sesión y variables de entorno de cada run. Es un módulo de Python con un objeto
`Extension` (o una función `(cfg) -> Extension`):

```python
from pathlib import Path
from starlette.responses import JSONResponse
from starlette.routing import Route
from bandeja.extensiones import Extension, Nucleo, Trabajo, Vista


def rutas(n: Nucleo):
    @n.protegido(False)  # con login; True si además escribe (pide CSRF)
    async def hola(request):
        return JSONResponse({"hola": len(n.store.list("tasks"))})

    return [Route("/api/hola", hola)]


async def cada_hora(n: Nucleo, ahora) -> bool:
    return False  # True si hizo algo


extension = Extension(
    nombre="hola",
    rutas=rutas,
    vistas=[Vista(id="hola", nombre="Hola", script="hola.js")],
    estaticos=Path(__file__).parent / "web",  # se sirve en /ext/hola/
    trabajos=[Trabajo("saludo", cada_hora, cada_minutos=60)],
    reglas=["Responde siempre en español."],
)
```

La vista (`web/hola.js`) se registra en la web:

```js
BandejaExt.vista("hola", {
  montar(donde) { BandejaExt.api("/api/hola").then((r) => { donde.textContent = `Tareas: ${r.hola}`; }); },
});
```

Si tu extensión ya lanza las tareas del tablero a su manera, decláralo con `Extension(lanza_tareas=True)`:
las [tareas automáticas](configuracion.md#tareas-automáticas) de serie no corren y sus mandos de «En directo»
no sale. Y si ya rellena la rama y el PR de las tareas, `Extension(sigue_git=True)` apaga la
[lectura de GitHub](configuracion.md#la-tarea-enseña-su-rama-y-su-pr) de serie y su regla de cierre.

### Dónde sale tu vista

- **En «Más»**, el buscador de vistas (Ctrl K o Ctrl Mayús P): ahí está siempre, sin hacer nada. En el
  escritorio se abre en un panel reducido; en el móvil, a pantalla completa.
- **En la barra lateral**, a pantalla completa, si la fijas con la chincheta (se guarda en ese
  dispositivo). Para que salga fijada desde el principio: `Vista(..., fijada=True)`. Cada persona
  puede quitarla.
- **Dentro de «En directo»**, con `BandejaExt.seccion("directo", { id, titulo, resumen, montar })`. Con `titulo`
  sale como una línea plegada y se monta al abrirla. `resumen()` devuelve el texto corto de esa
  línea; llama a `BandejaExt.resumen(id)` cuando cambie para repintarlo. Con `orden` menor que 20 va arriba, siempre a la vista: solo para controles.

- **Como un apartado de «Reuniones»**, con `BandejaExt.seccion("reunion", { id, titulo, registro })`:
  un registro propio con el mismo buscador, lista por días y lectura. `registro` lleva `coleccion`
  (la del store: si cambia, se recarga), `buscar`, `listar()`, `leer(id)`, `pintar` y, si quieres buscar dentro, `encontrar(texto)`; el ejemplo
  completo es el de las propias reuniones, en `reunion_web/reunion.js`.
- **En «Plugins», como plugin de serie**, con `Vista(..., plugin="Qué hace, en una frase")`: la
  persona lo ve en «Instalados» y puede apagarlo (sus rutas siguen; la vista desaparece).
- **En ningún menú**, con `Vista(..., interna=True)`: una página tuya, de mantenimiento, que solo se
  abre por su dirección (`/#id`). Oculta no es protegida: cualquiera con sesión puede abrirla.

Si tu extensión ya enciende una demo a su manera, dala con `Extension(demos=lambda n: [...])`
(`bandeja.demos.DemoPropia`) y saldrá en [Demos](demos.md), en la fila de su proyecto. Un paso más en
«Empieza por aquí» se añade con `BandejaExt.primerPaso({id, titulo, listo, hecho, cuerpo})`, y una pestaña
de Ajustes, con `SBAJ.anadir({id, nombre, nodo, montar})`.

«En directo» trae de serie «Te esperan a ti» y «Trabajando ahora». Para ajustarlas a tu equipo,
`Extension(directo=Directo(...))`: `yo` (el nombre con que sale la persona cuando una tarea es suya),
`por_que` (tu propio «por qué no arranca», si lanzas las tareas a tu manera) y `toca` (cuándo un
recordatorio entra en «Te esperan a ti») y `mandos` (`Mandos`: cómo parar, seguir y pausar con tu
lanzador, para «Automode» y «En pausa»; con `lanza_tareas` y sin ellos, no salen). Lo que no des, se
queda como de serie.

En Ajustes › «Por proyecto» (identidad visual y git) se suman datos con `Extension(ajustes_proyecto=AjustesProyecto(...))`: `detalle(nucleo, id, ficha, detalle)` añade claves a `GET /api/proyectos/<id>`, `fila(nucleo, id, ficha)` a cada proyecto de la lista y `solo_tablero=True` deja fuera los proyectos sin ficha en el tablero. Los bloques se ponen en la web con `SBPP.bloque({ id, orden, pintar(ctx) })` (la identidad va en 20 y GitHub en 40) y sus textos se cambian en `SBPP.textos`. Sin pantalla todavía: `POST /api/proyectos/nuevo` `{nombre, origen: "cero"|"empezado", tipo: "empresa"|"personal", unidoA?, idea?, madre?, carpeta?}` crea el proyecto entero, `GET /api/proyectos/<id>` devuelve `origen`, `tipo`, `idea` y `unidoA` y `PUT /api/proyectos/<id>/ficha` `{if_version, cambios}` los corrige.

Ajustes › «Comprobaciones» tiene arriba «En este ordenador» (`bandeja.comprobar`) y debajo lee GitHub Actions del repo de cada proyecto y solo mira. En la web, `SBCI.bloque({ id, orden, pintar(ctx) })` añade un bloque (runners van en 10, lo de ahora en 20 y los flujos en 50; con el mismo `id` sustituye al de serie, y con `nodo` queda fijo arriba) y `SBCI.textos` cambia los textos. Si tu instalación lee sus propios datos, `Extension(sirve_ci=True)` quita la ruta de serie y pones tu `GET /api/ci`, que puede partir de `bandeja.ci.leer`.

**Cancelar una tarea** también es de serie. `directo.yo` es además el nombre que firma la cancelación
(sin él, «ti»), y `Extension(al_cancelar=cancelar.Reglas(soltar=...))` cambia cómo se escribe la tarea
que se cierra, para soltar en la misma transacción algo que tuviera tomado.

`BandejaExt.hablarDe({campo, id, scope, titulo, cabecera, vacio, ruta})` abre (o reabre) la conversación ligada a
algo tuyo (`session.data[campo]`); el primer mensaje va a tu `ruta` (`{texto, adjuntos}` → `{session, run}`), que
crea la sesión, le pone ese campo y añade el contexto.

Para vistas que aparecen o desaparecen sin recargar: `BandejaExt.anadirVista(…)` y `BandejaExt.quitarVista(id)`; `BandejaExt.borrador(texto)` abre un
chat con el texto puesto, sin enviarlo.

Haz que quepa: el panel mide hasta 980 px de ancho y el móvil, 390.

Los ajustes propios de una extensión van en `[ext.<nombre>]` de la config y se leen con
`nucleo.ajustes("<nombre>")`.

## Hacerla tuya y mantenerla al día

Scroll Builder es un **punto de partida**: puedes cambiarlo y, aun así, recibir las mejoras nuevas.
- **Lo tuyo va fuera del núcleo** y una actualización no lo toca: la configuración
  (`~/.config/bandeja/config.toml`), tus datos (`~/.local/share/bandeja`) y tus ampliaciones como
  **extensión** (pestañas, proveedores de voz o imagen, reglas para Claude, trabajos programados). Pídele
  a tu Claude «añade X» y usará la skill `adaptar-bandeja`.
- **Si quieres cambiar el núcleo**, haz un fork o un clon, instálalo en modo editable
  (`uv tool install --editable .`) y trabaja en tu propia rama; `main` solo sigue al repositorio oficial.
- **Qué es local y qué no:** el dictado, la reunión y el oído van en tu equipo (`bandeja[voz]`,
  `bandeja[reunion]`) o con un proveedor de nube que eliges tú (Groq, OpenRouter, OpenAI u otro; Ajustes →
  Voz). Las claves se quedan en tu equipo.
- **Actualizar:** cada versión trae `CHANGELOG.md` (qué cambia y qué revisar) y `ACTUALIZAR.md`, el
  encargo que le das a tu Claude para unir la versión nueva con tu rama, comprobar que todo pasa y
  dejarte el reinicio a ti. `bandeja --version` dice cuál tienes.
