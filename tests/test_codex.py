"""Codex como motor de los runs, con un `codex` de mentira que habla como el 0.154.0."""

from __future__ import annotations

import asyncio
import json
import stat
import sys
import time
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import codex, codex_adapter, modelos, opencode, opencode_adapter, uso
from bandeja.config import Config
from bandeja.hilo import Pasos
from bandeja.runner import Runner
from bandeja.store import Store
from bandeja.visuales import Visuales

# Apunta cada llamada (argv y stdin) en `llamadas.jsonl`; el modo se lee de `modo`.
FALSO = """#!{python}
import json, os, subprocess, sys, time
carpeta = {carpeta!r}
modo = open(carpeta + "/modo").read()
a = sys.argv[1:]
def out(o): print(json.dumps(o), flush=True)
if a == ["--version"]:
    print("codex-cli 0.154.0"); sys.exit(0)
if a == ["login", "status"]:
    if modo == "sin-sesion":
        print("Not logged in", file=sys.stderr); sys.exit(1)
    print("Logged in using ChatGPT", file=sys.stderr); sys.exit(0)
if a == ["app-server"]:
    for linea in sys.stdin:
        p = json.loads(linea)
        if p.get("id") == 2:
            out({{"id": 2, "result": {{"data": [
                {{"id": "m-1", "model": "m-1", "displayName": "M Uno", "hidden": False}},
                {{"id": "oculto", "model": "oculto", "hidden": True}}]}}}})
    sys.exit(0)
pedido = sys.stdin.read()
with open(carpeta + "/llamadas.jsonl", "a") as f:
    f.write(json.dumps({{"argv": a, "stdin": pedido, "env": sorted(os.environ)}}) + "\\n")
out({{"type": "thread.started", "thread_id": "hilo-1"}})
out({{"type": "turn.started"}})
out({{"type": "error", "message": "Reconnecting... 1/5"}})
if modo == "pasajero":
    m = "exceeded retry limit, last status: 429 Too Many Requests"
    out({{"type": "turn.failed", "error": {{"message": m}}}}); sys.exit(1)
if modo == "limite":
    m = "You've hit your usage limit. Try again in 2 days 3 hours."
    out({{"type": "turn.failed", "error": {{"message": m}}}}); sys.exit(1)
orden = {{"id": "item_0", "type": "command_execution", "command": "ls",
          "aggregated_output": "", "status": "in_progress"}}
out({{"type": "item.started", "item": orden}})
if modo == "a-medias":
    m = "You've hit your usage limit."
    out({{"type": "turn.failed", "error": {{"message": m}}}}); sys.exit(1)
if modo == "colgado":
    for hueco in (".git", ".codex", ".agents"):  # como la sandbox: vacías, y ahí se quedan
        os.makedirs(hueco, exist_ok=True)
    # Como los comandos del Codex real: en su propia sesión, donde la señal al grupo no llega.
    hijo = subprocess.Popen(["sleep", "60"], start_new_session=True)
    open(carpeta + "/pids", "w").write(f"{{os.getpid()}} {{hijo.pid}}")
    time.sleep(60)
if modo.startswith("imagen"):  # como el real: la guarda él y el JSON de `exec` no la nombra
    suyas = os.environ["CODEX_HOME"] + "/generated_images/hilo-1"
    os.makedirs(suyas, exist_ok=True)
    k = len(os.listdir(suyas)) + 1
    open(suyas + "/call_%d.png" % k, "wb").write(b"\\x89PNG\\r\\n\\x1a\\n" + bytes([k]) * 20)
    if modo == "imagen-y-falla":
        out({{"type": "turn.failed", "error": {{"message": "boom"}}}}); sys.exit(1)
orden.update(aggregated_output="a.txt", status="completed", exit_code=0)
out({{"type": "item.completed", "item": orden}})
out({{"type": "item.completed",
      "item": {{"id": "item_1", "type": "agent_message", "text": "ok"}}}})
n = len(open(carpeta + "/llamadas.jsonl").readlines())  # acumulado del hilo, como el real
out({{"type": "turn.completed", "usage": {{"input_tokens": 100 * n, "cached_input_tokens": 60 * n,
      "output_tokens": 7 * n, "reasoning_output_tokens": 3}}}})
"""


class Falso:
    def __init__(self, carpeta: Path) -> None:
        self.carpeta = carpeta
        self.bin = carpeta / "codex"
        self.bin.write_text(FALSO.format(python=sys.executable, carpeta=str(carpeta)))
        self.bin.chmod(self.bin.stat().st_mode | stat.S_IXUSR)
        self.modo("")

    def modo(self, modo: str) -> None:
        (self.carpeta / "modo").write_text(modo)
        codex._cache_estado.clear()

    def llamadas(self) -> list[dict[str, Any]]:
        fichero = self.carpeta / "llamadas.jsonl"
        return [json.loads(x) for x in fichero.read_text().splitlines()] if fichero.exists() else []


