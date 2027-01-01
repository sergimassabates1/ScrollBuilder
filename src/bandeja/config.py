"""Configuración de la bandeja: nada escrito a fuego.

Vive en `~/.config/bandeja/config.toml` (o en `$BANDEJA_CONFIG`). Sin fichero, la bandeja arranca
con lo de por defecto: solo `127.0.0.1`, sin proyectos y sin plugin (Claude Code va con lo que
tenga el usuario). Ejemplo:

    port = 8790
    hosts = ["127.0.0.1", "localhost", "mi-equipo.mi-red.ts.net"]
    plugin_dir = "~/mi-plugin"          # opcional: `claude --plugin-dir`
    max_runs_simultaneos = 3            # runs de `claude` a la vez; el resto espera en cola
    data_dir = "~/.local/share/bandeja" # store, adjuntos, visuales y logs de los runs
    add_dirs = ["~/proyectos/_worktrees"]
    extensiones = ["mi_paquete.bandeja_ext:extension"]
    voz = "local"                       # opcional: sin él, el primer audio pregunta

    [proyectos.web]
    repo = "~/proyectos/web"
    name = "Mi web"

    [ext.mi-extension]   # lo que lea cada extensión; el núcleo no lo mira
    algo = 1
"""

from __future__ import annotations

import hashlib
import json
import os
import tomllib
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator, model_validator

from bandeja import i18n
from bandeja.entorno import quitar_claves_api

PUERTO_POR_DEFECTO = 8790
HOSTS_POR_DEFECTO = ["127.0.0.1", "localhost"]


_XDG = (("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"))


def _xdg(var: str, defecto: str) -> Path:
    # `scrollbuilder try`: todo lo de Scroll Builder bajo una carpeta temporal. Las XDG no se
    # cambian: las heredarían git, gh y claude dentro de cada run.
    if base := os.environ.get("BANDEJA_BASE"):
        return Path(base) / var.split("_")[1].lower()
    return _xdg_real(var, defecto)


def _xdg_real(var: str, defecto: str) -> Path:
    valor = os.environ.get(var)
    return Path(valor) if valor else Path.home() / defecto


def dir_config() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "bandeja"


def dir_datos() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / "bandeja"


def dir_estado() -> Path:
    return _xdg("XDG_STATE_HOME", ".local/state") / "bandeja"


def dir_estado_de(data_dir: Path) -> Path:
    """Dónde van los runs de la bandeja con esos datos y, al lado, sus `plugin*/`, `opencode/` y su
    config efectiva. La carpeta de estado es de la bandeja instalada; una con otros datos (un
    servidor de prueba) va aparte: su poda y su limpieza de logs borraban lo de la otra."""
    propios = Path(data_dir).expanduser().resolve()
    instalada = _datos_de_la_instalada()
    if instalada is None or propios == instalada:
        return dir_estado()
    return dir_estado() / f"instalacion-{huella_instalacion(propios)}"


def _datos_de_la_instalada() -> Path | None:
    """El `data_dir` de la bandeja instalada: el de la config de su servicio o, sin servicio, el de
    `config.toml`. Sin ninguna de las dos, el de serie si ya tiene tablero; si no, no se sabe (None)
    y nadie se muda. No depende de quién arranque antes ni de `BANDEJA_CONFIG`."""
    for ruta in (_config_del_servicio(), dir_config() / "config.toml"):
        if ruta is None or not ruta.is_file():
            continue
        try:
            texto = ruta.read_text(encoding="utf-8")
            datos = json.loads(texto) if ruta.suffix == ".json" else tomllib.loads(texto)
            return Path(datos.get("data_dir") or dir_datos()).expanduser().resolve()
        except (OSError, ValueError, TypeError, AttributeError):
            continue  # rota: esa bandeja tampoco arranca
    serie = dir_datos().resolve()
    return serie if (serie / "tablero.db").is_file() else None


