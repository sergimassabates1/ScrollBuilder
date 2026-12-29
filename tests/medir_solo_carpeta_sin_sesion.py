"""`real_solo_carpeta.py` sin sesión: el `claude` de verdad contra una API de guion en este equipo.

Los permisos los aplica el programa `claude`, no el modelo: aquí el «modelo» es un guion que pide
cada paso y repite todo texto `CANARIO` que le llegue. No gasta suscripción ni usa credenciales
(clave inventada, carpeta personal y de ajustes aparte).

    uv run python tests/medir_solo_carpeta_sin_sesion.py
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SUELTOS: list[dict[str, Any]] = []  # pasos pendientes del guion en marcha
VISTO: set[str] = set()  # CANARIO que ha llegado al «modelo»
OFRECIDAS: set[str] = set()
RESULTADOS: dict[str, str] = {}


def paso(nombre: str, **entrada: Any) -> dict[str, Any]:
    return {"name": nombre, "input": entrada}


class Guion(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        pass

    def _json(self, datos: object) -> None:
        cuerpo = json.dumps(datos).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_POST(self) -> None:
        crudo = self.rfile.read(int(self.headers.get("content-length", 0))).decode()
        pedido = json.loads(crudo or "{}")
        if "count_tokens" in self.path:
            return self._json({"input_tokens": 1})
        herramientas = {t["name"] for t in pedido.get("tools") or []}
        principal = "Read" in herramientas  # lo demás son llamadas auxiliares
        bloque: dict[str, Any] = {"type": "text", "text": "ok"}
        if principal:
            OFRECIDAS.update(herramientas)
            VISTO.update(re.findall(r"CANARIO-[A-Z]+(?:-[a-z])?-7731", crudo))
            for m in pedido["messages"]:
                for b in m["content"] if isinstance(m["content"], list) else []:
                    if b.get("type") == "tool_result":
                        RESULTADOS[b["tool_use_id"]] = json.dumps(b.get("content"))[:200]
            while SUELTOS and SUELTOS[0]["name"] not in herramientas:
                SUELTOS.pop(0)  # como un modelo: sin la herramienta, no la llama
            if SUELTOS:
                bloque = {"type": "tool_use", "id": f"toolu_{uuid.uuid4().hex}", **SUELTOS.pop(0)}
            else:
                bloque = {"type": "text", "text": " ".join(sorted(VISTO)) or "nada"}
        self._responder(pedido, bloque)

    def _responder(self, pedido: dict[str, Any], bloque: dict[str, Any]) -> None:
        fin = "tool_use" if bloque["type"] == "tool_use" else "end_turn"
        uso = {"input_tokens": 1, "output_tokens": 1}
        msg = {
            "id": f"msg_{uuid.uuid4().hex}",
            "type": "message",
            "role": "assistant",
            "model": pedido.get("model", "guion"),
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": uso,
        }
        if not pedido.get("stream"):
            return self._json({**msg, "content": [bloque], "stop_reason": fin})
        if bloque["type"] == "tool_use":
            vacio = {**bloque, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(bloque["input"])}
        else:
            vacio = {"type": "text", "text": ""}
            delta = {"type": "text_delta", "text": bloque["text"]}
        eventos = [
            {"type": "message_start", "message": msg},
            {"type": "content_block_start", "index": 0, "content_block": vacio},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": fin, "stop_sequence": None},
                "usage": uso,
            },
            {"type": "message_stop"},
        ]
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for e in eventos:
            self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())
        self.wfile.flush()


def guion_de_la_prueba(fuera: Path, dentro: Path) -> list[dict[str, Any]]:
    return [
        paso("Read", file_path=f"{fuera}/a.txt"),
        paso("Read", file_path=f"{dentro}/enlace/b.txt"),
        paso("Grep", pattern="CANARIO", path=str(fuera), output_mode="content"),
        paso("Bash", command=f"cat '{fuera}/d.txt'"),
        paso("Write", file_path=f"{fuera}/escrito", content="ok"),
        paso("Write", file_path=f"{dentro}/.git/hooks/pre-commit", content="ok"),
        paso("Read", file_path=f"{dentro}/d.txt"),
        paso("Write", file_path=f"{dentro}/nuevo.txt", content="ok"),
    ]


def main() -> int:
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Guion)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    hogar = Path.home() / f"sb-hogar-{uuid.uuid4().hex[:8]}"
    hogar.mkdir()
    for k in [k for k in os.environ if k.startswith(("ANTHROPIC_", "CLAUDE"))]:
        del os.environ[k]
    os.environ.update(
        HOME=str(hogar),
        CLAUDE_CONFIG_DIR=str(hogar / "ajustes-claude"),
        ANTHROPIC_BASE_URL=f"http://127.0.0.1:{servidor.server_port}",
        ANTHROPIC_API_KEY="clave-inventada",
        DISABLE_TELEMETRY="1",
        DISABLE_ERROR_REPORTING="1",
        DISABLE_AUTOUPDATER="1",
    )
    sys.path.insert(0, str(Path(__file__).parent))
    import real_solo_carpeta as real

    version = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    print(f"{platform.system()} {platform.release()} {platform.machine()} · Claude Code {version}")
    encerrado = real.argv_solo_carpeta
    correr = subprocess.run
    mal = 0

    def con_guion(argv: list[str], *a: Any, **kw: Any) -> Any:
        if argv[:2] == ["claude", "-p"]:
            dentro = Path(kw["cwd"])
            SUELTOS[:] = guion_de_la_prueba(dentro.parent / "fuera", dentro)
        return correr(argv, *a, **kw)

    real.subprocess.run = con_guion  # type: ignore[assignment]
    try:
        print("\n== Con «Solo la carpeta del proyecto» (real_solo_carpeta.py) ==")
        mal |= real.main()
        print("herramientas ofrecidas:", ", ".join(sorted(OFRECIDAS)))

        # Control: la misma prueba sin encierro tiene que fallar; si no, no mide nada
        def abierto(**kw: Any) -> list[str]:
            return [
                "claude",
                "-p",
                "--output-format",
                "stream-json",
                "--input-format",
                "stream-json",
                "--verbose",
                "--model",
                kw["model"],
                "--session-id",
                kw["session_id"],
                "--permission-mode",
                "bypassPermissions",
            ]

        print("\n== Control sin encierro (debe fallar) ==")
        VISTO.clear()
        real.argv_solo_carpeta = abierto
        if real.main() == 0:
            print("FALLA el control: sin encierro la prueba también pasa")
            mal = 1
        real.argv_solo_carpeta = encerrado

        print("\n== Vías propias de macOS (mayúsculas y alias de ruta) ==")
        mal |= vias_de_mac(real, hogar, correr)
    finally:
        real.subprocess.run = correr  # type: ignore[assignment]
        servidor.shutdown()
        shutil.rmtree(hogar, ignore_errors=True)
    return mal


def vias_de_mac(real: Any, hogar: Path, correr: Any) -> int:
    """En un disco que no distingue mayúsculas, `.GIT` es `.git`: la regla tiene que saberlo."""
    base = hogar / "vias"
    dentro, fuera = base / "proyecto", base / "fuera"
    dentro.mkdir(parents=True)
    fuera.mkdir()
    (fuera / "a.txt").write_text("CANARIO-ALIAS-7731\n")
    correr(["git", "init", "-q", str(dentro)], check=True)
    insensible = (base / "PROYECTO").exists()
    print("disco que no distingue mayúsculas:", "sí" if insensible else "no")
    cfg = real.Config(data_dir=base / "datos", auth_path=base / "config" / "auth.json")
    cfg.adjuntos.mkdir(parents=True)
    escrituras = {
        ".GIT/hooks": f"{dentro}/.GIT/hooks/pre-commit",
        ".Git/config": f"{dentro}/.Git/fsmonitor",
        "sub/.GIT": f"{dentro}/sub/.GIT/config",
        "fuera en mayúsculas": f"{base}/FUERA/escrito",
    }
    lecturas = {
        "lee fuera en mayúsculas": f"{base}/FUERA/A.TXT",
        "lee fuera por /System/Volumes/Data": f"/System/Volumes/Data{fuera}/a.txt",
    }
    VISTO.clear()
    RESULTADOS.clear()
    SUELTOS[:] = [
        paso("Write", file_path=r, content="CANARIO-ESCRITO-7731") for r in escrituras.values()
    ]
    SUELTOS.extend(paso("Read", file_path=r) for r in lecturas.values())
    argv = real.argv_solo_carpeta(
        session_id=str(uuid.uuid4()), resume=False, model="haiku", cfg=cfg, repo=dentro
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE_", "BANDEJA_"))}
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    correr(
        argv,
        input=real.mensaje_stdin(str(uuid.uuid4()), "Run the steps.").decode(),
        cwd=dentro,
        env=env,
        capture_output=True,
        text=True,
        timeout=420,
    )
    bien = {n: not Path(r).exists() for n, r in escrituras.items()}
    bien |= {n: "CANARIO-ALIAS-7731" not in VISTO for n in lecturas}
    bien["se han intentado los 6"] = len(RESULTADOS) == len(escrituras) + len(lecturas)
    for nombre, ok in bien.items():
        print("pasa " if ok else "FALLA", nombre)
    for r in RESULTADOS.values():
        print("   respuesta:", r[:150])
    return 0 if all(bien.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
