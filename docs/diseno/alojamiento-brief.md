# Alojamiento público: brief de las páginas y de sus dos pantallas en la app (SB-686)

**Cuándo se construye:** cuando haya webs **públicas**. El 30-12 el dueño decidió empezar por webs privadas en el equipo de
cada persona (SB-870), que no usan nada de esto. Hasta entonces, no se construye.

**Imágenes:** `alojamiento-maqueta.html?e=<estado>` (boceto con datos inventados, no es la app). El CSS de las páginas
públicas ya está escrito: `alojamiento-estilo.css`; `paginas.js` lo mete en su `<style>`. La app usa su `styles.css`.
Sin bucle de concepto: el estilo es el de `DESIGN.md`. Idea que se recuerde: no aplica (son vistas de utilidad).

## Para quién, objetivo y primeros 5 segundos
| `e=` | Quién llega | Objetivo (secundario) | En 5 s entiende y siente |
|---|---|---|---|
| `denuncia`, `error` | Alguien sin cuenta, desde el enlace al pie, en el móvil, quizá alarmado | Enviar la denuncia (correo, plazos) | «Aquí aviso de esta web»; que la lee una persona |
| `acuse` | Quien acaba de denunciar | Guardar la referencia | «Ha llegado, y sé qué pasa ahora» |
| `retirada` (410; igual 404 y 503) | Una visita | Saber que no está (escribir) | «No es un fallo mío» |
| `legal` | Quien va a aceptar, denunciar o exigir algo | Leer (saltar a un apartado) | Quién responde y de cuándo es |
| `panel` | Quien lleva el servicio, con prisa | Decidir la denuncia más urgente (buscar) | Cuántas hay y cuánto le queda |
| `pie` | Una visita de una web publicada | No estorbar (poder denunciar) | Dónde está alojada |
| `app-condiciones` | Quien va a publicar por primera vez | Aceptar y publicar (leer, ahora no) | «Sale a internet y respondo yo» |
| `app-retirada` | Quien publicó y ya no ve su web | Reclamar (llevarse sus ficheros) | Qué pasó, por qué y hasta cuándo responder |

## Jerarquía y piezas
**Públicas:** cabecera de 48 px (logo de 22 px y «Scroll Builder»; la lima solo en el logo) → título de 28 px → contenido en
columna de 640 px → **un** botón principal de 44 px → enlaces legales al pie. Texto de 16 px (evita el zoom del móvil al
escribir). Claro y oscuro según el sistema. Sin scripts ni recursos externos: la CSP se queda como está.

- **Denuncia:** dirección, motivo, qué pasa, nombre, correo, casilla, «Enviar denuncia». El 112 y el correo, justo
  debajo; los plazos, plegados.
- **Acuse:** la referencia en 28 px mono, seleccionable de un toque; después, a dónde se escribirá.
- **Legal:** índice plegado. En el móvil las tablas se apilan (una fila, un bloque).
- **Panel:** primero las denuncias sin decidir, la más urgente arriba, con su plazo (24 o 72 h). «Retirar la web» en rojo
  de contorno junto a «No retirar»; «Hechos» y «Base» plegados. Buscar, retiradas, últimas webs, invitación, registro y
  corte general, plegados al final.
- **Pie de la web publicada:** como hoy («Alojada con Scroll Builder · Denunciar esta web»), con toque de 44 px. Neutro,
  sin logo ni color: la web es de quien la publica.

## Las dos pantallas de la app (dentro de «Publicar», tabla de `publicar-brief.md`)
Solo para el destino «alojamiento de Scroll Builder», **que el motor aún no tiene**. Piezas: las de «Publicar», y
casillas de 20 px (las de «Lista con casillas»).

- **`app-condiciones`** sale al pulsar «Aprobar y publicar», no antes: la persona ya ha visto qué sale y a dónde (APR-1).
  La API responde 403 `condiciones` con `version`, los enlaces y `cierre`. **Dos casillas sin marcar** (mayor de 18; acepto las condiciones y el encargo),
  como pide el README del servicio; el botón, apagado hasta marcar las dos. Envía `POST /v1/instalacion/aceptacion` `{version, mayor_de_edad: true}` y publica sin más toques. Con 422
  (cambió la versión): vuelve a pedir `GET /v1/condiciones`, se desmarcan y dice «Han cambiado las condiciones». 