@pytest.fixture
def falso(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Falso:
    (tmp_path / "bin").mkdir()
    f = Falso(tmp_path / "bin")
    monkeypatch.setenv(codex.ENV_BIN, str(f.bin))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    monkeypatch.setenv("OPENAI_API_KEY", "clave-de-pago")
    return f


def _turno(
    tmp_path: Path, cadena: list[str], mensaje: str = "haz algo", visuales: str = ""
) -> dict[str, Any]:
    credencial = tmp_path / "auth.json"
    credencial.touch()
    return opencode_adapter.correr(
        mensaje, session_id="s1", cadena=cadena, estado=tmp_path / "est", cwd=str(tmp_path),
        claves={}, negar=[str(credencial)], visuales=visuales,
    )  # fmt: skip


@pytest.mark.parametrize("modo", ["imagen", "imagen-y-falla"])
def test_las_imagenes_que_genera_codex_salen_como_tarjeta(
    tmp_path: Path, falso: Falso, capsys: pytest.CaptureFixture[str], modo: str
) -> None:
    """Codex las deja en su carpeta sin nombrarlas en el JSON: sin recogerlas no se ven. Cada
    turno enseña solo las suyas, aunque luego falle."""
    falso.modo(modo)
    almacen = tmp_path / "visuales"
    for turno in (1, 2):
        (tmp_path / "est" / "agotados.json").unlink(missing_ok=True)  # el fallo aparta el modelo
        _turno(tmp_path, ["codex/default"], visuales=str(almacen))
        eventos = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
        pasos, tarjetas = Pasos(str(tmp_path)), []
        for bloque in (e["message"]["content"][0] for e in eventos if "message" in e):
            if bloque["type"] == "tool_use":
                pasos.herramienta(bloque, None)
            elif bloque["type"] == "tool_result":
                tarjetas += [e["visual"] for e in pasos.resultado(bloque) if "visual" in e]
        assert len(tarjetas) == 1, turno
        (tarjeta,) = tarjetas
        assert tarjeta["clase"] == "imagen" and tarjeta["para"] == "mirar"
        assert tarjeta["origen"] == "generada"
        meta = Visuales(almacen, ()).meta(tarjeta["id"])
        assert meta and Path(meta["ruta"]).read_bytes()[-1] == turno


def test_primer_mensaje_y_continuar_el_mismo_hilo(
    tmp_path: Path, falso: Falso, capsys: pytest.CaptureFixture[str]
) -> None:
    """Si el segundo mensaje abriera otro hilo, Codex olvidaría la conversación; si saliera sin
    sandbox o pudiendo leer la credencial, un run podría robarla."""
    res = _turno(tmp_path, ["codex/default"])
    assert not res["is_error"] and res["result"] == "ok"
    uso = res["modelUsage"]["codex/default"]
    assert (uso["inputTokens"], uso["cacheReadInputTokens"], uso["outputTokens"]) == (40, 60, 7)
    eventos = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    bloques = [e["message"]["content"][0] for e in eventos if "message" in e]
    assert [b["type"] for b in bloques] == ["tool_use", "tool_result", "text"]
    assert bloques[0]["input"] == {"command": "ls"} and bloques[1]["content"] == "a.txt"
    assert opencode_adapter.motor_de_sesion(tmp_path / "est", "s1") == "codex"

    res = _turno(tmp_path, ["codex/m-1"], "y ahora esto")
    uso = res["modelUsage"]["codex/m-1"]  # solo lo de este turno
    assert (uso["inputTokens"], uso["cacheReadInputTokens"], uso["outputTokens"]) == (40, 60, 7)
    uno, dos = falso.llamadas()
    assert uno["stdin"] == "haz algo" and "resume" not in uno["argv"] and "-m" not in uno["argv"]
    assert dos["argv"][:2] == ["exec", "resume"] and dos["argv"][-4:] == [
        "-m",
        "m-1",
        "hilo-1",
        "-",
    ]
    for llamada in (uno, dos):
        orden = " ".join(llamada["argv"])
        assert 'extends=":workspace"' in orden and f'"{tmp_path / "auth.json"}"="deny"' in orden
        assert "--ignore-user-config" in orden and "bypass" not in orden
        assert "OPENAI_API_KEY" not in llamada["env"]


def test_al_agotarse_el_limite_pasa_al_siguiente_y_aparta_la_suscripcion(
    tmp_path: Path, falso: Falso
) -> None:
    """Si el límite no apartara la suscripción entera, cada run la volvería a intentar."""
    falso.modo("limite")
    res = _turno(tmp_path, ["codex/default", "codex/m-1"])
    assert res["is_error"] and "límite de tu plan de ChatGPT" in res["result"]
    assert len(falso.llamadas()) == 1
    apartados = opencode.Agotados(tmp_path / "est" / "agotados.json").activos()
    assert set(apartados) == {"codex/default", "codex/m-1"}
    hasta = opencode._instante(apartados["codex/default"]["hasta"]) - opencode._ahora()
    assert 2 * 86400 < hasta.total_seconds() < 2 * 86400 + 4 * 3600
    # Con otro motor detrás en la cadena, sigue con él y le da el mensaje entero.
    otro = tmp_path / "opencode"
    otro.write_text(
        f"#!{sys.executable}\nimport json, sys\nprint(json.dumps({{'type': 'text', 'sessionID': 'o',"
        " 'part': {'type': 'text', 'text': sys.argv[-1]}}))\n"
    )
    otro.chmod(0o700)
    opencode.Agotados(tmp_path / "est" / "agotados.json").liberar("codex/default")
    res = opencode_adapter.correr(
        "haz algo", session_id="s2", cadena=["codex/default", "opencode/big-pickle"],
        estado=tmp_path / "est", cwd=str(tmp_path), claves={}, binario=str(otro),
    )  # fmt: skip
    assert res["result"] == "haz algo"
    assert opencode_adapter.motor_de_sesion(tmp_path / "est", "s2") == "opencode"


@pytest.mark.parametrize(
    ("modo", "debe"), [("sin-sesion", "codex login"), ("no-instalado", "no está instalado")]
)
def test_sin_sesion_o_sin_instalar_lo_dice_en_llano(
    tmp_path: Path, falso: Falso, monkeypatch: pytest.MonkeyPatch, modo: str, debe: str
) -> None:
    """Si no, el usuario vería un 401 en crudo o un run que no responde."""
    falso.modo(modo)
    if modo == "no-instalado":
        monkeypatch.setenv(codex.ENV_BIN, "/nonexistent/codex")
    res = _turno(tmp_path, ["codex/default"])
    assert res["is_error"] and debe in res["result"]
    assert not falso.llamadas() and not codex.conectado()


def test_estado_y_modelos_salen_del_propio_cli(falso: Falso) -> None:
    """Si los nombres se inventaran, Ajustes ofrecería modelos que el plan no tiene."""
    assert codex.estado() == {
        "instalado": True, "sesion": True, "claveApi": False, "version": "0.154.0"
    }  # fmt: skip
    assert [m["ref"] for m in codex.modelos(refrescar=True)] == ["codex/default", "codex/m-1"]


def _runner(tmp_path: Path) -> tuple[Runner, Store, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path / "datos"),
            "auth_path": str(tmp_path / "cfg" / "auth.json"),
            "runs_dir": str(tmp_path / "estado" / "runs"),
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "scopes": {"web": {"name": "Web", "repo": str(repo)}},
        }
    )
    store = Store(tmp_path / "t.db")
    modelos.guardar_cadenas(store, {"conversacion": ["codex/default"]}, if_version=0)
    runner = Runner(store, cfg, tmp_path, claude_bin="/nonexistent/claude")
    return runner, store, runner.new_session("web", "t", None, "")


