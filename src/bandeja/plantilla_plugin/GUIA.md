# Guía para hacer este plugin (para Claude)

La persona quiere un plugin de su Scroll Builder. Edita **esta carpeta**; ya está instalado desde ella, así
que cada cambio en `index.html` se ve al volver a abrirlo («Más» → el nombre del plugin, o «Plugins»).
Esta guía no se publica.

No es una copia de trabajo de git: no crees ramas, worktrees ni commits. Al terminar di solo qué hace y
dónde abrirlo, sin rutas ni palabras técnicas: la persona quizá no programa.

## Ficheros (no hay más: el resto se ignora)
- `bandeja-plugin.json`: `formato` 1 · `id` (no lo cambies) · `nombre` (≤ 40) · `descripcion`
  (≤ 140) · `version` (`x.y.z`, súbela al publicar cambios) · `autor` (≤ 60, sale publicado) ·
  `licencia` · `permisos` · `escucha` (solo si escucha) · `skills` (solo si trae) ·
  `espacio` (solo si es un espacio) · `datos` (solo si Claude ve lo que guardas). Ninguna otra clave.
- `index.html`: todo dentro (CSS y JavaScript en línea, imágenes como `data:`). ≤ 2 MB, UTF-8.
- El icono (abajo), `README.md`, `LICENSE`.
- `skills/<nombre>/SKILL.md`, si trae skills (ver «Skills»).

## Nombre, descripción e icono (es lo que hace que alguien lo instale)
- **Nombre:** ≤ 24 letras, con gancho y que diga solo qué hace: «Caza Ayudas», «Cuentas Claras»,
  «Graba Reuniones». No sirven ni los genéricos («Finanzas», «Utilidades») ni los que hay que
  explicar («Nova», «FinFlow»).
- **Descripción:** una frase de ≤ 70 letras con lo que consigue la persona, empezando por un verbo o
  por el resultado: «Apunta un gasto en una línea y mira si ganas o pierdes.»
- **Icono:** uno solo, `icono.svg` (≤ 20 KB, el preferido) o `icono.png` (≤ 200 KB, de 64 a 1024 px;
  recomendado 512). Cuadrado, **con su propio fondo de color** (se ve igual en claro y en oscuro),
  un dibujo sencillo que se entienda a 40 px y sin letras. Sin logos ni personajes de otros.
  El de la plantilla (un «+») cámbialo siempre.

## Lo que un plugin NO puede
Conectarse por su cuenta (ni `fetch`, ni scripts, fuentes o imágenes de fuera). Para buscar en
internet o hacer un trabajo largo, se lo pide a Claude con `proponer` y Claude deja el resultado con
`bandeja plugin entregar`. Tampoco puede tener servidor, usar
`localStorage` o cookies, abrir ventanas ni enviar formularios. No hay más ficheros que los de arriba.