def _config_del_servicio() -> Path | None:
    if os.environ.get("BANDEJA_BASE"):
        return None  # la prueba tiene sus carpetas: el servicio es de la instalación de verdad
    from bandeja import actualizacion  # tarde: importa este módulo

    return actualizacion.config_del_servicio()


def carpetas_reales() -> list[Path]:
    """En la prueba (`BANDEJA_BASE`), las carpetas de config, datos y estado de la instalación de
    verdad de este usuario: lo que protege sus secretos las sigue cubriendo. Fuera de ella, nada."""
    if not os.environ.get("BANDEJA_BASE"):
        return []
    todas = (*_XDG, ("XDG_STATE_HOME", ".local/state"))
    return [_xdg_real(var, defecto) / "bandeja" for var, defecto in todas]


def ruta_config() -> Path:
    env = os.environ.get("BANDEJA_CONFIG")
    return Path(env) if env else dir_config() / "config.toml"


def huella_instalacion(data_dir: Path) -> str:
    """Quién es esta bandeja: `/api/salud` la da sin login y `bandeja doctor` e `init`
    la comparan con la de su config. Es un hash de la carpeta de datos (no la revela y es la misma
    en cada arranque): un servidor de otra persona en ese puerto no se toma por tuyo."""
    ruta = Path(data_dir).expanduser().resolve()
    return hashlib.sha256(f"bandeja-instalacion:{ruta}".encode()).hexdigest()[:16]


def _ruta(valor: Any) -> str:
    """Expande `~` y resuelve; devuelve texto para que valga también al validar desde JSON."""
    return str(Path(str(valor)).expanduser().resolve())


_REMOTO = r"[A-Za-z0-9][A-Za-z0-9._-]*"


def _sin_pr(valores: Any) -> Any:
    """`pr` era «Abrir PRs», que ya no existe: una config que aún lo traiga carga igual. Apagado
    también impedía fusionar (`merge` lo necesitaba): quitarlo no puede abrir ese permiso."""
    if not isinstance(valores, dict):
        return valores
    resto = {k: v for k, v in valores.items() if k != "pr"}
    if valores.get("pr") is False:
        resto["merge"] = False
    return resto


class GitPermisos(BaseModel):
    """Lo que una sesión de la bandeja puede hacer en GitHub sin pedir permiso.

    De serie, en todos los proyectos: subir y fusionar los PRs que otros hayan abierto. Scroll
    Builder nunca abre PRs. Los límites no se configuran: ni push forzado ni borrar ramas
    remotas (reglas `deny`)."""

    model_config = ConfigDict(extra="forbid")
    push: bool = True  # git push de ramas
    merge: bool = True  # gh pr merge / comment / edit / ready
    remote: str = Field(default="origin", pattern=rf"^{_REMOTO}$")  # remoto al que se sube

    _compat = model_validator(mode="before")(_sin_pr)


class GitPermisosParcial(BaseModel):
    """Override de un proyecto: lo que no dice, lo hereda de `Config.git`."""

    model_config = ConfigDict(extra="forbid")
    push: bool | None = None
    merge: bool | None = None
    remote: str | None = Field(default=None, pattern=rf"^{_REMOTO}$")

    _compat = model_validator(mode="before")(_sin_pr)


