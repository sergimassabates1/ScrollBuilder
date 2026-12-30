# Reportes y objetivos

[← README](../README.es.md) · [English](reportes-y-objetivos.en.md)

Vienen en las instalaciones nuevas. Si la tenías de antes, añade a `extensiones` de
`~/.config/bandeja/config.toml` y reinicia:

```toml
"bandeja.reportes_ext:extension",
"bandeja.objetivos_ext:extension",
```

## Reportes

«Más» → «Reportes»: un interruptor diario, semanal y mensual por proyecto, apagados de serie.

- **Qué cuentan:** las tareas cerradas, lo que espera tu respuesta en ese momento, lo que se puede
  abrir (imágenes y enlaces que enseñó Claude o que van en la entrega de una tarea), los objetivos
  del proyecto con su avance y sus tokens de esos días (con qué parte son de todo lo gastado; se
  cuentan de las conversaciones de Claude Code de tu equipo, sin copiar su texto).
- **Cuándo salen:** el diario, cada día desde las 8:00 con lo de ayer; el semanal (lunes a domingo) los lunes desde las 8:00; el mensual, el día 1. Al
  encender uno sale el del último periodo terminado. Sin nada cerrado ni que ver, no sale.
  «Hacer uno ahora» resume los últimos 7 días.
- **Qué gastan:** una llamada corta a Haiku por reporte, sin herramientas, para el titular y tres
  frases. Los topes son por proyecto (el diario, hasta 31 al mes en cada uno). Las cifras y las listas
  las saca el código; una frase de Haiku con un número que no esté en lo que se le dio se descarta.
  A Claude se le dice además que no dé por cumplido un objetivo abierto. Como red, se descarta la
  frase que lo nombra y lo da por cumplido, o que dice «objetivo cumplido» sin que haya ninguno; no
  entiende cualquier forma de decirlo. Si
  la llamada falla, el reporte sale sin frases y no se reintenta.
- **Qué va a Claude:** el nombre del proyecto, cuántas tareas se cerraron, el título de cada una y la
  primera línea de lo que dice su entrega, cuántas cosas esperan tu respuesta y sus títulos, y los
  objetivos con su avance y si están abiertos o cumplidos. No van los tokens ni tus conversaciones.
  «Preguntar en un chat» manda además el reporte entero a esa conversación.
- **En pausa:** con el apagado suave o total del Automode o el proyecto en pausa, los automáticos esperan.
  Al reanudar sale como mucho uno de cada tipo, el del último periodo terminado: nunca los atrasados.
  «Hacer uno ahora» sí funciona en pausa, porque lo pides tú. La vista dice cuántos tokens gastó el último.
- **Preguntar:** «Preguntar en un chat» abre una conversación sobre ese reporte; Claude lo recibe con
  tu primer mensaje.

## Objetivos

«Más» → «Objetivos»: un árbol por proyecto con cuatro plazos (destino, mes, semana y día). Un
objetivo cuelga solo de otro de plazo más largo. El progreso es tareas hechas sobre tareas colgadas,
contando las de todo lo que cuelga de él. Arriba sale lo que toca ahora y lo que sigue; abajo, en
«Todos los objetivos», se añaden, se cambian y se cuelgan las tareas (también desde su ficha).

- **Propuestos:** un objetivo propuesto se acepta o descarta en la vista o en el Feed («Nuevo
  objetivo»). «Cambiar» descarta la propuesta y guarda tu motivo en su historial; para tener otra,
  pídesela a Claude.
- **Siguientes objetivos:** cuando los objetivos activos de un proyecto van de media por el 90 % o más
  (sin contar el destino, y sin ninguno de mes por debajo de la mitad), o ya están todos logrados, el
  Feed pregunta qué sigue con hasta tres para elegir. Uno con cifra cuenta por su cifra, no por sus
  tareas. El elegido, o el tuyo con tus palabras, queda activo a un mes y con su primera tarea.
  Si el proyecto está centrado en otros, se suma a ellos. Pregunta como mucho una vez cada 14 días por
  proyecto, usa tu suscripción y se apaga en Ajustes.
- **«Aún no toca»:** con objetivos activos en el proyecto, puedes apartar una carta del Feed porque
  antes va otra cosa. Nada se aparta solo. Vuelve a los 14 días, con «Verla ya» o, si su tarea tiene
  fecha, 72 horas antes. No sale en permisos, en lo que la pregunta o su tarea marcan como legal ni
  con la fecha a menos de 72 horas; una pregunta legal sin marcar sí se puede apartar.
- **Tareas de un objetivo que ya no sigue:** las tareas automáticas no arrancan las de un objetivo
  abandonado o sustituido, ni las de lo que cuelga de él, y dicen cuál es. Para que arranquen,
  cuélgalas de otro objetivo desde su ficha. Un objetivo propuesto no las para.
- **Terminal:** `bandeja objetivos arbol --scope <proyecto>`, `validar` y
  `cambiar --id <id> --data '{…}' --by <rol> --motivo <por qué> --origen <de dónde>`. Cada cambio
  queda en el historial del objetivo.
- **Quién manda:** lo que decides tú (`decidedBy: yo`) no lo cambia Claude por su cuenta. Una tarea
  automática no escribe como tú y, de un objetivo que no haya propuesto ella, solo anota el avance.

No gasta suscripción. Claude los lee con `bandeja objetivos arbol` (colección `goals`).

Extensiones: con `[ext.objetivos] solo_vista = true` se cargan solo la vista y sus rutas de lectura y
decisión, sin edición, cartas ni «Aún no toca», para quien trae las suyas; `quien`, `origen`,
`grupo` y `despues` cambian el nombre de la persona y el sitio en la barra.
