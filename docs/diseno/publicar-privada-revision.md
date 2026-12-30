# Webs privadas: revisión de diseño (SB-870)

**Veredicto vigente: iterar, con 5 retoques** · 2.ª revisión, CPO, 2026-12-31, sobre `c1470cbb` (lo instalado; la vista es
la de `b8f85be8`). Los 8 puntos de la 1.ª están bien y no se tocan. Lo instalado se puede usar mientras tanto.

## 2.ª revisión
**Cómo se ha mirado:** el paquete instalado, en una copia con datos inventados: 14 pantallas a 390×844, 375×667 (claro y
oscuro) y 1280×800. Desborde 0 px en las 56 capturas, ningún contenedor con scroll, 0 errores de página.

| Punto de la 1.ª lista | | Evidencia |
|---|---|---|
| 1 Palabras de lo privado | cumple | la tabla entera; queda el nombre de la sección, decisión 1 |
| 2 Tras entrar, a la web | cumple | desde `/w/taller/blog/` se acaba en `/w/taller/blog/` |
| 3 Esperar sin mentir | cumple | solo «Guardando una copia en tu ordenador» |
| 4 «Reintentar» | cumple | vuelve a pedir la página (1 → 2 peticiones) y se abre |
| 5 La página que falta | cumple | aviso de la app, claro y oscuro; «Ir al inicio de tu web» la abre |
| 6 «Copiar» en la fila | cumple | con versión anterior, 375×667 sin scroll |
| 7 Enlace para el móvil | cumple | enseña la dirección de fuera; sin ella, «Solo en este ordenador» |
| 8 Aviso de enlace de fuera | cumple | textos exactos |
| Volver a la app instalada | cumple | barra «‹ Scroll Builder», emulada; no probada en un móvil real |

### Jueces ciegos (Opus, 390; pregunta y umbral escritos antes)
| Versión | La ve solo su dueño | Citan el nombre de la sección | Citan otra cosa |
|---|---|---|---|
| A · «Publicar» (instalada) | 2 de 2 | **2 de 2** | «public» 2 de 2; «Copiar» 2 de 2, y dicen que el texto de al lado lo aclara |
| B · «Tus webs» | 2 de 2 | **0 de 2** | «public» 2 de 2; «Copiar» 2 de 2, igual |
| B con los 5 retoques | 2 de 2 | **0 de 2** | «Nada» en las dos pantallas, 2 de 2 |

Una primera ronda se anuló entera: los jueces eran subagentes y recibían el texto de la tarea. **Un juez ciego se lanza como
proceso aparte**, en una carpeta vacía con solo las capturas, y se le pregunta si sabía algo:
`claude -p --model opus --setting-sources project --strict-mcp-config --tools Read --allowedTools Read --no-session-persistence`

### Decisiones
1. **«Publicar» pasa a «Tus webs».** Sirve también para las que salen a internet, y la acción de esas sigue siendo «Publicar».
   En el ordenador el nombre no sale en la cabecera, pero sí en el menú.
2. **La prueba con el paquete instalado en una copia vale** como captura en producción de las pantallas con sesión, si los
   ficheros de la vista son idénticos a los instalados, los datos son inventados y lo que se ve sin sesión se mira en
   producción de verdad. No se pide la sesión del dueño ni se crea otra. No cubre un móvil real con la app instalada: eso lo
   prueba el dueño con la pregunta abierta de SB-870.
3. **Fuera de la lista:** «Copiar» **se queda** (sirve para abrirla en el móvil, y todos los jueces que la citan dicen que el
   texto de al lado lo aclara). El punto verde y «Volver a la de las HH:MM» **se arreglan** (retoques 2 y 3).

### Lista cerrada (2.ª)
| # | Dónde | Hoy | Pasa a |
|---|---|---|---|
| 1 | Nombre de la sección (menú, cabecera y título de la lista) | Publicar | Tus webs |
| | Enlace para volver a la lista | ‹ Tus webs | ‹ Todas |
| | Lista, enlace de abajo | Publicar otra web | Añadir otra web |
| 2 | Web privada, `publicado` y `vuelta`: el punto va con su palabra, como en la lista (8 px) | Tu web privada ● / Hoy, 00:33 · solo para ti | Tu web privada / ● Solo para ti · Hoy, 00:33 |
| 3 | Botón, si la anterior y la puesta dicen la misma hora | Volver a la de las 00:33 | Volver a la anterior |
| 4 | Detalle, versiones que dicen la misma hora | Hoy, 00:33 | Hoy, 00:33:12 |
| 5 | Web privada, «Qué lleva»: la carpeta, solo en el detalle | La carpeta «public» / 2 ficheros · 1 KB · html | 2 ficheros / 1 KB · html |

Con sus textos en inglés. Las webs que salen a internet no cambian en 2 y 5. Hay un prototipo que ya cabe en todos los
tamaños, en la rama local `proto/sb-870-pulido-cpo` (sin pruebas ni inglés: es punto de partida, no entrega).

