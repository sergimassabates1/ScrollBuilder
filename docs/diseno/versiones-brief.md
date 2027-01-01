# Volver atrás: brief de la pantalla (SB-691)

Para construir lo que falta de SB-644 sobre `GET /api/proyectos/<id>/versiones` (motor ya en producción).
**Imagen de cada estado:** `versiones-maqueta.html?e=<estado>` (CSS real de la app, datos inventados; es un boceto).

**Concepto:** el de SB-639 (volver atrás siempre a la vista, sin asustar; al volver, dice qué se ve y que lo de hoy
está guardado). La app ya tiene `DESIGN.md`: no hay otro bucle visual. Aquel dibujaba la web publicada; esto son los
archivos del proyecto, así que no hay foto de la web ni botón principal.

**Para quién:** quien no programa, en el móvil, justo después de que un cambio le haya salido mal. No sabe qué es git.
**Objetivo:** dejar el proyecto como estaba ayer. **Secundarios:** deshacerlo; copia en otra carpeta.
**En 5 segundos:** «puedo volver a ayer y no pierdo lo de hoy».
**Lo que la hace útil:** un toque, sin confirmar, porque siempre se puede deshacer.

## Dónde vive
Bloque **«Volver atrás»**, el primero de Ajustes › Por proyecto (`SBPP.bloque({id:"versiones", orden:10, guarda:false})`,
en un `web/ajustes-versiones.js`). Se llega también escribiendo «volver» en el buscador de «Más», que abre Ajustes con el
bloque a la vista. No es un destino de la barra ni una vista nueva. Desde el chat ya se puede (`bandeja versiones`).

**Espacio (medido sobre la maqueta a 390×844 y 375×667):** 303 px en lo normal y 351 px como mucho. Presupuesto:
**360 px**. «Identidad visual», que baja, sigue asomando en la primera pantalla de la sección.

## Qué se ve, de más a menos
1. Estado en una frase (`--letra-3`, 600) y una línea gris.
2. Un solo botón `.btn` de 44 px, a todo el ancho. No es `.pri`: no se empuja a volver.
3. El aviso, siempre que haya botón de volver.
4. Caja de dos filas: «Ver versiones · N ›» y «Copia en otra carpeta · No ›». El detalle va detrás.

## Qué estado se pinta (gana el primero que se cumple)
| # | `e=` | Si | Título | Línea gris | Botón |
|---|---|---|---|---|---|
| 1 | `cargando` | pidiendo | Cargando las versiones… | | ninguno |
| 2 | `sinred` | no llega | Tu ordenador no contesta | No sé cómo está el proyecto ahora. | Reintentar |
| 3 | `noadmite` | 404 `sin_versiones` | Aquí no se pueden guardar versiones | Este proyecto no tiene una carpeta propia, o a este equipo le falta un programa. | Que lo arregle Claude |
| 4 | `grande` | `problema` (E4) | Este proyecto es demasiado grande | No puedo guardar versiones solo. Lo que ya estaba guardado sigue ahí. | Que lo arregle Claude |
| 5 | `volviendo` | `POST volver` en curso | Volviendo a ayer… (o a hoy, o al 26 dic) | Primero guardo lo de hoy. Puede tardar un minuto. | «Volviendo…», apagado |
| 6 | `vacio` | `versiones` vacía | Todavía no hay versiones | Se guardan solas cuando Claude trabaja en el proyecto. | ninguno |
| 7 | `vuelto` · `vueltoviejo` · `vueltohoy` | `vuelta` (E2) | Estás viendo la versión de ayer / del 28 dic / de hoy a las 09:15 (la fecha es la de `vuelta.a`) | Lo de hoy está guardado. / Lo que tenías el 29 dic está guardado. / Lo que tenías antes está guardado. | Volver a la de hoy / Volver a la del 29 dic / Volver a como estaba antes |
| 8 | `soloHoy` | `ayer` nulo | Todavía no hay versión de ayer | Mañana podrás volver a como quede hoy. Las de hoy ya se pueden recuperar. | ninguno |
| 9 | `quieto` · `quietoviejo` | `ayer_igual` (E3) | Sin cambios desde ayer, 19:05 / desde el 26 dic | Ya está como ayer. / Ya está como entonces. Y en las dos: Para ir más atrás, mira las versiones. | ninguno |
| 10 | `normal` · `antigua` | lo demás | Tu proyecto, como está hoy | Último cambio: hoy, 18:40 | Volver a la versión de ayer / Volver a como estaba el 26 dic |

Título, línea y botón dicen «ayer» solo si esa fecha es de ayer en hora local; si no, la fecha. En la fila 7 manda la
primera opción que valga: si `vuelta.a` es de hoy, o del **mismo día que `deshacer`** (también al abrirlo días después),
el título lleva la hora («de hoy a las 09:15», «de ayer a las 09:15», «del 29 dic a las 09:15») y el botón dice «Volver a
como estaba antes»; si no, el botón dice «de hoy» solo si `deshacer` es de hoy, y si no su fecha. `volviendo` nombra
igual el destino.

**Después de volver** (mensaje `aj-aviso` bajo el botón, `role="status"`):
- Bien: cambia el estado. Al deshacer: «Listo: has recuperado lo de hoy.» (`recuperado`), o «lo del 29 dic» o «lo de antes», según el botón pulsado.
- `cambiados` y `borrados` a 0: «Ya estaba así: no se ha tocado nada.»
- `saltados`: «2 archivos no se han tocado: a, b» (`saltados`); con más de 3, los 3 primeros y «y N más».
- Claude trabajando (400): el texto del servidor, y el botón sigue (`ocupado`).
- Sin respuesta: «No sé si se hizo. Recarga para comprobarlo.»

