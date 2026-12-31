# Actualizar tu Scroll Builder sin perder lo tuyo

Este fichero es **el encargo** que le das a tu propio Claude (desde tu Scroll Builder, como una tarea o un
chat) cuando hay una versión nueva. Viaja con el código: cada versión trae sus instrucciones.
Pega esto: «Haz `git fetch upstream`, lee `ACTUALIZAR.md` de la versión nueva (`git show upstream/main:ACTUALIZAR.md`) y haz la actualización». Así sigues el encargo de la versión nueva, no el de la que tienes.

## Cómo debe estar montado tu Scroll Builder (una vez)
- **Lo tuyo va fuera del núcleo.** Configuración en `~/.config/bandeja/config.toml`, tus datos en
  `~/.local/share/bandeja`, y tus ampliaciones (pestañas, proveedores, reglas, trabajos) como
  **extensión** en tu propia carpeta (skill `adaptar-bandeja`). Todo eso una actualización **no lo toca**.
- **Si lo instalaste desde la URL del repositorio y no has cambiado el código**, no hace falta nada de
  esto: en una terminal, repite el instalador (`curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh`), que actualiza y reinicia solo. `uv tool upgrade`
  no basta, porque se queda en la etiqueta instalada. Si eres el Claude que corre dentro de Scroll Builder, no
  lo ejecutes (reinicia tu propia sesión): dale la orden a la persona.
- **Si lo instalaste desde la URL o desde un `.whl` y quieres cambiar el código**, primero, si se actualiza sola, ejecuta `scrollbuilder actualizar soltar` (si no, seguirá corriendo la versión de antes); después pasa a un clon: `git clone https://github.com/sergimassabates1/scrollbuilder ~/bandeja && cd ~/bandeja && git remote rename origin upstream`, `uv tool install --editable --force .` (con `'.[voz]'` si usas el dictado local) y listo; tu config y tus datos no se tocan.
- **El código es un clon de git** con dos remotos: `upstream` (el repositorio oficial) y, si quieres
  guardar tu copia, `origin` (tu fork). Instalado en modo editable (`uv tool install --editable .`) para
  que lo que haya en la carpeta sea lo que corre.
- **Si has cambiado el núcleo**, esos cambios viven en **tu rama** (`mia`), nunca en `main`. `main` sigue
  a `upstream/main` sin cambios propios. Cuantos menos cambios al núcleo, menos conflictos.

## Si vienes del repositorio antiguo
El repositorio público (`https://github.com/sergimassabates1/scrollbuilder`) empieza **sin historial**: no comparte
commits con una copia antigua, así que unirlo como una actualización normal falla. Tu configuración y tus
datos no cambian.
- **Lo instalaste desde la URL y no has cambiado el código:** vuelve a instalarlo desde la URL del
  repositorio público (con `bandeja[voz]` si usas el dictado local) y reinicia.
- **Tienes un clon con tu rama `mia`:** haz la copia del paso 2. Después clona el repositorio público en una
  carpeta nueva, pon `upstream` apuntando a él y lleva allí solo tus cambios (los commits de `mia` que no
  están en tu `main` antiguo), como parches. No borres el clon antiguo hasta comprobar que todo funciona.
  Sigue desde el paso 5.

## Qué hace quien actualiza (tu Claude)
1. **Comprueba el estado.** `git status` limpio (si no, guarda lo pendiente en un commit en `mia`),
   versión actual (`bandeja --version`; en la 0.1.0 no existe: mira `__version__` en `src/bandeja/__init__.py`) y rama actual.
2. **Haz copia antes de tocar nada:** etiqueta `antes-de-<versión nueva>` en tu rama y copia de la
   carpeta de datos (`~/.local/share/bandeja`) y de `~/.config/bandeja` (sin los secretos en ningún repo).
3. **Trae lo nuevo:** `git fetch upstream` y lee `CHANGELOG.md` (de `upstream/main`) entre tu versión y
   la nueva. Resume en 5 líneas qué cambia para esta persona y qué debe revisar.
