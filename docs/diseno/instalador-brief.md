# Brief: instalador con ventanas (Windows y Mac)

Para SB-866. Concepto aprobado: «Una cosa por ventana» (`instalador-concepto.md`, visual `058b8838ea804617bb9a746ac45465e8`).

- **Para quién:** alguien que no es técnico, en su PC, justo después de descargar y abrir el instalador.
- **Objetivo:** llegar con **abrir Scroll Builder** sin ver ninguna terminal. Secundarios: entrar en Claude y crear la cuenta.
- **En 5 segundos:** entiende qué está pasando y si le toca hacer algo; siente que puede esperar tranquilo.
- **Idea que se recuerde:** no aplica; lo útil es que cada ventana pide o cuenta una sola cosa.

## La ventana (la misma en todos los estados)
440 × 520 px, fija, sin desplazamiento; barra de título del sistema (los tres puntos de la imagen son ilustrativos).
De arriba abajo, centrado: icono de la app de 64 px (`web/icon.svg`) · título · una o dos líneas · **una** pieza
(barra, botón o campo) · como mucho un enlace. El logo, el título y la pieza no saltan de sitio al cambiar de estado.

## Recorrido
Instalando → Entra en Claude → Instalando → Tu cuenta → Listo. La 1 vuelve después de entrar en Claude.
La barra cuenta tres pasos fijos; uno ya hecho se salta sin renumerar.

| Paso | Windows | Mac | `@step` |
|---|---|---|---|
| 1 de 3 | Ubuntu | Herramientas de Apple | (lo pone `setup.ps1`) / `tools` |
| 2 de 3 | Claude Code | Claude Code | `claude` (entrar: `signin`) |
| 3 de 3 | Scroll Builder | Scroll Builder | `app` (cuenta: `account`) |

## Estados y textos
Idioma del sistema: español si es `es-*`; si no, inglés. «·» separa título, texto, botón y enlace.

| Estado | Español | Inglés |
|---|---|---|
| 1. Esperando | «Instalando Scroll Builder» · barra · «Instalando {qué} · paso {n} de 3 · puede tardar unos minutos» | "Installing Scroll Builder" · "Installing {what} · step {n} of 3 · this can take a few minutes" |
| 1b. Permiso de Windows | «Windows te pide permiso» · «Pulsa «Sí» en la ventana de Windows.» | "Windows needs your permission" · "Click Yes in the Windows window." |
| 1c. Permiso negado | «Falta tu permiso» · «Sin él no se puede instalar.» · «Pedir permiso otra vez» | "We need your permission" · "It can't be installed without it." · "Ask again" |
| 1d. Ventana de Apple | «Apple te pide un permiso» · «Pulsa «Instalar» en la ventana de Apple y espera aquí.» | "Apple needs your OK" · "Click Install in Apple's window and wait here." |
| 1e. Reiniciar | «Reinicia tu equipo» · «La instalación sigue sola al volver.» · «Reiniciar ahora» · «Más tarde» | "Restart your computer" · "Setup continues by itself when you're back." · "Restart now" · "Later" |
| 2. Entrar en Claude | «Entra en Claude» · «Se abre tu navegador. Vuelve aquí al terminar. Necesitas un plan de pago de Claude.» · «Entrar en Claude» | "Sign in to Claude" · "Your browser will open. Come back here when you're done. You need a paid Claude plan." · "Sign in to Claude" |
| 2b. Esperando al navegador | «Termina en tu navegador» · giro · «Abrir otra vez» · «Tengo un código» | "Finish in your browser" · "Open again" · "I have a code" |
| 2c. Pegar código | «Pega el código» · «Cópialo de la página de Claude.» · campo «Código» · «Continuar» · «Volver» | "Paste the code" · "Copy it from the Claude page." · "Code" · "Continue" · "Back" |
| 2d. Código que no vale | en 2c, bajo el campo: «Ese código no vale. Cópialo entero.» | "That code didn't work. Copy all of it." |
| 3. Tu cuenta | «Tu cuenta» · «Con Google, {who} guarda tu correo y el nombre y la dirección de este equipo para tu cuenta. Quien entre en ella podrá usar el equipo.» · «Continuar con Google» · «Usar usuario y contraseña» · «Privacidad y tus derechos» (segundo enlace: abre la política en el navegador; la ventana no cambia; `{who}` es el responsable de `src/bandeja/telemetria_responsable.json`) | "Your account" · "With Google, {who} saves your email and this computer's name and address for your account. Whoever gets in can use this computer." · "Continue with Google" · "Use a username and password" · "Privacy and your rights" |
| 3b. Esperando a Google | «Termina en tu navegador» · giro · «Usar usuario y contraseña» | "Finish in your browser" · "Use a username and password" |
| 3c. Usuario y contraseña | «Tu cuenta» · «Son nuevos, solo para Scroll Builder.» · «Usuario» · «Contraseña (12 o más)» · «Crear cuenta» · «Volver» | "Your account" · "They're new, only for Scroll Builder." · "Username" · "Password (12 or more)" · "Create account" · "Back" |
| 3d. Google falla | en 3: «No se ha podido entrar con Google. Prueba otra vez.» | "Couldn't sign in with Google. Try again." |
| 4. Terminado | «Scroll Builder está listo» · «Lo tienes en {el menú Inicio / Aplicaciones}.» · «Abrir Scroll Builder» | "Scroll Builder is ready" · "Find it in {the Start menu / Applications}." · "Open Scroll Builder" |
| 5. Error | «No se ha podido instalar» · {motivo} · «Tu avance está guardado.» · «Reintentar» · «Ver detalle» | "Couldn't install" · {reason} · "Your progress is saved." · "Try again" · "Show details" |

