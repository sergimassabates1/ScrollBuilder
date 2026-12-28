# Modo simple: concepto y brief

Propuesta, 2026-12-28. No hay nada construido y la imagen espera el visto bueno de quien mantiene el proyecto.
Imágenes: en la Bandeja, una maqueta hecha con código, el estilo real y datos inventados (el repo no lleva binarios
nuevos).

**Para quién:** quien dirige uno o varios negocios y no programa. Entra varias veces al día, casi siempre en el móvil.
**Objetivo:** contestar lo que espera su respuesta. **Secundarios:** ver si cada proyecto avanza hacia su objetivo y
pedir algo nuevo.
**En 5 segundos entiende:** «tengo 3 decisiones y un proyecto parado». **Siente:** que lo demás ya se está haciendo.

## Intención
- Al entrar se ve qué decidir, cómo va cada proyecto y su objetivo. Nada más.
- El Feed sigue siendo el Feed: los proyectos son tres líneas, no un panel.
- Nada técnico desaparece: está en «Más», bajo «Avanzado», con su nombre de siempre.
- Lo técnico aparece sin buscarlo solo si pide algo a la persona, y entonces es un post del Feed.

## Qué va dónde

| Hoy | Con el modo simple | Por qué |
|---|---|---|
| Feed | **A la vista**, es la entrada | Es donde se decide |
| Objetivos | **Se une** en «Proyectos» | Un objetivo sin saber si avanza no dice nada |
| En directo: quién trabaja y en qué | **Se une** en «Proyectos», como «Ahora: …» | Basta una frase por proyecto |
| En directo: reparto, límites, equipo, círculo | **Avanzado** | Es ajustar la máquina |
| Demos | **A la vista** | Es lo que ya se puede probar |
| Chat | En «Más» | Se pide y se contesta desde el Feed; la conversación es el detalle |
| Consumo | **Se une:** anillo arriba y, al tocarlo, si llega a fin de semana. Los tokens, en **Avanzado** | La persona pregunta «¿me llega?», no cuántos tokens |
| Reuniones | En «Más» | Sirve a quien no programa, pero no a diario |
| Ajustes: idioma, avisos, móvil, cuenta, voz | En «Más» → Ajustes | Se toca una vez |
| Ajustes: modelos, permisos, GitHub, comprobaciones, limpieza | **Avanzado** | Técnico |
| Terminal, Integraciones, Plugins, Tareas (hoy «Todas»), Autonomía, Reportes | **Avanzado** | Técnico o de consulta rara |
| Vistas de extensiones y plugins, y cualquier otra que no salga aquí | **Avanzado**, al final, con su nombre | Ninguna vista se pierde |
| Buscador (Ctrl K), chinchetas, espacios, «Contar un fallo» | Igual que hoy | Lo fijado sigue fijado |
| Modelo, esfuerzo, rama y carpeta dentro del chat | Se quedan dentro del chat | El chat ya no es la entrada |

Publicar, ramas y comandos: `publicar-sin-github.md` (propuesta en revisión, PR 120). El micrófono: `microfono-concepto.md`; aquí no cambia.

## Pantallas
1. **Entrada (Feed).** Arriba «Feed · 3 decisiones» y el anillo del plan. Debajo, «Tus proyectos»: una caja con una fila
   de 44 px por proyecto (logo de 24, nombre, objetivo, «Avanza» o «Parado»). Tres como mucho, primero los parados, y «Ver los 8». Se
   desplaza con el Feed. Después, los posts de siempre. En el ordenador, la caja va a la derecha del Feed.
2. **Proyectos.** Por proyecto, el «Objetivo en grande» de `DESIGN.md` con el titular a 20 px: nombre y estado, objetivo,
   pasos en tramos, «3 de 5 pasos hechos · para el 31 de enero», «Cambiar» y «Ahora: …».
3. **Un proyecto.** El mismo bloque, lo que te espera de él y lo hecho esta semana, con «Probar» si hay demo.
4. **Cambiar un objetivo.** En el sitio: el texto, la fecha, «Guardar» y «Cancelar».
5. **«Más».** Chat, Reuniones y Ajustes; «Avanzado», todo a la vista en dos columnas; y un interruptor, «Chat y En directo
   en la barra», que devuelve la barra de hoy y pasa Proyectos y Demos a «Más». Solo cambia la barra: «Tus proyectos»
   sigue en el Feed.

**Barra del móvil:** Feed · Proyectos · micrófono · Demos · Más. **En el ordenador:** los mismos destinos con su nombre
siempre visible (88 px en vez de 56) y, abajo, el «Chat acoplado» para pedir algo, en el Feed y en Proyectos.

## Reglas
- **Estado:** «Parado» si no hay nada en marcha y espera una respuesta, o si no se ha terminado nada de su objetivo en 7
  días. «Avanza» si no. Si lo para una pregunta, el post lo dice («espera tu respuesta para seguir») y va el primero.
