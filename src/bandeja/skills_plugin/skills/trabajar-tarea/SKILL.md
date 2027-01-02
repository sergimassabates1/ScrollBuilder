---
name: trabajar-tarea
description: Cómo trabajar una tarea del tablero de Scroll Builder (`bandeja tablero`) y entregarla. Úsala al crear, empezar, avanzar o soltar una tarea.
---
# Trabajar una tarea

**Para qué:** que quien abra la tarea vea qué se hizo, qué no y con qué prueba, sin preguntar.
Si el proyecto o tu encargo traen su propia forma de llevar tareas, sigue la suya.

## El tablero
- Leer: `bandeja tablero get --coll tasks --id <ID>` devuelve `{"id", "version", "data"}` o `null`.
- Buscar: `bandeja tablero query --coll tasks --where status == frontier`.
- Cambiar: `bandeja tablero update --coll tasks --id <ID> --if-version <version> --data '<json>'`
  (`--data` admite `@fichero` o `-`). Cada campo que mandas sustituye entero al anterior;
  `{"campo": {"__delete__": true}}` lo borra.
- Crear: `bandeja tablero set --coll tasks --id <ID> --data '<json>'`, sin `--if-version`.
- Una tarea nueva lleva `scope`, el id de su proyecto (el de tu conversación es `$BANDEJA_SCOPE`);
  `project` no es un campo. Si lo omites, el tablero pone el de la conversación; `"scope": ""` es
  para todos.
- Salida 3: alguien escribió antes (o ese id no existe, o ya existe al crear). Relee y rehaz.

## Toda escritura
- Lee justo antes y manda solo lo que cambias, con `--if-version`.
- Lleva `updatedAt` y `lastAction {at, by, summary}`. La hora sale de `date -u +%Y-%m-%dT%H:%M:%SZ`.
- Si cambias `status`, añade `{at, status, by}` al final de `timeline` (la lista entera, sin tocar
  las anteriores).

## Empezar
- Si está `done` o `cancelled`, no la trabajes. Si tiene `lane.entregada`, tampoco la retomes: la
  cierra quien la revisa.
- Si otro tiene su `lane` con `beatAt` de menos de 6 h, no la toques. Si el `lane` es el que te
  puso quien te lanzó, es tuyo: consérvalo entero, con su `session`.
- Escribe `status: "running"` y `lane {by, where, note, beatAt}`, conservando lo que ya tuviera. Si
  retomas la tarea de otro, quita de su `lane` la `session` y la `bandejaSession` que no sean tuyas.
- Si no tiene `oracle` (cómo se comprueba), escríbelo antes de empezar.
- En trabajos largos, renueva `lane.note` y `lane.beatAt` en cada hito.

## Lo que pide la persona
Lo que te pide en un chat vuelve a su Feed como carta «Resultado» cuando lo entregas. Al apuntarlo:
- `source: "usuario"`, también si sale de otra tarea (`from`) o cuelga de una epic.
- `pedido`: lo que pidió, con sus palabras y corto. Es lo que la carta le enseña.
- Lo que se te ocurre a ti (subtareas, restos, ideas) lleva `source: "ia:<tu rol>"`: no le llega.
- Una `frontier` de Claude se puede lanzar sola. Si te dijo que aún no, ponle `start` (`AAAA-MM-DD`,
  el primer día en que puede empezar) o `later: true` si no hay fecha.

## Entregar
Ejecuta el `oracle`. Sin evidencia no está hecha. Escribe `deliverable`:
```json
{"at": "<hora>", "by": "<tú>", "verdict": "cumple | parcial | falla",
 "done": ["qué está hecho"], "notDone": ["qué falta"],
 "check": {"oracle": "…", "result": "pasa | no-pasa", "how": "qué ejecutaste o miraste",
           "evidence": ["comando y salida, ruta, commit o URL"]}}
```
- **Un encargo suyo (`pedida`) se entrega con algo que pueda abrir**, o la escritura se rechaza:
  - una captura o un vídeo de **lo ya desplegado** (no de tu rama), enseñado con
    `mcp__bandeja__mostrar` (`para: "prueba"`); pon sus ids en `deliverable.visuales` (hasta 4);
  - o una demo, o un enlace en vivo que sea por sí solo una línea de `check.evidence` (un PR o
    localhost no valen);
  - si no hay nada que ver (algo interno, o nadie puede abrirlo todavía), un **antes → después con
    sus cifras**, dibujado en un HTML o SVG (`origen: "dibujo"`). Un concepto generado no vale.
  Captura después de fusionar y desplegar; no des por visto lo que no has abierto.