## El puente: `window.bandeja` (ya está cargado, devuelve promesas)
| Llamada | Qué hace | Permiso |
|---|---|---|
| `bandeja.leer()` | lo que guardaste, o `null` | ninguno |
| `bandeja.guardar(obj)` | guarda un JSON (≤ 256 KB) | ninguno |
| `bandeja.leerConVersion()` | `{datos, version}`: lo mismo, y de qué versión es | ninguno |
| `bandeja.guardar(obj, version)` | guarda solo si nadie lo cambió desde esa versión; si no, falla con `cambiado`: vuelve a leer y repite el cambio | ninguno |
| `bandeja.entregas()` | `[{cuando, datos}]`, la más nueva primero: lo que Claude deja con `bandeja plugin entregar <id> <fichero.json>` (≤ 256 KB, las 40 últimas) | ninguno |
| `bandeja.medios()` | `[{nombre,tipo,bytes,version}]`: los vídeos e imágenes que Claude deja con `bandeja plugin medio <id> <ficheros…>` (mp4, webm, png, jpg, webp; ≤ 40 MB cada uno) | ninguno |
| `bandeja.medio(nombre)` | ese fichero como `Blob`: `video.src = URL.createObjectURL(blob)` | ninguno |
| `bandeja.contexto({sobre, pista, borrador, hilo, proyecto})` | en el chat de debajo, de qué se habla («Vídeo 3 · Montaña»), el texto gris del campo y, si está vacío, un mensaje ya escrito que envía la persona. `sobre`, ≤ 120 letras; `borrador`, ≤ 500, y se ve entero. `hilo` (minúsculas, cifras y «-», ≤ 40) separa asuntos: cada uno lleva su conversación, su proyecto y su borrador. `proyecto` es el id con el que empieza un hilo nuevo; la persona lo ve y lo cambia. Con la persona escribiendo, el hilo no cambia hasta que sale del campo. Devuelve `{borrador}`: si se puso | `chat.acoplado` |
| `bandeja.alCambiar(fn)` | avisa mientras Claude avanza en ese chat y al acabar: vuelve a leer `entregas()` y `medios()` | ninguno |
| `bandeja.enlace(url)` | ofrece en la barra de arriba un enlace https; lo abre la persona. Si tu plugin ya ha cambiado, falla con `ha_cambiado` (`descargar`, igual) | `enlaces.proponer` |
| `bandeja.descargar(nombre)` | ofrece en la barra guardar uno de tus `medios()` | ninguno |
| `bandeja.subir(nombre, fichero)` | guarda un `File` que la persona ha elegido con tu `<input type=file>` y devuelve `{nombre,tipo,bytes}`. Mismos tipos y tamaño que `medios()`; no sustituye: usa un nombre nuevo cada vez (`ya_existe`, `demasiado`, `no_es_lo_que_dice`) | `medios.subir` |
| `bandeja.redes()` | `{redes:[{id,nombre,letras,cuentas:[{id,usuario,reconectar}]}], publicadas:[{ref,red,estado,url,cuando}]}`: las cuentas conectadas y lo que ya ha salido de tu plugin. Nunca claves | `redes.publicar` |
| `bandeja.conectarRed(red)` | abre los pasos para conectar esa red; acaba al cerrarlos, con `{cuentas}` | `redes.publicar` |
| `bandeja.publicar({red,cuenta,texto,medio,ref})` | enseña a la persona lo que va a salir, con su coste; publica solo si ella lo confirma. `medio`: uno de tus `medios()`, o nada. `ref`: tu id de esa publicación; la misma no sale dos veces en la misma cuenta. Devuelve `{estado,url,cuando}`, con `estado` `publicado`, `cancelado`, `fallido`, `incierto` (la red no contestó), `subiendo` o `enviando` (se cerró antes de acabar: míralo en `publicadas`) | `redes.publicar` |
| `bandeja.tareas()` | `[{id,title,status,scope,priority,due}]` | `tareas.leer` |
| `bandeja.gastos()` | `[{id,nombre,cada,mes,eur,nota}]`: el plan de Claude (`cada: "mes"`) y el gasto de cada integración por `mes`. Estimado | `gastos.leer` |
| `bandeja.avisar({id, en, texto})` | programa un aviso dentro de `en` segundos (≥ 60, hasta un año): sale aunque la persona esté en el chat, y si activó los avisos en un dispositivo, también se le envía ahí. `id` (minúsculas, cifras, «-», «_»): repetirlo lo cambia; `en: null` lo anula. `texto` ≤ 120. Hasta 20 pendientes, separados al menos un minuto | `avisos.programar` |
| `bandeja.proponer(texto)` | propone un mensaje para el chat; la persona lo abre y lo envía | `chat.proponer` |
| `bandeja.tema` | `"claro"` u `"oscuro"`. Si cambia con tu pantalla abierta, los colores cambian solos, sin recargar | ninguno |
| `bandeja.idioma` | el de Scroll Builder: `"es"` o `"en"`. En versiones anteriores no existe: usa entonces `navigator.language` | ninguno |

