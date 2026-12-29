# Modo simple: concepto y brief

Aprobado por quien mantiene el proyecto el 2026-12-28, mirando la imagen, con dos cambios que ya están aquí:
1. En la barra va **Reuniones** en vez de Demos.
2. En el móvil, el Feed **no lleva el resumen de proyectos**: solo publicaciones, con la estructura de un hilo de Twitter.

Lo dictó y una frase quedó cortada: que el resumen siga en el ordenador es una interpretación.
**Decidido después por el equipo, sin que lo haya visto quien lo aprobó:** el punto de aviso en «Proyectos», la cuenta de los
7 días de «Parado» y qué sale en la barra cuando falta una extensión.
Imágenes: en la Bandeja, una maqueta hecha con código, el estilo real y datos inventados (el repo no lleva binarios
nuevos).

**Para quién:** quien dirige uno o varios negocios y no programa. Entra varias veces al día, casi siempre en el móvil.
**Objetivo:** contestar lo que espera su respuesta. **Secundarios:** ver si cada proyecto avanza hacia su objetivo y
pedir algo nuevo.
**En 5 segundos entiende:** «tengo 3 decisiones y una tiene un proyecto parado». **Siente:** que lo demás ya se está haciendo.

## Intención
- Al entrar se ve qué decidir. Nada más.
- El Feed es solo publicaciones, una detrás de otra. Cómo va cada proyecto está en «Proyectos», a un toque; en el
  ordenador, además, a la derecha.
- Nada técnico desaparece: está en «Más», bajo «Avanzado», con su nombre de siempre (salvo «Todas», que pasa a «Tareas»).
- Lo técnico aparece sin buscarlo solo si pide algo a la persona, y entonces es un post del Feed.

## Qué va dónde

| Hoy | Con el modo simple | Por qué |
|---|---|---|
| Feed | **A la vista**, es la entrada | Es donde se decide |
| Objetivos | **Se une** en «Proyectos» | Un objetivo sin saber si avanza no dice nada |
| En directo: quién trabaja y en qué | **Se une** en «Proyectos», como «Ahora: …» | Basta una frase por proyecto |
| En directo: reparto, límites, equipo, círculo | **Avanzado** | Es ajustar la máquina |
| Demos | En «Más» | Lo que se puede probar ya llega como publicación y en su proyecto |
| Chat | En «Más» | Se pide y se contesta desde el Feed; la conversación es el detalle |
| Consumo | **Se une:** anillo arriba y, al tocarlo, si llega a fin de semana. Los tokens, en **Avanzado** | La persona pregunta «¿me llega?», no cuántos tokens |
| Reuniones | **A la vista** | Lo elige quien mantiene el proyecto: es de lo que usa quien dirige |
| Ajustes: idioma, avisos, móvil, cuenta, voz | En «Más» → Ajustes | Se toca una vez |
| Ajustes: modelos, permisos, GitHub, comprobaciones, limpieza | **Avanzado** | Técnico |
| Terminal, Integraciones, Plugins, Tareas (hoy «Todas»), Autonomía, Reportes | **Avanzado** | Técnico o de consulta rara |
| Vistas de extensiones y plugins, y cualquier otra que no salga aquí | **Avanzado**, en su propio grupo, «Plugins», con su nombre | Ninguna vista se pierde |
| Buscador (Ctrl K), chinchetas, espacios, «Contar un fallo» | Igual que hoy | Lo fijado sigue fijado |
| Modelo, esfuerzo, rama y carpeta dentro del chat | Se quedan dentro del chat | El chat ya no es la entrada |

Publicar, ramas y comandos: `publicar-sin-github.md` (propuesta en revisión, PR 120). El micrófono: `microfono-concepto.md`; aquí no cambia.

## Pantallas
1. **Entrada (Feed).** Arriba «Feed · 3 decisiones» y el anillo del plan. Debajo, solo publicaciones. Cada una: el logo del
   proyecto (32 px) en su columna a la izquierda y, a su derecha y alineado en la misma línea, todo lo demás (nombre y hora,
   la decisión, el porqué, las respuestas); 1 px entre una y otra, de lado a lado. Sin cajas ni bloques entre medias.
   **En el ordenador** (desde 1000 px de ancho), la misma publicación y, a la derecha del Feed, «Tus proyectos»: una fila de 44 px por proyecto
   (logo de 24, nombre, objetivo, «Avanza» o «Parado»), tres como mucho, primero los parados, y «Ver los 8».
