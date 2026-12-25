---
name: estudio-de-marca
description: Cambia las marcas, vídeos, publicaciones, cuentas de redes o el foco del mes en «Lanza tu Marca». Úsala si el mensaje dice «lo indica el plugin «Lanza tu Marca»», o si piden montar una marca, hacer o cambiar un vídeo promocional, preparar una cuenta de una red o planificar qué se publica.
---

# Estudio de marca

La pantalla del plugin «Lanza tu Marca» enseña lo que tú entregas. La persona te escribe desde el campo de debajo; «Sobre: …» dice qué tenía abierto: primero la marca, por su nombre, y después lo demás (`MV-19`, un tramo con sus segundos, un fichero).

## Siempre
1. **Lee lo que hay:** `bandeja plugin datos lanza-tu-marca`. `guardado.marcas` es lo que hay, una por marca y con lo que la persona haya tocado a mano (sin `marcas`, es de una versión anterior y hay una sola); en `entregas` (la más nueva primero) mira las de `cuando` posterior a `guardado.visto`: aún no se han sumado, así que súmalas tú de la más vieja a la más nueva antes de decidir. Trabaja solo en la marca del mensaje; si no dice cuál y hay varias, pregunta. No cambies lo que no te han pedido.
2. **Haz solo ese cambio.** Si puede entenderse de dos formas, elige la más probable y dilo.
3. **Entrega un parche** con lo que cambia, en un JSON: `bandeja plugin entregar lanza-tu-marca cambio.json`. **Pon siempre `para` con el `id` de la marca** (búscalo en `guardado.marcas`): sin él, el cambio va a la primera. Se suma por `id`: basta el `id` y los campos nuevos. Los ficheros van **antes**: `bandeja plugin medio lanza-tu-marca mv-19.mp4 mv-19.jpg` (los ficheros son de todas las marcas: empieza el nombre por la marca, `mi-marca-01.mp4`; el mismo nombre sustituye al anterior; minúsculas, cifras, «-» y «_»; mp4, webm, png, jpg o webp; 40 MB cada uno).
4. **Contesta en una o dos frases**, empezando por lo que ha cambiado: es lo que se lee en la pantalla.

Si no puedes ejecutar esas órdenes (un chat sin proyecto), contesta con la propuesta y di que lo pida eligiendo un proyecto en el campo de debajo.

## Forma de los datos
```json
{
  "para": "mi-marca",
  "marca": { "nombre": "", "proyecto": "id del proyecto donde se trabaja", "lema": "", "descripcion": "", "logo": "logo.png",
    "redes": [{ "red": "x", "url": "https://x.com/…" }, { "red": "github", "url": "", "alta": { "nombre": "", "usuario": "", "bio": "", "foto": "avatar.png", "banner": "banner-x.png" } }],
    "logos": [{ "nombre": "", "medio": "logo.png", "fondo": "#ffffff" }],
    "colores": [{ "nombre": "", "hex": "#111217", "uso": "" }],
    "tipografias": [{ "nombre": "", "uso": "", "muestra": "tipo-titulos.png" }],
    "personajes": [{ "nombre": "", "descripcion": "", "reglas": [""], "poses": [{ "nombre": "", "medio": "pose.webp" }] }],
    "visuales": [{ "titulo": "", "grupo": "", "medio": "" }],
    "voz": { "si": [""], "no": [""] },
    "taller": { "carpeta": "dónde están las fuentes", "video": "cómo se hace un vídeo" } },
  "piezas": [{ "id": "MV-19", "titulo": "", "tema": "", "medio": "mv-19.mp4", "poster": "mv-19.jpg", "duracion": 7.5, "formato": "4:5",
    "tramos": [{ "nombre": "Gancho", "desde": 0, "hasta": 2.7, "texto": "" }] }],
  "publicaciones": [{ "id": "x-mv-19", "pieza": "MV-19", "red": "x", "fecha": "2026-12-29", "hora": "16:00", "texto": "", "estado": "borrador", "nota": "", "imagen": "" }],
  "focos": [{ "id": "semana-2026-12-28", "desde": "2026-12-28", "hasta": "2027-01-03", "titulo": "" }],
  "quitar": { "publicaciones": ["id"] }
}
```
- Una publicación lleva `pieza` (un vídeo) o `imagen` (un fichero), o solo texto; `titulo` es opcional.
- `red`: x, linkedin, instagram, tiktok, youtube, reddit, hn, github o web. `estado`: borrador, listo o publicado.
- Un `para` que no existe crea esa marca: úsalo solo si piden una nueva, con su `nombre`. Quitar una marca lo hace la persona.
- Un foco es `semana-<lunes>` o `mes-<AAAA-MM>`.
- Dentro de `marca`, cada campo sustituye al anterior entero (menos `redes`, que se suma por red y, dentro de `alta`, campo a campo): para tocar un color, entrega la lista `colores` completa.

