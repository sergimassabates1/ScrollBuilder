---
name: trabajar-tarea
description: Cómo trabajar una tarea del tablero de Scroll Builder (`bandeja tablero`) y entregarla. Úsala al empezar, avanzar o soltar una tarea.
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
- Salida 3: alguien escribió antes (o ese id no existe, o ya existe al crear). Relee y rehaz.

## Toda escritura
- Lee justo antes y manda solo lo que cambias, con `--if-version`.
- Lleva `updatedAt` y `lastAction {at, by, summary}`. La hora sale de `date -u +%Y-%m-%dT%H:%M:%SZ`.
- Si cambias `status`, añade `{at, status, by}` al final de `timeline` (la lista entera, sin tocar
  las anteriores).

## Empezar
- Si está `done` o `cancelled`, no la trabajes. Si tiene `lane.entregada`, tampoco la retomes: la
  cierra quien la revisa.
- Si otro tiene su `lane` con `beatAt` de menos de 24 h, no la toques. Si el `lane` es el que te
  puso quien te lanzó, es tuyo: consérvalo entero, con su `session`.
- Escribe `status: "running"` y `lane {by, where, note, beatAt}`, conservando lo que ya tuviera. Si
  retomas la tarea de otro, quita de su `lane` la `session` y la `bandejaSession` que no sean tuyas.
- Si no tiene `oracle` (cómo se comprueba), escríbelo antes de empezar.
- En trabajos largos, renueva `lane.note` y `lane.beatAt` en cada hito.

## Entregar
Ejecuta el `oracle`. Sin evidencia no está hecha. Escribe `deliverable`:
```json
{"at": "<hora>", "by": "<tú>", "verdict": "cumple | parcial | falla",
 "done": ["qué está hecho"], "notDone": ["qué falta"],
 "check": {"oracle": "…", "result": "pasa | no-pasa", "how": "qué ejecutaste o miraste",
           "evidence": ["comando y salida, ruta, commit o URL"]}}
```
- Si ya había un `deliverable`, no se pierde: en la misma escritura añádelo al final de
  `deliverableLog` (una lista con los 5 últimos como mucho).
- **Si te lanzaron sola o te piden revisión, no la cierres:** en la misma escritura pon
  `lane.entregada` (la hora). Se queda en `running` y la cierra quien revisa.
- Si trabajas con la persona delante y no hay revisión, ciérrala solo si el `oracle` pasa:
  `status: "done"`, `doneOn` (`AAAA-MM-DD`) y borra `lane`.

## Si la tarea usa la tarjeta gráfica
Entrenar, generar imágenes o vídeo, o un modelo local: córrelo siempre con
`bandeja gpu usar --gb <GB que pide> -- <orden>`. Espera su turno y a que haya memoria, y lo suelta
al acabar o si el proceso muere. `bandeja gpu estado` dice quién la tiene. Puede esperar mucho: lánzalo
en segundo plano y adelanta lo que no use la gráfica. No escribas tú `gpu/main`. En un equipo sin
gráfica la orden corre igual.

## Si la tarea toca código en GitHub
- Pon el código de la tarea en la rama (`feat/<id>-…`) y en el título del PR: así la ficha enseña su
  rama, su PR y su fase (`bandeja tablero github` lo lee ya).
- Con el PR sin fusionar (o fusionado y sin desplegar, si el proyecto tiene `despliegue`) no pasa a
  `done`: la escritura se rechaza. No es un error que rodear: fusiónalo, ciérralo o deja la tarea
  abierta.

## Parar sin terminar
- Te falta una decisión: `status: "blocked-question"` y `question {id, at, text, to: "yo",
  options, recommendation}`, con las opciones ya preparadas. Una pregunta anterior respondida se
  guarda en `qlog`.
- La dejas: `status: "frontier"`, borra `lane` y escribe un `deliverable` parcial.
- No se puede seguir ni hay nada que preguntar: `status: "failed"` y por qué.

Lo que quede fuera, como mucho 3 tareas nuevas con `from: "<ID>"`, después de buscar duplicados.

## De quién es una tarea nueva
Ponle siempre `owner`.
- **Te lanzaron sola** (nadie te lo está pidiendo en el chat): `"owner": "yo"`. La persona decide si
  te la da; no se hace sola.
- **Te la pide la persona para que la haga Claude:** el responsable de la tarea que trabajas.
