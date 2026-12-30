#!/usr/bin/env bash
# Crea la base y el almacén (en la UE), aplica el esquema y despliega en la cuenta del token.
#   CLOUDFLARE_API_TOKEN=… TITULAR_NOMBRE=… TITULAR_NIF=… TITULAR_DOMICILIO=… TITULAR_CORREO=… ABUSO_CORREO=… ORDENES_CORREO=… \
#     REMITENTE=… [AVISOS_A=…] ./desplegar.sh mi-dominio.ejemplo
# Repetible. No toca ADMIN: se pone a mano en el panel de Cloudflare (README «Desplegar»).
set -euo pipefail
cd "$(dirname "$0")"
dominio="${1:?uso: ./desplegar.sh <dominio>}"
: "${CLOUDFLARE_API_TOKEN:?falta el token de la cuenta de alojamiento}"
# Sin titular no hay aviso legal, y sin remitente quien denuncia no recibe acuse ni decisión.
for v in TITULAR_NOMBRE TITULAR_NIF TITULAR_DOMICILIO TITULAR_CORREO ABUSO_CORREO ORDENES_CORREO REMITENTE; do
  [ -n "${!v:-}" ] || { echo "falta $v" >&2; exit 1; }
done
nombre=scrollbuilder-alojamiento
w() { npx --no-install wrangler "$@"; }

npm ci --no-audit --no-fund
id() { w d1 list --json | node -e 'const l=JSON.parse(require("fs").readFileSync(0));process.stdout.write(l.find(x=>x.name===process.argv[1])?.uuid??"")' "$nombre"; }
[ -n "$(id)" ] || w d1 create "$nombre" --jurisdiction eu
w r2 bucket info "$nombre" --jurisdiction eu > /dev/null 2>&1 || w r2 bucket create "$nombre" --jurisdiction eu

# La configuración con tu dominio y tu base no entra en git.
sed -e "s/ejemplo\.test/$dominio/g" -e "s/00000000-0000-0000-0000-000000000000/$(id)/" wrangler.toml > wrangler.produccion.toml
# Titular, contactos y remitente salen del entorno: el repo es público. Como texto TOML, con sus comillas.
node -e 'const fs=require("fs"),f="wrangler.produccion.toml";let t=fs.readFileSync(f,"utf8");
for(const v of "TITULAR_NOMBRE TITULAR_NIF TITULAR_DOMICILIO TITULAR_CORREO ABUSO_CORREO ORDENES_CORREO REMITENTE AVISOS_A CIERRE".split(" "))
  if(process.env[v])t=t.replace(new RegExp(`^${v} = ""`,"m"),()=>`${v} = ${JSON.stringify(process.env[v])}`);
fs.writeFileSync(f,t)'
w d1 execute "$nombre" --remote --yes --file schema.sql -c wrangler.produccion.toml
w deploy -c wrangler.produccion.toml
w secret list -c wrangler.produccion.toml | grep -q PIMIENTA ||
  node -e 'process.stdout.write(require("crypto").randomBytes(32).toString("base64url"))' | w secret put PIMIENTA -c wrangler.produccion.toml
echo "Desplegado. Falta, si no está: el registro DNS comodín y el secreto ADMIN."
