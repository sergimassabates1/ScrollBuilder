"""Un turno con `codex exec --json`, traducido al stream-json que habla el runner.

Lo llama el bucle de cadena de `opencode_adapter` (el proceso de los motores que no son Claude)
cuando el modelo que toca es `codex/…`. Sigue el hilo con `codex exec resume <id>`.

**Permisos**: un perfil propio que parte de `:workspace` (escribe solo en la carpeta del run y en
un temporal propio, no en `/tmp`; sin red, sin `.git`) y niega leer las credenciales y los secretos
de la bandeja. Una conversación sin proyecto no parte de ningún perfil: solo lee lo mínimo del
sistema, el propio CLI, su carpeta y los adjuntos (como con Claude), no escribe en ningún sitio y no
carga el `AGENTS.md` de ninguna carpeta;
sin aprobaciones (nadie las podría dar) y sin la config, reglas, plugins ni conectores personales.
Nunca `--dangerously-bypass-approvals-and-sandbox`.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from bandeja import codex, i18n, visuales

SALIDA_MAX = 20_000
PERFIL = "bandeja"
APAGADO = ("apps", "plugins", "hooks", "computer_use", "browser_use", "in_app_browser")


def argv_codex(
    binario: str,
    ref: str,
    sesion: str | None,
    negar: Sequence[str],
    temporal: str,
    solo_lectura: bool = False,
    leer: Sequence[str] = (),
    esfuerzo: str = "",
    reglas: str = "",
) -> list[str]:
    """La orden; el mensaje va por stdin (`-`), nunca en argv."""
    # Solo lo que existe y por su ruta real: con una que no está (o a través de un enlace), la
    # sandbox de Codex no puede montarla y no arranca.
    reales = (Path(n).resolve() for n in negar if Path(n).is_absolute())
    rutas = dict.fromkeys(str(r) for r in reales if r.exists())
    # `/tmp` entero no: al proteger `.git`, `.codex` y `.agents` de cada raíz escribible, la
    # sandbox los crea vacíos y, si se la mata, ahí se quedan (rompían lo que corría en `/tmp`).
    if solo_lectura:  # sin `extends`: el home del PC ni se ve
        vistas = (*codex.carpetas_del_programa(binario), *(Path(n).resolve() for n in leer))
        acceso = {":minimal": "read", **{str(r): "read" for r in vistas if r.exists()}}
    else:
        acceso = {":slash_tmp": "read", ":tmpdir": "read", temporal: "write"}
    acceso.update(dict.fromkeys(rutas, "deny"))
    tabla = ",".join(f"{json.dumps(r)}={json.dumps(v)}" for r, v in acceso.items())
    ajustes = [
        f'default_permissions="{PERFIL}"',
        *([] if solo_lectura else [f'permissions.{PERFIL}.extends=":workspace"']),
        f"permissions.{PERFIL}.filesystem={{{tabla}}}",
        'approval_policy="never"',
        *(
            ["project_doc_max_bytes=0", "project_root_markers=[]"]
            if solo_lectura
            else [
                f"shell_environment_policy.set={{TMPDIR={json.dumps(temporal)}}}",
                'project_doc_fallback_filenames=["CLAUDE.md"]',  # sin AGENTS.md, las del repo
            ]
        ),
        *(f"features.{f}=false" for f in APAGADO),
    ]
    if esfuerzo:
        ajustes.append(f"model_reasoning_effort={json.dumps(esfuerzo)}")
    if reglas:  # las de la bandeja, aparte de las del proyecto
        # `ensure_ascii` parte un emoji en dos `\u`, y eso no es TOML válido
        ajustes.append(f"developer_instructions={json.dumps(reglas, ensure_ascii=False)}")
    nombre = codex.modelo(ref)
    return [
        binario,
        "exec",
        *(["resume"] if sesion else []),
        "--json",
        "--skip-git-repo-check",
        "--ignore-user-config",
        "--ignore-rules",
        *(x for a in ajustes for x in ("-c", a)),
        *(["-m", nombre] if nombre else []),
        *([sesion] if sesion else []),
        "-",
    ]


def _herramientas(item: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Un `item` de Codex → (nombre de herramienta de Claude Code, entrada)."""
    tipo = item.get("type")
    if tipo == "command_execution":
        return [("Bash", {"command": str(item.get("command") or "")})]
    if tipo == "file_change":
        return [
            ("Write" if c.get("kind") == "add" else "Edit", {"file_path": str(c.get("path") or "")})
            for c in item.get("changes") or []
            if isinstance(c, dict)
        ]
    if tipo == "mcp_tool_call":
        args = item.get("arguments")
        nombre = f"mcp__{item.get('server')}__{item.get('tool')}"
        return [(nombre, args if isinstance(args, dict) else {})]
    if tipo == "web_search":
        return [("WebSearch", {"query": str(item.get("query") or "")})]
    return []


