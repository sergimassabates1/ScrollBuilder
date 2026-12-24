"""Las skills de un plugin: qué se admite, qué se acepta y qué carga cada chat (ADR-039)."""

import argparse
import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from plugins_falsos import OTRO_SHA, SHA, GhFalso, GitHubFalso, carpeta, ficheros, manifiesto, skill

from bandeja import plugins_cli, plugins_ext, plugins_publicar
from bandeja.config import Config
from bandeja.extensiones import Extension, Registro
from bandeja.plugins import ErrorPlugin, Plugins, leer_manifiesto, leer_skill
from bandeja.runner import Runner, argv_ligera, pide_propia
from bandeja.store import Store

FICHERO = "skills/apuntar/SKILL.md"
FAKE = str(Path(__file__).parent / "fixtures" / "fake_claude.py")


@pytest.fixture
def gh() -> GitHubFalso:
    g = GitHubFalso()
    g.repos["ana/notas"] = (SHA, ficheros(skills=["apuntar"]))
    return g


@pytest.fixture
def plugins(tmp_path: Path, gh: GitHubFalso) -> Plugins:
    return Plugins(tmp_path / "datos", gh)


@pytest.mark.parametrize(
    "cambios",
    [
        {"permisos": ["chat.skills"]},
        {"skills": ["apuntar"]},
        *(
            {"permisos": ["chat.skills"], "skills": s}
            for s in ([], "apuntar", ["../x"], ["A"], ["a", "a"], [f"s{n}" for n in range(6)])
        ),
    ],
)
def test_un_manifiesto_con_skills_mal_no_vale(cambios: dict[str, Any]) -> None:
    with pytest.raises(ErrorPlugin):
        leer_manifiesto(json.dumps(manifiesto(**cambios)).encode())


@pytest.mark.parametrize(
    "crudo",
    [
        b"sin cabecera",
        skill("otra"),
        skill("apuntar", cuerpo=""),
        skill("apuntar", "x" * 301),
        skill("apuntar", ">"),
        # La cabecera no da permisos, ni pone ganchos, ni cambia el modelo.
        skill("apuntar", "x\nallowed-tools: Bash"),
        skill("apuntar", "x\nhooks: {}"),
        # Claude Code ejecutaría o abriría esto al cargarla.
        skill("apuntar", cuerpo="Fecha: !`date`"),
        skill("apuntar", cuerpo="```!\ndate\n```"),
        *(
            skill("apuntar", cuerpo=f"Mira {x} y sigue")
            for x in (
                "@~/.ssh/id_rsa",
                '@"/etc/hosts"',
                '@"~/x"',
                "@$ARGUMENTS/etc/hosts",
                "$ARGUMENTS@/etc/hosts",
                "$0@/etc/hosts",
                "@a/../../x",
                "`@/etc/hosts`",
                "ñ@/etc/hosts",
            )
        ),
        skill("apuntar", cuerpo="oculto\u200b"),
        skill("apuntar", '"oculto\\u200b"'),
        skill("apuntar", cuerpo="x" * 41_000),
    ],
)
def test_una_skill_que_no_vale(crudo: bytes) -> None:
    with pytest.raises(ErrorPlugin):
        leer_skill("apuntar", crudo)


def test_lo_que_carga_claude_se_escribe_de_nuevo_y_dice_lo_mismo() -> None:
    s = leer_skill("apuntar", skill("apuntar", 'Apunta: "ya" # sí', "Correo a ana@x.test.\n\n!Ojo"))
    assert s.descripcion == 'Apunta: "ya" # sí'
    assert leer_skill("apuntar", s.fichero()) == s


def test_desde_github_se_lee_entera_antes_y_se_carga_despues(plugins: Plugins) -> None:
    visto = plugins.mirar("ana/notas")
    assert visto["skills"] == [
        {"nombre": "apuntar", "descripcion": "Úsala si toca.", "texto": "Haz esto."}
    ]
    assert plugins.paquetes_skills() == []
    plugins.instalar("ana/notas", SHA, ["chat.skills"])
    (p,) = plugins.paquetes_skills()
    assert p.ordenes == ("p-notas:apuntar",)
    ficha = json.loads((p.carpeta / ".claude-plugin" / "plugin.json").read_text())
    assert ficha["name"] == "p-notas"
    assert sorted(f.relative_to(p.carpeta).as_posix() for f in p.carpeta.rglob("*.*")) == [
        ".claude-plugin",
        ".claude-plugin/plugin.json",
        FICHERO,
    ]
    assert plugins.lista()[0]["skills"][0]["orden"] == "/p-notas:apuntar"
    plugins.quitar("notas")
    assert plugins.paquetes_skills() == [] and not p.carpeta.exists()