## Cambios al construirlo (30-12)
- El nombre del proyecto va junto a «Volver atrás»: desde «Más» las pestañas quedan fuera de la vista.
- La línea de `normal` y `antigua` acaba en «Lo de hoy se guarda antes.» (los dos primeros jueces no veían qué pasaba con lo de hoy).
- Estado `cortada` (`vuelta.a` nulo, la vuelta no terminó): «La vuelta se quedó a medias» y «Volver a como estaba antes».
- Deshacer una `cortada` deja el estado normal: la foto queda como `deshecha` y no se ofrece volver a lo que quedó a medias.
- `ayer_igual` mira la carpeta, no la última versión; con `cambiado`, la primera de la lista también se puede recuperar.
- Volver no borra lo que la versión elegida ignoraba: sale en «no se han tocado».

## Textos fijos
- **Aviso:** «Vuelven textos, fotos y diseño. Lo apuntado en tu app y tus contraseñas se quedan como hoy. No tienes que hacer nada.»
- Si el proyecto tiene la web publicada (`/api/publicar/{id}` con `actual`), se añade: «Tu web publicada no cambia.»
  Así no se confunde con «Volver a la versión de ayer» de Publicar, que sí cambia la web.
- **Prohibido en pantalla:** git, GitHub, commit, rama, repositorio, foto, fichero, dependencias, `.bundle`.

## Hojas (la lateral de 460 px; en el móvil, desde abajo)
- **Versiones** (`versiones`): filas «Hoy, 16:02 · Volver a esta»; la primera dice «Ahora». Debajo de la fecha:
  `turno` «Cambios de Claude», `antes` «Antes de que Claude empezara», `antes-de-volver` «Antes de volver atrás»,
  `vuelta:` «Volviste atrás»; la más antigua, si hay menos de 50, «Primera versión». Al pie, el aviso y «Tampoco se
  guardan los archivos de más de 10 MB.»
- **Copia** (`copia` → `carpeta` → `copiasi` → `copiapuesta` / `copiamal`): explica para qué, «Elegir carpeta» (la lista
  de carpetas de «Proyecto nuevo», `POST /api/bienvenida/carpetas`, sin escribir rutas) y **su sí**: «Sí, copiar ahí» /
  «Cancelar», diciendo que la copia lleva lo escrito dentro de los archivos y que, si la carpeta se sincroniza, sale del
  equipo. Solo ese botón manda `confirmado: true`. Puesta: carpeta, «Copiada hoy, 18:40», «Para recuperar el proyecto
  desde la copia, pídeselo a Claude.», «Dejar de copiar» y «Lo ya copiado no se borra.»

## Lo que el motor no da todavía (se hace con la pantalla)
| | Cambio en `versiones.py` / `versiones_web.py` | Por qué |
|---|---|---|
| E1 | `ayer` devuelve `{id, fecha}` | La lista corta en 50: con muchos cambios en un día, la fecha de ayer no viene |
| E2 | `vuelta`: nulo si la última no es `vuelta:X`. Si lo es, `deshacer` = la `antes-de-volver` **más antigua** de la tanda final de `vuelta:` y `antes-de-volver` seguidas (se recorre hacia atrás hasta la primera `turno` o `antes`, sin el tope de 50). Nulo si su contenido es igual al de la última; si no, `{a: {id, fecha de X}, deshacer: {id, fecha}}`. La web no usa `hoy`; deshacer es `volver {a: deshacer.id}` | **Medido:** `hoy` nunca vuelve a nulo y tras «volver a hoy» apunta a **ayer**. Coger «la anterior a la última» falla al volver dos veces seguidas (ayer y luego el 26) |
| E3 | `ayer_igual`: la versión de ayer y la última tienen el mismo contenido | Sin esto el botón se pulsa y no pasa nada |
| E4 | `problema`: el mensaje de `SinVersiones` de la última vez que no se pudo guardar | Un proyecto demasiado grande se vería como «Todavía no hay versiones», que es falso |
| E5 | `aviso()` con el texto de arriba (y su traducción) | Dice «ficheros» y «dependencias» |

## Piezas del DESIGN.md
`.pp-bloque` y `.pp-bcab`, `.btn`, caja de 1 px y radio 16 con filas de 44 px, `.aj-aviso`, `.loading.local`, la hoja
lateral del «Registro por grupos». Sin tokens ni componentes nuevos. Movimiento: el del bloque (240 ms), nada más.

## Qué no se hace
Confirmar antes de volver; lista de versiones a la vista; contar qué cambió en cada versión (el motor no lo sabe);
recuperar desde la copia con un botón (fuera de este corte); un segundo acento; `.pri` en este bloque.

## Cómo sabremos que funciona (antes de cerrar SB-644)
1. **Juez Opus ciego sin perfil técnico**, con `normal` a 390: «Ayer tu proyecto iba bien y hoy no. ¿Qué haces y qué
   pasa con lo de hoy?». Dos jueces; pasa si **los dos** dicen que pulsan «Volver a la versión de ayer» y que lo de hoy
   no se pierde o se puede recuperar. Si no dicen lo segundo, la línea gris de `normal` añade «Lo de hoy se guarda antes».
2. Otros dos, con `vuelto`: «¿Cómo dejas todo como hoy?». Los dos nombran «Volver a la de hoy».
3. En producción, proyecto de prueba sin git: volver a ayer, a hoy, a ayer otra vez y a hoy, y el título y el botón
   dicen la verdad en cada paso. Además: volver a ayer y, desde la lista, a una más antigua (deshacer lleva a hoy, no a
   ayer), y volver a una de hoy y abrirlo al día siguiente (no puede ofrecer
   «Volver a la de ayer»).
4. Cada estado a 390×844 y 375×667: bloque ≤ 360 px, sin desplazamiento horizontal y toques de 44 px.
