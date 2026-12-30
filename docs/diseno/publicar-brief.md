# Publicar: brief de la pantalla (SB-692)

Para construir la pantalla de SB-642 sobre `publicar_ext.py`. **Imagen de cada estado:** `publicar-maqueta.html?e=<estado>`
(CSS real de la app, datos inventados; es un boceto, no la app). Medido a 390×844 y 375×667: los once estados caben sin
desplazar.

**Concepto:** el de SB-639 (móvil y ordenador), que iba en la entrega que se aceptó el 28-12. La app ya tiene `DESIGN.md`,
así que no hay otro bucle visual ni pregunta nueva. Intención: manda la web, el estado se lee antes que nada, un botón
principal y volver atrás a la vista.

**Para quién:** quien no programa, en el móvil. Llega desde la carta del Feed o desde «Más».
**Objetivo:** publicar su web. **Secundarios:** volver a la anterior; saber qué sale y a dónde.
**En 5 segundos:** «mi web está publicada (o falta mi sí)». Siente que puede deshacerlo.
**Lo que la hace útil:** se mira una vez y después es un toque.

## Dónde vive
Una vista `publicar` de la extensión (`Vista("publicar", "Publicar", …, demanda="publicar")`), en «Más». No es un destino
nuevo de la barra. Con un proyecto preparado se abre directa; con varios, primero una fila por proyecto (nombre y estado).
En el ordenador, columna de 640 px y «Detalle» como hoja lateral de 460 px.

## Estados
| `e=` | Cuándo (`GET /api/publicar/{id}`) | Título | Botón principal | Además |
|---|---|---|---|---|
| `feed` | receta nueva o cambiada, sin aprobar | ¿Publico tu web? | Revisar y publicar | Ahora no |
| `sin` | `receta` nula | Sin preparar | Que la prepare Claude (abre el chat) | |
| `clave` | destino `cloudflare` y `clave` nula | Conecta tu Cloudflare | Conectar (`PUT clave`) | 3 pasos y campo oculto |
| `revisar` | `aprobada` falsa, sin versiones | Antes de publicar | Aprobar y publicar | Ahora no |
| `cambio` | `aprobada` falsa con versiones, o 409 `cambio` / `aprobar` | Míralo otra vez | Aprobar y publicar | el `detalle` del error |
| `bloqueo` | `vista.bloqueos` o 409 `bloqueo` | No se puede publicar | Que lo arregle Claude | sin botón de publicar |
| `publicando` | `fase` no nula | Publicando… | ninguno | pasos |
| `publicado` | `publicada` | Publicado | Abrir mi web | Publicar los cambios · Volver a la versión de ayer · Ver detalle |
| `vuelta` | `actual` no es la última de `versiones` | Publicado | Abrir mi web | Volver a la de hoy · Publicar los cambios |
| `dudoso` | `actual` y no `publicada`, sin `fase` | Sin comprobar | Publicar otra vez | Volver a la anterior |
| `detalle` | «Ver detalle» | Detalle | | destino, carpeta, programas, clave, versiones |

- **Otros casos:** aprobada sin versiones → «Listo para publicar», botón «Publicar». 409 `construir` o `destino` → «No se ha
  publicado», el `detalle` en una frase y «Probar otra vez» (con `destino` en Cloudflare, también «Cambiar la clave»).
  `a_la_vez` → `publicando`. `sin_anterior` → no se pinta «Volver». Sin conexión → «Tu ordenador no contesta» y «Reintentar».
- **Fechas:** `versiones[].at` viene en UTC (`20261230T174000`); se enseña en hora local como «Hoy», «Ayer» o «26 dic».
  El botón dice «Volver a la versión de ayer» solo si es de ayer; si no, «Volver a la del 26 dic».
- **Aprobar y publicar** llama a `aprobar` con la `firma` que se enseñó y después a `publicar`. Un solo toque.
- **Qué se ve antes de aprobar:** destino, carpeta, ficheros, peso, `vista.tipos`, número de `programas` (con «Ver ›» para
  la lista) y **todos** los `vista.hallazgos` (con más de 3, «Ver los N», desplegados antes de poder aprobar).
- **Límite:** la frase `limite` de la API, tal cual, encima del botón de aprobar y al pie del detalle.
- **Clave:** `type="password"`, `autocomplete="off"`, no se guarda en el navegador; después solo se ve la máscara. Enlace a
  `https://dash.cloudflare.com/profile/api-tokens`; permiso «Cuenta · Cloudflare Pages · Editar».
- **«Fusiona sola»:** esta pantalla **no lleva interruptor**. La regla salió de SB-642 y la lleva la cola (SB-677, PR 207):
  Ajustes › Por proyecto, apagada de serie. En el detalle, una fila «Subir cambios solo · Apagado · Ajustes ›» que lleva
  allí, con su valor real de `GET /api/cola/{id}`; si da 404 o no está la cola, la fila no sale. El bloque de la cola se
  titula hoy «Publicar lo aprobado» y se confunde con esta pantalla: renombrarlo a «Subir cambios solo».

## Piezas del DESIGN.md
`.btn.pri` (uno por estado) y `.btn`, de 44 px de alto; caja de 1 px y radio 16 con filas de 44 px; título `--letra-5`;
punto de estado `--ok`, `--s-prog` o `--urgent`, siempre con su palabra; `.loading.local` si la carga se nota; la hoja
lateral del «Registro por grupos». La carta del Feed es el post de siempre (piezas de `piezas.js`), no la caja del boceto.
Sin tokens ni componentes nuevos. Movimiento: transiciones de 150-240 ms.

## Lo que el motor no da todavía (se hace con la pantalla, en SB-642)
| | Cambio | Por qué |
|---|---|---|
| E1 | `estado` devuelve `fase`: `copia`, `construyendo`, `subiendo`, `comprobando` o nulo (nulo si nadie tiene el candado). La web consulta cada 2 s | Hoy `publicar` es una sola petición muda de hasta varios minutos |
| E2 | `POST volver {version?}`: cualquiera guardada del mismo destino | Tras volver, `actual.antes` apunta aún más atrás: no hay forma de recuperar la de hoy |
| E3 | Carta en el Feed al quedar una receta sin aprobar (una por firma); se quita al aprobar | Sin ella, nadie se entera de que falta su sí |
| E4 | Opcional: captura de la web al comprobarla, si hay Chrome en el equipo | El concepto enseña la web. La CSP (`frame-src 'self'`) no deja incrustarla. Sin captura, la tarjeta no sale y la dirección va en grande |

Antes de activar la extensión, además, los huecos 1-3 de la revisión de SB-642.

## Qué no se hace
Palabras técnicas (rama, commit, deploy, token) fuera de Avanzado; barra de porcentaje; confeti; prometer un tiempo sin
medirlo; decir «Publicado» sin comprobarlo; un segundo acento. Fuera: conectar Cloudflare por primera vez, el alojamiento
propio y sus pantallas (SB-686), apps con servidor.

## Cómo sabremos que funciona
1. Dos jueces Opus ciegos, uno con `publicado` a 390 y otro a 1280: «¿Qué es esto y qué harías?». Pasa si **los dos** dicen
   que la web está publicada y nombran abrirla, publicar o volver.
2. Otros dos, con `revisar`: «¿Qué va a pasar si pulsas el botón?». Pasan si los dos dicen que la web sale a internet y
   nombran la dirección.
3. Con un destino de prueba, en el móvil: aprobar, publicar dos veces, volver y recuperar la de hoy.
4. Cada estado a 390×844 y 375×667: `scrollHeight <= innerHeight`, salvo el detalle y `revisar` con más de 3 hallazgos.