class ScopeCfg(BaseModel):
    """Un proyecto: la carpeta donde trabajan sus conversaciones y su nombre en la web."""

    model_config = ConfigDict(extra="forbid")
    repo: Path
    name: str
    git: GitPermisosParcial | None = None
    # Carpeta de la copia que está en producción: con ella, una tarea no se cierra hasta que su
    # cambio fusionado esté ahí. Sin ella, fusionar es el final (`bandeja.git_tareas`).
    despliegue: Path | None = None

    _abs = field_validator("repo", mode="before")(_ruta)

    @field_validator("despliegue", mode="before")
    @classmethod
    def _despliegue_abs(cls, valor: Any) -> str | None:
        # La config efectiva (JSON) trae `null`: con `_ruta` sería la carpeta «None» del directorio
        # actual, y ahí nunca está ninguna fusión.
        return None if valor is None else _ruta(valor)


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    port: int = Field(default=PUERTO_POR_DEFECTO, ge=1, le=65535)
    # Idioma de la app (ADR-045). Sin la clave, español: así una instalación que ya existe no
    # cambia. `bandeja init` escribe `idioma = "en"` en las nuevas.
    idioma: Literal["es", "en"] = "es"
    # Hosts válidos (cabecera Host): sin esto, un DNS rebinding hablaría con la bandeja desde otra
    # web. Una entrada de fuera (Tailscale, un túnel) se añade aquí.
    hosts: list[str] = Field(default_factory=lambda: list(HOSTS_POR_DEFECTO))
    # `claude --plugin-dir`: opcional. Sin él, Claude Code va con los plugins del usuario.
    plugin_dir: Path | None = None
    # Las conversaciones nuevas copian una sesión ya preparada (escriben menos caché).
    sesion_base: bool = False
    # Un `settings.json` de Claude Code que va en cada conversación con proyecto, sea cual sea su
    # carpeta: skills y conectores que no se usan y solo ocupan contexto. Opcional.
    claude_settings: Path | None = None
    data_dir: Path = Field(default_factory=dir_datos)
    # Carpetas de trabajo extra (`--add-dir` y escribibles): worktrees, scratch…
    add_dirs: list[Path] = []
    auth_path: Path = Field(default_factory=lambda: dir_config() / "auth.json")
    # Proyectos (en el TOML, `[proyectos.<id>]`). Sin ninguno, la web ofrece uno: el home.
    _quitados: frozenset[str] | None = PrivateAttr(default=frozenset())
    scopes: dict[str, ScopeCfg] = Field(default_factory=dict, alias="proyectos")
    models: dict[str, str] = {"*": "sonnet"}
    # Los que se pueden elegir en el chat: alias de `claude --model`.
    chat_models: list[str] = ["opus", "sonnet", "haiku", "fable"]
    # Quién crea las conversaciones nuevas de un proyecto (el `owner` de la sesión): `{scope}`
    # se cambia por el id del proyecto. Una extensión con roles lo cambia (p. ej. `{scope}-cos`).
    owner_chat: str = "{scope}"
    backup_every_minutes: int = 60
    # Respaldo opcional: un repo git donde se vuelca el store (JSON) y se sube. Sin él, no hay.
    respaldo_repo: Path | None = None
    # `true` quita `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` y `ANTHROPIC_BASE_URL` del entorno
    # de cada `claude` (nunca se paga por token). De serie no se toca cómo entra cada uno.
    quitar_claves_api: bool = False
    max_turns: int | None = None  # sin tope, como Claude Code; el límite real es run_timeout_s
    run_timeout_s: int = 86400
    # Tras la respuesta, lo que se espera a los subagentes y comandos de fondo que sigan
    # vivos (`claude` retoma el turno al acabar cada uno). Pasado el rato, el run se cierra y la
    # bandeja enseña las tareas cortadas con «Reanudar» (un servidor de fondo no acaba nunca).
    espera_fondo_s: int = 3600
    # Tope de los comandos de fondo finitos (tests, builds); mientras sigan escribiendo
    # salida se renueva (hasta `espera_fondo_s`) y, si se cortan, el run enseña «Reanudar» con el
    # aviso de qué comando y cuánto tardó.
    espera_comandos_s: int = 900
    # Un servidor de fondo (un proceso que no termina, p. ej. `npm run dev`; ver `es_servidor` en el
    # runner) no retiene el run: este tope corto y no se ofrece para reanudar.
    espera_servidores_s: int = 60
    # Vigilancia de la sesión colgada: si el log del run no crece en tantos minutos y no hay
    # subagentes ni comandos de fondo vivos, el run se corta como fallido («sin actividad desde
    # HH:MM») y se ofrece «Reanudar». 0 la desactiva.
    sin_actividad_min: float = Field(default=20.0, ge=0)
    # Reanudación automática: cuando una sesión se corta sola (subagentes o comandos de fondo que
    # el cierre del run se llevó por delante, error de la API, sin actividad, tiempo agotado), la
    # bandeja le manda sola el mensaje de «Reanudar» tras `auto_reanudar_espera_s` (se duplica en
    # cada intento seguido). Tope de intentos seguidos sin un run limpio de por medio; 0 la apaga.
    # Nunca con el login caducado ni un límite de uso: ahí reintentar solo gasta intentos.
    auto_reanudar_max: int = Field(default=3, ge=0)
    auto_reanudar_espera_s: float = Field(default=20.0, ge=0)
    # Tope de runs de `claude` a la vez en toda la bandeja.
    # Los que pasan del tope esperan en cola (`queued`) hasta que sale uno. Es uso individual
    # y normal; sube el número solo si sabes lo que haces con tu propio límite de suscripción.
    max_runs_simultaneos: int = Field(default=3, ge=1)
    # En «auto» un clasificador decide cada acción en vez de preguntar (en `claude -p` no hay a
    # quién). Nunca bypassPermissions.
    permission_mode: Literal["auto", "acceptEdits", "dontAsk"] = "auto"
    # Fichero del store si no es `<data_dir>/tablero.db` (una instalación que ya tenía el suyo).
    store_db: Path | None = None
    # Compatibilidad con una instalación anterior: nombres de cookie de sesión que también se
    # aceptan al leer (al escribir se usa siempre `bandeja_sesion`) y prefijos de scope de systemd
    # de los runs vivos al actualizar (`<prefijo><run>.scope`; los nuevos son `bandeja-run-<run>`).
    cookie_legado: list[str] = []
    # Nombre de la cookie de sesión. El navegador no separa cookies por puerto: dos instalaciones en
    # 127.0.0.1 (la de `try` y la de verdad) se pisarían la sesión con el mismo nombre.
    cookie: str = Field(default="bandeja_sesion", pattern=r"^[a-z_]+$")
    # Una línea fija sobre la web (`scrollbuilder try`: lo que se va a borrar). Vacío, nada.
    aviso_fijo: str = ""
    scopes_legado: list[str] = []
    # Carpeta de trabajo temporal de los runs. Con ella, es lo único de `/tmp` donde pueden
    # escribir (privada, 0700, creada antes de cada run); sin ella, una sesión escribe en todo
    # `/tmp`.
    scratch: Path | None = None
    # Claves y suscripciones del Web Push: secretos, nunca dentro de un repo ni del
    # directorio de datos. Por defecto, `~/.config/bandeja/webpush.json`.
    push_path: Path | None = None
    # Claves de OpenCode, un JSON 0600 (`opencode.Claves`): secretos, nunca dentro de un
    # repo ni del directorio de datos. Por defecto, `~/.config/bandeja/secretos/opencode.json`.
    opencode_claves: Path | None = None
    adjuntos_dir: Path | None = None  # por defecto, <data_dir>/adjuntos
    visuales_dir: Path | None = None  # por defecto, <data_dir>/visuales
    # El stream-json de cada run, para que sobreviva a un reinicio. Nunca dentro de un repo.
    runs_dir: Path | None = None  # por defecto, `dir_estado_de(data_dir)/runs`
    runs_keep_days: int = 7
    git: GitPermisos = Field(default_factory=GitPermisos)
    # Servicios del sistema que una sesión nunca para (`systemctl --user stop …`).
    servicios_protegidos: list[str] = ["bandeja", "bandeja-cloudflared"]
    # Servicios (o procesos) que el dictado nunca congela para quedarse con la GPU: patrones
    # (regex) sobre la unidad de systemd o el nombre del proceso, p. ej. el servidor de una demo
    # o un modelo local que atiende a alguien. Se suman a `BANDEJA_OIDO_NO_CONGELAR` (coma).
    gpu_no_congelar: list[str] = []
    # Rutas que una sesión nunca edita, además de la config de Claude Code.
    rutas_protegidas: list[str] = [
        "~/.claude.json",
        "~/.config/bandeja/**",
        "~/.cloudflared/**",
        "~/.ssh/**",
    ]
    # Claves de los proveedores de la nube (voz…): un JSON 0600 fuera de repos y datos. Una
    # extensión que ya guarde las suyas puede apuntarlo a ese fichero (misma forma).
    claves_path: Path = Field(default_factory=lambda: dir_config() / "secretos" / "claves.json")
    # Proveedor de voz de serie (`local`, `groq`…): sin él, el primer audio pregunta.
    voz: str | None = None
    # Servicio de cuentas (`cuentas.py`): por defecto, el oficial en el dominio de marca; se
    # puede personalizar o apagar con "". Sin vincular no contacta; vinculada consulta consumo.
    cuentas_url: str = Field(
        default="https://app.scrollbuilder.dev",
        pattern=r"^(|https://[a-z0-9.-]+|http://127\.0\.0\.1:\d+)$",
    )
    # Pestaña «Terminal»: una shell real en este equipo, detrás del mismo login. `false` la quita.
    terminal: bool = True
    # La llamada mínima a Haiku que lee cuánta cuota queda (`uso.Sondeo`). Con `false` el dato
    # solo llega cuando Claude trabaja y, sin uno reciente, las tareas automáticas no arrancan.
    leer_cuota: bool = True
    # Extensiones: `paquete.modulo:objeto` (una `Extension` o una función `(cfg) -> Extension`).
    extensiones: list[str] = []
    # Ajustes de cada extensión (`[ext.<nombre>]`): el núcleo no los lee.
    ext: dict[str, dict[str, Any]] = {}

    _abs = field_validator("data_dir", "auth_path", "claves_path", mode="before")(_ruta)

    @field_validator(
        "plugin_dir",
        "claude_settings",
        "respaldo_repo",
        "adjuntos_dir",
        "visuales_dir",
        "runs_dir",
        "store_db",
        "scratch",
        "push_path",
        "opencode_claves",
        mode="before",
    )
    @classmethod
    def _opcional_abs(cls, valor: Any) -> Any:
        return None if valor is None else _ruta(valor)

    @field_validator("add_dirs", mode="before")
    @classmethod
    def _lista_abs(cls, valor: Any) -> Any:
        return [_ruta(v) for v in valor] if isinstance(valor, list) else valor

    @model_validator(mode="after")
    def _derivadas(self) -> Config:
        if self.adjuntos_dir is None:
            self.adjuntos_dir = self.data_dir / "adjuntos"
        if self.visuales_dir is None:
            self.visuales_dir = self.data_dir / "visuales"
        if self.runs_dir is None:
            self.runs_dir = dir_estado_de(self.data_dir) / "runs"
        if self.push_path is None:
            self.push_path = dir_config() / "webpush.json"
        if self.opencode_claves is None:
            self.opencode_claves = dir_config() / "secretos" / "opencode.json"
        if "{scope}" not in self.owner_chat:
            raise ValueError(i18n.t("owner_chat debe llevar «{scope}»"))
        return self

    # Siempre con valor tras validar (`_derivadas`): para el tipado.
    @property
    def adjuntos(self) -> Path:
        assert self.adjuntos_dir is not None
        return self.adjuntos_dir

    @property
    def visuales(self) -> Path:
        assert self.visuales_dir is not None
        return self.visuales_dir

    @property
    def push(self) -> Path:
        assert self.push_path is not None
        return self.push_path

    @property
    def claves_opencode(self) -> Path:
        assert self.opencode_claves is not None
        return self.opencode_claves

    @property
    def runs(self) -> Path:
        assert self.runs_dir is not None
        return self.runs_dir

    @property
    def store_path(self) -> Path:
        return self.store_db or self.data_dir / "tablero.db"

    @property
    def dir_sin_proyecto(self) -> Path:
        """Carpeta de trabajo, vacía, de las conversaciones sin proyecto."""
        return self.data_dir / "sin-proyecto"

    @property
    def quitados(self) -> frozenset[str] | None:
        """Los proyectos quitados desde la app (`proyectos_quitar`). No es un ajuste: no se lee del
        TOML ni se escribe en él. None: no se pudo saber cuáles son."""
        return self._quitados

    @quitados.setter
    def quitados(self, ids: frozenset[str] | None) -> None:
        self._quitados = ids

    def quitado(self, scope_id: str | None) -> bool:
        """¿Está quitado? Sin saber cuáles lo están, lo está todo el que no esté en la config: sin
        ella, sus conversaciones irían con los permisos de git de todos."""
        if self._quitados is None:
            return bool(scope_id) and scope_id not in self.scopes
        return scope_id in self._quitados

    def owner_de(self, scope_id: str) -> str:
        return self.owner_chat.replace("{scope}", scope_id)

    def git_de(self, scope_id: str | None) -> GitPermisos:
        """Permisos de git y gh de un proyecto: el estándar y, encima, su override."""
        sc = self.scopes.get(scope_id) if scope_id else None
        if sc is None or sc.git is None:
            return self.git
        return self.git.model_copy(update=sc.git.model_dump(exclude_none=True))

    def scope(self, scope_id: str) -> ScopeCfg:
        try:
            return self.scopes[scope_id]
        except KeyError:
            raise KeyError(i18n.t("proyecto desconocido: {0}").format(scope_id)) from None