2. **Proyectos.** Por proyecto, el «Objetivo en grande» de `DESIGN.md` con el titular a 20 px: nombre y estado, objetivo,
   pasos en tramos, «3 de 5 pasos hechos · para el 31 de enero», «Cambiar» y «Ahora: …».
3. **Un proyecto.** El mismo bloque, lo que te espera de él y lo hecho esta semana, con «Probar» si hay demo.
4. **Cambiar un objetivo.** En el sitio: el texto, la fecha, «Guardar» y «Cancelar».
5. **«Más».** Chat, Demos y Ajustes; «Avanzado», todo a la vista en dos columnas; y un interruptor, «Chat y En directo
   en la barra», que devuelve la barra de hoy y pasa Proyectos y Reuniones a «Más» (el interruptor lo
   dice). Solo cambia la barra.

**Barra del móvil:** Feed · Proyectos · micrófono · Reuniones · Más. **En el ordenador:** los mismos destinos con su nombre
siempre visible (88 px en vez de 56) y, abajo, el «Chat acoplado» para pedir algo, en el Feed y en Proyectos.

**Dos cuidados con Reuniones en la barra:** hoy su icono es un micrófono y quedaría al lado del botón de micrófono, así que
en la barra lleva una onda de voz; y es un plugin de serie que puede no estar o estar
apagado: entonces su sitio lo ocupa Demos y, si tampoco está, Chat.
**Sin el Feed o sin Objetivos** (una instalación antigua puede no tenerlos), la barra sencilla ni se ofrece ni se aplica:
sigue la de hoy. Nadie llega a una pantalla que pida editar un fichero.

## Reglas
- **Estado:** con algo en marcha, siempre «Avanza». Sin nada en marcha, «Parado» si espera una respuesta o si no se ha
  terminado nada de su objetivo en 7 días, contados desde lo último terminado o, si no hay nada, desde que se puso el
  objetivo; si no, «Avanza». Sin objetivo no hay estado. Si lo para una pregunta, el post lo dice («espera tu respuesta
  para seguir») y va el primero (no entra en el primer corte: ver «Después»).
- **Aviso de parado:** «Proyectos» lleva el punto de aviso de siempre si hay algún proyecto parado, con pregunta o sin ella.
- **Pasos, no porcentaje:** los tramos cuentan tareas del objetivo, no el objetivo. Si el objetivo tiene una cifra medida,
  se dice la cifra («4 de 10 guarderías»); si no, solo los pasos. Con más de 12 pasos los tramos no se distinguen: barra
  continua, siempre con «15 de 40 pasos hechos» al lado para que no se lea como lo que falta del objetivo.
- **Al cambiar un objetivo:** «Claude revisa los pasos» solo sale si de verdad se le encarga. Si no, «Objetivo guardado».
- **Plan:** sin frase en el móvil mientras llegue. Si al ritmo de hoy no llega, un post lo dice y qué se puede hacer. Sin
  dato para calcularlo, no se dice nada.
- **Permisos, avisos y fallos que piden algo a la persona no se esconden nunca:** van al Feed. A «Avanzado» solo va la
  lista de permisos ya dados.
- **Quién lo ve:** de serie en las instalaciones nuevas. En las que ya existen, al actualizar: el Feed como hilo llega a
  quien tiene el Feed, y la vista «Proyectos», a quien tiene Objetivos; actualizar no enciende ninguna extensión. «Más» se
  reordena en todas. La barra no cambia sin un sí: un post, una sola vez, enseña un dibujo de la barra nueva y ofrece «Probar» o «Seguir como
  ahora». Se guarda en la instalación, igual en el móvil y en el ordenador.
- **Vacíos:** sin decisiones, «Nada que decidir. Claude sigue» (solo si hay algo en marcha); sin proyectos, la bienvenida;
  sin objetivo, «Ponle un objetivo» en «Proyectos».

## Estilo
Fila de lista, post, «Objetivo en grande», anillo, chips, «Chat acoplado» y hoja «Más», con sus variables. Se añaden a
`DESIGN.md` al construir: la publicación con el logo en su columna (sustituye a la de «El Feed»), la caja «Tus proyectos» del
ordenador, los tramos de pasos, las dos columnas de «Avanzado» y la barra lateral
con nombres. **No se hace:** panel de cifras, segundo color, tarjetas dentro de tarjetas, un asistente que explique el modo.

**Medido en la maqueta:** sin moverse caben enteras, con sus respuestas, dos decisiones a 375×667 y tres a 390×844; antes de
quitar el resumen, una a 375. Todo el contenido de una publicación empieza en la misma línea (60 px). Con más de tres
proyectos, «Proyectos» se desplaza.

