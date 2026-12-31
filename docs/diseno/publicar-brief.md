# Publicar: brief de la pantalla (SB-692)

Para construir la pantalla de SB-642 sobre `publicar_ext.py`. **Imagen de cada estado:** `publicar-maqueta.html?e=<estado>`
(CSS real de la app, datos inventados; es un boceto, no la app).

**Primera versión (SB-642, 30-12):** solo carpetas **ya listas**; la app no construye ni ejecuta nada del proyecto. Por eso no
existen `construir`, `programas`, los estados `revisarsin`, `cambioprog` y `construida`, ni la hoja «Programas». Tampoco están la
captura de la web (E4) ni la fila «Subir cambios solo» (llega con SB-677). Lo demás, como sigue.

**Concepto:** el de SB-639 (móvil y ordenador), aceptado con su entrega en la noche del 28 al 29-12. La app ya tiene
`DESIGN.md`, así que no hay otro bucle visual ni pregunta nueva. Intención: manda la web, el estado se lee antes que nada,
un botón principal y volver atrás a la vista.

**Para quién:** quien no programa, en el móvil. Llega desde la carta del Feed o desde «Más».
**Objetivo:** publicar su web. **Secundarios:** volver a la anterior; saber qué sale y a dónde.
**En 5 segundos:** «mi web está publicada (o falta mi sí)». Siente que puede deshacerlo.
**Lo que la hace útil:** se mira una vez y después es un toque.

## Dónde vive
Vista `publicar` de la extensión (`Vista("publicar", "Publicar", …, demanda="publicar")`), en «Más». No es un destino nuevo
de la barra. Con un proyecto con receta se abre directa; con varios, `lista`; sin ninguno, `sin` del proyecto elegido.
En el ordenador, columna de 640 px; «Detalle» y «Programas» como hoja lateral de 460 px.

## Qué estado se pinta
Sobre `GET /api/publicar/{id}`. **Se mira de arriba abajo y gana el primero que se cumple.** «En la calle» = hay `actual`.

| # | `e=` | Si | Título | Botón principal | Además |
|---|---|---|---|---|---|
| 1 | `sinred` | la petición no llega | Tu ordenador no contesta | Reintentar | no se pinta nada de antes como actual |
| 2 | `sin` | `receta` nula | Sin preparar | Que la prepare Claude | |
| 3 | `publicando` | `fase` no nula (E1), o `POST` en curso o `a_la_vez` | Publicando… | ninguno | pasos |
| 4 | `bloqueo` | `vista.bloqueos`, o `vista` nula | No se puede publicar | Que lo arregle Claude | los motivos; Ver detalle |
| 5 | `nada` | `vista.ficheros` = 0 y la receta no lleva `construir` | No hay nada que publicar | Que lo arregle Claude | nombra la carpeta |
| 6 | `clave` | `cloudflare` y `clave` nula | Conecta tu Cloudflare | Conectar (`PUT clave`) | 3 pasos y campo oculto |
| 7 | `cambio` · `cambioprog` · `cambiodestino` · `construida` | `aprobada` falsa y `cambio` no nulo (E5) | Míralo otra vez | Aprobar y publicar | qué cambió, dicho y marcado (abajo) |
| 8 | `revisar` · `revisarsin` · `muchos` · `otravez` | `aprobada` falsa (sin `cambio`: nunca se aprobó o se retiró) | Antes de publicar | Aprobar y publicar | Ahora no |
| 9 | `dudoso` | en la calle y `publicada` falsa | Sin comprobar | Publicar otra vez | `fallo` si lo hay; Volver |
| 10 | `nosalio` | `publicada` y `fallo` | No ha salido | Probar otra vez | Abrir mi web; Que lo arregle Claude |
| 11 | `vuelta` | `publicada` y `actual` no es la última de `versiones` | Publicado | Abrir mi web | Volver a la de hoy · Publicar los cambios |
| 12 | `publicado` | `publicada` | Publicado | Abrir mi web | Publicar los cambios · Volver a la versión de ayer · Ver detalle |
| 13 | `fallo` | `fallo` | No se ha publicado | Probar otra vez | Que lo arregle Claude; con Cloudflare, Cambiar la clave |
| 14 | `listo` | lo demás | Listo para publicar | Publicar | Ver detalle |

**Qué pasa con la web que ya está en la calle** cuando ganan 4, 5, 6 o 7: esas pantallas no la tapan. El subtítulo dice su
estado real («Tu web sigue como estaba», o «Lo último que envié está sin comprobar» si `publicada` es falsa) y «Ahora no»
se cambia por la fila «Abrir mi web ↗ · Ver detalle» (en el detalle está «Volver», si `puedeVolver`).

**Qué cambió (fila 7).** El subtítulo sale de `cambio.que`; si la web está en la calle, se le añade «Tu web sigue como estaba.»

