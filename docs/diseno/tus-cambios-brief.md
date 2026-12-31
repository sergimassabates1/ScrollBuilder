# Brief: «Tus cambios» (SB-890, para construir SB-684)

**Concepto:** `tus-cambios-concepto.md`, aprobado: opción A, «Por estado».

1. **Para quién y cuándo.** Quien pidió un cambio y quiere saber si ya lo tiene. Llega desde «Más», desde un aviso del Feed o desde Ajustes. Móvil primero. No sabe qué es un commit.
2. **Objetivo.** Saber en 5 segundos si algo está parado. Secundario: ver en qué paso va lo demás.
3. **Primeros 5 segundos.** Entiende: «esto ya está, esto va y esto se ha parado». Siente: no tengo que perseguirlo.
4. **Qué la hace útil.** Un cambio, una fila, con su último intento. Con cambios de muchos proyectos a la vez, en una sola lista.

## Decisiones
- **Dónde vive:** vista propia «Tus cambios», en el buscador de «Más» y fijable. No entra en la barra de serie. El aviso de un parado la abre.
- **Ajustes, «Publicar lo aprobado»:** conserva Encendida, Pide revisión y Pruebas. Las 5 líneas de cambios y «Volver a probar» salen; en su sitio, «Ver tus cambios ›».
- **Cuatro estados, ni uno más.** «Devuelto» no es un quinto:

| La cola dice | Se ve como | Segunda línea |
|---|---|---|
| esperando, sin revisar | Esperando | Falta revisarlo |
| esperando | Esperando | El siguiente / En cola |
| publicando | Publicando | Probando, paso 1 de 3 |
| en producción | En producción | hoy 14:26 |
| parado | Parado | motivo en llano |
| en main, sin instalar; actualización sola encendida | Esperando | Se instala en cuanto no haya nada abierto |
| en main, sin instalar; apagada | Parado, sin «Volver a probar» | La actualización automática está apagada |
| devuelto, «hay un commit posterior a la revisión» | Esperando | Falta revisar lo último |
| devuelto, «no está abierto para fusionar» | no sale | |
| devuelto, lo demás | Parado | La revisión pide cambios |

- **Pasos:** Probar · Instalar · Guardar (lo que la cola distingue hoy). Donde no se instala nada: Probar · Guardar. Ni «Unir» ni «Comprobar».
- **Sin «Deshacer»** (la cola no deshace un cambio; «Volver atrás», SB-644, es de todo el proyecto y no va en las filas). Sin PR, commits, ramas, nombres de pruebas ni GitHub, tampoco en «Ver más».
- **Título:** el del cambio sin el código de tarea ni «(#n)».
- **Tiempo:** «Suele tardar N min» con la mediana de las pasadas de ese proyecto. Sin dato, no se dice.

## Jerarquía
1. Aviso de publicación parada (si `aviso`), con «Volver a probar».
2. Parado. 3. Publicando. 4. Esperando. 5. En producción: 2 filas y «Ver N más».

Un grupo vacío no se pinta. Sin parados, lo primero es Publicando.

## Estilo (DESIGN.md)
- Rótulo de grupo con su número como `.c-grp`; **una caja por grupo** (1 px `--line`, radio 16) con filas `.row` separadas por 1 px, de dos líneas (14 y 12 px), 48 a 60 px. El boceto pinta una caja por fila: manda esto.
- Color solo de estado: `--urgent` parado, `--s-prog` publicando, `--faint` esperando, `--ok` hecho. La barra de pasos, tres tramos de 4 px.
- Cada fila lleva el logo o el punto de color de su proyecto junto a su nombre.
- Tocar una fila la despliega en el sitio: motivo entero, «Ir a la conversación» y, si está parado, «Volver a probar» (un botón; reintenta todo lo parado del proyecto, y lo dice).
- Vacío: «Aún no hay cambios. Lo que pidas saldrá aquí.» Cola apagada en todos: esa línea y «Encender en Ajustes».

## Qué no se hace
Tarjeta gigante para lo que se publica, porcentajes inventados, cuentas atrás, confeti, una fila por commit.

## Lo que falta en los datos (para SB-684)
- `Cola.estado` no da la fase de la tanda ni junta proyectos, y corta en 20 filas.
- Hace falta agrupar por cambio (tarea, PR o título) y quedarse con el último intento. El 30-12, al menos 6 de 11 filas «parado» o «devuelto» de la cola real eran intentos viejos de algo ya publicado o vuelto a pedir (contado a mano sobre `bandeja cola estado`, dos proyectos).
- Un «devuelto» que pasa a Parado hoy no avisa en el Feed: tiene que avisar una vez.
- El motivo en llano está en el commit 752deba4 (SB-891), sin publicar.

## Oráculo
- Prueba de 5 s a ciegas (Opus, 2 de 2 jueces) con la captura a 390: «¿Hay algo parado y qué es?».
- A 390×844 y 375×667: lo parado y lo que se publica se ven sin desplazar. La lista sí se desplaza (lectura larga).
- En producción: los cuatro estados, un cambio sin tarea y ningún cambio dos veces.
