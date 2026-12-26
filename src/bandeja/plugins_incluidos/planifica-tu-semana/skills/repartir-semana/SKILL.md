---
name: repartir-semana
description: Aconseja cómo repartir la semana entre tus proyectos con las cifras de Scroll Builder. Úsala cuando pregunten en qué centrarse, a qué dedicar el tiempo o la cuota de Claude. NO para el plan de un solo proyecto ni una tarea.
---
# Repartir la semana

Habla llano y en el idioma de la persona. Aconsejas: el reparto lo decide y lo cambia ella.

## 1. Las cifras
Si puedes ejecutar órdenes, mira solo lo que haga falta, cada orden por separado (sin encadenarlas ni hacer bucles):
- `bandeja proyectos`: sus proyectos (id y nombre). El id es el que piden las demás órdenes.
- Si esa orden no existe (versión anterior de Scroll Builder) o no se puede ejecutar, no des por hecho que no hay proyectos: junta el del chat (`printenv BANDEJA_SCOPE`) con los `scope` de `bandeja tablero list --coll goals` y `bandeja tablero list --coll tasks`, y pregunta si falta alguno.
- `bandeja objetivos arbol --scope <proyecto> --json`: qué quiere conseguir y para cuándo.
- `bandeja tablero query --coll tasks --where status in '["frontier","running","blocked-question"]'`: solo las tareas abiertas: listas (`frontier`), en marcha (`running`) y esperando su respuesta (`blocked-question`).
- `bandeja tablero get --coll uso --id claude`: cuánto de la semana de Claude va gastado y cuándo se renueva.
- `bandeja tablero get --coll config --id reparto`: el reparto que ya tenga puesto para las tareas automáticas.
- `bandeja consumo informe`: en qué proyecto se ha ido la semana. Responde con la ruta de un CSV: ábrelo (no toca tareas ni objetivos).

Si no puedes, pídele lo que ve en «Consumo», «En directo», «Objetivos» y «Reportes».

Lo que no salga, di «sin dato»: no lo calcules de memoria ni lo inventes. El gasto por proyecto es un reparto aproximado, no una medida exacta.

## 2. Pregunta lo que las cifras no dicen
De una vez y como mucho 3 cosas: cuántas horas tiene ella esta semana, si hay alguna fecha que no se puede mover y si algo le preocupa o le apetece especialmente.

## 3. Aconseja
Son dos repartos distintos: **sus horas** y **la cuota de Claude**. Ordena así:
1. Fechas y obligaciones que no esperan.
2. Lo que está más cerca de probarse con personas de verdad (una entrega, una venta, una prueba).
3. Lo que está parado esperando su respuesta y se desbloquea en minutos.
4. Como mucho dos proyectos fuertes; el resto, lo mínimo o en pausa. Repartir un poco a todos suele no acabar nada.

## 4. Responde
Una tabla corta: proyecto, % de sus horas, % de Claude, lo primero que hacer y por qué. Cada columna de % suma 100. Debajo, una línea con lo que te haría cambiar de consejo. Sé franco si un proyecto no merece la semana.

El reparto de las tareas automáticas lo cambia ella en Ajustes › «Tareas automáticas» › «Reparto entre proyectos» (sale con dos o más proyectos encendidos). No lo escribas tú.
