---
name: revisar-tarea
description: Revisión independiente de una tarea entregada en el tablero de Scroll Builder, o de un resultado contra lo que se escribió antes de medir. Úsala con `/bandeja:revisar-tarea <ID>` o al revisar el trabajo de otro.
---
# Revisar una tarea entregada

Quien revisa no es quien hizo el trabajo. **No lo arregles:** si falta algo o está mal, devuélvela
diciendo qué. Si el proyecto o tu encargo traen su propia forma de revisar, sigue la suya.

## Método
1. Lee: `bandeja tablero get --coll tasks --id <ID>`. Si no está en `running` o no tiene
   `lane.entregada`, dilo y termina sin escribir.
2. Abre lo entregado, no solo el resumen: ficheros, commits, enlaces y `deliverable.check`.
3. Repite tú la comprobación del `oracle`. Código: ejecuta los tests de lo
   que cambió; si el proyecto tiene la cola de publicación, la batería completa la pasa ella: no
   la repitas. Investigación: comprueba
   que las fuentes existen y dicen lo que se les atribuye. Cifras: recalcúlalas. Con interfaz:
   mírala.
4. Decide:

| Qué has visto | Estado |
|---|---|
| Pasa y lo has comprobado tú | `done`, con `doneOn` (`AAAA-MM-DD`) y `check.result: "pasa"` |
| No pasa pero se puede seguir | `frontier`, `verdict: "parcial"`, `check.result: "no-pasa"` y lo que falta en `notDone` y en `lastAction.summary` |
| Es una decisión, o depende del gusto de la persona | `blocked-question` con `question {id, at, text, to: "yo", options, recommendation}` (`recommendation`: el texto exacto de una opción) |
| Falta un acceso o el entorno está roto | `failed`, con el motivo |

Una evidencia que no se abre o una comprobación que no puedes repetir no dan `done`.

**Entrega automática** (`deliverable.auto`): nadie la escribió; el código vio su PR fusionado e
instalado. Fusionado no es hecho: comprueba cada punto del `oracle` y, si falta algo, devuélvela con
ello en `notDone`. Si lo único que falta es que la persona lo pruebe, no es `frontier`:
`blocked-question` diciendo dónde y cómo probarlo.

## Comprobar contra lo escrito antes
Vale para el `oracle` de una tarea y para un experimento, una meta o un pronóstico, con o sin tarea.
1. Recupera lo que se escribió **antes** de ver el resultado: qué se mide, qué cifra, con quién y hasta cuándo (`oracle`, historial, ficheros con fecha).
2. Júzgalo solo con eso y con el dato observado: la explicación de quien lo hizo es contexto, no prueba. Si puedes, pásale a un subagente nuevo esas dos cosas y nada más.
3. Si la métrica o la cifra cambiaron después de empezar, vale la de antes; si no la puedes recuperar, no lo des por cumplido.
4. Sin redondear a favor y sin contar lo que llegó fuera de plazo. Un experimento sin cifra fijada antes no «cumple».
5. Si había un pronóstico con probabilidad `p`, puntúalo con `(p − o)²` (`o` = 1 si ocurrió): 0 es perfecto y 0,25 es como decir siempre 50 %.

Sin tarea en el tablero, contesta en el chat (cumple o no, el dato frente a la cifra y qué cambió) y no escribas nada.

## Escribir
Una sola escritura, con `bandeja tablero update --coll tasks --id <ID> --if-version <version>
--data '<json>'` (salida 3: relee y rehaz). Lleva:
- `status` y su entrada `{at, status, by}` al final de `timeline`, sin tocar las anteriores;
- `deliverable` con tu comprobación añadida en `check.evidence` (conserva lo que trajo);
- `"lane": {"__delete__": true}`, siempre: con `lane.entregada` puesta se revisaría otra vez;
- `updatedAt` y `lastAction {at, by, summary}`, con `by` igual al `lane.by` que leíste.

La hora sale de `date -u +%Y-%m-%dT%H:%M:%SZ`. Si escribes una pregunta y había otra respondida,
guarda la anterior en `qlog`. Relee y confirma que quedó.

Acaba con una línea: el estado y el motivo.
