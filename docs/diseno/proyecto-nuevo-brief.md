# Brief: crear un proyecto hablando

Concepto: `proyecto-nuevo-concepto.md`. Móvil primero; en escritorio, la misma columna centrada (560 px máx.).

- **Para quién:** quien tiene una idea o un proyecto y no quiere rellenar nada. Llega desde el «+» de la barra.
- **Objetivo:** pulsar «Crear proyecto». Secundario: corregir lo que no le guste.
- **En 5 segundos:** entiende que solo tiene que contarlo; siente que es fácil.

## La entrada: barra sobre la caja de texto
`.chip` con el punto de color de cada proyecto: los tres de uso más reciente, «Ver más» (el resto, «Sin proyecto» y
añadir una carpeta) y «+». Una sola línea. El elegido siempre se ve. En una conversación empezada, tocar otro
proyecto abre una nueva en él.

## Los cuatro pasos
| Paso | Qué se ve | Texto (es / en) |
|---|---|---|
| 1. Pregunta | Pregunta a 28 px, una línea de apoyo y la caja de dictado | «¿Qué quieres crear?» / "What do you want to create?" · «Cuéntame la idea, para quién es y qué quieres conseguir.» / "Tell me the idea, who it's for and what you want to achieve." |
| 2. Empieza la marca | Nombre, tres colores y los datos en píldoras; la siguiente pregunta; el dictado; el botón | «¿Qué quieres conseguir primero?» / "What do you want to achieve first?" · «Crear logo y marca» / "Create logo and brand" |
| 3. Se crea | Logo en boceto y tres líneas con su estado real | «Creando tu marca» / "Creating your brand" · «Colores y letra», «Logo», «Página web» / "Colors and type", "Logo", "Web page" |
| 4. Listo | Logo, colores, vista previa de la landing y objetivo; el botón | «Otra marca» / "Another brand" · «Crear proyecto» / "Create project" |

## Reglas
- **Datos:** nombre, idea, de cero o ya empezado, empresa o personal, unido a otro proyecto y objetivos. Salen de lo
  que se cuenta; lo que no se dice queda vacío, nunca se inventa.
- **Preguntas:** solo por lo que falte, de una en una y dos como mucho. «Unido a» no se pregunta.
- **Corregir:** cada dato se toca o se dice. También vale escribir en todo el recorrido.
- **«Crear logo y marca»** se activa con nombre e idea. Si no hay nombre, se propone uno y se marca como propuesto.
- **Espera:** meta, 30 s para el paso 3. El tiempo que se enseña es el medido, no la meta. A los 45 s se puede
  seguir: lo que falte llega después y se dice.
- **Si algo falla:** se dice qué y se ofrece reintentar esa pieza; lo demás no se pierde.
- **Ya empezado:** se elige su carpeta al final, y la marca parte de la que ya tenga.
- **Personal:** icono y un color; sin landing. El botón dice «Crear icono» / "Create icon".
- **La landing** se guarda en la carpeta del proyecto. No se publica. No lleva cifras, clientes ni opiniones
  inventadas.
- **Crear es de la persona:** Claude propone y su botón crea. Hasta entonces, ni carpeta ni proyecto.
- **Recargar** no pierde nada; salir a medias deja un borrador.

## Estilo
Componentes de `DESIGN.md`: `.chip`, `.btn.pri`, la caja de dictado del chat, tarjeta de 1 px con radio 16. Nuevo, y
se añade a `DESIGN.md` al construirlo: la pregunta en pantalla, las tres muestras de color y la lista de estado de la
espera. Los colores de la marca de la persona solo salen en sus muestras, su logo y su landing, nunca en la app.
Con `prefers-reduced-motion`, el logo aparece sin dibujarse.

## Qué no se hace
Pasos numerados, barra de progreso inventada, confeti, dos botones principales a la vez ni otra pantalla de entrada
aparte del micrófono del Feed: ese micrófono también puede empezar aquí.

## Oráculo
- 8 de 10 audios de prueba acaban en un proyecto creado con los datos bien, con dos preguntas o menos y 0 datos
  inventados.
- Prueba de 5 s sobre el paso 1: 2 de 2 jueces ciegos dicen que hay que contar la idea.
- A 390×844 y 375×667, cada paso cabe sin desplazarse y su botón se ve.