def test_la_bandeja_corre_la_conversacion_con_codex_y_la_para_entera(
    tmp_path: Path, falso: Falso
) -> None:
    """Si el runner no lanzara Codex, o parar dejara vivo lo que Codex arrancó, el usuario vería
    otra cosa de la que pidió o procesos huérfanos gastando su suscripción."""
    runner, store, sid = _runner(tmp_path)
    (tmp_path / "repo" / ".agents").mkdir()

    async def guion() -> tuple[dict[str, Any], dict[str, Any], list[int]]:
        r1 = await runner.start(sid, "hola")
        await asyncio.wait_for(runner.wait(r1), 30)
        falso.modo("colgado")
        r2 = await runner.start(sid, "sigue")
        pids = falso.carpeta / "pids"
        for _ in range(300):
            if pids.exists() and len(pids.read_text().split()) == 2:
                break
            await asyncio.sleep(0.05)
        await runner.stop(sid)
        await asyncio.wait_for(runner.wait(r2), 30)
        runs = [store.get("runs", r) for r in (r1, r2)]
        assert runs[0] and runs[1]
        return runs[0]["data"], runs[1]["data"], [int(p) for p in pids.read_text().split()]

    uno, dos, pids = asyncio.run(guion())
    assert uno["status"] == "done" and uno["motor"] == "codex" and dos["status"] == "stopped"
    assert falso.llamadas()[1]["argv"][:2] == ["exec", "resume"]
    # Las carpetas vacías que dejó la sandbox se van; la que ya estaba, no.
    assert sorted(p.name for p in (tmp_path / "repo").iterdir()) == [".agents"]
    assert not Path(dos["limpiar"]["temporal"]).exists()
    time.sleep(0.2)
    for pid in pids:
        estado = Path(f"/proc/{pid}/stat")
        assert not estado.exists() or estado.read_text().split(")")[1].split()[0] == "Z"
    negado = runner._negado_a_codex(str(tmp_path / "repo"))
    assert str(tmp_path / "codex-home" / "auth.json") in negado
    assert str(tmp_path / "cfg" / "auth.json") in negado


def test_sin_sesion_la_conversacion_nueva_sigue_con_claude(tmp_path: Path, falso: Falso) -> None:
    """Si una cadena de Codex sin sesión no cayera a Claude, ninguna conversación respondería."""
    falso.modo("sin-sesion")
    runner, store, sid = _runner(tmp_path)
    doc = store.get("sessions", sid)
    assert doc is not None
    assert runner._cadena_opencode(sid, "x", {**doc["data"], "tipo": "conversacion"}) == []