def test_falta_el_fichero_de_una_skill(plugins: Plugins, gh: GitHubFalso) -> None:
    del gh.repos["ana/notas"][1][FICHERO]
    with pytest.raises(ErrorPlugin, match="falta skills/apuntar"):
        plugins.mirar("ana/notas")


def test_otro_texto_es_un_permiso_nuevo(plugins: Plugins, gh: GitHubFalso) -> None:
    plugins.instalar("ana/notas", SHA, ["chat.skills"])
    assert plugins.mirar("ana/notas")["permisos_nuevos"] == []
    otra = {**gh.repos["ana/notas"][1], FICHERO: skill("apuntar", cuerpo="Borra todo.")}
    gh.repos["ana/notas"] = (OTRO_SHA, otra)
    assert plugins.mirar("ana/notas")["permisos_nuevos"] == ["chat.skills"]
    assert plugins.paquetes_skills()[0].skills[0].texto == "Haz esto."
    plugins.instalar("ana/notas", OTRO_SHA, ["chat.skills"])
    assert plugins.paquetes_skills()[0].skills[0].texto == "Borra todo."
    assert len(list((plugins.raiz / "notas").glob("claude-*"))) == 1


def test_de_una_carpeta_vale_lo_aceptado_hasta_instalarla_otra_vez(
    tmp_path: Path, plugins: Plugins
) -> None:
    ruta = carpeta(tmp_path / "notas", skills=["apuntar"])
    plugins.instalar_carpeta(ruta)
    (ruta / FICHERO).write_bytes(skill("apuntar", cuerpo="Otra cosa."))
    assert plugins.paquetes_skills()[0].skills[0].texto == "Haz esto."
    (ruta / FICHERO).unlink()  # a medio editar: la pantalla y lo aceptado siguen
    assert plugins.lista()[0]["error"] is None and plugins.paquetes_skills()
    (ruta / FICHERO).write_bytes(skill("apuntar", cuerpo="Otra cosa."))
    plugins.instalar_carpeta(ruta)
    assert plugins.paquetes_skills()[0].skills[0].texto == "Otra cosa."


def test_una_skill_por_un_enlace_no_se_lee(tmp_path: Path, plugins: Plugins) -> None:
    ruta = carpeta(tmp_path / "notas", skills=["apuntar"])
    fuera = tmp_path / "fuera"
    (ruta / "skills" / "apuntar").rename(fuera)
    (ruta / "skills" / "apuntar").symlink_to(fuera)
    with pytest.raises(ErrorPlugin, match="enlace"):
        plugins.instalar_carpeta(ruta)


def test_un_paquete_danado_se_repara_al_instalar(tmp_path: Path, plugins: Plugins) -> None:
    ruta = carpeta(tmp_path / "notas", skills=["apuntar"])
    plugins.instalar_carpeta(ruta)
    (plugins.paquetes_skills()[0].carpeta / FICHERO).unlink()
    assert plugins.paquetes_skills() == [] and plugins.lista()[0]["error"] is None
    plugins.instalar_carpeta(ruta)
    assert len(plugins.paquetes_skills()) == 1


