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
- Si está `done` o `cancelled`, no la trabajes.
- Si otro tiene su `lane` con `beatAt` de menos de 24 h, no la toques. Si el `lane` es el que te
  puso quien te lanzó, es tuyo.
- Escribe `status: "running"` y `lane {by, where, note, beatAt}`, conservando lo que ya tuviera.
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
- **Si te lanzaron sola o te piden revisión, no la cierres:** en la misma escritura pon
  `lane.entregada` (la hora). Se queda en `running` y la cierra quien revisa.
- Si trabajas con la persona delante y no hay revisión, ciérrala solo si el `oracle` pasa:
  `status: "done"`, `doneOn` (`AAAA-MM-DD`) y borra `lane`.

## Parar sin terminar
- Te falta una decisión: `status: "blocked-question"` y `question {id, at, text, to: "yo",
  options, recommendation}`, con las opciones ya preparadas. Una pregunta anterior respondida se
  guarda en `qlog`.
- La dejas: `status: "frontier"`, borra `lane` y escribe un `deliverable` parcial.
- No se puede seguir ni hay nada que preguntar: `status: "failed"` y por qué.

Lo que quede fuera, como mucho 3 tareas nuevas con `from: "<ID>"`, después de buscar duplicados.