## Prueba del concepto (simulada)
**Es de la versión anterior a la aprobada:** Demos en la barra y el resumen de proyectos encima del Feed del móvil. La
aprobada no la ha probado nadie todavía. Jueces IA nuevos, sin ver el brief, manejando la maqueta a toques; criterios escritos antes. **No son personas:** orienta,
no demuestra. La maqueta contesta siempre bien, tiene tres proyectos y no enseña Ajustes por dentro ni rama o carpeta.

| | Ronda 1 | Ronda 2, corregida | Umbral |
|---|---|---|---|
| 3 founders, 5 encargos cada uno, sin abrir un chat | 15 de 15 | 15 de 15 | 13 de 15 |
| 1 técnico por ronda: terminal y modelo | 2 toques cada uno | 2 toques cada uno | 2 o menos |
| Frase del plan «Tienes Claude hasta el lunes» | | **1 de 2, no pasa** | 2 de 2 |

**Se corrigió:** la barra continua parecía lo que falta para el objetivo (ahora, tramos); el interruptor no decía qué
hacía; al volver a la barra de hoy se perdía Proyectos.
**Sigue sin resolver:** nadie entendió «queda 62 %»; la frase del móvil se quitó y la nueva del ordenador («Claude tiene
para toda la semana») está sin probar. «Feed» y la ★ no se entienden solos. El micrófono marca el proyecto que se
está viendo y 4 de 4 jueces de móvil avisaron de que así se pide al negocio equivocado: lo decide su propio brief.

## Primer corte (días) y su prueba
Las tres pueden ir a la vez, sin dejar huecos (la lectura de estado la hace la 3; la usan la 2 y el punto de aviso de la 1): hasta que esté la 3, «Proyectos» abre la vista Objetivos de hoy. En el móvil,
Chat no sale de la barra antes de que esté el micrófono; en el ordenador, sigue en la barra lateral hasta que se pueda pedir
desde el Feed.

1. **La barra y «Más».** Destinos (Feed, Proyectos, Reuniones, Más), «Avanzado» y el interruptor (`nav-movil.js`, `tablero.js`). *Prueba (navegador, 375 y 1280):* cada vista de hoy se abre en 2 toques o menos con el
   interruptor en los dos lados; la barra de una instalación que ya existe no cambia sin un sí; una vista de extensión
   desconocida y las fijadas siguen saliendo; sin Reuniones, o con él apagado, sale Demos, y sin los dos, Chat; sin el Feed o sin Objetivos no
   hay oferta y la barra es la de hoy; con un proyecto parado sale el punto en «Proyectos» y sin ninguno, no.
2. **El Feed como un hilo.** La publicación con el logo en su columna, en los dos tamaños, y «Tus proyectos» solo en el
   ordenador, con la misma lectura de estado, objetivo y pasos que la 3. *Prueba:* a 375 no sale el resumen; todo el
   contenido de una publicación empieza en la misma línea; las respuestas de la primera caben sin moverse a 375×667; los casos
   avanza, parado, sin objetivo y sin proyectos; sin nada en marcha, una tarea terminada ayer y una pregunta que bloquea dan «Parado»; un objetivo puesto hoy no
   sale «Parado»; con trabajo en marcha y nada terminado en 8 días, «Avanza»; de 8
   proyectos salen 3, con los parados delante, y «Ver los 8».
3. **La vista «Proyectos».** Objetivo en grande, cambiarlo en el sitio (`PATCH /api/arbol/{id}`) y el detalle. *Prueba:*
   cambiar texto y fecha, que siga tras recargar y que un cambio hecho a la vez en otro sitio no se pise.

**Después, lo primero:** que la pregunta que para un proyecto lo diga («espera tu respuesta para seguir») y vaya la primera.
Sin el resumen en el móvil, es lo que hace que se vea al entrar. Necesita las piezas 2 y 3 juntas. *Prueba:* con dos preguntas, la
que para un proyecto sale antes aunque sea más nueva, y al contestarla se quita la frase.
**Después:** «Feed · 3 decisiones» y «Nada que decidir. Claude sigue»; «Todas» pasa a «Tareas»; «Modelos» y «Permisos» como
entradas de «Avanzado»; la caja de pedir en el ordenador (con el micrófono ya hecho), el aviso del plan y separar Ajustes en dos.

**Oráculo de lo construido:** los mismos 5 encargos sobre la app real, con jueces nuevos y el mismo umbral, antes de publicar la versión que lo lleva (las instalaciones nuevas bajan la última versión publicada, no `main`); y, en cuanto se
pueda, 3 personas que no programen. Esa es la prueba que cuenta.