**Chat debajo de tu pantalla** (`chat.acoplado`): lo pinta Scroll Builder, fuera de tu marco. Escribe y envía la persona; tú
solo dices de qué va con `contexto`, y ella lee esa etiqueta. Acompáñalo de una skill que sepa hacer el cambio. Claude ve lo
que la persona tiene guardado, y lo entregado que quizá aún no se ha sumado, con `bandeja plugin datos <id>`.

**Publicar en redes** (`redes.publicar`): di cuáles en el manifiesto, `"redes": ["x", "linkedin", "linkedin-pagina"]` (no hay más por ahora).
Al instalar tu plugin, las que pidas salen también en «Integraciones». Las claves, el alta y el envío son de Scroll Builder.

Si cambias `permisos`, la persona tiene que aceptarlos: `bandeja plugin instalar <esta carpeta>`.
Pide solo los que uses.

## Avisar a una hora («avísame cuando…»)
Un temporizador en `index.html` (`setTimeout`) solo corre con la pantalla abierta: **no sirve para avisar**. Usa
`bandeja.avisar` en cuanto se sepa la hora. Para algo que se repite («un descanso cada 50 minutos»), programa los
siguientes de una vez (hasta 20) y anúlalos con `en: null` al parar. El ordenador donde está Scroll Builder tiene que
estar encendido. No suena ninguna alarma propia: es una notificación. No puede reaccionar a lo que la persona hace
fuera (cuánto lleva trabajando, qué tiene abierto).

## Escuchar las conversaciones
Con el permiso `chat.escuchar`, Claude le pasa a tu plugin lo que la persona cuente en sus chats, sin que tenga que
abrirlo. El plugin no ve la conversación: solo el dato. En el manifiesto:

```json
"permisos": ["chat.escuchar"],
"escucha": {
  "cuando": "dice que ha leído un libro o que quiere leerlo",
  "ejemplo": { "libros": [{ "titulo": "Dune", "leido": true }] }
}
```

- `cuando`: una línea (≤ 400). Di también cómo rellenar los campos. La persona lo lee antes de instalar.
- `ejemplo`: la forma exacta (≤ 600). Lo que no tenga las mismas claves y tipos se rechaza. Usa una lista: vacía, anula.
- Llega en `bandeja.entregas()` como `{id, via: "chat", cuando, datos}`. Si Claude corrige, repite el `id` con otro
  `cuando`: guarda los dos para no duplicar y para cambiar lo que ya tenías. Guarda también lo que se oyó: si luego
  la persona, o Claude con `datos.cambiar`, lo cambió o lo quitó, una corrección no debe deshacerlo.
- Se quedan las 200 últimas. Si cambias `escucha`, hay que volver a instalar.

## Que Claude vea y cambie lo que guardas
Con `datos.ver`, la persona pregunta en el chat («¿qué tengo mañana?») y Claude mira tus listas. Con `datos.cambiar`
(necesita el otro) también añade, cambia y quita («pasa a Ana a las 18:00»). En el manifiesto:

```json
"permisos": ["datos.ver", "datos.cambiar"],
"datos": {
  "citas": { "que": "las citas de sus clientes", "ejemplo": { "cliente": "Ana", "fecha": "2026-12-24", "hora": "17:30", "importe": 20 } }
}
```

- Guarda un objeto con esa lista: `{ "citas": [{ "id": "a1", "cliente": "Ana", … }] }`. **Cada elemento lleva un `id` de
  texto, único.** Lo que no declares en `ejemplo` Claude no lo ve, y se conserva cuando cambia el elemento.
- `ejemplo`: de 1 a 20 campos con un texto, un número o true/false. Se comprueba el tipo; si el ejemplo es una fecha
  (`2026-12-24`) o una hora (`17:30`), tiene que ser una de verdad. `que` (≤ 200): di también qué significa un campo vacío.
- Con `datos.cambiar` hay que guardar siempre con versión: Claude puede cambiar algo con tu pantalla abierta. Vuelve a leer
  cada pocos segundos y antes de cada cambio.
- Solo funciona en chats **sin proyecto** (los del espacio de un plugin lo son). Si además escuchas, ahí Claude apunta
  directamente en la lista y no llega ninguna entrega.

