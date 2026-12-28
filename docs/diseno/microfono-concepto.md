# Concepto: micrófono en el Feed

Imagen: en la Bandeja, visual `66da61bb619d4da79118aadfa32b9e0b` (la app real con datos de ejemplo y el botón añadido por código).

## Intención
- El micrófono es parte del Feed, no una pantalla nueva.
- En el móvil está siempre a mano: en el centro de la barra inferior, sobresaliendo de ella en una muesca.
- No molesta: sin etiqueta, sin insignia y sin quitar sitio a los posts.
- Se pide y se ve la respuesta sin salir del Feed y sin abrir el chat.

## Cómo se llegó
1. Tres pantallas nuevas (todo a la vez, una respuesta grande, todos los proyectos): descartadas.
2. El dueño pide el micrófono dentro del Feed, en el centro de la barra del móvil y fuera del cuerpo de la
   barra, con una imagen de referencia; el resto lo decide diseño.

## Brief para construir (solo móvil, ≤760 px)
- **Botón:** círculo de 56 px en `--accent`, centro de la barra, 28 px por encima de ella, con muesca de 74 px
  (borde 1 px `--line`). Icono de micrófono de trazo. No es un quinto destino. Con el teclado abierto se
  esconde con la barra.
- **Al tocar:** sube una hoja sobre la barra con el cuadro de dictado del chat, ya grabando; arriba,
  «Sobre: …» y el proyecto de lo que se está viendo. El mismo botón pasa a ↑ (enviar). Cerrar no tira lo dictado.
- **Después:** una línea de estado encima de la barra (en marcha, hecho, fallo), lo último que dijo Claude en
  dos líneas y «Conversación ›», como en el «Chat acoplado» de `DESIGN.md`. Sale en cuanto se envía.
- **Componentes:** los de «Chat acoplado» y «Barra inferior del móvil». El cambio de la barra se escribe en
  `DESIGN.md` en el mismo PR.
- **No tapar:** el Feed y las demás vistas con desplazamiento, y los avisos de abajo, dejan sitio para los 28 px
  que sobresalen. Se mide en 390×844 y 375×667.
- **Fuera de esta entrega:** escritorio, gasto y demos pintados como respuesta, y mover enjambres por voz más
  allá de lo que ya hace una conversación.
- **Oráculo:** en el móvil, desde el Feed: tocar, dictar, enviar y ver la respuesta sin abrir Chat; el botón no
  tapa ninguna respuesta de un post; el escritorio no cambia.
