# El Feed de cartas

[← README](../README.es.md)

## El Feed de cartas

Con la extensión `bandeja.mazo_ext:extension` (`extensiones = [...]` en la config), todo lo que espera una respuesta tuya (preguntas de una tarea, preguntas con botones de una conversación, imágenes por juzgar, avisos) se reparte en **cartas**, agrupadas por proyecto en montones (o en un feed). Se contesta tocando; deslizar a la derecha elige la recomendada y a la izquierda descarta; lo contestado espera 50 s para poder **Deshacer**. La voz de la llamada lee las mismas cartas (`bandeja.mazo_voz`) y la pestaña **Feed** ocupa el primer sitio de la barra del móvil. Sin más extensiones trae tres tipos de carta: **Pregunta**, **Sí / No** y **Demostración**.

**Tus propias clases de carta** (un resultado por valorar, una regla propuesta, una nota…) son una extensión más, sin tocar el núcleo:
- *Los datos:* tus tarjetas entran por `Extension.bandeja` (claves nuevas de `/api/bandeja`, p. ej. `notas_por_ver`).
- *El aspecto y las respuestas:* un script de tu extensión se apunta con `(window.SBCARTAS_EXT = window.SBCARTAS_EXT || []).push((api) => …)` y usa `api.tipo(def)` (nombre, sello, de qué claves sale, cómo se pinta la carta, cómo se contesta), `api.valoracion(v)` (estrellas y opinión al dar algo por visto), `api.gancho(nombre, fn)` y `api.usuario(nombre)`. Los colores de tus proyectos, con `registrarColores`. La referencia completa está en los comentarios de `mazo_web/cartas.js` y un ejemplo en `tests/js/cartas-ext.test.js`.
- *La voz:* `mazo_voz.registrar_fuente`, `registrar_cartas` y `registrar_fuera` (cómo se lee y cuándo solo se anuncia), `mazo_preferencias.registrar_tipo` (para poder decir «esto no me lo preguntes») y `mazo_plantillas.registrar_prefijos` (los códigos de tus tareas, para que la voz no los lea).