## Skills: lo que funciona en el chat
La pantalla es para mirar y tocar; lo que se pide hablando va en una **skill**. Claude la usa solo cuando
toca, en cualquier chat, y la persona la puede pedir escribiendo «/». Si el plugin hace algo que se pide
con una frase («búscame ayudas»), tráela. En el manifiesto:

```json
"permisos": ["chat.skills"],
"skills": ["buscar-ayudas"]
```

y en `skills/buscar-ayudas/SKILL.md`:

```markdown
---
name: buscar-ayudas
description: Busca subvenciones para un proyecto. Úsala cuando pregunten por ayudas o financiación.
---

Qué hacer, paso a paso y corto. Para que el resultado salga en la pantalla del plugin, escríbelo en un
JSON y déjalo con `bandeja plugin entregar <id> <fichero.json>`.
```

- De 1 a 5 skills; nombre en minúsculas y con «-», igual que su carpeta. Hasta 40 KB cada una.
- `description` (≤ 300, una línea) decide cuándo la usa Claude: di qué hace y **cuándo** usarla.
- La cabecera solo lleva `name` y `description`. Un fichero por skill, sin scripts. No valen las órdenes que se
  ejecutan al cargarla (`!` y comillas invertidas) ni la «@» fuera de un correo (abriría un fichero).
- Trabaja con los permisos del chat donde se use. Sin proyecto, Claude solo busca en la web y lee adjuntos: que la skill
  sirva también así (si no puede entregar, que conteste en el chat).
- La persona lee la skill entera antes de instalar y vale la que aceptó: si la cambias, vuelve a instalar.

## Espacio: que la app entera sea la del plugin
Para quien quiere abrir Scroll Builder y ver **su** herramienta (una agenda, un taller, un estudio). La persona lo
activa con «Usar su espacio» y vuelve cuando quiere con «Volver a Scroll Builder». En el manifiesto:

```json
"permisos": ["espacio.interfaz", "espacio.instrucciones"],
"espacio": {
  "barra": [
    { "vista": "plugin", "nombre": "Hoy" },
    { "vista": "chat", "nombre": "Ayudante" }
  ],
  "colores": { "claro": { "acento": "#b4451f" }, "oscuro": { "acento": "#f0936b" } },
  "instrucciones": "Hablas con quien lleva una peluquería. Responde corto y sin hablar de código."
}
```

- `barra`: de 1 a 3 entradas, en orden; la primera es la de inicio. `vista`: `plugin` (tu pantalla), `chat`, `feed`,
  `directo` o `tareas`. `nombre` ≤ 14 letras. Lo que no pongas sigue en «Más»: un espacio ordena, no quita.
- `colores` (opcional): `acento`, `fondo` y `panel`, en `claro` y en `oscuro`. Si algo no se lee bien, se rechaza.
- `instrucciones` (opcional, ≤ 1500; piden `espacio.instrucciones`): cómo trata Claude a la persona en los chats que
  abra **dentro** del espacio. La persona las lee enteras antes de instalar y las puede quitar de un chat.
- No puedes tocar el botón de volver ni cambiar otras vistas o plugins. Ejemplo completo: «Mi Negocio».

## Aspecto
Usa los colores ya definidos: `--bg --panel --line --hover --text --muted --faint --accent
--accent-soft --on-accent --ok --urgent --s-prog --s-q`, y `--font`, `--mono`. Sirven en claro y en
oscuro. Bordes de 1 px `--line`, radio 6 (botones) o 12 (tarjetas), sin sombras. Se tiene que ver
bien en un móvil de 390 px. Escribe sin jerga técnica.

Pinta con `textContent`, no con `innerHTML`, todo lo que venga de las tareas o de lo guardado.

## Antes de darlo por hecho
1. `bandeja plugin comprobar <esta carpeta>` sin errores, avisos ni consejos.
2. Publicar lo decide la persona, desde «Plugins» → «Publicar» o `bandeja plugin publicar` en su
   terminal (tú no puedes confirmarlo). Es público salvo que elija privado.