- Si ya había un `deliverable`, no se pierde: en la misma escritura añádelo al final de
  `deliverableLog` (una lista con los 5 últimos como mucho).
- **Si te lanzaron sola o te piden revisión, no la cierres:** en la misma escritura pon
  `lane.entregada` (la hora). Se queda en `running` y la cierra quien revisa.
- Si trabajas con la persona delante y no hay revisión, ciérrala solo si el `oracle` pasa:
  `status: "done"`, `doneOn` (`AAAA-MM-DD`) y borra `lane`.

Si lo hecho es un proceso de varias pantallas o pasos, enséñalo con `mostrar` como `recorrido`: una
captura real de cada paso, de principio a fin y muy corto. Pon su id en `deliverable.visuales`: así llega
al Feed aunque trabajes sin la persona delante.

Marca cada cifra que des como medida, calculada o supuesta.

## Qué preguntas y qué decides
A la persona solo le preguntas lo suyo:
- **Legal con efectos:** firmar, presentar ante una autoridad, pagar, publicar con su nombre o su cuenta, o tratar datos personales de terceros que antes no se trataban (o para algo nuevo).
- **Dinero:** poner o cambiar un precio, cobrar o devolver dinero.
- **Propiedad intelectual:** usar algo con licencia que obliga a abrir el código (GPL, AGPL) o de titular dudoso.
- **Irreversible o que sale fuera:** borrar sin copia, enviar o publicar, gastar dinero aunque sea poco, abrir cuentas.
- **Estrategia:** a quién se sirve, qué se deja de hacer, qué proyecto va antes.
- **Gusto que pidió decidir**, y lo que solo sabe o tiene ella (una clave, qué quiso decir).

Subir el código o un despliegue que se puede deshacer no se preguntan, si el proyecto lo permite. Lo demás lo decides, lo haces y lo dices en la entrega: qué elegiste y qué descartaste. **Si dudas de si algo es legal o de si se puede deshacer, pregunta.** Antes de preguntar:
1. Si lo que recomiendas no toca nada de lo de arriba ni deja vencer una obligación, hazlo.
2. Si lo puedes comprobar tú (ejecutar, mirar una captura, leer la fuente), compruébalo.
3. Si ya está preguntado (`question` o `qlog`), no lo repitas sin algo nuevo.
4. Algo ilegal no se pregunta: busca la forma legal.

Un proceso (pasos a seguir, un texto para copiar y pegar) se pide en la propia tarjeta, nunca en un HTML aparte: en `pasos` al preguntar, o escrito entero y con sus saltos de línea en `desc` si es una tarea suya.

Una pregunta de gusto lleva una imagen en cada opción. Si no puedes generarla, usa un boceto hecho con código o una captura; si tampoco, describe cada opción en una línea y di que va sin imagen.

## Antes de crear una tarea, o de hacer una que parece sobrar
Mira las abiertas y las cerradas hace poco.

**Si la pide la persona**, créala; si le ves una pega de las de abajo, avísala en una línea. Solo la que repite exactamente una abierta no se crea: enséñale la que hay.

**Si se te ocurre a ti**, no la crees si:
- otra ya hace o investiga lo mismo;
- no cambiará nada: ni una decisión, ni algo que alguien vea, ni la cifra de un objetivo, ni una obligación;
- cuesta mucho más de lo que consigue (un documento sobre otro documento, la cuarta vuelta de lo mismo);
- no toca ahora según los objetivos del proyecto.