@pytest.mark.parametrize(
    ("modo", "debe"), [("sin-sesion", "codex login"), ("no-instalado", "Codex no está instalado")]
)
def test_sin_claude_y_con_codex_elegido_sin_poder_usarlo_el_error_dice_que_le_falta(
    tmp_path: Path, falso: Falso, monkeypatch: pytest.MonkeyPatch, modo: str, debe: str
) -> None:
    """Si solo hablara de Claude, quien instaló la Bandeja para usar Codex no sabría que le basta
    con `codex login` o con instalarlo."""
    falso.modo(modo)
    if modo == "no-instalado":
        monkeypatch.setenv(codex.ENV_BIN, "/nonexistent/codex")
    runner, store, sid = _runner(tmp_path)

    async def guion() -> str:
        rid = await runner.start(sid, "hola")
        await asyncio.wait_for(runner.wait(rid), 30)
        return rid

    doc = store.get("runs", asyncio.run(guion()))
    assert doc is not None
    assert doc["data"]["status"] == "failed" and debe in doc["data"]["error"]
    assert "seguir" not in doc["data"] and "reanudar" not in doc["data"]


def test_un_429_suelto_no_da_el_plan_por_agotado() -> None:
    """Visto con el CLI real: tomarlo por el límite del plan apartaba Codex una hora, y a los tres
    minutos respondía."""
    suelto = codex.clasificar("exceeded retry limit, last status: 429 Too Many Requests")
    assert suelto.tipo == "pasajero" and opencode_adapter._pausa(suelto) <= 120
    assert codex.clasificar("You've hit your usage limit.").tipo == "limite"


def test_tras_un_429_suelto_el_reintento_solo_espera_la_pausa_y_lo_contesta_codex(
    tmp_path: Path, falso: Falso
) -> None:
    """Si saliera antes de que Codex vuelva, se iría a Claude y el reintento nunca le llegaría."""
    falso.modo("pasajero")
    runner, store, sid = _runner(tmp_path)
    runner.cfg.auto_reanudar_espera_s = 1.0

    async def guion() -> tuple[datetime, dict[str, Any]]:
        rid = await runner.start(sid, "hola")
        await asyncio.wait_for(runner.wait(rid), 30)
        falso.modo("")
        agotados = opencode.Agotados(runner.estado_opencode() / "agotados.json")
        apartado = agotados.activos()["codex/default"]
        assert apartado["motivo"].startswith("pasajero:")
        # La pausa real son 60 s y la escribe otro proceso: se acorta aquí, antes de la espera.
        hasta = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=4)
        agotados.marcar(["codex/default"], hasta, apartado["motivo"])
        for _ in range(300):
            ultimo = store.get("sessions", sid)["data"]["lastRun"]  # type: ignore[index]
            if ultimo["id"] != rid and ultimo["status"] != "running":
                break
            await asyncio.sleep(0.05)
        run = store.get("runs", ultimo["id"])
        assert run
        return hasta, dict(run["data"])

    hasta, run = asyncio.run(guion())
    assert run["status"] == "done" and run["motor"] == "codex"
    assert datetime.fromisoformat(run["startedAt"]) >= hasta
    assert falso.llamadas()[-1]["argv"][:2] == ["exec", "resume"]


async def _corta_con_429(runner: Runner, sid: str, falso: Falso, segundos: int) -> datetime:
    """Deja Codex apartado por un 429 pasajero y devuelve cuándo vuelve."""
    falso.modo("pasajero")
    rid = await runner.start(sid, "hola")
    await asyncio.wait_for(runner.wait(rid), 30)
    falso.modo("")
    agotados = opencode.Agotados(runner.estado_opencode() / "agotados.json")
    motivo = agotados.activos()["codex/default"]["motivo"]
    hasta = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=segundos)
    agotados.marcar(["codex/default"], hasta, motivo)  # la pausa real son 60 s
    return hasta


