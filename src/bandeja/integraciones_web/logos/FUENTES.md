# Logos de Integraciones

Se sirven desde aquí porque la CSP de la bandeja no deja cargar imágenes de fuera. Son SVG de una sola tinta: la web los usa como máscara y los pinta con el color del catálogo (`CATALOGO` en `src/bandeja/integraciones.py`) o con el del texto, y en gris si la integración no está conectada. Los de imágenes (OpenRouter, fal y OpenAI) van aquí porque los declara `bandeja.imagen_ext`; los de la voz de la llamada (Gemini y Qwen) porque los declara `bandeja.llamada_ext`; los de proveedores de otras extensiones van con ellas.

| Fichero | Origen | Licencia | Notas |
|---|---|---|---|
| `claude.svg` | Simple Icons 16.38.1, slug `claude`: https://cdn.jsdelivr.net/npm/simple-icons@16.38.1/icons/claude.svg (fuente que cita Simple Icons: https://claude.ai) | CC0 1.0 (el SVG); la marca es de Anthropic | Color de marca según Simple Icons: `#D97757`. Descargado el 2026-11-25, sin cambios. |
| `opencode.svg` | Hecho a mano para la bandeja: un marco cuadrado con un cuadrado más pequeño dentro (evoca el cursor de terminal), dibujado con trazos | Propio | No se descargó el logo de OpenCode (sin licencia comprobada; no está en Simple Icons 16.38.1). Se pinta con el color del texto. Sirve a las dos filas, OpenCode Go y OpenCode Zen. |
| `gmail.svg` | Hecho a mano para la bandeja: un sobre dibujado con trazos | Propio | La integración Gmail. Sin licencia comprobada del logo de Google/Gmail, se dibuja un sobre sencillo de una tinta y se pinta con el color del catálogo. |
| `openrouter.svg` | Simple Icons 16.38.1, slug `openrouter`: https://cdn.jsdelivr.net/npm/simple-icons@16.38.1/icons/openrouter.svg (fuente: https://openrouter.ai) | CC0 1.0 (el SVG); la marca es de OpenRouter | Se pinta con el color del texto (el `#94A3B8` de Simple Icons se pierde en el tema claro). Descargado el 2026-11-25, sin cambios. |
| `fal.svg` | Hecho a mano para la bandeja: la palabra «fal» en minúsculas, dibujada con trazos (sin tipografía ni cuadrado) | Propio | Simple Icons no tiene fal (slugs `fal` y `falai`: 404) y fal.ai no publica un kit de marca con licencia (`/brand`, `/press`, `/brand-kit` y `/media-kit`: 404, comprobado el 2026-11-25). Sin color de marca claro en fal.ai, se pinta con el del texto. La primera versión (una «f» en un cuadrado redondeado) se confundía con Facebook. |
| `gemini.svg` | Hecho a mano para la bandeja: una estrella de cuatro puntas | Propio | La voz de la llamada (Gemini Live). Sin licencia comprobada del logo de Gemini, se dibuja una estrella sencilla de una tinta y se pinta con el color del texto. |
| `qwen.svg` | Hecho a mano para la bandeja: una «Q» dibujada con un círculo y una cola | Propio | La voz de la llamada con Qwen Omni (Alibaba Cloud). Sin licencia comprobada del logo de Qwen ni de Alibaba, se dibuja una «Q» sencilla de una tinta y se pinta con el color del texto. |
| `openai.svg` | Hecho a mano para la bandeja: monograma «O» sobre un cuadrado | Propio | Simple Icons retiró el logo de OpenAI (no está en `data/simple-icons.json` de la 16.38.1 y `icons/openai.svg` da 404 en esa versión). Sin una licencia clara, monograma. |
| `codex.svg` | Hecho a mano para la bandeja: el símbolo de terminal `>_`, dibujado con trazos | Propio | El anillo de uso de Codex. Mismo motivo que `openai.svg` (sin licencia clara del logo); el `>_` se distingue de OpenCode a 11 px. |
| `x.svg` | Simple Icons 16.38.1, slug `x`: https://cdn.jsdelivr.net/npm/simple-icons@16.38.1/icons/x.svg | CC0 1.0 (el SVG); la marca es de X Corp. | Se pinta con el color del texto. Descargado el 2026-12-23, sin cambios. |
| `linkedin.svg` | Hecho a mano para la bandeja: las letras «in» recortadas en un cuadrado | Propio | Simple Icons no tiene LinkedIn en la 16.38.1 (`icons/linkedin.svg`: 404). |
| `local.svg` | Hecho a mano para la bandeja: un monitor dibujado con trazos | Propio | «En este equipo» (tu servidor de imágenes). Se pinta con el color del texto. |

`claude.svg`, `opencode.svg` y `codex.svg` se usan además dentro del anillo de uso de cada suscripción (Claude, OpenCode Go y Codex), servidos en `/static/logos/`.

Simple Icons: https://simpleicons.org (licencia CC0 de los SVG: https://github.com/simple-icons/simple-icons/blob/develop/LICENSE.md). CC0 cubre el dibujo, no la marca: aquí solo se usan para nombrar la integración a la que se conecta el usuario, en su propia bandeja.