class Turno:
    """Traduce los eventos de un `codex exec --json`. `prefijo` hace únicos los ids: Codex vuelve
    a empezar en `item_0` en cada turno."""

    def __init__(self, ref: str) -> None:
        self.ref = ref
        self.prefijo = uuid.uuid4().hex[:8]
        self.abiertas: set[str] = set()

    def _mensaje(
        self, ident: str, bloque: dict[str, Any], rol: str = "assistant"
    ) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": rol, "content": [bloque]}
        if rol == "assistant":
            msg.update(id=ident, model=self.ref)
        return {"type": rol, "message": msg}

    def traducir(self, ev: dict[str, Any], hay_texto: bool = False) -> list[dict[str, Any]]:
        item = ev.get("item")
        if ev.get("type") not in ("item.started", "item.completed") or not isinstance(item, dict):
            return []
        fin = ev["type"] == "item.completed"
        base = f"{self.prefijo}-{item.get('id')}"
        if item.get("type") == "agent_message":
            texto = str(item.get("text") or "")
            if not (fin and texto):
                return []
            delta = {"type": "text_delta", "text": ("\n\n" if hay_texto else "") + texto}
            return [
                {"type": "stream_event", "event": {"type": "content_block_delta", "delta": delta}},
                self._mensaje(base, {"type": "text", "text": texto}),
            ]
        salida: list[dict[str, Any]] = []
        for i, (nombre, entrada) in enumerate(_herramientas(item)):
            ident = f"{base}-{i}"
            if ident not in self.abiertas:  # al empezar: el runner sabe que hay algo en marcha
                self.abiertas.add(ident)
                uso = {"type": "tool_use", "id": ident, "name": nombre, "input": entrada}
                salida.append(self._mensaje(ident, uso))
            if fin:
                dado = item.get("aggregated_output") or item.get("error") or ""
                resultado = {
                    "type": "tool_result",
                    "tool_use_id": ident,
                    "content": str(dado)[:SALIDA_MAX],
                    "is_error": item.get("status") in ("failed", "declined"),
                }
                salida.append(self._mensaje(ident, resultado, "user"))
        return salida


def tokens(uso: dict[str, Any]) -> dict[str, Any]:
    """El `usage` de `turn.completed` en la forma de la cuenta de `opencode_adapter` (Codex cuenta
    lo cacheado dentro de la entrada y el razonamiento dentro de la salida)."""
    cache = int(uso.get("cached_input_tokens") or 0)
    return {
        "tokens": {
            "input": max(int(uso.get("input_tokens") or 0) - cache, 0),
            "output": int(uso.get("output_tokens") or 0),
            "cache": {"read": cache, "write": 0},
        }
    }


def del_turno(uso: dict[str, Any], fichero: Path) -> dict[str, Any]:
    """`turn.completed` da lo gastado por todo el hilo, no por el turno (visto con el 0.154.0):
    se resta lo apuntado del turno anterior. Si alguna cifra baja, se toma tal cual llega."""
    previo: dict[str, Any] = {}
    with contextlib.suppress(OSError, ValueError):
        previo = json.loads(fichero.read_text(encoding="utf-8"))
    ahora = {k: int(v) for k, v in uso.items() if isinstance(v, int)}
    fichero.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fichero.write_text(json.dumps(ahora), encoding="utf-8")
    if any(v < int(previo.get(k) or 0) for k, v in ahora.items()):
        return ahora
    return {k: v - int(previo.get(k) or 0) for k, v in ahora.items()}


def imagenes_de(hilo: str = "*") -> list[Path]:
    """Las que Codex generó en ese hilo. Las guarda él en su carpeta y el JSON de `codex exec` no
    las nombra (visto en el código del 0.154.0): hay que ir a buscarlas."""
    halladas = (codex.casa() / "generated_images").glob(f"{Path(hilo).name}/*.png")
    return sorted(p for p in halladas if p.is_file() and not p.is_symlink())