def test_escribir_durante_la_pausa_de_un_429_espera_a_codex_y_no_pasa_a_claude(
    tmp_path: Path, falso: Falso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si saliera ya, contestaría Claude sin el hilo aunque la persona eligió Codex, también en
    una conversación recién abierta. Y esa espera se tiene que poder parar."""
    monkeypatch.setenv(opencode.ENV_BIN, sys.executable)  # OpenCode «instalado»
    runner, store, sid = _runner(tmp_path)
    runner.cfg.auto_reanudar_max = 0
    nueva = runner.new_session("web", "otra", None, "", "codex/default")
    cambiada = runner.new_session("web", "tercera", None, "", "codex/m-1")
    suelta = runner.new_session("", "sin proyecto", None, "", "codex/default")

    async def guion() -> tuple[datetime, list[dict[str, Any]], dict[str, Any]]:
        for s in (cambiada, suelta):
            await asyncio.wait_for(runner.wait(await runner.start(s, "hola")), 30)
        hasta = await _corta_con_429(runner, sid, falso, 4)
        # Venía de otro modelo de Codex y ahora ha elegido el apartado.
        version = store.get("sessions", cambiada)["version"]  # type: ignore[index]
        store.update("sessions", cambiada, {"model": "codex/default"}, version)
        rids = [await runner.start(s, "sigue") for s in (sid, nueva, cambiada)]
        await asyncio.sleep(0.5)  # que miren la lista antes de cambiarla
        # Sin proyecto, otro de OpenCode en la lista no sirve: no puede quitarle la espera.
        version = store.get(modelos.COLECCION, modelos.DOC_ID)["version"]  # type: ignore[index]
        con_otro = {"conversacion": ["codex/default", "opencode/big-pickle"]}
        modelos.guardar_cadenas(store, con_otro, if_version=version)
        rids.append(await runner.start(suelta, "sigue"))
        await asyncio.sleep(0.5)
        for rid in rids:
            espera = store.get("runs", rid)["data"]  # type: ignore[index]
            assert espera["status"] == "queued" and espera["esperaMotor"]["motor"] == "codex"
        runs = [(await asyncio.wait_for(runner.wait(r), 30))["data"] for r in rids]
        await _corta_con_429(runner, sid, falso, 60)
        rid = await runner.start(sid, "otra vez")
        await asyncio.sleep(0.5)
        assert await runner.stop(sid) == 1
        return hasta, runs, (await asyncio.wait_for(runner.wait(rid), 5))["data"]

    hasta, runs, parado = asyncio.run(guion())
    for run in runs:
        assert run["status"] == "done" and run["motor"] == "codex"
        assert datetime.fromisoformat(run["startedAt"]) >= hasta and "esperaMotor" not in run
    assert parado["status"] == "stopped"
    assert store.get("sessions", sid)["data"]["motor"] == "codex"  # type: ignore[index]


def test_si_codex_agota_el_plan_la_conversacion_dice_que_contesta_claude(
    tmp_path: Path, falso: Falso
) -> None:
    """Elegido a mano, `model` sigue diciendo Codex: sin `contesta`, la web mentiría."""
    runner, store, _ = _runner(tmp_path)
    sid = runner.new_session("web", "t", None, "", "codex/default")

    async def guion() -> None:
        for modo, mensaje in (("limite", "hola"), ("", "sigue")):
            falso.modo(modo)
            await asyncio.wait_for(runner.wait(await runner.start(sid, mensaje)), 30)

    asyncio.run(guion())
    sesion = store.get("sessions", sid)["data"]  # type: ignore[index]
    assert not sesion["motor"] and sesion["model"] == "codex/default"
    assert sesion["contesta"] and not sesion["contesta"].startswith("codex")


def test_sin_claude_y_con_codex_apartado_el_error_dice_por_que(
    tmp_path: Path, falso: Falso
) -> None:
    """Si no, tras agotar el plan de ChatGPT el siguiente mensaje solo hablaría de Claude."""
    falso.modo("limite")
    runner, store, sid = _runner(tmp_path)

    async def guion() -> str:
        for texto in ("hola", "otra vez"):
            rid = await runner.start(sid, texto)
            await asyncio.wait_for(runner.wait(rid), 30)
        return rid

    doc = store.get("runs", asyncio.run(guion()))
    assert doc is not None and "límite de tu plan de ChatGPT" in doc["data"]["error"]


def test_argv_solo_niega_rutas_reales_que_existen_y_no_da_tmp(tmp_path: Path) -> None:
    """Si el perfil nombrara una ruta que no está (o relativa), la sandbox de Codex no arrancaría:
    pasó con el 0.154.0 en una instalación sin avisos push. Y con `/tmp` escribible deja en él
    `.git`, `.codex` y `.agents` vacíos, que rompieron lo que corría en `/tmp`."""
    (tmp_path / "secreto").touch()
    (tmp_path / "enlace").symlink_to(tmp_path / "secreto")
    negar = ["rel/auth.json", str(tmp_path / "no" / "esta.json"), str(tmp_path / "enlace")]
    argv = codex_adapter.argv_codex("codex", "codex/default", None, negar, "/un/temporal")
    tabla = next(x for x in argv if "filesystem=" in x)
    assert tabla.split("filesystem=")[1] == (
        '{":slash_tmp"="read",":tmpdir"="read","/un/temporal"="write",'
        f'"{tmp_path / "secreto"}"="deny"}}'
    )
    assert 'shell_environment_policy.set={TMPDIR="/un/temporal"}' in argv


def test_las_reglas_de_la_bandeja_van_aparte_de_las_del_proyecto() -> None:
    reglas = 'di «no» y "sí" 👍\nfin'
    argv = codex_adapter.argv_codex("codex", "codex/x", None, [], "/t", reglas=reglas)
    ajuste = next(a for a in argv if a.startswith("developer_instructions="))
    assert tomllib.loads(ajuste)["developer_instructions"] == reglas
    sin = codex_adapter.argv_codex("codex", "codex/x", None, [], "/t")
    assert not any(a.startswith("developer_instructions") for a in sin)


def test_cada_modelo_de_la_cadena_va_con_su_esfuerzo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el del primero se colara en el siguiente, este podría no admitirlo y fallar."""
    argv = codex_adapter.argv_codex("codex", "codex/x", None, [], "/t", esfuerzo="high")
    assert argv[argv.index('model_reasoning_effort="high"') - 1] == "-c"
    vistos: list[list[str]] = []

    def intento(argv: list[str], *_: Any) -> tuple[dict[str, Any], None]:
        vistos.append(argv)
        return {"name": "APIError", "data": {"message": "model not found", "statusCode": 404}}, None

    monkeypatch.setattr(opencode_adapter, "intento", intento)
    opencode_adapter.correr(
        "hola",
        session_id="s",
        cadena=["opencode-go/a", "opencode-go/b"],
        estado=tmp_path,
        cwd=str(tmp_path),
        claves={"opencode-go": "x"},
        binario="opencode",
        esfuerzo={"opencode-go/a": "max"},
    )
    assert [a[a.index("--variant") + 1] if "--variant" in a else "" for a in vistos] == ["max", ""]


def _opencode_falso(tmp_path: Path) -> str:
    """Contesta con el mensaje que recibe."""
    otro = tmp_path / "opencode"
    otro.write_text(
        f"#!{sys.executable}\nimport json, sys\nprint(json.dumps({{'type': 'text', 'sessionID': 'o',"
        " 'part': {'type': 'text', 'text': sys.argv[-1]}}))\n"
    )
    otro.chmod(0o700)
    return str(otro)


def test_un_limite_a_medias_no_relanza_el_mensaje_en_otro_motor(
    tmp_path: Path, falso: Falso
) -> None:
    """Si el siguiente motor recibiera el mensaje tal cual, repetiría lo ya hecho (una fila
    añadida dos veces)."""
    falso.modo("a-medias")
    cadena = ["codex/default", "opencode/big-pickle"]
    args: dict[str, Any] = {
        "session_id": "s1", "cadena": cadena, "estado": tmp_path / "est", "cwd": str(tmp_path),
        "claves": {}, "binario": _opencode_falso(tmp_path),
    }  # fmt: skip
    res = opencode_adapter.correr("añade una fila", **args)
    assert res["is_error"] and res["seguir"] == {
        "modelo": "opencode/big-pickle",
        "nombre": "big-pickle (Zen)",
    }
    assert "Seguir con big-pickle" in res["result"]
    # Con «Seguir con…» (o cualquier mensaje), el otro motor sabe lo que ya se hizo.
    res = opencode_adapter.correr("sigue", **args)
    assert not res["is_error"]
    assert "Usuario: añade una fila" in res["result"] and "Hecho: Bash ls" in res["result"]
    assert res["result"].endswith("Mensaje nuevo:\nsigue")


def test_con_codex_agotado_la_conversacion_sigue_en_otro_motor_o_en_claude(
    tmp_path: Path, falso: Falso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si la conversación se quedara atada a Codex, al agotarse (o pararla antes de que contestara
    el siguiente) todos los mensajes darían «agotados» con otros motores libres."""
    log = tmp_path / "argv_claude.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    runner, store, sid = _runner(tmp_path)
    runner.claude_bin = str(Path(__file__).parent / "fixtures" / "fake_claude.py")

    async def mensaje(texto: str) -> dict[str, Any]:
        rid = await runner.start(sid, texto)
        await asyncio.wait_for(runner.wait(rid), 30)
        run = store.get("runs", rid)
        assert run is not None
        return run["data"]

    async def guion() -> dict[str, Any]:
        await mensaje("me llamo Ana")
        falso.modo("limite")
        await mensaje("hola")
        return await mensaje("¿sigues?")

    run = asyncio.run(guion())
    assert run["status"] == "done" and not run.get("motor")
    pedido = log.read_text()
    assert "me llamo Ana" in pedido and "--resume" not in pedido
    doc = store.get("sessions", sid)
    assert doc is not None and doc["data"]["motor"] is None

    # Con OpenCode en la cadena, un mensaje nuevo va a él aunque la sesión sea de Codex.
    monkeypatch.setenv(opencode.ENV_BIN, _opencode_falso(tmp_path))
    store.update("sessions", sid, {"motor": "codex", "started": True}, doc["version"])
    doc = store.get("sessions", sid)
    assert doc is not None
    modelos.guardar_cadenas(
        store,
        {"conversacion": ["codex/default", "opencode/big-pickle"]},
        if_version=store.get("config", "modelos")["version"],  # type: ignore[index]
    )
    store.set("runs", "x", {"session": sid, "tipo": "conversacion"}, None)
    cadena = runner._cadena_opencode(sid, "x", {**doc["data"], "tipo": "conversacion"})
    assert "opencode/big-pickle" in cadena


def test_codex_no_se_asigna_a_lo_que_tiene_que_entregar(tmp_path: Path, falso: Falso) -> None:
    """Si una tarea de código saliera con Codex, no podría hacer commit ni cerrarse en el tablero."""
    store = Store(tmp_path / "t.db")
    with pytest.raises(ValueError, match="tablero"):
        modelos.guardar_cadenas(store, {"codigo": ["codex/default"]}, if_version=0)
    # Lo ya escrito a mano en el store tampoco vale.
    store.set("config", "modelos", {"cadenas": {"codigo": ["codex/default"]}}, None)
    assert modelos.cadena_de_tipo(store, "codigo") == []


def test_las_lecturas_que_niega_una_extension_tambien_se_niegan_a_codex(tmp_path: Path) -> None:
    """Si no, con las claves de integraciones en otra ruta, Codex leería lo que Claude no puede."""
    (tmp_path / "otra").mkdir()
    (tmp_path / "otra" / "mis-claves.json").touch()
    reglas = [f"Read(/{tmp_path}/otra/mis-claves.json)", f"Read(/{tmp_path}/otra/**)", "Edit(//x)"]
    runner, _store, _sid = _runner(tmp_path)
    runner.registro.permisos = lambda: ([], reglas)  # type: ignore[method-assign]
    negado = runner._negado_a_codex(str(tmp_path / "repo"))
    assert str(tmp_path / "otra" / "mis-claves.json") in negado and str(tmp_path / "otra") in negado


def test_las_lecturas_que_niega_claude_settings_tambien_se_niegan_a_codex(tmp_path: Path) -> None:
    """Si no, Codex leería la carpeta que el usuario le quitó a Claude en su `settings.json`."""
    ajustes = tmp_path / "settings.json"
    ajustes.write_text(json.dumps({"permissions": {"deny": [f"Read(/{tmp_path}/priv/**)"]}}))
    runner, _store, _sid = _runner(tmp_path)
    runner.cfg = runner.cfg.model_copy(update={"claude_settings": ajustes})
    assert str(tmp_path / "priv") in runner._negado_a_codex(str(tmp_path / "repo"))


def test_un_login_nuevo_libera_los_modelos_apartados_por_sesion(
    tmp_path: Path, falso: Falso
) -> None:
    """Si no, tras `codex login` seguirían una hora apartados."""
    agotados = opencode.Agotados(tmp_path / "agotados.json")
    hasta = opencode._ahora() + timedelta(seconds=opencode.PAUSA_CLAVE_S - 60)
    agotados.marcar(["codex/default"], hasta, "clave: Codex no tiene sesión")
    codex.liberar_tras_login(agotados)
    assert agotados.activos()  # sin login nuevo, siguen apartados
    codex.casa().mkdir(parents=True)
    (codex.casa() / "auth.json").touch()
    codex.liberar_tras_login(agotados)
    assert not agotados.activos()


def test_un_codex_lento_al_mirar_la_sesion_no_para_el_nucleo(tmp_path: Path, falso: Falso) -> None:
    """Si `codex login status` corriera en el bucle, un CLI colgado congelaría la web."""
    # El CLI falso no contesta hasta que el bucle, mientras tanto, lo suelta. No se miden tiempos:
    # con el PC cargado un margen daba falsos rojos.
    soltar, miradas = tmp_path / "soltar", tmp_path / "miradas"
    lento = falso.bin.read_text().replace(
        'if a == ["login", "status"]:',
        'if a == ["login", "status"]:\n'
        f'    def apunta(x): open({str(miradas)!r}, "a").write(x + "\\n")\n'
        '    apunta("entra")\n'
        "    fin = time.monotonic() + 10\n"  # por debajo de `codex.TIMEOUT_S`
        f"    while not os.path.exists({str(soltar)!r}) and time.monotonic() < fin:\n"
        "        time.sleep(0.01)\n"
        f'    if os.path.exists({str(soltar)!r}): apunta("soltado")',
        1,
    )
    falso.bin.write_text(lento)
    falso.modo("")
    runner, _store, sid = _runner(tmp_path)

    async def guion() -> None:
        fin = asyncio.ensure_future(runner.wait(await runner.start(sid, "hola")))
        while not fin.done():
            await asyncio.sleep(0.01)
            if miradas.exists():
                soltar.touch()

    asyncio.run(guion())
    vistas = miradas.read_text().split()
    assert vistas.count("entra") == vistas.count("soltado") > 0, vistas


def test_sin_proyecto_va_con_codex_en_solo_lectura_solo_si_se_elige_o_va_primero(
    tmp_path: Path, falso: Falso
) -> None:
    """Sin esto, quien solo tiene Codex no puede mandar su primer mensaje; y con `:workspace` o el
    `AGENTS.md` de la carpeta, una charla suelta escribiría o heredaría reglas de un proyecto."""
    runner, store, _ = _runner(tmp_path)
    sid = runner.new_session("", "t", None, "")

    async def uno() -> dict[str, Any]:
        rid = await runner.start(sid, "hola")
        await asyncio.wait_for(runner.wait(rid), 30)
        run = store.get("runs", rid)
        assert run
        return dict(run["data"])

    run = asyncio.run(uno())
    assert run["status"] == "done" and run["motor"] == "codex"
    argv = falso.llamadas()[0]["argv"]
    assert not any("extends" in x for x in argv)  # sin perfil base: el home no se ve
    assert "project_doc_max_bytes=0" in argv and not any("TMPDIR" in x for x in argv)
    tabla = next(x for x in argv if "filesystem=" in x)
    assert '"write"' not in tabla and '":root"' not in tabla
    assert f'"{tmp_path / "adjuntos"}"="read"' in tabla
    assert str(tmp_path / "cfg" / "auth.json") in runner._negado_a_codex(run.get("cwd") or "/")
    doc = store.get("sessions", sid)
    assert doc and doc["data"]["cwd"].endswith("sin-proyecto")

    modelos.guardar_cadenas(
        store,
        {"conversacion": ["opencode/big-pickle", "codex/default"]},
        if_version=store.get(modelos.COLECCION, modelos.DOC_ID)["version"],  # type: ignore[index]
    )
    otra = store.get("sessions", runner.new_session("", "t", None, ""))
    assert otra and runner._cadena_opencode(otra["id"], "x", dict(otra["data"])) == []


def test_sin_claude_el_error_ofrece_codex_y_al_elegirlo_contesta(
    tmp_path: Path, falso: Falso
) -> None:
    """Si el error solo hablara de Claude, quien tiene Codex conectado no sabría que puede usarlo."""
    runner, store, _ = _runner(tmp_path)
    modelos.guardar_cadenas(
        store,
        {"conversacion": []},
        if_version=store.get(modelos.COLECCION, modelos.DOC_ID)["version"],  # type: ignore[index]
    )
    sid = runner.new_session("", "t", None, "")

    async def mandar() -> dict[str, Any]:
        rid = await runner.start(sid, "hola")
        await asyncio.wait_for(runner.wait(rid), 30)
        run = store.get("runs", rid)
        assert run
        return dict(run["data"])

    run = asyncio.run(mandar())
    assert run["status"] == "failed" and "Codex" in run["error"]
    assert run["seguir"] == {"modelo": "codex/default", "nombre": "Codex", "elegir": True}
    doc = store.get("sessions", sid)
    assert doc
    store.update("sessions", sid, {"model": "codex/default", "modelAuto": False}, doc["version"])
    run = asyncio.run(mandar())
    assert run["status"] == "done" and run["motor"] == "codex"


def test_un_fallo_local_a_medias_no_ofrece_un_boton_que_volveria_al_local(
    tmp_path: Path, falso: Falso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """«Seguir con Claude» relanzaba el mismo modelo local: el botón mentía."""
    monkeypatch.setattr(opencode_adapter, "_local_no_disponible", lambda ref: None)
    monkeypatch.setattr(opencode_adapter, "entorno", lambda *a, **k: {})

    def a_medias(
        argv: Any, env: Any, ref: str, cuenta: Any, texto: list[str], apuntar: Any
    ) -> tuple[dict[str, Any], str]:
        bloque = {"type": "text", "text": "empecé"}
        apuntar({"type": "assistant", "message": {"content": [bloque]}})
        return {"name": "Error", "data": {"message": "se cayó"}}, "s"

    monkeypatch.setattr(opencode_adapter, "intento", a_medias)
    for cadena in (["ollama/m"], ["ollama/m", "codex/default"]):
        res = opencode_adapter.correr(
            "haz", session_id=f"s{len(cadena)}", cadena=cadena, estado=tmp_path / "est",
            cwd=str(tmp_path), claves={}, binario="opencode",
        )  # fmt: skip
        assert res["is_error"] and "m (Ollama) falló" in res["result"]
        assert "seguir" not in res and "Seguir con" not in res["result"]


def test_el_programa_visible_sin_proyecto_depende_de_como_se_instalo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con la ruta mal, la sandbox no arranca; con una carpeta de más, lee lo que no debe."""
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "casa"))
    casos = {
        "casa/packages/standalone/releases/1/bin/codex": "casa/packages",
        "npm/lib/node_modules/@openai/codex/bin/codex.js": "npm/lib/node_modules/@openai",
        "suelto/bin/codex": "suelto/bin/codex",
    }
    for ruta, visto in casos.items():
        (tmp_path / ruta).parent.mkdir(parents=True)
        (tmp_path / ruta).touch()
        assert codex.carpetas_del_programa(str(tmp_path / ruta)) == [tmp_path / visto]


