# «Enviar cuando se renueve»: concepto y brief (SB-694, para SB-80)

**Imagen:** `aviso-limite-maqueta.html` (sin `?e`, la lámina entera; `?e=<estado>`, cada uno). Es un boceto con el CSS real
de la app y datos inventados. Medido: los siete estados caben sin desplazar a 390×844 y 375×667.
No hay bucle visual: la app ya tiene `DESIGN.md` y no cambia el estilo.

**Intención:** un límite no es un fallo, es una espera con hora. Manda la hora; hay un toque para no tener que volver y
siempre se ve qué va a pasar.

**Para quién:** quien no programa, en el móvil, que acaba de encargar algo y lee un error.
**Objetivo:** pulsar «Enviar cuando se renueve». **Secundarios:** anularlo; seguir ya con otro modelo.
**En 5 segundos:** «se me acabó el uso, vuelve a las 15:45». Siente que no ha perdido nada.

## Estados del chat
Una caja dentro del hilo (1 px, radio 16, punto `--s-prog`), en el pie del turno que chocó. Sustituye a «Falló», al texto
del error, a «Reintentar» / «Seguir con…», a «Reanudar» y al aviso de «tarea en segundo plano cortada».

| `e=` | Cuándo | Título | Frase | Botón |
|---|---|---|---|---|
| `hora` | `limite.sePuedeEsperar` | Se acabó tu uso de Claude por ahora (semanal: «…de esta semana») | Se renueva {cuándo}. Tu mensaje no se ha perdido. | **Enviar cuando se renueve ({corto})** |
| `programado` | `session.alRenovar.run` es este run | Se enviará solo {cuándo} | Puedes cerrar la app. Si apagas el ordenador, saldrá al encenderlo. | Anular envío (vuelve a `hora`) |
| `enviado` | el turno ya tiene otro detrás | la caja se queda en una línea gris «Límite de uso · hora» | | |
| `gasto` | límite de gasto (ver E1) | Has llegado a tu límite de gasto | Esperar no lo arregla. El límite se cambia en tu cuenta de Claude. | ninguno |
| `modelo` | `limite.tipo` de Opus o Sonnet | Se acabó {modelo} por esta semana | Se renueva {cuándo}. | Enviar cuando se renueve · Responder ahora con {otro} |
| `sinhora` | sin `hasta` y no es gasto | Has llegado al límite de uso | Claude no ha dicho a qué hora se renueva. | Reintentar |

- **Cuándo**, en hora del dispositivo: «hoy a las 15:45», «mañana a las 9:00», «el lunes 4 de enero a las 9:00».
  **Corto** (botón): «15:45», «mañana 9:00», «lun 9:00»; a más de 6 días, «4 ene, 9:00».
- **Otro modelo:** con límite de Opus, Sonnet; con límite de Sonnet, Opus. Cambia el modelo de la conversación, manda
  «sigue desde donde se quedó» (lo que ya hace «Seguir con…») y anula lo programado. No se promete que ese tenga uso.
- **Sesiones automáticas** (`sePuedeEsperar` falso con `hasta`): la caja con «Se renueva {cuándo}.», sin botón.
- **Escribir mientras espera:** se puede. Si ese mensaje entra, lo programado se anula (ya lo hace el servidor). Si
  choca también, su caja sale en `hora` y al pulsar sustituye a la anterior. Las cajas viejas quedan en su línea gris.
- **Al renovarse vuelve a chocar:** sale otra vez `hora` con la hora nueva; no se programa solo.
- **Otros motores** (Codex, locales) no traen `limite`: siguen como hoy.

## Feed (`e=feed`)
El post de siempre (`piezas.js`, logo del proyecto). Solo si la persona programó el envío.
- **Esperando:** «Tu encargo saldrá solo {cuándo}», el encargo en una línea y «Anular envío»; tocarlo abre la
  conversación. **No suma en el número de la barra:** no hay nada que decidir.
- **Al terminar**, sustituye al anterior: «Enviado y contestado», «Ver respuesta» (principal) y «Visto». Sí suma.
- **Si no pudo salir:** «No se ha podido enviar», con «Abrir conversación» y «Visto».
- Anular quita el post.

## Lo que el servidor del PR 162 no da todavía
| | Cambio | Por qué |
|---|---|---|
| E1 | `limite.gasto: true` | Hoy gasto, sin hora y sesión automática dan lo mismo (`sePuedeEsperar` falso) y la pantalla no puede distinguirlos |
| E2 | Las dos cartas del Feed (esperando y terminado) | No hay nada en el servidor que las cree |
| E3 | Saber que un envío programado falló | `_enviar` solo lo apunta en el registro, y borra `alRenovar` antes de mandar |

## Piezas del DESIGN.md
`.btn.pri` (uno por caja) y `.btn`, de 44 px; caja de 1 px y radio 16; título `--letra-3`; el post del Feed. Sin tokens
ni componentes nuevos. Al construirlo, añadir a `DESIGN.md` §5 una línea «Aviso de límite».

## Qué no se hace
Palabras como «rate limit», «API» o el error en inglés; cuenta atrás que se mueve; dos botones principales; decir
«enviado» antes de que salga.

## Cómo sabremos que funciona
3 jueces Opus ciegos, con perfil no técnico y la pantalla construida a 390: «¿Qué ha pasado, qué harías y cuándo se
hará?». Pasa con 3 de 3. Sobre el boceto de `hora`, 1 de 1 lo dijo bien (no sustituye a la prueba sobre la app); sus
dudas (¿se puede anular?, ¿dejo la app abierta?) las contesta `programado`.