**{qué}:** «Ubuntu», «Claude Code», «Scroll Builder», «las herramientas de Apple» / "Apple's tools".

| `@error` o caso | {motivo} en español | {reason} in English |
|---|---|---|
| Apple's tools are not installed yet. | Faltan las herramientas de Apple. | Apple's tools aren't installed yet. |
| Claude Code did not install. · …I cannot find it. | No se ha instalado Claude Code. | Claude Code didn't install. |
| You are not signed in to Claude. | No has entrado en Claude. | You're not signed in to Claude. |
| uv did not install. · Scroll Builder did not install. | No se ha instalado Scroll Builder. | Scroll Builder didn't install. |
| Scroll Builder did not start. | Está instalado, pero no arranca en este equipo. | It's installed, but it won't start on this computer. |
| Ubuntu no queda instalado (Windows) | No se ha instalado Ubuntu. | Ubuntu didn't install. |
| Sin conexión | No hay internet. Conéctate y reintenta. | No internet. Connect and try again. |
| Cualquier otro | Algo ha fallado. | Something went wrong. |

## Reglas
- **Verdad en la espera:** la barra avanza solo al acabar un paso; dentro del paso se mueve sin porcentaje. «unos N
  minutos» solo con tiempos medidos en la prueba real; hasta entonces, «puede tardar unos minutos».
- **Sin terminal en ningún camino:** ni la de Ubuntu al crear su usuario, ni una contraseña de `sudo`, ni la de Apple.
- **Ya instalado:** abre la app sin enseñar ventanas. Al actualizar: 1 y 4, sin 2 ni 3.
- **Cerrar y volver:** reabrir sigue donde estaba; con el equipo reiniciado, solo.
- **Código y contraseña:** van al proceso por su entrada; nunca a un registro, fichero ni línea de órdenes. «Ver
  detalle» (con «Copiar») no los lleva.
- **Google:** si no está disponible, la ventana 3 abre directamente en 3c. «Terminado» solo cuando la vinculación
  está comprobada. Botón con la marca oficial de Google y logo de Claude a color.

## Estilo (`DESIGN.md`; claro u oscuro según el sistema)
| Pieza | Tokens |
|---|---|
| Fondo · texto · apoyo | `--panel` · `--text` · `--muted` |
| Título · texto · apoyo pequeño | `--letra-5` (28) peso 600 · `--letra-3` (16) · `--letra-1` (12); Inter incluida en el instalador |
| Botón principal | `--accent` + `--on-accent`, 48 px de alto, `--radio-control` (8), ancho completo; uno por ventana |
| Botón de Google · campos | borde 1 px `--line`, fondo `--panel`, 48 px, `--radio-control` |
| Barra | 6 px, `--radio-pildora`, `--accent` sobre `--line` |
| Error en campo | `--peligro-texto` |
| Márgenes | lados `--e5` (40); entre bloques `--e4` (24); dentro, `--e2` (8) |

Movimiento: fundido de 240 ms entre estados; con `prefers-reduced-motion`, sin fundido y la barra quieta.
La lima, solo dentro del icono. **Cambio frente al concepto:** la S va en su cuadro oscuro, como el icono de la app
(lima sobre blanco casi no se ve). Componente nuevo que se añade a `DESIGN.md` al construir: la ventana del instalador.

## Qué no se hace
Licencia con «Siguiente», elegir carpeta, lista de pasos o columna lateral, porcentajes inventados, registro a la
vista, dos botones principales, confeti.

## Por resolver al construir (CTO), sin probar en Windows ni Mac reales
1. Crear el usuario de Ubuntu sin su consola (hoy `setup.ps1` la abre) e instalar lo que pida `sudo`.
2. Que el navegador se abra desde Ubuntu; la ventana guarda el enlace para «Abrir otra vez».
3. Con Google: crear el usuario local, abrir la app ya dentro (`/movil/canje`) y vincular. La app debe dejar poner
   una contraseña desde Ajustes, o quien desvincule se queda fuera sin terminal.
4. Reinicio en Windows: la continuación (`RunOnce`) tiene que volver a la ventana, no a PowerShell.

## Oráculo
- Prueba de 5 s con 2 jueces ciegos sobre las capturas de 1, 2, 3 y 1e: 2 de 2 dicen qué pasa y qué harían.
- Capturas de todos los estados a 440 × 520, en es y en: nada cortado ni con desplazamiento.
- El de SB-866, en un Windows y un Mac reales: del doble clic a la app en el navegador sin ver ninguna terminal.
