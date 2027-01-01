# Publicar una web

[← Guía](guia.md) · [English](publicar.en.md)

Scroll Builder puede poner en marcha la web de un proyecto: **solo para ti**, o **en internet** en un
sitio que ya tengas. Claude la prepara y tú la apruebas y la publicas con un botón. La app no construye
ni inventa el destino: copia una carpeta ya lista. Solo valen webs de ficheros (páginas, estilos,
imágenes), no programas de servidor ni bases de datos.

**[Antes que nada: viene apagado](#encenderlo)**, se enciende una vez.

## Qué camino elegir

| Lo que quieres | Camino | Qué necesitas tener ya |
|---|---|---|
| Verla **solo tú** | [Web privada](#web-privada) | Nada, solo encenderlo |
| Que la vea **cualquiera**, y tu web está en Cloudflare Pages | [Cloudflare](#en-tu-cloudflare) | El proyecto de Pages creado, una clave y Node.js en el ordenador |
| Lo mismo, y tu web está en un Worker de Cloudflare | [Cloudflare](#en-tu-cloudflare) (**sin probar con una cuenta real**) | El Worker creado, que sea solo una web, una clave y Node.js |
| Que la vea cualquiera, y tienes un servidor propio | [Tu servidor](#tu-servidor-o-una-carpeta) | Entrar por SSH sin contraseña y una web que ya sirva esa ruta |
| Tu ordenador ya sirve webs desde una carpeta | [Una carpeta](#tu-servidor-o-una-carpeta) | Ese servidor web ya montado |

Si no sabes cuál, empieza por la **web privada**: no sale de tu equipo. Después puedes pedirle a Claude
que la pase a otro camino.

## Encenderlo

Hoy «Tus webs» no viene encendido y no hay botón para hacerlo. Se añade una línea a un fichero de ajustes
(Claude no puede hacerlo por ti: la app protege esa carpeta de las conversaciones).

1. En el ordenador donde está Scroll Builder, abre el fichero `~/.config/bandeja/config.toml` con un editor
   de texto (en Linux, en una terminal: `nano ~/.config/bandeja/config.toml`; se guarda con Ctrl+O e Intro, y se sale con Ctrl+X). Haz antes una copia del
   fichero, por si algo queda mal.
2. Busca `extensiones = [` y, dentro de los corchetes, añade esta línea, con su coma:

   ```toml
     "bandeja.publicar_ext:extension",
   ```

3. Guarda y reinicia Scroll Builder: `systemctl --user restart bandeja` (en macOS,
   `launchctl kickstart -k gui/$(id -u)/com.bandeja.serve`). Si lo arrancas a mano, ciérralo y vuelve a
   ejecutar `scrollbuilder serve`.
4. En la app, abre **Más**: ahora sale **Tus webs**.

Para apagarlo, quita la línea y reinicia. Las webs privadas dejan de abrirse; las que ya están en internet
siguen ahí.

## Pedirle a Claude que la prepare

Vale para todos los caminos.

1. **Más › Tus webs** y toca tu proyecto (pone «Sin preparar»).
2. Pulsa **Que la prepare Claude**. Se abre una conversación del proyecto con el encargo ya escrito:
   «Prepara la publicación de mi web con publicar_web.»
3. Antes de enviarlo, añade a dónde la quieres: «privada», o los datos de tu Cloudflare, servidor o carpeta
   (más abajo). Envíalo. **La clave de Cloudflare nunca se escribe en el chat.**

Claude guarda qué carpeta sale y a dónde. No publica ni aprueba: eso solo lo haces tú.

## Web privada

Se abre en tu Scroll Builder, en `/w/<proyecto>/`, solo si has entrado con tu usuario.

1. En el **Feed** sale «Tu web privada está lista». Pulsa **Verla y crear el enlace** (o entra por
   **Tus webs**).
2. Mira **Qué lleva** y pulsa **Crear mi enlace**.
3. Pulsa **Abrir mi web ↗**. **Copiar** copia el enlace.

Después:

- **Cambiaste la web:** **Poner los cambios**.
- **Volver atrás:** **Volver a la de las …** (o **Volver a la anterior** / **Volver a la versión de ayer**). Para
  regresar, **Volver a la última**. En **Ver detalle** están las versiones, con **Volver a esta**.
- **Abrirla en el móvil:** antes activa el acceso desde fuera ([cómo](guia.md#lejos-de-la-mesa)). Si debajo
  del enlace pone «Solo en este ordenador», ese enlace no sirve en el móvil.

**Límites:**

- Con el ordenador apagado o suspendido, no se abre.
- No carga nada de fuera: las letras, librerías e imágenes tienen que estar en la carpeta.
- No funcionan los formularios, ni lo que la página pida mientras se usa, y no recuerda nada entre visitas.
- Una página que, con todo lo suyo, pase de 40 MB no se abre.
- La web va aislada: no puede leer tu sesión ni tus proyectos. Aun así, un código que lleve dentro podría
  enviar fuera lo que la propia web contiene: no metas en ella código en el que no confíes.

**Retirarla:** no hay un botón solo para esto. Puedes:

- Quitar el proyecto: **Ajustes → Por proyecto → Quitar proyecto → Sí, quitar**. El enlace deja de abrirse
  («Aquí no hay nada») y tu carpeta, tus chats y tus tareas no se borran. Con **Recuperar**, vuelve.
- O, si quieres seguir con el proyecto, dejar en la web una página en blanco y pulsar **Poner los cambios**
  (las versiones anteriores siguen guardadas en tu ordenador).

## En tu Cloudflare

> **Sin probar contra una cuenta real.** Las pantallas y el recorrido se han probado con un sustituto que
> imita a Cloudflare. El envío a una cuenta de verdad no se ha comprobado, ni en Pages ni en Workers. Haz la
> primera prueba con una web que no te importe.

**Antes:**

- El proyecto de **Pages** o el **Worker** tiene que existir ya: la app no crea ninguno
  ([cómo se crea uno de Pages](https://developers.cloudflare.com/pages/get-started/direct-upload/)). En Pages,
  su rama de producción tiene que llamarse `main`. Un Worker tiene que ser solo una web, sin código; si tiene
  código o no existe, no sale nada.
- En el ordenador tiene que estar [Node.js](https://nodejs.org). La primera vez, la app descarga de npm la
  herramienta de Cloudflare (`wrangler`).
- Dile a Claude: si es Pages o Worker, el nombre del proyecto, el
  [identificador de tu cuenta](https://developers.cloudflare.com/fundamentals/account/find-account-and-zone-ids/)
  (32 letras y números; no es la clave) y la dirección de tu web.

**La primera vez** (en **Tus webs**, o con **Revisar y publicar** desde el Feed):

1. Sale **Conecta tu Cloudflare**. Pulsa **Abrir ↗** y crea en Cloudflare un token personalizado (la app lo llama «clave»:
   es lo mismo).
2. Dale **solo** el permiso que dice la pantalla, y limítalo a tu cuenta:

   | Tu web está en | Permiso |
   |---|---|
   | Pages | **Cuenta · Cloudflare Pages · Editar** |
   | Workers | **Cuenta · Workers Scripts · Editar** |

3. Pégala en la app (no en el chat) y pulsa **Guardar la clave**.
4. Mira **A dónde** y **Qué sale**, y pulsa **Aprobar y publicar**.

**Si dice «Cloudflare no ha aceptado la clave»:** **Cambiar la clave**. Si ya tenías una versión publicada,
ese botón no sale: entra en **Ver detalle → Clave → Cambiar** y después **Probar otra vez**. Si pasas una web
de Pages a Workers (o al revés), cambia también la clave: el permiso es otro.

**La clave:**

- Se guarda en tu ordenador, en `~/.config/bandeja/secretos/claves.json`, un fichero que solo tu usuario
  puede leer. La app solo te enseña sus 4 últimos caracteres. Se usa para hablar con Cloudflare y nada más.
  La app impide a las conversaciones de Claude abrir esa carpeta, pero no es un muro: un programa que se
  ejecute en tu equipo podría leerla.
- **Para quitarla:** bórrala o revócala **en Cloudflare** (en la página de tus tokens): así deja de valer. La
  app no tiene botón para borrarla; para que tampoco quede guardada, **Ver detalle → Clave → Cambiar**, escribe
  cualquier palabra (por ejemplo `borrada`) y **Guardar la clave**. Quitar el proyecto no la borra.

## Tu servidor o una carpeta

Dile a Claude:

- **Carpeta de este equipo:** la ruta que tu servidor web ya enseña y la dirección de la web.
- **Servidor:** además, cómo entras en él (`usuario@servidor.ejemplo.com`). Tiene que ser Linux y dejarte
  entrar por SSH sin escribir contraseña.

La ruta **no puede ser una carpeta que ya exista con ficheros**: la app no sustituye lo que no puso ella. Crea
ahí un enlace y guarda las versiones al lado, en `<ruta>.versiones`.

Después: **Revisar y publicar** en el Feed → mira **A dónde** y **Qué sale** → **Aprobar y publicar**.

Probado: la carpeta, en un equipo Linux. El servidor, solo con un sustituto de SSH: **sin probar contra un
servidor real**.

## Publicar, volver atrás y retirar (en internet)

- **Publicar cambios:** **Publicar los cambios**. «Publicado» sale cuando la dirección responde con la versión
  nueva. La app no construye nada: si tu web se genera con un programa, pide antes a Claude que la genere.
- **Te vuelve a preguntar** («Míralo otra vez») si cambia el destino o la carpeta, o aparece un tipo de fichero
  nuevo o un dato que parece personal.
- **Volver atrás:** **Volver a la anterior**, **Volver a la de las …** o **Ver detalle → Volver a esta**. Se
  guardan las últimas versiones (las 5 últimas), y solo se vuelve a las que fueron al mismo destino.
- **Retirar la aprobación** (**Ver detalle → Retirar**) hace que la app vuelva a preguntarte antes de publicar.
  **No quita la web de internet.**
- **Quitar una web de internet:** borra el proyecto o el Worker en Cloudflare, o los ficheros en tu servidor.
  La app no lo hace. Publicar encima una página de «cerrado» cambia lo que se ve, pero Cloudflare y el servidor
  pueden seguir guardando las versiones anteriores. Lo que ya se haya visto o copiado no se puede recoger.

## Qué sale de tu equipo

| Camino | Sale | A dónde |
|---|---|---|
| Web privada | La web, solo cuando la abres desde otro aparato | A ese aparato, por el acceso que activaste (con un túnel de Cloudflare, pasa por Cloudflare) |
| Cloudflare | La carpeta publicada y tu clave | A Cloudflare. `wrangler` se descarga de npm y puede enviar a Cloudflare sus propias estadísticas de uso |
| Servidor | La carpeta publicada | A tu servidor |
| Carpeta | Nada lo envía la app; lo enseña tu servidor web | A quien entre en la web |

- En internet, **todo lo que haya en la carpeta lo puede ver cualquiera**. La app añade un fichero,
  `version-publicada.txt`, para saber qué versión responde.
- No salen: los ficheros ocultos (salvo `.well-known`), `.git` ni `node_modules`. Un `.env`, un fichero de
  claves, una base de datos o código de servidor **paran la publicación** («No se puede publicar»). También
  más de 2000 ficheros o 100 MB.
- Si ve correos, teléfonos, DNI o cuentas bancarias, te los enseña antes. **Es una ayuda, no una garantía:** no
  mira dentro de imágenes, PDF ni comprimidos. Revisa tú lo que vas a publicar; si hay datos de otras personas,
  responder de ellos es cosa tuya.
- Claude, al preparar la web, trabaja con los ficheros del proyecto como en cualquier conversación
  ([privacidad](privacidad.md)).
- Las copias de las versiones quedan en tu ordenador, en `~/.local/share/bandeja/publicaciones/`.

## Qué está probado

Recorrido el 2 de enero de 2027 en una instalación aparte, con datos inventados, en Linux y en un navegador con
el tamaño de un móvil:

| Qué | Cómo |
|---|---|
| Encenderlo, web privada, carpeta, volver atrás, aviso de fichero nuevo, bloqueo de `.env`, retirar la aprobación, quitar y recuperar el proyecto | Probado |
| Servidor por SSH, Cloudflare Pages y Workers | Solo con sustitutos: **sin probar contra un servidor o una cuenta reales** |
| Que Claude prepare la web desde el chat | El botón abre el encargo; la preparación se simuló sin gastar Claude |
| macOS y un móvil de verdad | No en este recorrido |
