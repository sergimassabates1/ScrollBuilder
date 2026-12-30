# Webs privadas: revisión de diseño (SB-870)

**Veredicto: iterar** · CPO, 2026-12-30, sobre `4020ef28` (lo instalado). Datos inventados.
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