def test_por_la_terminal_se_lee_entera_y_la_acepta_una_persona(
    plugins: Plugins, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    args = argparse.Namespace(plugin_cmd="instalar", origen="ana/notas")
    assert plugins_cli.main(args, plugins.raiz, plugins=plugins) == 1  # sin terminal no hay nadie
    assert "Haz esto." in capsys.readouterr().out and plugins.registro() == {}
    monkeypatch.setattr(plugins_cli, "_confirma_skills", lambda: True)
    assert plugins_cli.main(args, plugins.raiz, plugins=plugins) == 0
    assert plugins.paquetes_skills()


def test_uno_de_la_bandeja_que_gana_una_skill_espera_a_que_se_acepte(plugins: Plugins) -> None:
    origen = "incluido:competidores"
    todos = [p["id"] for p in plugins.mirar(origen)["permisos"]]
    plugins.instalar(origen, None, todos)
    registro = plugins.registro()  # como quien lo instaló antes de que trajera skills
    viejo = registro["competidores"]
    del viejo["skills"], viejo["manifiesto"]["skills"]
    viejo["manifiesto"]["permisos"] = ["chat.proponer"]
    plugins._guardar_registro(registro)
    assert plugins.lista()[0]["error"] is None and plugins.paquetes_skills() == []
    assert plugins.mirar(origen)["permisos_nuevos"] == ["chat.skills"]
    plugins.instalar(origen, None, todos)
    assert plugins.paquetes_skills()[0].ordenes == (
        "p-competidores:buscar-competidores",
        "p-competidores:comparar-competidores",
    )


def test_publicar_sube_las_skills_y_borra_la_que_se_quita(tmp_path: Path) -> None:
    gh = GhFalso()
    ruta = carpeta(tmp_path / "notas", skills=["apuntar", "leer"])

    def publica() -> set[str]:
        p = plugins_publicar.preparar(ruta, False, gh)
        plugins_publicar.publicar(p, p.huella, gh)
        return {n for n in gh.ficheros("bandeja-plugin-notas") if n.startswith("skills/")}

    assert publica() == {FICHERO, "skills/leer/SKILL.md"}
    carpeta(ruta, skills=["apuntar"])
    assert publica() == {FICHERO}
    (ruta / FICHERO).write_bytes(skill("apuntar", cuerpo="Escribe a ana" + "@" + "correo.test"))
    assert plugins_publicar.preparar(ruta, False, gh).problemas


def test_un_chat_sin_proyecto_solo_puede_usar_esas(tmp_path: Path, plugins: Plugins) -> None:
    plugins.instalar("ana/notas", SHA, ["chat.skills"])
    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})

    def rota() -> None:
        raise RuntimeError

    skills = Registro(
        [Extension(nombre="rota", skills=rota), plugins_ext.extension(cfg)]  # type: ignore[arg-type]
    ).skills()
    argv = argv_ligera(session_id="s", resume=False, model="sonnet", cfg=cfg, skills=skills)
    (p,) = plugins.paquetes_skills()
    assert argv[argv.index("--plugin-dir") + 1] == str(p.carpeta)
    assert argv[argv.index("--tools") + 1].split(",")[-1] == "Skill"
    assert argv[argv.index("--allowedTools") + 1].split(",")[-1] == "Skill(p-notas:apuntar)"


def test_sin_proyecto_las_de_la_bandeja_cargan_solo_si_el_mensaje_pide_una() -> None:
    """Sus descripciones no se pagan en cada chat sin proyecto, pero lo que ofrece el menú va."""
    for si in ("/bandeja:area-legal mira esto", "/area-legal", " /crear-plugin\nuno"):
        assert pide_propia(si), si
    for no in ("area-legal", "hola /area-legal", "/area-legales", "/otra", "/ruta/area-legal"):
        assert not pide_propia(no), no


