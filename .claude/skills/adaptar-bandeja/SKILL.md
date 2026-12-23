---
name: adaptar-bandeja
description: Añade a la bandeja un proveedor (voz, imágenes…), una pestaña, una ruta de la API, un trabajo programado o una regla para Claude como EXTENSIÓN, sin tocar el núcleo. Úsala cuando la persona diga «añade una pestaña/proveedor/botón…», «quiero que la bandeja haga X» o «adáptala a mi caso». No uses para arreglar un fallo del núcleo ni para instalar la bandeja (eso es el README).
---

# Adaptar la bandeja con una extensión

Una extensión es un paquete Python **aparte** (en la carpeta de la persona, p. ej. `~/bandeja-ext/`)
con un objeto `bandeja.extensiones.Extension`. La bandeja la carga desde `config.toml`. Así las
actualizaciones del núcleo no pisan lo suyo. Referencia completa:
`docs/extensiones.md` y `src/bandeja/extensiones.py` (los campos de `Extension`, `Vista`, `Trabajo`,
`Proveedor` y `Nucleo` están documentados ahí).

## Reglas (de `CLAUDE.md`, no se negocian)
- La extensión **no lee ni guarda credenciales de Claude** (`~/.claude`, tokens, llavero) ni abre
  acceso a otra persona con la sesión de la bandeja. Si lo que piden exige eso, di que no se puede y por qué.
- No toques `src/bandeja/`. Si algo del núcleo impide lo que piden, dilo con el motivo concreto y propón el cambio mínimo aparte, con test.
- Claves de proveedores en la nube: no las escribas en el código ni en `config.toml`; el núcleo las
  guarda en Ajustes → Integraciones (`~/.config/bandeja/secretos/claves.json`).

## Antes: ¿basta un plugin?
Si piden una vista que solo lee tareas, guarda sus propios datos o deja un borrador en el chat, haz un **plugin**, no una
extensión: `bandeja plugin nuevo <id>` y sigue la `GUIA.md` que crea. No necesita Python ni reiniciar, y se
puede compartir. No lo publiques tú: publicarlo lo confirma la persona. Si necesita internet, rutas, trabajos o
proveedores, sigue con una extensión.

## Pasos
1. **Aclara lo mínimo** que falte (qué debe verse o hacerse, y dónde). Si está claro, no preguntes.
2. **Elige la pieza** según lo que piden:

   | La persona quiere… | Campo de `Extension` |
   |---|---|
   | Una pestaña con su vista | `vistas=[Vista(id, nombre, script)]` + `estaticos=` (carpeta con el JS/CSS; se sirve en `/ext/<nombre>/`) |
   | Datos nuevos para la web o la API | `rutas=` (usa `Nucleo.protegido(False)` para leer, `True` si escribe) y `colecciones=` si la web debe refrescarlas |
   | Algo que se repite (cada hora, cada día) | `trabajos=[Trabajo(nombre, fn, cada_minutos=…)]` |
   | Otra forma de transcribir voz u otra capacidad | `proveedores=[Proveedor(capacidad="voz", …)]` |
   | Que Claude siga una norma en todas las sesiones | `reglas=["…"]` |
   | Variables de entorno para cada run | `entorno_run=` |

3. **Crea el paquete** (si no existe) en la carpeta de la persona, fuera de este repo:
   `pyproject.toml` (build `hatchling`, dependencia `bandeja`, `packages = ["src/<paquete>"]`) y
   `src/<paquete>/__init__.py` con `extension = Extension(nombre="…", …)`. Los ids (nombre,
   vista) usan minúsculas, cifras, `-` y `_`, y una vista no puede llamarse como las del núcleo
   (`bandeja`, `chat`, `ajustes`, `silla`, `directo`, `empresas`, `roles`, `crono`, `todas`).
4. **La vista web** (`web/<id>.js`) se registra así:
   ```js
   BandejaExt.vista("hola", { montar(donde) { BandejaExt.api("/api/hola").then((r) => { donde.textContent = r.hola; }); } });
   ```
   Sale en «Más» (Ctrl K) y se abre en un panel de hasta 980 px; en el móvil, completa. Si la quieren en la
   barra lateral desde el principio, `Vista(..., fijada=True)`; si no, basta con la chincheta.
   Pinta con `textContent` o escapando todo: nunca pegues datos en `innerHTML` sin escapar (XSS).
5. **Test** de la extensión en su propio paquete (pytest + `starlette.testclient.TestClient` o llamando a
   las funciones). Sin gastar suscripción: no lances `claude` de verdad en tests.
6. **Instálala y actívala.** Los dos cambios van juntos:
   - Reinstala la bandeja con la extensión dentro de su mismo entorno:
     `uv tool install git+https://github.com/sergimassabates1/scrollbuilder --reinstall --with-editable <carpeta-de-la-extensión>`.
     Si la tiene instalada desde un clon, dentro de la carpeta del clon usa `.` en vez de la URL (con
     `--editable` si así la instaló). Repite cada `--with-editable` que ya tuviera y, si usa voz,
     `"bandeja[voz] @ git+https://…"` (desde un clon, `'.[voz]'`).
   - En `~/.config/bandeja/config.toml`: `extensiones = ["<paquete>:extension"]` (y, si necesita
     ajustes, una sección `[ext.<nombre>]`).
   - Reinicia: `systemctl --user restart bandeja` (Linux/WSL) o
     `launchctl kickstart -k gui/$(id -u)/com.bandeja.serve` (Mac).
7. **Compruébalo de verdad:** `bandeja doctor`, abre http://127.0.0.1:8790 y enséñale a la persona
   dónde está lo nuevo (qué vista buscar en «Más», qué pulsar, qué debería ver). Si algo no aparece, mira
   `journalctl --user -u bandeja -n 40` (Mac: `~/.local/state/bandeja/bandeja.log`).

## Al terminar
Dile en dos o tres líneas qué añadiste, dónde vive (ruta de la extensión) y cómo quitarla (borrar
su línea de `extensiones` y reiniciar). No hagas commit en este repo de lo que es de la persona.
