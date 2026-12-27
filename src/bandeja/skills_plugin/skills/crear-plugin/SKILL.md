---
name: crear-plugin
description: Crea un plugin de Scroll Builder (una vista nueva con su nombre, descripción, icono y código) a partir de una definición en palabras. Úsala cuando pidan crear, hacer o montar un plugin o una extensión de Scroll Builder, o mejorar uno propio. NO para extensiones Python.
---
# Crear un plugin de Scroll Builder

De una frase a un plugin instalado que se puede abrir. La persona no tiene que saber programar.

1. **Entiende la definición.** Con lo que haya dicho, decide tú lo razonable. Pregunta solo si no se
   sabe para qué sirve (una vez, con opciones).
   **Antes de construir, di lo que no se podrá.** Si la frase pide algo que un plugin no hace (ver «Lo que
   un plugin NO puede» en la guía), dilo en una línea con lo que sí harás. Si pide avisos («avísame cuando…»),
   van con `bandeja.avisar`, nunca solo con un temporizador en la pantalla; di de entrada que el ordenador tiene que
   estar encendido y que no se promete que llegue con Scroll Builder cerrado, aunque active los avisos en ese dispositivo.
2. **Nombre y descripción** (antes de programar, y díselos):
   - nombre ≤ 24 letras, con gancho y autoexplicativo («Caza Ayudas», «Cuentas Claras»);
   - descripción de una frase ≤ 70 letras con lo que consigue la persona;
   - el `id` es el nombre en minúsculas, sin tildes y con «-».
3. **Crea la carpeta:** `bandeja plugin nuevo <id>`, sin `--carpeta`. Deja en
   `~/scrollbuilder-plugins/<id>` un plugin que ya funciona y lo instala. Edítalo ahí. No es código del
   proyecto del chat: aunque otra regla pida rama o worktree, aquí no hay git, ramas ni commits.
   **Lee su `GUIA.md` entera**: formato, puente con la Bandeja, permisos y aspecto. Manda sobre esta skill.
4. **Icono** (nunca se queda el «+» de la plantilla):
   - de serie, escribe tú `icono.svg`: cuadrado, fondo de color, dibujo blanco sencillo, sin letras;
   - si la persona da una imagen o pide una ilustración (o la genera una herramienta de imágenes),
     guárdala como `icono.png` cuadrado de 512 px y **borra `icono.svg`**. Solo puede haber uno.
     Para recortar y convertir sirve `uv run --with pillow python` si no hay otra cosa a mano.
5. **Programa** `index.html` con lo mínimo que cumple la definición: primero la acción principal,
   estados vacío y de error, y que se vea bien a 390 px. Si necesita internet, sigue el camino de la
   guía (`proponer` + `entregar`): no uses `fetch`.
   **¿Pantalla, chat o las dos?** Lo que se mira o se toca, en la pantalla; lo que se pide hablando, en una
   skill del plugin (`skills/<nombre>/SKILL.md`, permiso `chat.skills`), que Claude usa solo en cualquier chat.
   Si quieren preguntar o cambiar en el chat lo que guarda («¿qué tengo mañana?»), declara `datos` (ver la guía).
   Si quieren que **toda la app** sea suya («que al abrirlo sea la agenda de mi peluquería»), añade un `espacio`
   (menú, colores e instrucciones para Claude; ver la guía). Para una sola vista, no.
   Tras crearla o cambiarla: `bandeja plugin instalar <carpeta>`.
6. **README.md:** qué hace y cómo se usa, en cinco líneas. `autor`: lo que diga la persona.
7. **Comprueba:** `bandeja plugin comprobar <carpeta>` sin errores, avisos ni consejos. Si puedes,
   abre `index.html` en un navegador y mira que no falle.
8. **Entrega:** nombre, qué hace y dónde abrirlo («Más» → su nombre). Si pide permisos, di en palabras
   normales qué podrá hacer. Nada de carpetas, rutas, ficheros, comandos, git, ramas, worktrees ni
   commits: la persona puede no saber qué son. Publicar lo decide ella («Plugins» → «Publicar»): no lo
   hagas tú.