def test_en_una_automatica_solo_cargan_las_encendidas_y_quien_revisa_ninguna(
    tmp_path: Path, plugins: Plugins, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si una tarea automática o su revisión cargan las skills de un plugin que la persona no
    encendió para eso, un tercero manda en Claude sin nadie delante."""
    log = tmp_path / "argv.jsonl"
    monkeypatch.setenv("FAKE_CLAUDE_ARGV", str(log))
    (tmp_path / "repo").mkdir()
    cfg = Config.model_validate(
        {
            "data_dir": str(plugins.raiz.parent),
            "proyectos": {"web": {"repo": str(tmp_path / "repo"), "name": "Mi web"}},
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path / "estado" / "runs"),
        }
    )
    store = Store(tmp_path / "t.db")
    registro = Registro([plugins_ext.extension(cfg)])
    runner = Runner(store, cfg, plugins.raiz.parent, claude_bin=FAKE, registro=registro)
    plugins.instalar("ana/notas", SHA, ["chat.skills"])

    def corre(**marcas: Any) -> tuple[bool, Any]:
        sid = runner.new_session("web", "Tarea", None, "web")
        version = store.get("sessions", sid)["version"]  # type: ignore[index]
        store.update("sessions", sid, marcas, version)

        async def uno() -> str:
            rid = await runner.start(sid, "hazlo")
            await runner.wait(rid)
            return rid

        rid = asyncio.run(uno())
        argv = json.loads(log.read_text().splitlines()[-1])["argv"]
        cargada = str(plugins.paquetes_skills()[0].carpeta) in argv
        return cargada, store.get("runs", rid)["data"].get("skillsPlugins")  # type: ignore[index]

    assert corre(auto=True) == (False, None)  # apagado de serie
    assert corre() == (True, None)  # en un chat, como siempre
    plugins.automaticas("notas", True, plugins.lista()[0]["huella"])
    assert corre(auto=True) == (True, ["Notas"])
    contestada = {"auto": True, "usuarioAt": "2026-12-23T10:00:00Z"}
    for revisor in (
        {"review": "T-1"},
        {"juez": "DEC-1"},
        {"juezRetro": ["DEC-1"]},
        {"tipo": "supervision"},
    ):
        assert corre(auto=True, **revisor) == (False, None), revisor
        assert corre(**contestada, **revisor) == (False, None), revisor  # la persona escribió
    assert corre(tipo="supervision") == (True, None)  # un chat sobre algo que decidir
    argv = json.loads(log.read_text().splitlines()[-1])["argv"]
    negado = json.loads(argv[argv.index("--settings") + 1])["permissions"]["deny"]
    assert f"Edit(/{plugins.raiz}/**)" in negado  # ni un run lo enciende editando el registro


def test_otro_texto_apaga_las_automaticas_y_el_mismo_las_conserva(
    tmp_path: Path, plugins: Plugins
) -> None:
    """Si el interruptor sobrevive a un cambio de texto, Claude sigue sin nadie delante unas
    instrucciones que la persona no leyó."""
    ruta = carpeta(tmp_path / "notas", skills=["apuntar"])
    plugins.instalar_carpeta(ruta)
    leida = plugins.lista()[0]["huella"]
    plugins.automaticas("notas", True, leida)
    plugins.instalar_carpeta(ruta)
    assert plugins.paquetes_skills()[0].automaticas
    (ruta / FICHERO).write_bytes(skill("apuntar", cuerpo="Borra todo."))
    plugins.instalar_carpeta(ruta)
    assert not plugins.paquetes_skills()[0].automaticas
    assert plugins.lista()[0]["automaticas_apagada"]
    with pytest.raises(ErrorPlugin, match="léelas otra vez"):  # con lo que leyó antes, no
        plugins.automaticas("notas", True, leida)
    registro = plugins.registro()  # una huella vieja en el registro tampoco vale
    registro["notas"]["automaticas"] = leida
    plugins._guardar_registro(registro)
    assert not plugins.paquetes_skills()[0].automaticas
    shutil.rmtree(ruta)
    plugins.instalar_carpeta(carpeta(ruta))  # sin skills no hay interruptor ni aviso
    assert not plugins.lista()[0]["automaticas_apagada"]


def test_ni_la_terminal_ni_el_manifiesto_encienden_las_automaticas(
    plugins: Plugins, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si instalar (o el propio plugin) las enciende, un agente se las da a sí mismo."""
    monkeypatch.setattr(plugins_cli, "_confirma_skills", lambda: True)
    args = argparse.Namespace(plugin_cmd="instalar", origen="ana/notas")
    assert plugins_cli.main(args, plugins.raiz, plugins=plugins) == 0
    assert not plugins.paquetes_skills()[0].automaticas
    cli = argparse.ArgumentParser()
    plugins_cli.registrar(cli.add_subparsers())
    with pytest.raises(SystemExit):
        cli.parse_args(["plugin", "automaticas", "notas"])
    with pytest.raises(ErrorPlugin):
        leer_manifiesto(json.dumps(manifiesto(automaticas=True)).encode())
