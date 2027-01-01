# Instalación en detalle

[← README](../README.es.md) · [English](instalacion.en.md)

## Probarlo sin instalar

Arranca una copia temporal en un puerto libre de `127.0.0.1` y abre el navegador ya dentro (no hay
contraseña que inventar). El enlace (`/entrar`) no lleva ningún secreto: solo deja pasar, una vez, a
un navegador de tu mismo usuario del equipo.

```bash
uvx --from git+https://github.com/sergimassabates1/scrollbuilder scrollbuilder try
# sin uv:
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh -s -- --try
```

- Usa tu sesión de Claude Code (hace falta `claude` instalado y con sesión) y gasta tu plan o tu saldo de API.
- Su config y sus datos van a una carpeta temporal. **Ctrl+C** (o cerrar la terminal) corta lo que
  hayan dejado en marcha sus conversaciones y la borra. No instala servicio ni toca
  `~/.config/bandeja` ni una instalación que ya tengas, y sus conversaciones tienen prohibido leer
  los secretos de las dos. Al cerrar, si algo no se pudo borrar, dice dónde está.
- Un aviso fijo en la app lo recuerda: «Prueba: al cerrarla se borran chats, tareas y objetivos. Los
  ficheros de tus proyectos se quedan.» También se borra lo creado en un chat sin proyecto (al
  cerrar dice cuántos ficheros eran).
- Sin uv, `--try` baja una copia temporal de uv y de Python y la borra al salir. Con `uvx`, uv guarda
  su caché como siempre.
- Se quedan: el historial que Claude Code guarda de las conversaciones (`~/.claude`) y los cambios
  que los agentes hagan en tus ficheros.
- No hay acceso desde fuera (ni móvil), ni demos, ni dictado local (`--voice` no se aplica).
- Si matan a la fuerza el proceso principal (`kill -9`), el servidor se cierra solo y borra la
  carpeta. Si matan a los dos, `scrollbuilder-try-*` queda en el directorio temporal del sistema.
- Probado en Linux. En Mac y WSL2, no.
- `--no-abrir` no abre el navegador; `--port` elige puerto. Pulsar Intro vuelve a abrir el enlace.
- En WSL2, o en un Mac sin `lsof`, no se puede saber de quién es la conexión: no se abre el
  navegador y la terminal enseña un enlace de un solo uso para copiar.
- `/entrar` confía en la conexión: si compartes con otra persona un proxy tuyo en este equipo (por
  ejemplo `ssh -D`), lo que entre por él cuenta como tuyo. No lo compartas mientras pruebas.
- Un enlace pinchado desde otra web no entra: pégalo en la barra del navegador.

## Paquete `.deb` (Ubuntu y Debian)