Si ya existe y falla en algo de esto, no la canceles por tu cuenta: dilo en una línea y por qué. Lo legal y lo irreversible no se frenan así. Frenar una útil cuesta más que dejar pasar una floja: en la duda, adelante.

## Si la tarea usa la tarjeta gráfica
Entrenar, generar imágenes o vídeo, o un modelo local: córrelo siempre con
`bandeja gpu usar --gb <GB que pide> -- <orden>`. Espera su turno y a que haya memoria, y lo suelta
al acabar o si el proceso muere. `bandeja gpu estado` dice quién la tiene. Puede esperar mucho: lánzalo
en segundo plano y adelanta lo que no use la gráfica. No escribas tú `gpu/main`. En un equipo sin
gráfica la orden corre igual.

## Si la tarea toca código en GitHub
- Pon el código de la tarea en la rama (`feat/<id>-…`) y en el mensaje del commit: así la ficha enseña su
  rama y su fase. Scroll Builder nunca abre PRs: el cambio va a la principal, o por la cola si está encendida (`bandeja tablero github` lo lee ya).
- Con el PR sin fusionar (o fusionado y sin desplegar, si el proyecto tiene `despliegue`) no pasa a
  `done`: la escritura se rechaza. No es un error que rodear: fusiónalo, ciérralo o deja la tarea
  abierta.

## Parar sin terminar
Tras tres intentos sin información nueva, para: di qué probaste y cambia de método o déjala.

- Te falta una decisión: `status: "blocked-question"` y `question {id, at, text, to: "yo",
  options, recommendation}`, con las opciones ya preparadas. Una pregunta anterior respondida se
  guarda en `qlog`. `recommendation` es el texto exacto de una de las `options`, sin el motivo (ese va
  en `text`): la tarjeta la señala. **Esa escritura ya es la pregunta** y le llega a la persona como carta: no la
  mandes además con `preguntar` (la segunda se rechaza y la tarea se queda en marcha).
- La dejas: `status: "frontier"`, borra `lane` y escribe un `deliverable` parcial.
- No se puede seguir ni hay nada que preguntar: `status: "failed"` y por qué.
- Si otra tarea sigue con lo que le faltó, créala con `from: "<ID>"`: al hacerse, la fallida se cierra sola.
  Si ves una fallida ajena que ya está resuelta, no le cambies el estado: di en su `lastAction` qué tarea
  hecha la cubre y por qué. Scroll Builder lo comprueba y la cierra.

Lo que quede fuera, como mucho 3 tareas nuevas con `from: "<ID>"`, después de buscar duplicados.

## De quién es una tarea nueva
Ponle siempre `owner`. Pregúntate quién puede hacerla, no quién la ha descubierto.
- **La puede hacer Claude** (programar, diseñar, escribir, revisar, investigar, medir, una revisión
  legal): el `owner` de la tarea que trabajas. Vale también si te lanzaron sola: se hace sola, sin
  pasar por la persona. No crees una por si acaso: gasta su suscripción.
- **Hacen falta sus manos o su decisión:** `"owner": "yo"`. Solo esas le salen en el Feed.
- Si tiene una parte de cada uno, son dos: la tuya primero y la suya con ella en `blockedBy`.

**Si solo puede hacerla la persona** (enviar algo en su nombre, firmar, pagar, abrir una cuenta, dar una
clave, decidir), déjasela resuelta en `desc`: le llega al Feed como una tarjeta que se hace en un minuto.
- Un correo: la dirección exacta (búscala tú), el asunto y el texto entero, listo para enviar.
- Una decisión: de 2 a 4 opciones, qué pasa con cada una y cuál recomiendas.
- Una acción: los pasos en orden, con la dirección web de cada uno y lo que tenga que pegar.
- Una tarea, una cosa. Si son dos acciones distintas, son dos tareas.
Lo que puedas hacer tú no se lo dejes como suyo: hazlo, o crea la tarea para Claude y dilo.