| `cambio.que` | Subtítulo | Qué se marca | `e=` |
|---|---|---|---|
| `destino` | Ahora saldría a otro sitio. | «A dónde», con «(nuevo)» | `cambiodestino` |
| `carpeta` | Ahora sale otra carpeta. | «Qué sale», con «(nueva)» | |
| `programas` | Ha cambiado cómo se construye. | «La construye · 1 cambiado»; en la hoja, «cambiado» o «nuevo» | `cambioprog` |
| `tipos` | Hay un tipo de fichero nuevo: {tipos}. | el tipo, con «(nuevo)» | `cambio` |
| `hallazgos` | Hay datos nuevos que parecen personales. | la fila del dato, con «nuevo» | |
| `construida` | Ya está construida. Esto es lo que saldrá. | nada: es la primera vez | `construida` |
| dos o más | Han cambiado varias cosas. | todo lo anterior que toque | |

**Retirar la aprobación** no es un cambio: `cambio` es nulo y sale la fila 8. Con la web en la calle (`otravez`) el
subtítulo es «Tu web sigue como estaba. Apruébala para publicar otra vez.» y, sin `puedeVolver`, el detalle no ofrece
«Volver a esta» y dice «Para volver atrás, aprueba primero.» (`detallesin`).

**`fallo`:** es la última operación que no salió, también un «Volver». Se enseña entero en una frase y lo quita el motor con
la siguiente vez que sale bien, al aprobar o al preparar. No se cierra a mano ni se esconde al recargar. La web no
distingue códigos al recargar: por eso `nosalio` y `fallo` ofrecen siempre «Probar otra vez» y «Que lo arregle Claude».
El 409 de un `POST` se resuelve pidiendo `GET` y aplicando la tabla.

**Carpeta vacía o que falta** (409 `carpeta`): sin `construir`, fila 5. Con `construir`, tras intentarlo queda `fallo`
(«No existe la carpeta «public».») y sale la fila 10 o 13.

## Reglas
- **A dónde** (`receta.destino`): arriba la `url` sin `https://`; debajo, `cloudflare` «Tu cuenta de Cloudflare»,
  `carpeta` «Una carpeta de este equipo» y la `ruta`, `servidor` «Tu servidor» y `servidor`.
- **Antes de aprobar:** destino, carpeta, ficheros, peso, `vista.tipos`, número de `programas` (con «Ver ›», hoja
  `programas`) y los `vista.hallazgos`. Hasta 3, a la vista. Con más (`muchos`), el principal es «Ver los N datos» y
  «Aprobar y publicar» solo sale en la pantalla que los lista (`datos`).
- **Sin construir todavía** (`revisarsin`: `construir` y `vista.ficheros` = 0): no hay contenido que enseñar y el motor no
  ejecuta nada sin aprobar. Se dice así; al publicar construye, para ante lo que encuentre y sale `cambio` con lo real.
  Son dos toques la primera vez, a propósito. No decir «14 ficheros» ni «0 ficheros».
- **Aprobar y publicar:** `aprobar` con la `firma` enseñada y después `publicar`. Un toque.
- **Límite:** la frase `limite` de la API, tal cual, encima de «Aprobar y publicar» y al pie del detalle.
- **Direcciones:** «Abrir mi web» usa la `url` del destino de la versión `actual`, no la de la receta.
- **Fechas:** `versiones[].at` viene en UTC (`20261230T174000`); en hora local: «hoy», «ayer» o «26 dic». El botón dice
  «Volver a la versión de ayer» solo si es de ayer; si no, «Volver a la del 26 dic». Sin `puedeVolver` no se pinta, ni
  en la pantalla ni en las versiones del detalle (E2).
- **Clave:** `type="password"`, `autocomplete="off"`, sin guardarla en el navegador; después solo la máscara. Enlace a
  `https://dash.cloudflare.com/profile/api-tokens`; permiso «Cuenta · Cloudflare Pages · Editar». «Cambiar» abre `clave`.
- **«Que la prepare / lo arregle Claude»:** conversación nueva del proyecto con el texto escrito, que envía la persona:
  «Prepara la publicación de mi web con publicar_web.» o «La publicación de mi web no sale: {motivo}. Arréglalo.»
- **Aviso en el Feed** (`feed`, E3): post normal de `piezas.js`, «¿Publico tu web?», «Revisar y publicar» / «Ahora no».
- **Lista** (`lista`, E6): nombre y estado con punto y palabra: Publicada, Falta tu sí, No ha salido, Sin comprobar.
- **«Fusiona sola»:** esta pantalla **no lleva interruptor**. La regla salió de SB-642 y la lleva la cola (SB-677, PR 207,
  sin fusionar): Ajustes › Por proyecto, apagada de serie. En el detalle, fila «Subir cambios solo · Apagado · Ajustes ›»
  con su valor de `GET /api/cola/{id}`; si da 404, la fila no sale. El bloque de la cola se titula hoy «Publicar lo
  aprobado» y se confunde con esta pantalla: renombrarlo a «Subir cambios solo».

