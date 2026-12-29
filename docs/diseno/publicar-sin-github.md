# Publicar sin ver GitHub, despliegues ni comandos

Propuesta para decidir, 2026-12-28. No hay nada construido. Precios consultados ese día.

**Qué ve la persona:** «Publicando…» → «Publicado», «Volver a la versión de ayer» y «Ver detalle». Ramas, GitHub
y registro siguen en «Avanzado» para quien programa.

## Son dos problemas

| | Actualizar Scroll Builder | Publicar lo que crea la persona |
|---|---|---|
| Hoy | Repetir el instalador en la terminal | GitHub, un alojamiento, claves y permisos sueltos |
| Propuesta | Un actualizador aparte: copia los datos, prueba la versión nueva, cambia y, si falla, vuelve solo | La app publica, no la conversación. La persona aprueba la carpeta y el destino |
| Lo que no resuelve | La primera instalación y el inicio de sesión en Claude siguen siendo de la persona | Abrir su cuenta en el alojamiento, una vez |

## Dónde se toca hoy lo técnico

| Momento | Hoy | Con la propuesta |
|---|---|---|
| Instalar | Orden en la terminal o descargable | Igual; el descargable evita la orden |
| Iniciar sesión en Claude | Navegador, lo hace la persona | Igual: la app nunca toca esa credencial |
| Actualizar y reiniciar | Repetir la orden | Sola, tras un sí |
| Guardar versiones | Git a mano o ninguna; una carpeta nueva creada en la web no lo tiene | Sola, en cada cambio |
| Subir, revisar y fusionar | GitHub y un permiso por cambio | No existe para quien no programa; con git, una regla que se enciende por proyecto |
| Desplegar | Orden, panel ajeno o permiso | «Publicar», con el destino ya aprobado |
| Claves | Copiar y pegar de cada servicio | «Conectar» donde el servicio lo permita |
| Volver atrás | Git o reinstalar | «Volver a la versión de ayer» |

## Dónde vive lo que crea

| | 1. En su equipo y en su alojamiento | 2. En su GitHub | 3. En cuentas nuestras |
|---|---|---|---|
| Código | Versiones guardadas en el equipo, sin que vea git | Repositorio privado suyo | Organización nuestra |
| Web | Su cuenta de Cloudflare, conectada una vez | Hace falta otro alojamiento: GitHub Pages no admite negocios | Subdominio nuestro |
| Qué hace la persona | Crear una cuenta y pulsar «Conectar» | Crear dos cuentas y conectar las dos | Nada |
| Cuota nuestra al mes | 0 € | 0 € | 31 € hasta 1.000 webs, 68 € con 3.000 (calculado) |
| Plazo | Días si la conexión funciona; si no, se pega una clave | Igual | Sin fecha: antes, contratos |
| Riesgo mayor | Si el disco muere sin copia fuera, se pierde el historial | Sigue viendo GitHub al conectarlo | Datos de terceros y webs ajenas a nuestro cargo |
| Legal | Sin freno para nosotros; la persona responde de su web | Con condiciones | No antes de cumplir la lista de abajo |

La cuota de la vía 3 son 25 $ de Workers for Platforms (1.000 webs incluidas, 0,02 $ cada una de más) y 2 puestos de
GitHub Team a 4 $, a 1,0677 $ por euro. **No incluye** abogado, seguro ni atender avisos de abuso: sin presupuestar.

**Recomendada: la 1.** Para esconder GitHub no hace falta tener los repositorios de nadie: basta con no necesitarlo.
La copia fuera se ofrece a todos sin nombrar GitHub: una carpeta sincronizada que elija la persona, con su sí. La 2
queda en «Avanzado». La 3 se reabre si crear la cuenta de alojamiento frena a la gente.

### Por qué Cloudflare primero

| Plan gratis | Límite que importa |
|---|---|
| Cloudflare Workers | Peticiones a ficheros estáticos gratis y sin límite; 100 webs por cuenta |
| Netlify | 300 créditos al mes y 15 por publicación: 20 publicaciones como mucho y, al agotarse, **se pausan todas las webs** |
| Vercel | Solo uso personal o no comercial: no vale para un negocio |

Por comprobar antes de construir: que la conexión de Cloudflare pueda volver a una app instalada en `localhost`. Si no,
la persona pega una clave una vez. Cloudflare también deja publicar sin cuenta y reclamar la web en 60 minutos: sirve
para enseñar el resultado antes de pedir el registro.

