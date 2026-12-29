# Alojamiento de webs publicadas

Las webs estáticas que se publican desde Scroll Builder viven en `<nombre>.<dominio>`. Quien publica no crea
ninguna cuenta y su código sigue en su equipo: aquí solo llega la web ya hecha. Un Worker, una base D1 (decide
qué se ve en cada visita) y un almacén R2 (los ficheros), los dos en la UE. No corre código de nadie.

Estado: probado en el simulador de Cloudflare, **sin desplegar**. No se abre a nadie de fuera hasta cumplir lo
legal (registro por invitación de serie).

## API para la app

Base `https://api.<dominio>`. JSON. Salvo el alta, todo lleva `Authorization: Bearer <credencial>`.
La credencial es de una instalación y solo ve y toca sus webs: guárdala como cualquier otra clave.

| Petición | Qué hace | Respuesta |
|---|---|---|
| `POST /v1/instalaciones` `{invitacion}` | Alta. Una vez | `201 {instalacion, credencial, topes}` |
| `POST /v1/sitios/<nombre>/versiones` `{ficheros:[{ruta, bytes, sha256}]}` | Abre una versión (la web entera) | `201 {version, subir:[{i, ruta}]}` |
| `PUT /v1/sitios/<nombre>/versiones/<version>/ficheros/<i>` (bytes) | Sube un fichero. Repetible | `200` |
| `POST /v1/sitios/<nombre>/versiones/<version>/publicar` | La pone a la vista, entera o nada | `200 {version, direccion}` |
| `POST /v1/sitios/<nombre>/volver` `{version?}` | Vuelve a la anterior (o a esa) | `200 {version, direccion}` |
| `GET /v1/sitios/<nombre>` | Estado, versiones y, si está retirada, `retirada` | `200` |
| `GET /v1/sitios/<nombre>/versiones/<version>` y `…/ficheros/<i>` | Exportar | manifiesto y bytes |
| `DELETE /v1/sitios/<nombre>` | Borra versiones y ficheros. El nombre sigue siendo suyo | `200` |
| `GET /v1/instalacion` | Todo lo que el servicio sabe de ella | `200` |
| `POST /v1/instalacion/credencial` | Cambia la credencial; la vieja deja de valer | `201 {credencial}` |
| `DELETE /v1/instalacion` | Borra la cuenta y sus webs | `200` |

**Decir «Publicado»** solo cuando un `GET` de `direccion` (desde el equipo de la persona, sin caché) responda
`200` con la cabecera `x-version` igual a la `version` publicada.

**Retirada** (`estado: "retirada"`): `retirada` = `{referencia, categoria, alcance, origen, hechos, base, fecha,
reclamar, plazo_dias}`. Hay que enseñárselo a quien publicó.

**Errores** `{error, …}`: `credencial` 401 · `invitacion`, `registro_cerrado`, `retirada`,
`instalacion_bloqueada`, `demasiadas_webs`, `demasiados_nombres` 403 · `no_existe` 404 · `nombre_ocupado`, `faltan_ficheros` (con
`subir`), `sin_version_anterior`, `cambio_a_la_vez` 409 · `grande` 413 · `nombre`, `ruta`, `tipo`, `huella`,
`tamano`, `sin_ficheros`, `sin_portada`, `demasiados_ficheros`, `fichero_grande`, `web_grande` 422 ·
`demasiadas`, `demasiadas_publicaciones` 429 · `parado` 503 · `servicio_lleno` 507.

## Qué se admite

- Topes (variables del Worker): 500 ficheros, 10 MB por fichero, 25 MB por web, 5 webs y 30 publicaciones al día
  por instalación (20 nombres contando las borradas), 3 versiones guardadas, 9 GB en total.
- Tiene que haber `index.html`. Solo tipos de web (`TIPOS` en `src/reglas.js`): ni ejecutables, ni comprimidos,
  ni mapas de código, ni ficheros ocultos (`.env`, `.git`).
- Nombres: 3 a 40 letras, cifras o guiones; sin marcas, bancos, `login`, `admin` o `soporte`.
- Solo `GET` y `HEAD`. Sin service workers (seguirían sirviendo una web retirada). Los formularios no llegan aquí.

## Denuncia y retirada

- `https://api.<dominio>/denunciar` (y `/_sb/denunciar` en cada web): sin cuenta, con referencia.
- `https://api.<dominio>/admin`: retirar (vale en la siguiente visita), restaurar, bloquear una instalación,
  parar todas las webs, crear invitaciones y bajar el registro de decisiones en CSV.
- Lo retirado se guarda 6 meses; denuncias y decisiones, 3 años (`src/limpieza.js`).
- Correo (acuse, decisión y aviso): secreto `RESEND_CLAVE` y variables `REMITENTE` y `AVISOS_A`. Sin ellos no sale.

## Aislamiento entre webs

Cada web es un origen distinto: no lee el almacenamiento de las demás. Pero hasta que el dominio esté en la
[Public Suffix List](https://publicsuffix.org) una web puede escribir cookies para todo el dominio. El servicio
no usa ni lee cookies; una web publicada no debe fiarse de las suyas. La lista pide miles de usuarios.

## Probar

```sh
npm ci
npm test            # workerd, D1 y R2 simulados; sin cuenta ni red
npm run local       # http://api.localhost:8787 y http://<nombre>.localhost:8787
npm run medir       # operaciones por visita y factura mensual
```

## Coste medido

Una visita a una web de 8 ficheros: 8 peticiones al Worker, 8 consultas (46 filas) a D1 y 8 lecturas de R2 solo
si la caché está vacía. La caché ahorra lecturas de R2, no peticiones.

| Al mes, 2000 visitas por web | 100 webs | 1000 webs | 3000 webs |
|---|---|---|---|
| Workers de pago y R2 (USD, peor caso: sin caché) | 5 | 9 | 32 |

Precios del 29-12-2026, con R2 a 0,0185 USD/GB-mes (altas desde 2027); la CPU extra supone 3 ms por petición.

## Desplegar

En una cuenta de Cloudflare solo para esto y un dominio que no sea el de la app (un corte no la arrastra).

1. Cuenta, verificación en dos pasos, R2 activado y dominio (Registrar).
2. DNS: registro `AAAA`, nombre `*`, valor `100::`, con proxy (nube naranja).
3. Token de API con Workers Scripts, D1, R2 y Workers Routes (editar).
4. `CLOUDFLARE_API_TOKEN=… ./desplegar.sh <dominio>` (sin probar contra una cuenta real). Contactos de denuncia y
   remitente, en el mismo entorno: `ABUSO_CORREO`, `REMITENTE`, `AVISOS_A`.
5. En el panel: Workers → este Worker → Settings → Variables and Secrets → secreto `ADMIN` (24+ al azar).
