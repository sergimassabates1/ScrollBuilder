# Reportes y objetivos

[← README](../README.es.md)

Vienen en las instalaciones nuevas. Si la tenías de antes, añade a `extensiones` de
`~/.config/bandeja/config.toml` y reinicia:

```toml
"bandeja.reportes_ext:extension",
"bandeja.objetivos_ext:extension",
```

## Reportes

«Más» → «Reportes»: un interruptor semanal y otro mensual por proyecto, apagados de serie.

- **Qué cuentan:** las tareas cerradas, lo que espera tu respuesta en ese momento y lo que se puede
  abrir (imágenes y enlaces que enseñó Claude o que van en la entrega de una tarea).
- **Cuándo salen:** el semanal (lunes a domingo) los lunes desde las 8:00; el mensual, el día 1. Al
  encender uno sale el del último periodo terminado. Sin nada cerrado ni que ver, no sale.
  «Hacer uno ahora» resume los últimos 7 días.
- **Qué gastan:** una llamada corta a Haiku, sin herramientas, para el titular y tres frases (van a
  Claude los títulos de las tareas). Las cifras y las listas las saca el código. Si la llamada falla,
  el reporte sale sin frases y no se reintenta.

## Objetivos

«Más» → «Objetivos»: objetivos del mes y, dentro, de la semana. El progreso es tareas hechas sobre
tareas colgadas; el mes suma las de sus semanas. Cada tarea se cuelga desde aquí o desde su ficha.
No gasta suscripción. Claude los lee y escribe con `bandeja tablero` (colección `goals`).
