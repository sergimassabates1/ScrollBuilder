# Concepto: instalador con ventanas («Una cosa por ventana»)

Imagen aprobada por quien mantiene el proyecto: en la Bandeja, visual `058b8838ea804617bb9a746ac45465e8`
(generada; el repo no lleva binarios generados). Sirve para Windows y Mac.

## Vueltas
1. Tres direcciones: una cosa por ventana, lista de pasos y columna lateral. Elegida **una cosa por ventana**.

## Intención
- Cada ventana pide o cuenta una sola cosa: logo, título y, debajo, la barra o un botón. Nada de terminal.
- Tres momentos: instalando (barra, qué hace y cuánto tarda), entrar en Claude y tu cuenta.
- En «Tu cuenta», Google es lo principal; usuario y contraseña, un enlace discreto.
- Mucho aire, un solo acento y la lima solo en el logo, como la bienvenida de la app.

## Lo técnico que el diseño tiene que contar
| Caso | Qué pasa | Estado |
|---|---|---|
| Entrar en Claude | `claude auth login` funciona sin terminal: abre el navegador y espera. A veces la página da un código que hay que pegar | Comprobado en Linux |
| Ubuntu en Windows | Windows pide permiso con su propia ventana y, la primera vez, puede pedir reiniciar | Sin probar en un Windows real |
| Herramientas de Apple | Las instala una ventana de Apple; la nuestra espera (30 minutos como mucho) | Sin probar en un Mac real |
| Fallo | Se dice qué ha fallado; abrir el instalador otra vez sigue donde estaba | `setup.sh` ya lo marca |
| Cuenta | Usuario y contraseña los crea `bandeja init`; Google vincula el equipo desde la app abierta | Sin construir |

`installers/setup.sh` con `SCROLLBUILDER_UI=1` no espera ninguna tecla y marca por dónde va con líneas
`@step tools|claude|signin|app|account`, `@done` y `@error <motivo>`.