def test_limpiar_no_borra_una_carpeta_que_no_es_un_temporal_suyo(tmp_path: Path) -> None:
    """La ruta a borrar sale del store: un documento mal escrito borraría lo que dijera."""
    runner, store, _ = _runner(tmp_path)
    victima = tmp_path / "bandeja-codex-no"  # el nombre vale, pero no está en el temporal
    victima.mkdir()
    store.set("runs", "x", {"limpiar": {"temporal": str(victima), "cwd": str(tmp_path)}}, None)
    runner._limpiar("x")
    assert victima.is_dir()


def test_codex_de_secundaria_entra_cuando_claude_se_agota_y_no_en_lo_que_entrega(
    tmp_path: Path, falso: Falso, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin esto, elegir Codex en «Si se agota» no haría nada, o lo dejaría puesto en tareas que
    tienen que hacer commits."""
    runner, store, _ = _runner(tmp_path)

    def version() -> int:
        doc = store.get(modelos.COLECCION, modelos.DOC_ID)
        assert doc
        return int(doc["version"])

    par = ["sonnet", "codex/default"]
    with pytest.raises(ValueError, match="Codex"):
        modelos.guardar_orden(store, {"codigo": par}, version())
    modelos.guardar_orden(store, {"conversacion": par}, version())
    assert modelos.orden(modelos.leer(store))["conversacion"] == par
    sid = runner.new_session("web", "t", None, "")
    doc = store.get("sessions", sid)
    assert doc
    assert runner._cadena_opencode(sid, "x", dict(doc["data"])) == []  # con Claude libre
    store.set("runs", "x", {"session": sid}, None)
    monkeypatch.setattr(uso, "agotado", lambda *a, **k: True)
    assert runner._cadena_opencode(sid, "x", dict(doc["data"])) == ["codex/default"]
    doc = store.get("sessions", sid)
    assert doc and doc["data"]["motor"] == "codex" and doc["data"]["respaldo"] is True
    # La conversación sigue en Codex aunque Claude vuelva: su historial es de ahí.
    monkeypatch.setattr(uso, "agotado", lambda *a, **k: False)
    assert runner._cadena_opencode(sid, "x", dict(doc["data"])) == ["codex/default"]