[Descargar el `.deb`](https://github.com/sergimassabates1/scrollbuilder/releases/latest/download/Scroll-Builder-linux.deb).
Si el sistema no lo abre: `sudo apt install ./Scroll-Builder-linux.deb`, en la carpeta donde esté. No
hay que bajar otro con cada versión: la primera vez instala la última.

Para comprobar que ha bajado entero, baja también
[`SHA256SUMS`](https://github.com/sergimassabates1/scrollbuilder/releases/latest/download/SHA256SUMS) a la
misma carpeta y ejecuta en ella `sha256sum -c --ignore-missing SHA256SUMS`: tiene que decir
`Scroll-Builder-linux.deb: OK`. Detecta una descarga
rota; no es una firma. Para no fiarte de la release, constrúyelo tú desde su etiqueta y compara la suma.

Desde el menú encuentra Claude Code en el PATH, en `~/.local/bin` y en nvm (la versión de node más nueva
que lo tenga), sin ejecutar tu `.bashrc`.

`deb/build.sh` genera `dist/scrollbuilder_<versión>_all.deb` y `dist/SHA256SUMS` (reproducible: mismo commit,
mismos bytes). Añade «Scroll Builder» al menú de aplicaciones. No lleva el programa: la primera vez
abre una terminal y ejecuta el `install.sh` de siempre (para tu usuario, sin sudo): el de la última versión,
comprobado con su suma, o el que trae el paquete si no puede bajarlo; después arranca
lo instalado y abre la app. Quitar el paquete (`sudo apt remove scrollbuilder`) quita solo el icono;
el programa se quita con `install.sh --uninstall`.

## Descargables para Windows y Mac

En la [última versión](https://github.com/sergimassabates1/scrollbuilder/releases/latest): `ScrollBuilder-Setup.exe`
(Windows) y `Scroll-Builder-mac.dmg` (Mac con Intel o chip de Apple). Al abrirlos, una sola ventana (sin terminal) instala lo que
falte, te pide entrar en Claude en tu navegador y crea tu cuenta, con Google o con usuario y contraseña.

- **Van sin firmar, así que el sistema avisa.** Windows: «Más información» → «Ejecutar de todas formas». Mac:
  cierra el aviso, abre Ajustes del Sistema → Privacidad y seguridad y pulsa «Abrir igualmente».
- **Windows:** si no tienes Ubuntu (WSL2), lo instala Windows, que pide permiso y puede pedir reiniciar; al volver
  sigue solo. El usuario de Ubuntu lo crea el instalador, sin contraseña (para `sudo`: `wsl -u root`).
- **Mac:** arrastra Scroll Builder a Aplicaciones y ábrelo. Si faltan las herramientas de desarrollo de Apple,
  abre su instalador y espera a que termines.
- Después, el mismo icono abre la app. Desinstalar el `.exe` o tirar la app del Mac a la papelera quita
  solo el acceso: el programa se quita con `install.sh --uninstall` (en Windows, dentro de Ubuntu).
- **Los que hay ahora en la descarga son los anteriores y aún abren una terminal:** los de ventana se publican cuando estén probados.
- Las ventanas son nuevas y **todavía no se han probado en un Windows ni en un Mac**. **Tampoco:** que el instalador ponga Ubuntu, Claude Code o las herramientas de Apple, el reinicio de Windows, el inicio
  de sesión real y el uso diario. [Dinos qué falla](https://github.com/sergimassabates1/scrollbuilder/issues).

## Instalarla
Requisitos: Linux, macOS o Windows con WSL2, curl y tu propia cuenta de Claude (plan de pago o API).
[uv](https://docs.astral.sh/uv/) (baja Python 3.13 o posterior si no lo tienes), git y
[Claude Code](https://code.claude.com/docs/en/overview) también hacen falta: si no están, el instalador se
ofrece a ponerlos (con terminal).

**Con un comando** (comprueba todo, instala y configura):

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

Qué hace `install.sh`, en orden: comprueba el sistema (Linux, macOS o WSL2) y git; si falta git, lo
explica, pregunta y lo instala (en Linux con `sudo`, que pide tu contraseña del equipo; en macOS abre la
ventana de Apple y espera); si falta uv, pregunta y usa el instalador oficial de Astral (sin terminal, para
y da la orden); instala con
`uv tool install` la última etiqueta `vX.Y.Z` publicada, o `main` si no hay ninguna; y ejecuta
`scrollbuilder init`. Si falta Claude Code,
pregunta y lanza el instalador oficial de Anthropic (`claude.ai/install.sh`, sin modificar); después te pide
que inicies sesión tú en la página de Anthropic y sigue solo (con tu propia cuenta: plan de pago o API). Scroll
Builder nunca ve ni guarda tus credenciales. `sudo` solo se usa para git. Sin terminal (o con
`--no-interactive`) no pregunta ni instala nada de eso: instala el programa y dice lo que queda. Repetirlo actualiza: respeta los extras (`voz`, `reunion`), no toca
config, usuario ni servicio, y solo reinicia. Si instalaste con `--with`, `--editable` o desde
una carpeta, hace `uv tool upgrade` y, si sigues en una etiqueta vieja, lo dice y da la orden. Si no puede
leer las etiquetas, avisa de que instala `main`.

Si ya hay otro programa llamado `bandeja` (otra herramienta de uv, un Scroll Builder instalado desde otro
repositorio, un ejecutable propio en `~/.local/bin` o un servicio con ese nombre), para sin tocar nada y
dice qué hacer. `--uninstall` apaga primero el acceso por Tailscale y el túnel de Cloudflare; si no puede,
no quita nada y da la orden para apagarlos.

| Opción o variable | Para qué |
|---|---|
| `sh -s -- --try` | Probarlo una vez sin instalar |
| `sh -s -- --dry-run` | Ver qué haría, sin cambiar nada |
| `sh -s -- --uninstall` | Apagar el acceso remoto y quitar el servicio y el programa; tus datos se quedan |
| `sh -s -- --no-interactive` | No preguntar nada (scripts) |
| `BANDEJA_VERSION=v0.4.0` | Instalar esa etiqueta |
| `BANDEJA_ORIGEN=<carpeta o .whl>` | Instalar desde una copia local |

**A mano, con uv:**

```bash
uv tool install git+https://github.com/sergimassabates1/scrollbuilder
scrollbuilder init                         # pregunta usuario y contraseña (12 caracteres o más)
```

Con dictado por voz en tu equipo:

```bash
uv tool install "bandeja[voz] @ git+https://github.com/sergimassabates1/scrollbuilder"
```

Para separar voces en las reuniones, `bandeja[reunion]` en el mismo formato. Si tu terminal no
encuentra `bandeja`, ejecuta `uv tool update-shell` y abre una terminal nueva.

**Desde un clon** (para cambiar el código), dentro de la carpeta clonada:

```bash
uv tool install .                    # o, para cambiarla: uv tool install --editable .
uv tool install '.[voz]'             # con dictado por voz
```

**Desde un archivo, sin GitHub ni git.** Si te han pasado el archivo `bandeja-<versión>-py3-none-any.whl`
(unos 400 KB), no necesitas el repositorio:

```bash
uv tool install ./bandeja-<versión>-py3-none-any.whl     # con voz: uv tool install './bandeja-<versión>-py3-none-any.whl[voz]'
scrollbuilder doctor                                       # dice qué falta (claude, sesión, usuario…) y cómo arreglarlo
scrollbuilder init
```

Para actualizar, instala el archivo nuevo con
`uv tool install --force ./bandeja-<versión nueva>-py3-none-any.whl`; tu config y tus datos
(`~/.config/bandeja`, `~/.local/share/bandeja`) no se tocan. Para quitarla: `uv tool uninstall bandeja`.
El archivo se genera con `uv build` en la carpeta del repositorio (deja el `.whl` y el `.tar.gz` en `dist/`).

`scrollbuilder init` comprueba Python, `uv` y la sesión de `claude`, crea la config y el usuario,
instala el arranque automático (systemd de usuario en Linux y WSL, launchd en Mac) y abre
http://127.0.0.1:8790. No toca tus credenciales de Claude. Si algo falla, lo dice y cómo arreglarlo;
`scrollbuilder doctor` repite las comprobaciones cuando quieras. Si al instalar por primera vez otro programa usa
el 8790, `init` elige el siguiente puerto libre, lo escribe en `port` de tu `config.toml` y lo dice: usa esa
dirección en lugar de la del 8790. En ese caso escribe además un `cookie` propio, para que entrar aquí no cierre
la sesión de otra app en `127.0.0.1`. Una config que ya existe no se cambia. Si la otra app está parada justo al
instalar, `init` se queda con el 8790 y ella no podrá arrancar: instala con la otra en marcha. Con dos apps en
el equipo, ojo con el acceso desde fuera: activar Tailscale publica en el 443 sin mirar si ya había algo, y
desactivarlo lo apaga. Al desinstalar solo se apaga en Tailscale lo que apunta al puerto escrito en tu
`config.toml`; si no se puede leer, no se apaga nada y lo dice. Si en tu puerto contesta el servidor
de otra persona o de otra instalación, no da verde: dice «hay otro servidor en el puerto» y enseña
quién escucha. `scrollbuilder doctor --informe` saca lo mismo sin rutas personales, usuarios, correos,
tokens ni nombre del equipo, para pegarlo en una incidencia.

Sin terminal (un script o un agente): `printf '%s\n' "$CONTRASENA" | bandeja init --no-interactivo
--usuario <nombre> --password-stdin`. Opciones: `--no-servicio` (sin arranque automático) y
`--no-abrir` (sin navegador). Para cambiar la contraseña: `scrollbuilder usuario <nombre>`
(`--password-stdin` la lee de la entrada estándar).

Sin systemd de usuario (contenedores, WSL sin activarlo), `init` avisa, acaba bien (código 0) y dice
que arranques con `scrollbuilder serve`. El navegador solo se abre si hay escritorio (no por SSH).

- **WSL** necesita systemd: añade `[boot]` y `systemd=true` a `/etc/wsl.conf`, ejecuta
  `wsl --shutdown` desde Windows y vuelve a abrir WSL.
- **Safari** no guarda cookies `Secure` por `http://127.0.0.1`: Scroll Builder las manda sin `Secure`
  solo cuando entras por 127.0.0.1 o localhost; por cualquier otro nombre (túnel, Tailscale) van con él.
- Logs: `journalctl --user -u bandeja` en Linux; `~/.local/state/bandeja/bandeja.log` en Mac.
- Probarla sin instalar nada permanente: `scrollbuilder try` (arriba).

## Conectar el móvil (o entrar desde fuera)

De serie Scroll Builder solo se abre en el propio equipo. En **Ajustes → Acceso** hay dos formas de
llegar desde otro sitio, y en las dos se pide usuario y contraseña (o tu cuenta, si la vinculaste):

- **Tailscale** (la recomendada para uso propio): instala Tailscale en el equipo y en el móvil con la
  misma cuenta y pulsa «Activar Tailscale». La dirección es privada: solo la abren tus equipos.
- **Cloudflare**: un túnel con tu propio dominio (hace falta `cloudflared`) o una dirección de prueba
  `trycloudflare.com`, que se apaga al reiniciar la app (hay que volver a activarla en el ordenador). Son direcciones de internet: cualquiera que las
  conozca llega a la pantalla de login. La pestaña Terminal no se abre por esta vía.

## Actualizar

Vuelve a ejecutar el instalador. Pasa a la última versión publicada y reinicia el servicio:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
```

`uv tool upgrade bandeja` no basta: el instalador deja fijada una etiqueta de versión y `upgrade` no sale
de ella. Sin arranque automático, reinicia `scrollbuilder serve` a mano.

Si trabajas desde un clon, sigue [ACTUALIZAR.md](../ACTUALIZAR.md).

### Que se actualice sola (Linux y WSL)

Con el arranque automático de systemd, Scroll Builder puede actualizarse sola. Lo pregunta una vez (una
tarjeta en el chat, y **Ajustes › Actualizaciones**); GitHub y PyPI ven la IP de tu equipo. Sin un sí no
pasa nada.

- Cada versión nueva se instala al lado de la actual, con las dependencias exactas de `uv.lock`, y arranca
  contra una copia de tus datos sin planificador, runs ni avisos (no gasta suscripción). La prueba ve
  que la nueva y la de ahora arrancan con esos datos; no lee una a una tus tareas y conversaciones.
- Después cambia y reinicia. Si la nueva no responde con su versión, o faltan tareas o chats, vuelve sola,
  lo dice y no repite esa versión. Tus datos no se restauran nunca.
- Espera mientras haya una terminal, una llamada o un dictado abiertos. Las conversaciones siguen.
- Solo se instalan versiones firmadas con una clave de `src/bandeja/firmantes`. Mientras no haya ninguna,
  la tarjeta no sale.
- Quien desarrolla la app puede seguir `main`, elegido solo en su equipo:
  `scrollbuilder actualizar canal main` y `scrollbuilder actualizar activar`. Un commit se instala solo si
  pasó el CI de GitHub o, cuando GitHub no lo ejecutó, `ci-local.sh --publicar` sobre ese mismo código
  (también vale la nota «Fusionado con CI local» que el dueño del repo deja en el PR de esa fusión).
  Si la punta de `main` no lo cumple, se instala el último commit que sí, entre los 20 de encima del
  instalado; nunca uno anterior a él.
  Si tienes `gh` con sesión, las comprobaciones se miran con tu cuenta (GitHub la ve); sin él, sin
  cuenta, y GitHub solo admite 60 consultas por hora.
- **Desactivar** deja de buscar versiones y se queda en la que corre; no vuelve a la anterior.
- No es un aislamiento: quien corra con tu usuario puede cambiar estos ficheros.
- Antes de reinstalar a mano con `uv tool install` (para pasar a un clon, por ejemplo), ejecuta
  `scrollbuilder actualizar soltar`: si no, seguirá corriendo la versión que puso el actualizador, aunque
  repitas `scrollbuilder init`. El instalador ya lo hace.

Sin systemd o con paquetes tuyos en la instalación, se actualiza repitiendo el instalador.

**En un Mac está sin probar y viene apagado:** no pregunta nada y se actualiza repitiendo el instalador. El
mismo actualizador está hecho sobre launchd (un LaunchAgent, `com.bandeja.actualizar`, hace la pasada cada
10 minutos), pero solo se ha probado con un launchd simulado. Si quieres probarlo, con el arranque automático
puesto: `scrollbuilder actualizar mac si` y `scrollbuilder actualizar activar`; `scrollbuilder actualizar mac no`
lo apaga. En Mac, además, espera mientras haya una conversación respondiendo, porque al reiniciar se cortaría.

## Desinstalar

Si activaste el acceso por Tailscale o Cloudflare, apágalo antes en Ajustes → Acceso. Después:

```bash
curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh -s -- --uninstall
```

O a mano:

```bash
# Linux y WSL
systemctl --user disable --now bandeja
rm ~/.config/systemd/user/bandeja.service
systemctl --user daemon-reload
# macOS
scrollbuilder actualizar soltar   # solo si probaste a que se actualice sola
launchctl bootout gui/$(id -u)/com.bandeja.serve
rm ~/Library/LaunchAgents/com.bandeja.serve.plist
# en los dos
uv tool uninstall bandeja
```

Tu configuración y tus datos se quedan en `~/.config/bandeja`, `~/.local/share/bandeja` y
`~/.local/state/bandeja`; bórralos a mano si ya no los quieres. `scrollbuilder init` activa además el
«linger» de systemd (que tus servicios arranquen sin iniciar sesión): si nada más lo usa,
`loginctl disable-linger`.
