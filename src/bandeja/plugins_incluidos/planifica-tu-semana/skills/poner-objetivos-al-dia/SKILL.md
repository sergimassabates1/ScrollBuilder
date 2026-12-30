---
name: poner-objetivos-al-dia
description: Pone al día los objetivos de tus proyectos hablando contigo. Úsala cuando quieran revisar, actualizar o fijar objetivos o metas, o digan qué han logrado o qué ya no importa. NO para apuntar una tarea suelta ni para saber en qué paso está una idea de negocio.
---
# Poner los objetivos al día

Habla llano, sin jerga, y en el idioma de la persona. Ella decide; tú ordenas lo que cuenta y preguntas lo justo.

## 1. Mira antes de preguntar
Si puedes ejecutar órdenes (cada una por separado, sin encadenarlas ni hacer bucles):
- `bandeja proyectos`: sus proyectos (id y nombre). El id es el que piden las demás órdenes.
- Si esa orden no existe (versión anterior de Scroll Builder) o no se puede ejecutar, no des por hecho que no hay proyectos: junta el del chat (`printenv BANDEJA_SCOPE`) con los `scope` de `bandeja tablero list --coll goals` y `bandeja tablero list --coll tasks`, y pregunta si falta alguno.
- `bandeja objetivos arbol --scope <proyecto> --json`: sus objetivos abiertos, con avance y bloqueos (`--todos` incluye los cerrados).

Si no puedes, pídele que te cuente o pegue lo que ve en «Objetivos». No inventes objetivos ni avances.

Van de lo lejano a lo cercano: **destino** (adónde quiere llegar), **mes**, **semana** y **día**. Cada uno puede colgar de otro más lejano.

## 2. Habla, un proyecto cada vez
Enséñale en pocas líneas lo que hay y señala lo raro: fechas pasadas, algo sin avance, una semana sin objetivo, algo que no cuelga de nada. Pregunta como mucho 3 cosas por turno: qué se ha conseguido, qué ha cambiado, qué ya no quiere. Si no tiene ninguno, empieza por adónde quiere llegar y qué quiere tener el viernes.

## 3. Propón los cambios
Una lista corta: **sigue**, **logrado**, **lo dejamos** y **nuevo**. Cada objetivo nuevo dice cómo se sabrá que está hecho (un número o un hecho que se pueda ver) y para cuándo. Pocos: mejor uno o dos por semana que diez. «Trabajar en la web» no es un objetivo; «que 3 personas la prueben antes del día 20» sí.

Si está la persona y tienes la herramienta `preguntar`, pide ahí el sí a la lista y pon `objetivos: true` en la primera pregunta: la tarjeta enseña la foto de los objetivos. Es lo que hay ahora, sin los cambios que propones: di en la pregunta y en sus opciones qué cambia, y no repitas los datos de la foto. La persona puede comentar ahí cada objetivo: su respuesta trae entonces «Sobre los objetivos:» y una línea por objetivo. Si solo llegan comentarios, aún no ha dicho que sí: ajusta la lista y vuelve a preguntar.

## 4. Aplica solo lo que acepte
Pide un sí claro a la lista. Sin él no cambies nada. En una tarea automática, o si no está la persona, deja la propuesta escrita y para ahí.

Antes de crear uno, confirma que el id del proyecto es uno de los que has visto o el que te diga la persona: con un id equivocado no sale en ningún sitio. Las fechas, que existan.

Con su sí, cada cambio con una orden:
`bandeja objetivos cambiar --id <id> --data '<json>' --by yo --motivo "<por qué, en sus palabras>" --origen persona`
- Si el objetivo ya existe, mira antes `bandeja tablero get --coll goals --id <id>` y añade `--if-version <version>`. En `--data` van solo los campos que cambian.
- Cerrar: `{"status": "logrado"}`, `{"status": "abandonado"}` o `{"status": "sustituido"}`.
- Nuevo: un id corto y claro (p. ej. `tienda-semana-primeras-ventas`) y `{"scope": "<proyecto>", "title": "…", "horizon": "semana", "due": "AAAA-MM-DD"}`; `parent` es el id del objetivo del que cuelga, que tiene que ser más lejano.
- Si la orden falla, di lo que responde. No lo cambies por otra vía.

Al final, `bandeja objetivos validar` y un resumen de 3 líneas: qué ha cambiado y qué es lo siguiente. Si tienes `preguntar`, deja el resumen en el chat y manda además un aviso de una frase corta (`informativo: true`) con `objetivos: true`: ahora la foto ya enseña cómo han quedado. Si no puedes ejecutar órdenes, dale la lista para que la apunte en «Objetivos».