## Volver atrás

- **La web:** la app publica otra vez la copia local anterior. La de hoy queda guardada y se puede volver a ella.
- **La app:** vuelve el programa, no los datos; restaurar los de ayer borraría lo hecho hoy. La versión anterior tiene
  que saber leer los datos nuevos.
- **Fuera por ahora:** apps con servidor y base de datos. La pantalla no promete volver atrás en ellas.

## Reglas

- **Qué sale:** la primera vez se ve la carpeta, la cuenta y la dirección pública: «Publicar» o «Cancelar». Solo sale esa
  carpeta. Se vuelve a preguntar si cambian el destino, la receta o los programas que la construyen, y se para si
  aparece un tipo de fichero nuevo, una clave o algo que parezca datos personales.
- **Fusionar:** apagado de serie. Quien lo enciende en un proyecto acepta que la app una un cambio con la revisión hecha
  sobre ese commit exacto y las pruebas en verde. Sin encenderlo, en un proyecto con git no hay ramas, commits ni subidas
  por nuestra cuenta.
- **Actualizar:** un sí una vez, con dos botones iguales, y se dice qué servidor ve la IP. Solo versiones publicadas, con
  la firma comprobada antes de ejecutar nada; nunca `main`. Quien desarrolla la app puede seguir `main` en su equipo.
- **Verdad:** «Publicado» solo sale si la dirección responde con la versión nueva.
- **Límite que hay que decir:** Claude trabaja con el mismo usuario del equipo. Que publique la app y no la conversación
  evita errores y deja rastro, pero no es un aislamiento. Las claves llevan permisos mínimos y se pueden desconectar.

## Condiciones de la vía 3

Titular identificado; contrato de encargo y lista de subencargados (RGPD, art. 28); GitHub de pago con su acuerdo de datos;
condiciones de uso, contacto y aviso y retirada (Reglamento de Servicios Digitales, arts. 11-17); aviso legal (LSSI,
art. 10); exportación, borrado y copias. Los contratos los revisa un abogado colegiado.

## Primer corte

1. **La app publica lo aprobado**, solo en destinos que ya existen y admiten volver atrás. La clave del destino se pega
   una vez en la app. Incluye la regla de fusión, apagada de serie.
2. **La app se actualiza sola** en Linux y WSL y vuelve atrás si falla. En Mac, después.
3. **Versiones de cada proyecto y «Volver a la versión de ayer»**, sin GitHub.

Al acabarlo, quien no programa puede volver atrás, pero **todavía no puede publicar desde cero**: conectar Cloudflare es
el paso siguiente. Tampoco quita crear cuentas, ni los trámites que GitHub solo deja hacer en su web.

## Imagen concepto

Móvil (tres estados) y ordenador (con el detalle abierto), generadas con datos inventados. El repo no lleva binarios
generados; lo que cuentan es esto:

- Manda la web de la persona, en grande; el estado se lee antes que nada.
- Un botón principal, «Abrir mi web», y volver atrás siempre a la vista, sin asustar.
- Al volver, dice qué versión se ve y que la de hoy está guardada.
- El detalle dice dónde está, cuánto tardó y si se abre. Lo técnico, un nivel más abajo, en
  «Avanzado».

## Fuentes

[Cloudflare: Workers](https://developers.cloudflare.com/workers/platform/pricing/) ·
[límites](https://developers.cloudflare.com/workers/platform/limits/) ·
[Workers for Platforms](https://developers.cloudflare.com/cloudflare-for-platforms/workers-for-platforms/reference/pricing/) ·
[conexión de terceros](https://developers.cloudflare.com/fundamentals/oauth/create-an-oauth-client/) ·
[publicar sin cuenta](https://developers.cloudflare.com/workers/platform/claim-deployments/) ·
[Netlify: créditos](https://docs.netlify.com/manage/accounts-and-billing/billing/billing-for-credit-based-plans/how-credits-work/) ·
[Vercel: condiciones](https://vercel.com/legal/terms) ·
[GitHub: precios](https://github.com/pricing) ·
[límites de Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) ·
[RGPD](https://eur-lex.europa.eu/eli/reg/2016/679/oj) ·
[Servicios Digitales](https://eur-lex.europa.eu/eli/reg/2022/2065/oj) ·
[LSSI](https://www.boe.es/buscar/act.php?id=BOE-A-2002-13758) ·
[cambio de divisa del BCE](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html)
