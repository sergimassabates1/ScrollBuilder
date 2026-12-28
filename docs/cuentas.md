# Entrar con tu cuenta

[← README](../README.es.md) · [English](cuentas.en.md)

Una bandeja es de una persona y vive en su equipo. La cuenta sirve para **entrar en la tuya desde cualquier
dispositivo** (con Google, GitHub o código por correo, solo de los métodos que tenga activos el servicio) y para ver
tus equipos y preferencias de configuración, tengas o no un ordenador vinculado.

La entrada a la cuenta apunta **de serie al servicio oficial en el dominio de Scroll Builder**,
`https://app.scrollbuilder.dev`. Para personalizarla o apagarla, escribe `cuentas_url` **al principio de
`config.toml`, encima de la primera línea que empiece por `[`** (si la pones al final, debajo de
`[proyectos...]`, el arranque la rechaza) y **reinicia Scroll Builder** (`systemctl --user restart bandeja`
en Linux; en Mac, `launchctl kickstart -k gui/$(id -u)/com.bandeja.serve`):

```toml
cuentas_url = "https://cuentas.mi-dominio.example"  # o "" para no usar cuentas
```

La dirección personalizada lleva el formato `https://dominio` (sin puerto, ruta ni `/` final), salvo
`http://127.0.0.1:puerto` para pruebas locales. Si tu `config.toml` ya tenía `cuentas_url` escrito
(incluso `""`), se respeta al actualizar. Si tu cuenta usa el acceso integrado del propio servicio
(`PROXY_CORREO`), el servicio te redirige solo al origen de administración al intentar vincular.

**Mientras el equipo no está vinculado, la app no contacta con el servicio por su cuenta ni en segundo plano.**
Lo único que hace antes de vincular es responder en local a la pantalla de Ajustes. Cuando tú pulsas «Vincular
este equipo» ya sale una petición para abrir la pantalla de permiso (lleva el nombre y la dirección de este equipo,
y tu IP como en cualquier conexión). **Después de vincular**, la app consulta además en segundo plano —como mucho
una vez por hora, o una vez al día si el servicio no ofrece ese acceso— si se acerca el tope de consumo del acceso
web; no envía proyectos ni conversaciones en esa consulta.

La cuenta también se puede crear desde el móvil en `https://scrollbuilder.dev/start/` (con la versión nueva
de `/start` publicada): al terminar entras en la app de tu cuenta, aunque todavía no tengas un ordenador
vinculado.

## Vincular tu equipo
1. Ajustes → **Cuenta** → «Vincular este equipo» y entra con tu cuenta.
2. Si tu servicio de cuentas abre túneles, ya está: en un minuto verás tu dirección «Desde fuera». No hace falta
   Tailscale ni configurar nada (la bandeja descarga `cloudflared` si falta). Si no, activa un acceso en
   Ajustes → Acceso.
3. En el móvil abre la dirección de tu Scroll Builder y pulsa «Entrar con mi cuenta», o abre la lista de equipos del servicio.

En un **dispositivo nuevo** basta con tu cuenta. Quien entra aquí usa tu equipo, así que protege tu correo, Google o
GitHub con la verificación en dos pasos. Si quieres que además se pida la contraseña de Scroll Builder, una sola vez
por dispositivo, enciéndelo en Ajustes → Cuenta (si vinculaste cuando venía encendido, sigue como estaba, también si quitas el equipo y lo vinculas otra vez).

Cerrar sesión olvida el dispositivo y te lleva a cerrar también tu cuenta en ese navegador (hazlo si el equipo no es tuyo), y cambiar la contraseña los olvida todos. El usuario y la contraseña siguen valiendo siempre.

## Qué sale de tu equipo
Desde un ordenador al vincular: el nombre de tu equipo, su dirección y cuándo se vincula y se usa por última vez
(al pulsar «Vincular», antes de completar el permiso, se abre un intento que caduca a los 10 minutos). Desde el
navegador al crear la cuenta: tu correo, cuándo la creaste y la usaste por última vez y, según el método de entrada
activo (Google, GitHub si está habilitado o código por correo si está habilitado), el identificador que da ese
proveedor. Si desde el móvil eliges preparar datos, el servicio guarda el paquete para instalar (usuario, idioma y
preferencia de IA; proyectos y frase solo en enlaces antiguos) durante 30 días, y las preferencias de proveedor de
IA y de gestor de documentos como preferencias de la cuenta hasta que las cambies, borres la cuenta o pasen 24 meses
sin usarla. **Nunca** claves de API, tokens, contraseñas, el contenido de tus proyectos, tus conversaciones,
archivos ni tu sesión de Claude. Con el túnel automático, además, el tráfico entre tu móvil y tu equipo pasa
por Cloudflare, que lo descifra para entregarlo. «Quitar de mi cuenta» borra el equipo del servicio, y en la web del servicio puedes borrar la cuenta entera.

Quitar un equipo impide entrar con la cuenta, pero no cierra las sesiones abiertas (duran hasta 30 días). Para
cerrarlas todas, cambia la contraseña con `scrollbuilder usuario <nombre>` y reinicia Scroll Builder.

## Varias personas
Cada persona, su Scroll Builder, su suscripción de Claude y su cuenta. Dos cuentas no comparten un Scroll Builder: quien entra
puede ejecutar órdenes en el equipo, y las condiciones de Anthropic no permiten prestar la sesión de Claude.