def cargar_config(path: Path | None = None) -> Config:
    """La config de `path` (TOML o JSON), o la de `ruta_config()`. Sin fichero, la de serie, salvo
    que `BANDEJA_CONFIG` la señale a propósito (un run de la bandeja la recibe para cargar las
    mismas extensiones): ahí un fichero que falta es un error, no la config de serie, que no cierra
    lo que las extensiones cierran."""
    ruta = path or ruta_config()
    if not ruta.is_file():
        if path is not None or os.environ.get("BANDEJA_CONFIG"):
            raise FileNotFoundError(i18n.t("no existe la configuración {0}").format(ruta))
        quitar_claves_api(False)
        return Config()
    texto = ruta.read_text(encoding="utf-8")
    datos = json.loads(texto) if ruta.suffix == ".json" else tomllib.loads(texto)
    cfg = Config.model_validate(datos)
    quitar_claves_api(cfg.quitar_claves_api)
    return cfg


def nombre_efectiva(data_dir: Path) -> str:
    """El fichero de la config efectiva de esta instalación. La carpeta de estado es común a todo el
    usuario: con otros datos (un servidor de prueba) va con su huella y no pisa la del real."""
    if Path(data_dir).expanduser().resolve() == dir_datos().resolve():
        return "config-efectiva.json"
    return f"config-efectiva-{huella_instalacion(data_dir)}.json"


def guardar_efectiva(cfg: Config, destino: Path) -> Path:
    """Escribe la config tal como la usa esta bandeja (privada, 0600) para que otros procesos suyos
    (el servidor MCP de cada run) carguen exactamente la misma, vengan los ajustes de un TOML o
    se hayan construido a mano."""
    destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    texto = json.dumps(cfg.model_dump(mode="json", by_alias=True), ensure_ascii=False)
    tmp = destino.with_name(f"{destino.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texto)
    tmp.replace(destino)
    return destino


def modelo_para(cfg: Config, owner: str) -> str:
    """Modelo del rol: coincidencia exacta y, si no, el primer patrón que encaje (en orden)."""
    if owner in cfg.models:
        return cfg.models[owner]
    for patron, modelo in cfg.models.items():
        if fnmatch(owner, patron):
            return modelo
    return "sonnet"