## Web privada (SB-870)
**Revisión del 30-12: iterar. Los 8 cambios de `publicar-privada-revision.md` están aplicados** (SB-870-PULIDO).
**2.ª revisión (31-12): los 5 retoques están aplicados.** La sección se llama «Tus webs»; «‹ Todas» y «Añadir otra web».

Destino `privada`: no sale del equipo; se abre en `/w/<proyecto>/` de su Scroll Builder, solo con su sesión. No pide el sí
previo (solo la ve ella): los estados son `sin`, `listo`, `publicando`, `publicado`, `vuelta`, `fallo` y `bloqueo`.
En ellos no se dice «publicar»: «Tu web privada», «Crear mi enlace», «Preparando tu web…», «Poner los cambios».
- «A dónde» pasa a ser «Enlace»: `/w/<proyecto>/` con la dirección desde la que se mira; desde este equipo, con la de
  fuera si la hay y, si no, «Solo en este ordenador». «Copiar» va en la misma fila cuando el enlace ya abre.
- En lugar de `limite`: «Con tu ordenador apagado no se abre.»
- `publicado`: subtítulo «● Solo para ti · Hoy, 00:33», «Abrir mi web», «Poner los cambios». Sin «Retirar la aprobación».
- «Qué lleva» sin la carpeta (va en el detalle). Si dos versiones dicen la misma hora: «Volver a la anterior» y, en el
  detalle, con segundos.
- El marco (`privada.js`): sin sesión, entrar vuelve a la página pedida (`/?volver=`, solo rutas `/w/`); sin conexión,
  «Reintentar»; la página que falta o pesa demasiado, con salida; instalada como app, barra «‹ Scroll Builder».
- «Hacer pública» no se enseña: aún no hay dónde.
- Un enlace de fuera dentro de la web no se abre solo: el marco enseña la dirección con «Abrir» y «Cancelar».

## Piezas del DESIGN.md
`.btn.pri` (uno por estado) y `.btn`, de 44 px de alto; caja de 1 px y radio 16 con filas de 44 px; título `--letra-5`;
punto de estado `--ok`, `--s-prog` o `--urgent`, siempre con su palabra; `.loading.local` si la carga se nota; la hoja
lateral del «Registro por grupos». Sin tokens ni componentes nuevos. Movimiento: transiciones de 150-240 ms.

## Lo que el motor no da todavía (se hace con la pantalla, en SB-642)
| | Cambio en `publicar.py` | Por qué |
|---|---|---|
| E1 | `estado` devuelve `fase`: `construyendo` (solo con `construir`), `copia`, `subiendo`, `comprobando` o nulo (nulo si nadie tiene el candado). En ese orden. La web consulta cada 2 s | Hoy `publicar` es una sola petición muda de hasta varios minutos |
| E2 | `POST volver {version?}`: cualquiera guardada del mismo destino. `puedeVolver` (arriba y en cada versión) solo si `volver` no daría 409: hay aprobación y su destino es el de la receta y el de la versión. Con test | Tras volver, `actual.antes` apunta aún más atrás: no se recupera la de hoy. **Medido:** tras «Retirar», `puedeVolver: true` y `volver` da 409 `aprobar` |
| E3 | Carta en el Feed al quedar una receta sin aprobar (una por firma); se quita al aprobar | Sin ella nadie se entera de que falta su sí |
| E4 | Opcional: captura de la web al comprobarla, si hay Chrome. Sin captura, la tarjeta de la web no sale | El concepto enseña la web y la CSP no deja incrustarla |
| E5 | En `estado`: `aprobada` falsa también si `vista` trae un tipo o un hallazgo que no está en lo aprobado, y `cambio`: nulo si no hay aprobación o nada cambió; si no, `{que: [...], tipos, hallazgos, programas}` (lo nuevo o cambiado). Para saber `que`, `aprobar` guarda además `carpeta`, `construir` y la huella de cada programa. `construida` en vez de `tipos` si lo aprobado no tenía ningún fichero. Con test de cada caso | **Medido:** tras el 409 por un `.pdf` nuevo, `GET` da `aprobada: true`; con un programa cambiado, `aprobada: false`, `fallo` nulo y ningún motivo |
| E6 | `GET /api/publicar`: `id`, `nombre` y estado corto de los proyectos con receta, sin revisar carpetas | `lista` no puede calcular huellas de todos los proyectos |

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
3. Con un destino de prueba, en el móvil: aprobar, publicar dos veces, volver, recuperar la de hoy, añadir un PDF
   (sale `cambio` y sigue tras recargar), cambiar un programa (sale `cambioprog`), retirar la aprobación (sale `otravez`, sin «Volver») y romper el destino (sale `nosalio` y sigue tras recargar).
4. Cada estado a 390×844 y 375×667: `scrollHeight <= innerHeight`, salvo `datos`, el detalle y `lista` con muchos.