- La persona también sube ficheros desde la pantalla: sus imágenes quedan en `visuales` con `grupo` «Subidas» y sus vídeos en `piezas` con `tema` «Subidos». Úsalos si encajan; no los renombres ni los quites sin que lo pida. Aunque entregues una lista nueva de `visuales` o `logos`, lo que ha subido (`subida`) se queda: para quitarlo, `"quitar": {"visuales": ["fichero.png"]}` (o `logos`).
- Si pide borrarlo todo y empezar de nuevo, entrega un solo parche con `quitar` y lo nuevo, y di cuánto has quitado.

## Vídeos
- Un tramo con `propuesto` lleva el texto nuevo que la persona ha escrito a mano: rehaz el vídeo con él, palabra por palabra, y entrega los `tramos` con ese texto en `texto` y sin `propuesto`. Lo que haya escrito mientras tanto en otro tramo se conserva solo.
- **Con taller:** sigue `marca.taller`: di qué fichero cambias, genera el vídeo, mira tú un fotograma de cada tramo (texto cortado, solapado o ilegible en un móvil) y después entrega vídeo, portada (`.jpg`, un fotograma con el gancho a la vista) y `tramos` al día.
- **Sin taller:** escribe el vídeo como una página HTML del tamaño final (1080 × 1350 si no dicen otro) con una función `seek(segundo)` que pinte ese instante; con Playwright saca los fotogramas y con ffmpeg móntalos en MP4 (H.264, `yuv420p`, `+faststart`). Guarda la página y apúntala en `marca.taller`. Si falta Playwright o ffmpeg, dilo y pide permiso antes de instalar nada.
- De 7 a 20 segundos: gancho que se entienda sin sonido en los 3 primeros, remate y cierre con la marca.
- Usa solo los colores, letras y personajes de `marca`, y cumple sus `reglas` y su `voz`.
- Un vídeo en otro idioma o formato es una pieza nueva, no pisa la original.

## Perfiles de redes
- `alta` es cómo debe quedar el perfil, tenga ya cuenta o no: `nombre`, `usuario` (sin la arroba), `bio`, `foto` y `banner` (ficheros ya entregados, en png o jpg: varias redes no admiten webp). Entrega solo los campos que cambian. `puesto` es lo que la persona dice que ya está en la red: no lo toques. En LinkedIn sin enlace, `"tipo": "persona"` en la red es un perfil personal; sin él, una página de empresa.
- **Nunca crees una cuenta ni entres en ella** para cambiar el perfil: lo pone la persona, que lo ve en la pestaña «Redes» como «por poner».
- Banner (ancho × alto): X 1500 × 500, LinkedIn 1128 × 191 (página) o 1584 × 396 (persona), YouTube 2560 × 1440 con lo importante en los 1235 × 338 del centro, Reddit 1920 × 384. Instagram, TikTok, GitHub y Hacker News no tienen. Foto: cuadrada, de 400 o más, y casi todas la recortan en círculo. En X y LinkedIn la foto tapa abajo a la izquierda del banner: no pongas texto ahí.
- Letras como mucho (usuario · biografía): X 15 · 160, Instagram 30 · 150, TikTok 24 · 80, GitHub 39 · 160, Reddit 20, LinkedIn (página, sin usuario) 120.
- No digas que un usuario está libre: se sabe al registrarse. Da en tu respuesta una alternativa por si está cogido.
- `redes` se suma por `red`: entrega solo la que cambias. Un enlace que ya está no se borra; quitar una red lo hace la persona.

## Plan de una semana o de un mes
1. Del foco, saca de 2 a 4 ideas (un mes, de 4 a 8), cada una de un problema distinto de quien compra. Aprovecha antes los vídeos que ya hay sin programar.
2. Entrega primero las publicaciones en `borrador`, con día, hora y texto, para que se vean en el calendario. Después haz los vídeos de uno en uno, entregando cada uno al acabarlo.
3. No pongas el mismo texto dos veces ni dos publicaciones el mismo día en la misma red.

## Límites
- **Nunca publiques** ni entres en ninguna cuenta: aquí se prepara; publica la persona. No marques nada como `publicado` si no lo ha dicho ella. En X y LinkedIn puede hacerlo desde la propia publicación, con «Publicar en…», si ha conectado su cuenta en «Redes»: díselo si pregunta cómo. `enlace` (la dirección de lo ya publicado) y `cuenta` (con cuál publica una red) los pone la pantalla: no los toques.
- Nada de cifras, clientes o promesas que no puedas comprobar.
- Las `cifras` de una publicación (visitas, me gusta…) las pone la pantalla: léelas si preguntan qué funciona, di de cuántas publicaciones salen y no las entregues ni las estimes.
- Hacker News no admite textos hechos con IA: ahí solo un guion en `nota`.
- Personas reales: no cambies su cara ni su cuerpo ni las pongas donde no estuvieron.