### Se da por cerrada cuando
Los 5 retoques están instalados, con captura de `listo`, `publicado`, dos versiones del mismo minuto, detalle y lista a
390×844 y 375×667 (desborde 0), y dos jueces lanzados como arriba no citan el nombre de la sección ni «public». Lo comprueba
quien revise la entrega contra esta tabla: **no hace falta otra ronda del CPO**.

---

# 1.ª revisión (30-12): iterar, 8 cambios, ya aplicados

**Iterar** · CPO, 2026-12-30, sobre `4020ef28` (lo instalado). Datos inventados.
Se entiende y es seguro; falla en lo que pasa alrededor: volver tras entrar, los errores y las palabras.

## Jueces ciegos (Opus; pregunta y umbral escritos antes de las capturas; deciden 2 de 2)
| Estado | 390 | 1280 |
|---|---|---|
| Listo: qué pasa al pulsar y quién la verá | acierta | acierta |
| Publicado: qué es, quién la abre y cuándo no | acierta | acierta |
| Enlace sin sesión: qué pasa y qué harías | acierta | acierta |
| Aviso de enlace de fuera: qué ha pasado | acierta | acierta |

Lo que dijeron sin preguntárselo: «Publicar» choca con «solo para ti» (4 de 4 que vieron esos estados); no saben si la
dirección con números sirve en el móvil (4 de 4); «de fuera», ¿de qué? (2 de 2); esperaba volver solo a la web (1 de 2).

## Rúbrica
| # | Criterio | | Evidencia |
|---|---|---|---|
| 1 | Objetivo claro | cumple | 8 de 8 |
| 2 | Jerarquía | cumple | un botón principal por estado; la web, a pantalla entera |
| 3 | Idea que se recuerde | no aplica | vista de la app |
| 4 | DESIGN.md | a medias | la página que falta sale sin estilo y en blanco también en oscuro |
| 5 | Sin tics de IA | cumple | |
| 6 | Verdad | no | «Subir tu web» en una web que no sale del equipo |
| 7 | Acceso | cumple | medido: contraste ≥ 4,5, toque ≥ 44 px, foco en «Cancelar»; claro, oscuro e inglés |
| 8 | Acabado | no | dos errores sin salida útil |
| 9 | Concepto | no aplica | hereda el de SB-639 |
| 10 | Aprendizajes | a medias | APR-67: cuatro botones apilados |
| 11 | Fricción | no aplica | sin registro ni pago nuevos |
| 12 | Móvil sin scroll | no | con una versión anterior, a 375×667: 556 px en 529. Sin «Copiar enlace» cabría (504, calculado) |

## Lista cerrada
1. **Palabras de lo privado.** No se dice «publicar» ni «publicado» en los estados de una web privada:

   | Sitio | Hoy | Pasa a |
   |---|---|---|
   | Carta | ¿Publico tu web? · Revisar y publicar | Tu web privada está lista · Verla y crear el enlace |
   | `listo` | Listo para publicar · Publicar | Tu web privada · Crear mi enlace |
   | `publicando` | Publicando… | Preparando tu web… |
   | `publicado`, `vuelta` | Publicado · Publicar los cambios | Tu web privada · Poner los cambios |
   | `fallo` | No se ha publicado | No se ha podido preparar |
   | Lista y versiones | Publicada | Privada (lista) · En uso (versiones) |
   | «Qué sale» | Qué sale | Qué lleva |
2. **Tras entrar, a la web.** «Entra para verla» lleva a `/` y ahí se queda (medido). Al entrar se abre sola la página
   pedida, y el texto deja de decir «abre otra vez este enlace». Solo rutas propias bajo `/w/`: nunca una dirección de fuera.
3. **Esperar sin mentir.** Fuera «Subir tu web», «Comprobar que se abre» y «Puede tardar unos minutos»: solo «Guardando
   una copia en tu ordenador».
4. **«Tu ordenador no contesta»** ofrece «Reintentar» (vuelve a pedir esa página), no «Abrir Scroll Builder», que tampoco abrirá.
5. **La página que falta** usa el mismo aviso que los demás (`.marco-aviso`, claro y oscuro) con «Ir al inicio de tu web».
   Lo mismo la que pesa demasiado.
6. **«Copiar enlace»** pasa a la fila «Enlace», a la derecha, como «Copiar»; se quita el botón de abajo. Con versión
   anterior, 375×667 cabe sin scroll.
7. **Un enlace que sirva en el móvil.** Desde `127.0.0.1` se enseña y se copia el de fuera si lo hay
   (`cuentas.direccion_publica`); si no, bajo el enlace: «Solo en este ordenador».
8. **Aviso de enlace de fuera:** título «Este enlace sale de tu web». Y «Solo se abre con tu sesión» pasa a «Solo se abre
   si has entrado en tu Scroll Builder».

## Sin comprobar
Con la app instalada en el móvil, «Abrir mi web» puede dejar a la persona sin botón para volver: el marco no lleva ninguno.
Se mira en un móvil o emulado antes de cerrar la iteración; si no hay vuelta, se añade.

## Se da por cerrada cuando
Los 8 puntos, con captura de cada uno a 390×844 y 375×667 y prueba de los puntos 2, 4 y 5; y dos jueces nuevos ante `listo`
y `publicado` dicen quién la ve y ninguno dice que parece pública.
