# Demos de tus proyectos

[← README](../README.es.md) · [English](demos.en.md)

«Más» → **Demos**: una fila por proyecto y un botón.

| Ves | Qué hace |
|---|---|
| **Preparar** | Abre una conversación en el proyecto: Claude mira cómo se arranca y deja la demo lista (unos minutos) |
| **Activar** | La enciende. La primera vez ves antes el comando que se va a ejecutar |
| **Abrir ↗** / **Apagar** | Con la demo encendida. Si no la apagas, se apaga sola (4 horas de serie, de 1 a 24) |
| **Arreglar con Claude** | Si falla: le pasa el error a Claude |

También puedes pedirlo en el chat: «prepara la demo de este proyecto» o «enciende la demo de mi web».

## Dónde corren

Se elige una vez para todos (primer uso, la propia vista o **Ajustes → Demos**), y cada proyecto puede tener el suyo al abrir su fila.

- **Este equipo:** gratis y privado. Se abre en `localhost`, así que solo en el ordenador de Scroll Builder.
- **Mi servidor:** un VPS u otro ordenador con Linux, por SSH. Usa tu clave de siempre (Scroll Builder no guarda ninguna) y tiene que entrar sin contraseña: si `ssh usuario@servidor` te funciona en la terminal, vale. Sus registros quedan allí, en `~/.bandeja-demos`. Si tu ordenador está apagado a la hora de apagarla, se corta sola a las 24 horas.
- **Un servicio externo:** Vercel, Netlify, Fly… La demo está siempre publicada; Scroll Builder guarda su dirección y comprueba que responde. Claude te pregunta antes de publicar, crear una cuenta o gastar.

## Qué se ejecuta y quién lo decide

El comando lo lanza Scroll Builder, fuera de los permisos de la conversación que lo escribió. Por eso un comando nuevo, o cambiado, **no corre hasta que lo ves y pulsas «Activar»**. Desde entonces Claude puede encender y apagar esa misma demo con la herramienta `demo_proyecto`. Lo que se aprueba es el comando: si dentro llama a un script del proyecto y ese script cambia, no se vuelve a preguntar.

La demo recibe el puerto en `PORT` y no hereda las claves del proceso de Scroll Builder ni las de systemd (sí lo que ponga tu perfil de la terminal). Los comandos y tu servidor no entran en el respaldo (`bandeja tablero volcar`).

Sin systemd (macOS), si la demo se cierra sola y deja un proceso hijo suelto, ese hijo no se para solo.

En una instalación anterior, añade `"bandeja.demos_ext:extension"` a `extensiones`.
