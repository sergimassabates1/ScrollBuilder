-- D1 con jurisdicción eu. Sin correos ni IP de quien publica: una instalación es un identificador y el hash de su clave.
-- Fechas en milisegundos Unix.
CREATE TABLE IF NOT EXISTS instalaciones (
  id TEXT PRIMARY KEY,
  hash TEXT NOT NULL UNIQUE,
  creada INTEGER NOT NULL,
  revocada INTEGER
);
CREATE TABLE IF NOT EXISTS invitaciones (
  hash TEXT PRIMARY KEY,
  caduca INTEGER NOT NULL
);
-- El nombre de una web publicada no pasa nunca a otra instalación: la fila queda aunque se borre.
CREATE TABLE IF NOT EXISTS sitios (
  nombre TEXT PRIMARY KEY,
  instalacion TEXT,                 -- NULL: su instalación se borró
  estado TEXT NOT NULL DEFAULT 'activa' CHECK (estado IN ('activa', 'retirada', 'borrada')),
  version TEXT,                     -- la que se sirve
  publicada INTEGER,                -- se publicó alguna vez: el nombre ya no se libera
  retirada INTEGER,                 -- cuándo se retiró; el porqué, en `decisiones`
  conservar INTEGER,                -- una autoridad manda guardar lo retirado: no se borra al vencer el plazo
  reserva INTEGER,                  -- hasta cuándo una autoridad prohíbe avisar de la retirada
  creada INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sitios_instalacion ON sitios (instalacion);
CREATE TABLE IF NOT EXISTS versiones (
  id TEXT PRIMARY KEY,
  sitio TEXT NOT NULL,
  estado TEXT NOT NULL DEFAULT 'borrador' CHECK (estado IN ('borrador', 'lista', 'borrando')), -- borrando: ya nadie la toca
  creada INTEGER NOT NULL,
  publicada INTEGER,                -- la primera vez: ordena «volver a la anterior»
  bytes INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_versiones_sitio ON versiones (sitio);
CREATE TABLE IF NOT EXISTS ficheros (
  version TEXT NOT NULL,
  ruta TEXT NOT NULL,
  i INTEGER NOT NULL,
  bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  subido INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (version, ruta)
);
CREATE INDEX IF NOT EXISTS ix_ficheros_i ON ficheros (version, i);
CREATE TABLE IF NOT EXISTS denuncias (
  id TEXT PRIMARY KEY,
  sitio TEXT NOT NULL,
  url TEXT NOT NULL,
  version TEXT,                     -- la que se veía al denunciar
  motivo TEXT NOT NULL,
  detalle TEXT NOT NULL,
  nombre TEXT NOT NULL DEFAULT '',
  correo TEXT NOT NULL DEFAULT '',
  creada INTEGER NOT NULL
);
-- Registro de decisiones (Reglamento de Servicios Digitales, art. 17): sin datos de quien denuncia.
CREATE TABLE IF NOT EXISTS decisiones (
  id TEXT PRIMARY KEY,
  sitio TEXT NOT NULL,
  denuncia TEXT,                    -- su referencia, si la hubo
  recibida INTEGER,                 -- cuándo llegó la denuncia
  url TEXT NOT NULL,                -- la dirección denunciada o, sin denuncia, la de la web
  categoria TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('retirada', 'restaurada', 'sin_retirada')),
  alcance TEXT NOT NULL CHECK (alcance IN ('web', 'instalacion')),
  origen TEXT NOT NULL,
  hechos TEXT NOT NULL,
  base TEXT NOT NULL,
  actuada INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_decisiones_sitio ON decisiones (sitio, actuada);
-- Qué condiciones aceptó cada instalación y cuándo. Se guarda 3 años desde que se borra (`fin`).
CREATE TABLE IF NOT EXISTS aceptaciones (
  instalacion TEXT NOT NULL,
  version TEXT NOT NULL,
  fecha INTEGER NOT NULL,
  fin INTEGER,
  PRIMARY KEY (instalacion, version)
);
CREATE TABLE IF NOT EXISTS limites (
  clave TEXT NOT NULL,
  ventana INTEGER NOT NULL,
  n INTEGER NOT NULL,
  hasta INTEGER NOT NULL,
  PRIMARY KEY (clave, ventana)
);
CREATE TABLE IF NOT EXISTS ajustes (
  clave TEXT PRIMARY KEY,
  valor TEXT NOT NULL
);
