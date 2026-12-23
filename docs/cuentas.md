# Entrar con tu cuenta

[← README](../README.es.md)

Una bandeja es de una persona y vive en su equipo. La cuenta sirve para **entrar en la tuya desde cualquier
dispositivo** con Google, GitHub o un código por correo, y para ver tus equipos en una lista si tienes varios.

Está **apagada de serie**. Se enciende con la dirección de un servicio de cuentas en `config.toml`:

```toml
cuentas_url = "https://cuentas.ejemplo.com"
```

## Vincular tu equipo
1. Para entrar desde fuera, activa antes un acceso (Ajustes → Modelos → Acceso).
2. Ajustes → **Cuenta** → «Vincular este equipo» y entra con tu cuenta.
3. En el móvil abre la dirección de tu Scroll Builder y pulsa «Entrar con mi cuenta», o abre la lista de equipos del servicio.

En un **dispositivo nuevo** se pide también la contraseña de Scroll Builder, una sola vez: quien entra aquí usa tu
equipo, y así no basta con que alguien entre en tu correo. Se apaga en Ajustes → Cuenta. Cerrar sesión olvida el
dispositivo y te lleva a cerrar también tu cuenta en ese navegador (hazlo si el equipo no es tuyo), y cambiar la contraseña los olvida todos. El usuario y la contraseña siguen valiendo siempre.

## Qué sale de tu equipo
Solo si vinculas: tu correo, el nombre de tu equipo, su dirección y el último día que entraste con la cuenta.
**Nunca** tus proyectos, conversaciones, archivos, contraseña ni tu sesión de Claude. «Quitar de mi cuenta» lo
borra del servicio, y en la web del servicio puedes borrar la cuenta entera.

Quitar un equipo impide entrar con la cuenta, pero no cierra las sesiones abiertas (duran hasta 30 días). Para
cerrarlas todas, cambia la contraseña con `scrollbuilder usuario <nombre>` y reinicia Scroll Builder.

## Varias personas
Cada persona, su Scroll Builder, su suscripción de Claude y su cuenta. Dos cuentas no comparten un Scroll Builder: quien entra
puede ejecutar órdenes en el equipo, y las condiciones de Anthropic no permiten prestar la sesión de Claude.