- **Cierre:** con `cierre` (en `GET /v1/instalacion` o en las condiciones), la línea «El servicio cierra el D: guarda tu
  copia» sale en `app-condiciones` **y en todos los estados de «Publicar»** de este destino, también para quien ya aceptó.
  En `app-condiciones` **sustituye** a la línea «Es una beta» (como quinta línea no cabe a 375×667): `?e=app-condiciones&cierre`.
- **`app-retirada`** gana a todos los estados de «Publicar» salvo `sinred`. Pinta `retirada` de `GET /v1/sitios/<nombre>`:

| Fila | Campo | Cómo se dice |
|---|---|---|
| Subtítulo | `fecha` | «Nadie puede verla desde el D mes.» |
| Motivo | `categoria` | El mismo texto del formulario de denuncia |
| Hechos · Base | `hechos`, `base` | Enteros, sin recortar |
| Origen | `origen` | Una denuncia · Orden de una autoridad · Revisión nuestra |
| Alcance | `alcance` | `web`: Esta web · `instalacion`: Todas tus webs |
| Referencia | `referencia` | Mono, copiable |
| Pie | `reclamar`, `plazo_dias` | Fecha límite calculada (`fecha` + días). Sin `reclamar`, no sale el botón |

«Reclamar» abre un correo con la referencia en el asunto. «Descargar mis ficheros» usa la exportación de la API (vale
también con la instalación bloqueada). Además, **un aviso en el Feed** «Tu web se ha retirado» (una vez por
`referencia`): quien no abre «Publicar» también tiene que enterarse (APR-69).

## Lo que no es solo CSS (hoy falla)
1. Un envío con un dato que falta **borra todo lo escrito** salvo la dirección. Se conserva todo y se marca el campo.
2. El motivo viene **preelegido en «phishing»**. Empieza en «Elige un motivo».
3. El acuse promete «Te diremos qué hemos decidido» aunque no haya correo configurado o la denuncia sea anónima. Sin
   envío posible: «No podremos escribirte. Guarda la referencia y pregunta en {buzón}».
4. La privacidad **se sale de ancho en el móvil** (medido: 421 px en 390).
5. El panel no dice el plazo que queda, y «Parar todas las webs» está arriba, a un toque. Ese botón, «Bloquear» y «Borrar
   ficheros» van dentro de un `<details>` («Sí, parar todas»): sin scripts, esa es la confirmación.

## Qué no se hace
Segundo acento, sombras, degradados; la lima fuera del logo; decir el motivo de una retirada a las visitas; casillas
premarcadas; iconos de advertencia grandes; prometer un correo que no se puede enviar.

## Antes de construir
El texto de las cuatro líneas y de las casillas de `app-condiciones`, y lo que se enseña de una retirada, los da por buenos
Legal (SB-687 revisa los textos publicados, no estos). Si Legal pide que algo se lea antes de aceptar, va a la vista.

## Cómo sabremos que funciona
1. **Móvil sin scroll** a 390×844 y 375×667: `acuse`, `retirada`, `pie`, `app-condiciones` y `app-retirada` (el boceto
   cumple, medido). Excepciones declaradas, con scroll: `denuncia` y `error` (formulario legal sin scripts), `legal`
   (lectura) y `panel` (lista). Ninguna se desborda a lo ancho y todo botón o desplegable mide 44 px o más.
2. **Dos jueces Opus ciegos por estado**, con la captura a 390, «¿Qué es esto y qué harías?». Pasa si los dos dicen:
   denunciar una web (`denuncia`); ha llegado y guardar la referencia (`acuse`); que va a publicar en internet y que
   responde (`app-condiciones`); que la retiraron, por qué y que puede reclamar (`app-retirada`).
3. En el simulador (`npm run local`): denunciar con un fallo a propósito sin perder lo escrito, retirar desde el panel y
   ver el 410 y el motivo en la app; aceptar, subir `VERSION` y que vuelva a pedirlo.
4. Contraste AA en claro y oscuro, y el formulario entero con teclado.