def tarjeta(imagen: Path, almacen: visuales.Visuales, ref: str) -> list[dict[str, Any]]:
    """La imagen como si la hubiera enseñado `mostrar`: así la pintan el hilo y el Feed. Si no se
    puede copiar (demasiado grande, almacén lleno), no sale."""
    titulo = i18n.t("Imagen de Codex")
    try:
        meta = almacen.guardar_fichero(imagen, titulo, "", de_confianza=True, generada_por="codex")
    except (OSError, visuales.VisualInvalido):
        return []
    ident = f"imagen-{meta['id']}"
    turno = Turno(ref)
    entrada = {"ruta": str(imagen), "titulo": titulo, "para": "mirar"}
    uso = {"type": "tool_use", "id": ident, "name": visuales.NOMBRE_COMPLETO, "input": entrada}
    dado = f"(visual {meta['id']})\n{visuales.linea_origen(meta)}"
    resultado = {"type": "tool_result", "tool_use_id": ident, "content": dado, "is_error": False}
    return [turno._mensaje(ident, uso), turno._mensaje(ident, resultado, "user")]


def intento(
    argv: list[str],
    cwd: str,
    mensaje: str,
    ref: str,
    *,
    emitir: Callable[[dict[str, Any]], None],
    sumar: Callable[[str, dict[str, Any]], None],
    texto: list[str],
    carpeta: Path,
    al_hilo: Callable[[str], None],
    almacen: visuales.Visuales | None = None,
) -> tuple[str | None, str | None]:
    """Un turno de Codex. Devuelve (mensaje de error o None, id de su hilo).

    Los eventos `error` sueltos son avisos (reintentos de red): solo fallan el turno
    `turn.failed` o una salida con error."""
    hilo: str | None = None
    fallo: str | None = None
    aviso = ""
    turno = Turno(ref)
    # Las de antes (y luego las ya enseñadas). Se miran antes de lanzarlo: al leer
    # `thread.started`, Codex ya puede haber guardado una.
    vistas = set(imagenes_de())

    def ensenar_imagenes() -> None:
        if hilo is None or almacen is None:
            return
        for imagen in imagenes_de(hilo):
            if imagen not in vistas:
                vistas.add(imagen)
                for salida in tarjeta(imagen, almacen, ref):
                    emitir(salida)

    with tempfile.TemporaryFile("w+") as errores:
        proc = subprocess.Popen(
            argv, cwd=cwd, env=codex.entorno(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=errores, text=True, errors="replace",
        )  # fmt: skip
        assert proc.stdin is not None and proc.stdout is not None
        try:
            with contextlib.suppress(BrokenPipeError):  # murió al arrancar: lo dice su stderr
                proc.stdin.write(mensaje)
                proc.stdin.close()
            for linea in proc.stdout:
                try:
                    ev = json.loads(linea)
                    tipo = ev.get("type")
                except (ValueError, AttributeError):
                    continue
                if tipo == "thread.started":
                    hilo = str(ev.get("thread_id") or "") or None
                    if hilo:  # ya: si lo paran a mitad, el siguiente mensaje sigue este hilo
                        al_hilo(hilo)
                elif tipo == "turn.completed":
                    fichero = carpeta / f"{Path(hilo or 'sin-hilo').name}.uso"
                    sumar(ref, tokens(del_turno(ev.get("usage") or {}, fichero)))
                elif tipo == "turn.failed":
                    fallo = str((ev.get("error") or {}).get("message") or i18n.t("el turno falló"))
                elif tipo == "error":
                    aviso = str(ev.get("message") or "")
                for salida in turno.traducir(ev, bool(texto)):
                    emitir(salida)
                    if salida["type"] == "assistant":
                        bloque = salida["message"]["content"][0]
                        if bloque["type"] == "text":
                            texto.append(bloque["text"])
                ensenar_imagenes()  # en cuanto están: si lo paran después, ya salieron
        finally:
            with contextlib.suppress(Exception):
                proc.terminate()
            proc.wait(timeout=10)
        ensenar_imagenes()
        if fallo is None and proc.returncode != 0:
            errores.seek(0)
            cola = (errores.read().strip().splitlines() or [""])[-1][-300:]
            fallo = aviso or cola or i18n.t("codex salió con {0}").format(proc.returncode)
    return fallo, hilo
