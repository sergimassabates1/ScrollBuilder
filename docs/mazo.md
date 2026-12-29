# El Feed de cartas

[← README](../README.es.md) · [English](mazo.en.md)

## El Feed de cartas

Con la extensión `bandeja.mazo_ext:extension` (`extensiones = [...]` en la config), todo lo que espera una respuesta tuya (preguntas de una tarea, preguntas con botones de una conversación, imágenes por juzgar, avisos) se reparte en **cartas**, agrupadas por proyecto en montones (o en un feed, con lo más nuevo arriba). Se contesta tocando; deslizar a la derecha elige la recomendada y a la izquierda descarta; lo contestado espera 50 s para poder **Deshacer**. La voz de la llamada lee las mismas cartas (`bandeja.mazo_voz`) y la pestaña **Feed** ocupa el primer sitio de la barra del móvil. Sin más extensiones trae tres tipos de carta: **Pregunta**, **Sí / No** y **Demostración**.

**Tus propias clases de carta** (un resultado por valorar, una regla propuesta, una nota…) son una extensión más, sin tocar el núcleo:
- *Los datos:* tus tarjetas entran por `Extension.bandeja` (claves nuevas de `/api/bandeja`, p. ej. `notas_por_ver`).
- *El aspecto y las respuestas:* un script de tu extensión se apunta con `(window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => …)` y usa `api.tipo(def)` (nombre, sello, de qué claves sale, cómo se pinta la carta, cómo se contesta), `api.valoracion(v)` (estrellas y opinión al dar algo por visto), `api.gancho(nombre, fn)` y `api.usuario(nombre)`. Los colores de tus proyectos, con `registrarColores`. La referencia completa está en los comentarios de `mazo_web/cartas.js` y un ejemplo en `tests/js/cartas-ext.test.js`.
- *La voz:* `mazo_voz.registrar_fuente`, `registrar_cartas` y `registrar_fuera` (cómo se lee y cuándo solo se anuncia), `mazo_preferencias.registrar_tipo` (para poder decir «esto no me lo preguntes») y `mazo_plantillas.registrar_prefijos` (los códigos de tus tareas, para que la voz no los lea).

## Cartas claras, sin repetidas, con valoración y memoria

Las cuatro cosas vienen con el Feed y sus datos se quedan en tu equipo.

- **Cartas bien redactadas.** En Ajustes, «Redactar mejor las cartas» (apagado de serie, porque gasta tu suscripción: una llamada por pregunta, como mucho 30 por hora). Encendido, cada pregunta se reescribe antes de enseñarla: título, porqué y opciones claras. Las opciones son las mismas y al contestar se manda la original. Mientras se redacta, la carta espera como mucho 30 s; si falla, sale tal cual. Si no se entiende, «⋯ → Mal planteada» la redacta otra vez. Los permisos y los avisos no se reescriben.
- **Recordatorios y sin repetidas.** Di «recuérdame…» y ese día aparece una carta con **Hecho**, **Más tarde** y **Descartar**. Y si una conversación o tarea quiere preguntar algo que ya te espera en ese proyecto, o que ya contestaste en esa tarea, no te llega dos veces. Las palabras casi iguales se frenan sin gastar nada; con **Redactar mejor las cartas** encendido, además, un modelo ligero caza la misma pregunta escrita de otra forma (unos 1.300 tokens y 3 segundos).
- **Valorar de un toque.** Lo que solo hay que ver (una imagen, un aviso) lleva 👍 y 👎; lo mismo un visual por el que Claude pide nota. El comentario aparece solo con 👎 y es opcional; tocar otra vez el pulgar lo quita.
- **Aprende de lo que dices.** Cuando dices «siempre…», «nunca…» o «a partir de ahora…», Claude lo apunta y lo sigue en las siguientes conversaciones y tareas. En Ajustes, «Lo que he aprendido de ti», lo ves, editas, pausas o borras. Empieza vacío.