4. **Une, sin pisar:** `git switch main && git merge --ff-only upstream/main`; después, en tu rama,
   `git merge main`. Si hay conflictos: **gana lo de la persona** en lo que ella cambió a propósito, y
   **gana lo nuevo** en lo demás; si no puedes distinguirlo, no adivines: deja ese conflicto, di cuál es y
   por qué, y pregúntaselo a la persona con opciones.
5. **Comprueba:** `uv sync`, `uv run pytest -q`, `uv run ruff check .`, y con Scroll Builder ya instalado
   `scrollbuilder doctor`. Prueba también que **su extensión carga** (mira el log de arranque). Si algo falla por
   culpa de la actualización, arréglalo en tu rama (con test); si es del repo oficial, no lo parches
   en silencio: dilo.
6. **No reinicies el servicio tú.** Esta misma tarea corre dentro de Scroll Builder: reiniciarlo corta tu
   propia sesión. Termina con el aviso «Listo; reinicia Scroll Builder (Linux: `systemctl --user restart bandeja`; Mac:
   `launchctl kickstart -k gui/$(id -u)/com.bandeja.serve`) y recarga la página», y la persona lo hace cuando quiera.
7. **Vuelta atrás** (si algo sale mal). **Antes de cambiar de versión**, con la nueva todavía en marcha:
   - quita de `extensiones`, en tu `config.toml`, lo que la versión anterior no tenga, o no arranca:
     `"bandeja.autonomia_ext:extension"` si vuelves a una anterior a la 0.10.0, y además
     `"bandeja.consumo_ext:extension"` si es anterior a la 0.9.0;
   - si añadiste `leer_cuota` a tu `config.toml` y vuelves a una anterior a la 0.10.0, quita esa línea, o no arranca;
   - apaga en Reportes los **diarios** (una versión anterior a la 0.9.0 no los conoce; si la nueva no arranca y los
     tenías encendidos, vuelve a poner la carpeta de datos de la copia del paso 2);
   - si tienes tareas automáticas encendidas, apágalas o revisa sus topes: una anterior a la 0.9.0 tampoco conoce el
     máximo, el techo de la semana ni el reparto propios, y podría gastar más;
   - si vuelves a una anterior a la 0.10.0, tampoco tienes los tres frenos nuevos (repartir por horas, parar al llegar
     al límite y tope por tarea): apaga antes las tareas automáticas o baja sus topes;
   - si vuelves a una anterior a la 0.11.0, tampoco tienes «Solo lo prioritario»: apaga antes las tareas automáticas de
     los proyectos que lo tengan puesto, o empezarán solas también las demás.

   Después, `git switch -c vuelta antes-de-<versión nueva>`, reinstala (`uv tool install --editable --force .`, o
   `'.[voz]'` si usas el dictado local) y reinicia. Por último, **reanuda a mano** (en la ficha de la tarea) lo que un
   freno de gasto dejó en pausa: la versión anterior no lo sigue sola. Los datos de la copia del paso 2 siguen ahí.

   **Si lo instalaste con la orden del README** (no tienes clon ni etiqueta): haz primero lo de la lista de arriba y
   después, en una terminal, pide la versión a la que vuelves (por ejemplo `v0.9.0`):
   `curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | BANDEJA_VERSION=v0.9.0 sh`.
   Cambia el programa y reinicia; tu configuración y tus datos se quedan como estén. Si eres el Claude que corre
   dentro de Scroll Builder, no la ejecutes: dale la orden a la persona.

## Informe final (corto)
Versión de antes y de ahora · 3 novedades que le interesan a esta persona · conflictos resueltos (y
cómo) · lo que debe hacer ella (reiniciar, revisar algo del «Qué debes revisar al actualizar»).

## Reglas que no se rompen
- Nunca lees ni copias credenciales de Claude (`~/.claude`, tokens). Ver `CLAUDE.md`.
- No fuerces nada (`push --force`, `reset --hard`) ni toques `main` con cambios propios.
- No mandes nada fuera (ni tu fork) sin que la persona lo haya pedido.
