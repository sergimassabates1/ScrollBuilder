# Primer uso, proyectos y móvil

[← README](../README.es.md) · [English](primer-uso.en.md)

## Empezar en el móvil

En `https://scrollbuilder.dev/start/` (cuando esté publicada la versión nueva de `/start`) eliges tu usuario, el
idioma y tu preferencia de IA (Claude, Gemini o Codex), con la marca de Scroll Builder. **No pide proyectos, GitHub ni Tailscale y nunca pide claves de IA.** Al terminar creas
tu cuenta (o entras con ella) y vas **directamente a la app de tu cuenta, aunque no tengas ordenador**: allí ves tu
correo y lo que falta para que trabajen agentes (conectar un proveedor de IA y elegir/conectar un destino para los
documentos, además de un equipo donde ejecutarse). Puedes dejar guardadas esas preferencias sin que se conecten solas.

Si prefieres instalar en un ordenador desde el principio, el último paso del móvil tiene una opción plegable para
compartir o copiar un enlace para el ordenador. Abre `scrollbuilder.dev/start/#pc=CÓDIGO`, con la orden
`… | sh -s -- --setup=CÓDIGO`, que trae tu usuario y tu idioma y **no crea proyectos**. Nunca lleva contraseñas.
Para usar Claude Code completo, inicia sesión en Claude en ese ordenador; Codex cubre conversación y resumen en
esta beta y Gemini necesita configuración aparte (la app lo recuerda). Después, desde Ajustes → Cuenta puedes
[vincular ese equipo](cuentas.md#vincular-tu-equipo). Los enlaces antiguos que guardaban proyectos solo los ofrecen con tu confirmación.

## Primer uso y proyectos

### La bienvenida

En una instalación sin proyectos ni conversaciones, lo primero que sale es la bienvenida:

1. **Lo que ya tienes**: al abrirse busca sola tus agentes (Claude Code, Codex…) y tus proyectos: tus repos git y las carpetas donde has usado Claude Code o Codex (de ese historial solo la carpeta y la fecha). La búsqueda se hace en tu ordenador y sus resultados no se envían a nadie más. Sin Claude Code, o sin su sesión iniciada, te dice qué hacer; puedes seguir sin él, pero no hay objetivos, y la marca sale solo si tu proyecto ya la tiene (logo, colores o letra).
2. **Selecciona 1 proyecto** de la lista. Con **Otra carpeta o una nueva…** (o directamente, si no se encuentra ninguno) ves las carpetas de tu carpeta personal y eliges una pulsando, creas una con **Crear una carpeta nueva** o escribes la ruta.
3. **El permiso**: qué se envía a Claude, con tu cuenta, y **Analizar**. Gasta de tu plan, cuenta en el consumo de ese proyecto y no cambia nada en él.
4. **Tu marca**: logo, nombre, colores y qué es. Si no tiene, Claude te propone una.
5. **Tres objetivos**. Desmarca o cambia los que quieras y acepta.
6. En el Feed quedan dos cosas: tu marca («Sí, es esta» o «Mejorarla») y un primer paso, que puedes encargar a Claude. Se ven en el dispositivo donde hiciste la bienvenida.

«Empezar sin proyecto» la salta. Para volver a verla, añade `?bienvenida` al final de la dirección. Si recargas a mitad del análisis, sigue donde estaba.

### Empieza por aquí

Después de la bienvenida, **Chat** enseña «Empieza por aquí»: preguntar algo (sin proyecto),
añadir un proyecto, conectar el móvil, elegir tus herramientas (agente, idioma, voz, imágenes y Gmail; cada una se cambia después en
Ajustes o Integraciones), [conectar GitHub](#github) y [dónde corren tus demos](demos.md). Estos tres
últimos se pueden saltar uno a uno. «Ahora no» la esconde en ese dispositivo.
Para volver a verla, añade `?guia` al final de la dirección de Scroll Builder.

Un proyecto es una carpeta donde trabajan las conversaciones: Claude puede leerla y cambiarla. Se
añade desde esa guía o desde **Nueva conversación → Ver más → Añadir una carpeta**, sobre la caja de texto (**+** crea un proyecto contándolo): Scroll Builder propone los
repos git de tu carpeta personal (hasta 4 niveles) y con **Otra carpeta…** escribes la ruta de
cualquier otra (no hace falta git). Queda disponible al momento y se guarda como una tabla
`[proyectos.<id>]` al final de tu `config.toml`, sin tocar lo demás. No se puede añadir la raíz, tu
carpeta personal entera, carpetas ocultas o del sistema, las `rutas_protegidas`, el `plugin_dir` ni las
del propio Scroll Builder. Si no puede añadir (config en JSON o sin fichero), la web no lo ofrece. Para quitar uno, Ajustes › «Por proyecto» › «Quitar proyecto»: deja de salir, pero su carpeta, sus conversaciones y sus tareas no se borran, y se recupera desde ahí mismo. Mientras, sus conversaciones se pueden leer pero no siguen. Lo que decía de él la config queda en `proyectos-quitados.json`, a su lado. Para cambiarle el nombre, edita el `config.toml` y reinicia. Con la config en
JSON, o si embebes Scroll Builder sin pasar `config_ruta` a `servir`, se añaden a mano.
La tarjeta de datos de uso sale tras tu primera respuesta recibida, no sobre la guía.

`scrollbuilder init` crea la config con el **Feed**, **Integraciones** e **imágenes** encendidos (ver
[el Feed](mazo.md) e [integraciones](integraciones.md)). Una config que ya existía no cambia: añade las líneas de `extensiones` si las quieres.

## GitHub

Solo hace falta para publicar plugins y que Claude suba código o abra PR; el paso se
puede saltar. En una instalación nueva, subir, abrir PR y fusionar vienen apagados: conectar GitHub no
los enciende, eso se hace en la [línea `git = …` de `config.toml`](configuracion.md#github-lo-que-claude-puede-hacer) (ahí se explica también qué pasa en instalaciones anteriores, sin esa línea). Scroll Builder comprueba cinco cosas y enseña la orden de lo que falte, que ejecutas tú en
la terminal de tu ordenador:

| Requisito | Orden |
|---|---|
| [git](https://git-scm.com/downloads) instalado | según tu sistema |
| [GitHub CLI](https://cli.github.com) (`gh`) instalado | según tu sistema |
| Sesión iniciada | `gh auth login --hostname github.com --git-protocol https --web` |
| git puede subir | `gh auth setup-git` (o `gh` configurado por SSH) |
| Nombre y correo para los commits | `git config --global user.name "…"` y `user.email "…"` |

## Conectar un móvil

1. En **Ajustes → Acceso**, activa un acceso desde fuera (lo más fácil, Tailscale) y espera a que
   salga como activo.
2. Pulsa **Conectar un móvil** (o, en Linux, ejecuta `scrollbuilder movil` en una terminal; pide tu contraseña) y
   escanea el QR con la cámara. El móvil queda con la sesión iniciada.

El código del QR es una llave: vale **una sola vez**, caduca a los **10 minutos**, crear otro anula
el anterior y no lo compartas. El QR se genera en tu equipo (con
[`segno`](https://github.com/heuer/segno), BSD) y en la web sale un aviso cuando un móvil se conecta.
La sesión es como la del login (30 días) y hoy no se puede cerrar a distancia: si pierdes el móvil,
vuelve a crear el usuario (`scrollbuilder usuario <nombre>`) y reinicia Scroll Builder: se cierran todas.

## Llevar una conversación sin proyecto a un proyecto

En una conversación **Sin proyecto**, en el menú de opciones (junto a Enviar), **Llevar a un
proyecto…**: eliges proyecto y se abre una conversación nueva con un resumen de lo hablado
(objetivo, decisiones, pendientes y enlaces) **escrito en el cuadro, sin enviar**. Revísalo y
mándalo tú: puede traer texto de páginas web, así que va citado como material, no como órdenes. El
resumen lo hace Haiku sin herramientas; si falla, se copian los últimos mensajes recortados y se
dice. La conversación original no cambia; solo enlaza a la nueva.
