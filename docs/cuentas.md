# Entrar con tu cuenta

[← README](../README.es.md) · [English](cuentas.en.md)

Una bandeja es de una persona y vive en su equipo. La cuenta sirve para **entrar en la tuya desde cualquier
dispositivo** con Google, GitHub o un código por correo, y para ver tus equipos en una lista si tienes varios.

Está **apagada de serie**. Se enciende con la dirección de un servicio de cuentas en `config.toml`:

```toml
cuentas_url = "https://cuentas.ejemplo.com"
```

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
Al crear la cuenta: tu correo, cuándo la creaste y la usaste por última vez y, si entras con Google o GitHub, el
identificador que ellos nos dan. Si vinculas: el nombre de tu equipo, su dirección y cuándo lo vinculaste y usaste
por última vez. Si empiezas en el móvil y lo guardas: el usuario, el idioma, los nombres de hasta tres proyectos y
la frase sobre el primero, durante 30 días. **Nunca** el contenido de tus proyectos, tus conversaciones, archivos,
contraseña ni tu sesión de Claude. Con el túnel automático, además, el tráfico entre tu móvil y tu equipo pasa
por Cloudflare, que lo descifra para entregarlo. «Quitar de mi cuenta» borra el equipo del servicio, y en la web del servicio puedes borrar la cuenta entera.

Quitar un equipo impide entrar con la cuenta, pero no cierra las sesiones abiertas (duran hasta 30 días). Para
cerrarlas todas, cambia la contraseña con `scrollbuilder usuario <nombre>` y reinicia Scroll Builder.

## Varias personas
Cada persona, su Scroll Builder, su suscripción de Claude y su cuenta. Dos cuentas no comparten un Scroll Builder: quien entra
puede ejecutar órdenes en el equipo, y las condiciones de Anthropic no permiten prestar la sesión de Claude.