- **Pasos, no porcentaje:** los tramos cuentan tareas del objetivo, no el objetivo. Si el objetivo tiene una cifra medida,
  se dice la cifra («4 de 10 guarderías»); si no, solo los pasos.
- **Al cambiar un objetivo:** «Claude revisa los pasos» solo sale si de verdad se le encarga. Si no, «Objetivo guardado».
- **Plan:** sin frase en el móvil mientras llegue. Si al ritmo de hoy no llega, un post lo dice y qué se puede hacer. Sin
  dato para calcularlo, no se dice nada.
- **Permisos, avisos y fallos que piden algo a la persona no se esconden nunca:** van al Feed. A «Avanzado» solo va la
  lista de permisos ya dados.
- **Quién lo ve:** de serie en las instalaciones nuevas. En las que ya existen, la barra no cambia: un post,
  una sola vez, enseña la imagen y ofrece «Probar» o «Seguir como ahora». Se guarda en la instalación, igual en el móvil y en el ordenador.
- **Vacíos:** sin decisiones, «Nada que decidir. Claude sigue» (solo si hay algo en marcha); sin proyectos, la bienvenida;
  sin objetivo, «Ponle un objetivo» en su fila.

## Estilo
Fila de lista, post, «Objetivo en grande», anillo, chips, «Chat acoplado» y hoja «Más», con sus variables. Se añaden a
`DESIGN.md` al construir: la caja «Tus proyectos», los tramos de pasos, las dos columnas de «Avanzado» y la barra lateral
con nombres. **No se hace:** panel de cifras, segundo color, tarjetas dentro de tarjetas, un asistente que explique el modo.

**Medido en la maqueta:** «Tus proyectos» ocupa 146 px; el Feed conserva el 74 % de su alto a 375×667 y el 80 % a 390×844,
y las respuestas de la primera decisión se ven enteras sin moverse. Con más de tres proyectos, «Proyectos» se desplaza.

## Prueba del concepto (simulada)
Jueces IA nuevos, sin ver el brief, manejando la maqueta a toques; criterios escritos antes. **No son personas:** orienta,
no demuestra. La maqueta contesta siempre bien, tiene tres proyectos y no enseña Ajustes por dentro ni rama o carpeta.

| | Ronda 1 | Ronda 2, corregida | Umbral |
|---|---|---|---|
| 3 founders, 5 encargos cada uno, sin abrir un chat | 15 de 15 | 15 de 15 | 13 de 15 |
| 1 técnico por ronda: terminal y modelo | 2 toques cada uno | 2 toques cada uno | 2 o menos |
| Frase del plan «Tienes Claude hasta el lunes» | | **1 de 2, no pasa** | 2 de 2 |

**Se corrigió:** la barra continua parecía lo que falta para el objetivo (ahora, tramos); el interruptor no decía qué
hacía; al volver a la barra de hoy se perdía Proyectos.
**Sigue sin resolver:** nadie entendió «queda 62 %»; la frase del móvil se quitó y la nueva del ordenador («Claude tiene
para toda la semana») está sin probar. «Feed», «Demos» y la ★ no se entienden solos. El micrófono marca el proyecto que se
está viendo y 4 de 4 jueces de móvil avisaron de que así se pide al negocio equivocado: lo decide su propio brief.

## Primer corte (días) y su prueba
Las tres pueden ir a la vez, sin dejar huecos: hasta que esté la 3, «Proyectos» abre la vista Objetivos de hoy. En el móvil,
Chat no sale de la barra antes de que esté el micrófono; en el ordenador, sigue en la barra lateral hasta que se pueda pedir
desde el Feed.

1. **La barra y «Más».** Destinos, «Avanzado» y el interruptor (`nav-movil.js`, `tablero.js`). «Modelos» y «Permisos»
   abren Ajustes en su sitio. *Prueba (navegador, 375 y 1280):* cada vista de hoy se abre en 2 toques o menos con el
   interruptor en los dos lados; una instalación que ya existe no cambia sin un sí; una vista de extensión desconocida y las fijadas siguen saliendo.
2. **«Tus proyectos» en la entrada.** Una sola lectura con objetivo, estado y pasos de cada proyecto. *Prueba:* los casos
   avanza, parado, sin objetivo y sin proyectos; una tarea terminada ayer y una pregunta que bloquea dan «Parado»; de 8
   proyectos salen 3, con los parados delante, y «Ver los 8»; el Feed conserva el 70 % a 375×667.
3. **La vista «Proyectos».** Objetivo en grande, cambiarlo en el sitio (`PATCH /api/arbol/{id}`) y el detalle. *Prueba:*
   cambiar texto y fecha, que siga tras recargar y que un cambio hecho a la vez en otro sitio no se pise.

**Después:** la caja de pedir en el ordenador (con el micrófono ya hecho), el aviso del plan y separar Ajustes en dos.

**Oráculo de lo construido:** los mismos 5 encargos sobre la app real, con jueces nuevos y el mismo umbral; y, en cuanto se
pueda, 3 personas que no programen. Esa es la prueba que cuenta.
