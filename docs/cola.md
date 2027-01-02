# La cola de publicación

Junta lo revisado, lo prueba en este equipo, aparta lo que falla y es la que escribe en `main`, sin PR.
**Nace apagada** y se enciende por proyecto en **Ajustes › Por proyecto › Publicar lo aprobado**.
Necesita Linux o WSL con systemd de usuario.
Con la cola encendida, **En directo** enseña bajo el círculo en qué paso va cada cambio, en qué orden sale lo que está en fila y, de lo atascado, por qué y si alguien lo está arreglando.

- **Qué entra:** el commit exacto que dejó una conversación (herramienta `cola`, `pedir`) y aprobó
  **otra** (`revisar`). Un commit posterior no entra. También un PR con `APROBADO` sobre su commit actual, solo si el proyecto
  deja fusionar (Ajustes › GitHub). Ahí vale el comentario, como hasta ahora: no comprueba quién lo escribió.
  Al encenderla entran los PR abiertos que ya estén aprobados.
- **Cómo prueba:** con la orden que escribas en los ajustes. Vacía: `./ci-local.sh`, o
  `uv sync --all-packages && uv run pytest -q`, o `npm ci && npm test`.
- **Tandas** de 8 como mucho, con una sola pasada de las pruebas para todas; lo que toca la propia cola, la instalación o las dependencias va solo.
- **Con un rojo** repite solo las pruebas de pytest que fallaron para hallar al culpable, lo aparta con su
  motivo y pasa la batería entera una vez al final. Si `main` ya falla, para y lo dice. Cada aviso de algo
  apartado sale como recordatorio en tu Feed; se pueden apagar en ese mismo bloque («Avisos»).
- **Una prueba que falla a ratos no para a nadie:** si es lo único rojo y, repetida sola, pasa tres veces sobre el mismo
  código, la tanda sigue y se crea una tarea para arreglar esa prueba (con las tareas automáticas encendidas). Una prueba que
  se salta no cuenta como verde, y la que cae en tres baterías seguidas ya no se perdona: está rota.
- **Con las tareas automáticas encendidas, lo que no entra lo arregla Claude**, sin avisarte: si su tarea
  sigue abierta, la retoma con el motivo; si no, se crea una tarea «Arreglar y publicar» (también cuando
  `main` ya falla, y su arreglo pasa delante). La tarea de arreglo hereda el
  objetivo de la original; con `main` roto toma uno del foco. Sale en tu Feed si tras tres arreglos sigue
  sin entrar, si la tarea es tuya o la has apartado o pausado, o si tu foco, tus pausas o tus vetos no
  dejan arrancar el arreglo. También si nadie la va a trabajar: fallada, a la espera de ti, de otra
  tarea o de una fecha, sin intentos o parada por ti.
- **Scroll Builder se instala antes de guardar en `main`** si tiene encendida la actualización sola; si no
  arranca, `main` no cambia. Sin ella, guarda en `main` y lo dice. Con una llamada, un dictado o una
  terminal abiertos no reinicia ni se queda esperando: comprueba que arranca contra una copia de tus datos,
  guarda en `main` y la actualización sola la pone después. Hasta entonces el cambio sale como
  «en main, sin instalar», no como «en producción».
- **Si un cambio tarda más de lo previsto** (45 min publicándose, o tres pasadas de las pruebas; 15 min
  aprobado sin empezar) sale en tu Feed, una vez. Con «Avisos» apagado, no.
- **Tus cambios** (en «Más») enseña en qué va cada cambio de los proyectos con la cola: parado (y por qué),
  publicándose, esperando o en producción, un cambio por fila. Si la revisión devuelve uno y nadie lo vuelve
  a pedir en una hora, sale también en tu Feed.
- **Después de subir** corre `./tras-publicar.sh` si el commit publicado lo trae (con un origen remoto). Si
  falla, lo publicado se queda y sale en tu Feed. Scroll Builder lo usa para etiquetar la versión nueva.
- Un temporizador por proyecto (`scrollbuilder-cola@<id>`); no hace falta ninguna conversación abierta.
  `bandeja cola estado` enseña qué espera, qué entró y qué se apartó.

## La versión periódica

Para un proyecto con la versión en `pyproject.toml` y un `CHANGELOG.md` con «Sin publicar».
`bandeja cola version-activar <proyecto>` pone un temporizador (9:00 y 21:00, y al encender el equipo si
se saltó uno); `version-desactivar` lo quita y `bandeja cola version <proyecto>` lo lanza ahora. No usa
Claude. Si la rama principal trae cambios desde la última etiqueta, sube el último número, cierra
«Sin publicar» y mete ese commit en la cola. Ese commit no lo revisa una conversación: la cola comprueba
que es exactamente eso, byte a byte, y pasa las mismas pruebas que los demás. `tras-publicar.sh` lo
etiqueta (firmado si el equipo tiene la clave) y crea la Release con los instaladores.

Con la actualización sola en el canal «publicadas», la cola ya no instala la app antes de publicar: llega
con la versión, como a los demás.

**Límite:** no es un aislamiento. Claude trabaja con tu mismo usuario en este equipo.
