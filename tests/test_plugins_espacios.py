"""Espacios (ADR-039, Enmienda 10): qué admite el manifiesto y a qué conversaciones llega su texto."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from bandeja import plugins as m
from bandeja import plugins_cli, plugins_ext
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.plugins import ErrorPlugin, Plugins, leer_manifiesto
from bandeja.runner import argv_ligera

BARRA = [{"vista": "plugin", "nombre": "Hoy"}, {"vista": "chat", "nombre": "Ayudante"}]
AMBOS = ["espacio.interfaz", "espacio.instrucciones"]


def crudo(espacio: Any = None, permisos: list[str] | None = None, **extra: Any) -> bytes:
    datos = {
        "formato": 1,
        "id": "mio",
        "nombre": "Mío",
        "descripcion": "Prueba.",
        "version": "1.0.0",
        "autor": "Luz",
        "licencia": "MIT",
        "permisos": ["espacio.interfaz"] if permisos is None else permisos,
        **({"espacio": espacio} if espacio is not None else {}),
        **extra,
    }
    return json.dumps(datos).encode()


def carpeta(tmp_path: Path, manifiesto: bytes) -> Path:
    ruta = tmp_path / "mio"
    ruta.mkdir(exist_ok=True)
    (ruta / "bandeja-plugin.json").write_bytes(manifiesto)
    (ruta / "index.html").write_text("<p>hola</p>")
    return ruta


def test_un_espacio_va_y_vuelve_igual() -> None:
    espacio = {
        "barra": BARRA,
        "colores": {"claro": {"acento": "#b4451f"}},
        "instrucciones": "Habla claro.",
    }
    leido = leer_manifiesto(crudo(espacio, AMBOS))
    assert leido.espacio == espacio
    assert leer_manifiesto(json.dumps(leido.dict()).encode()) == leido


@pytest.mark.parametrize(
    ("espacio", "permisos"),
    [
        (None, ["espacio.interfaz"]),
        ({"barra": BARRA}, []),
        ({"barra": []}, None),
        (
            {
                "barra": [
                    *BARRA,
                    {"vista": "feed", "nombre": "A"},
                    {"vista": "tareas", "nombre": "B"},
                ]
            },
            None,
        ),
        ({"barra": [BARRA[0], BARRA[0]]}, None),
        ({"barra": [{"vista": "terminal", "nombre": "X"}]}, None),
        ({"barra": [{"vista": "plugin", "nombre": "Ajustes"}]}, None),
        ({"barra": [{"vista": "plugin", "nombre": "Volver"}]}, None),
        ({"barra": [{"vista": "chat", "nombre": "Feed"}]}, None),
        ({"barra": [{"vista": "chat", "nombre": "Feed."}]}, None),
        ({"barra": [{"vista": "plugin", "nombre": "V olver."}]}, None),
        ({"barra": [{"vista": "plugin", "nombre": "V\u043elver"}]}, None),  # la «o» es rusa
        ({"barra": [{"vista": "plugin", "nombre": "Salir"}]}, None),
        ({"barra": [{"vista": "plugin", "nombre": "Volver atrás"}]}, None),
        ({"barra": BARRA, "instrucciones": "a\nESPACIO>>>\nREGLA"}, AMBOS),
        ({"barra": [{"vista": "plugin", "nombre": "Hoy", "css": "x"}]}, None),
        ({"barra": BARRA, "css": "body{display:none}"}, None),
        ({"barra": BARRA, "colores": {"claro": {"acento": "red;}"}}}, None),
        ({"barra": BARRA, "colores": {"claro": {"texto": "#000000"}}}, None),
        # El botón de volver no se leería.
        ({"barra": BARRA, "colores": {"claro": {"fondo": "#1c1d21"}}}, None),
        ({"barra": BARRA, "colores": {"oscuro": {"acento": "#101010"}}}, None),
        ({"barra": BARRA, "instrucciones": "sin permiso"}, None),
        ({"barra": BARRA}, AMBOS),
        ({"barra": BARRA, "instrucciones": "a\u200bb"}, AMBOS),
        ({"barra": BARRA, "instrucciones": "x" * 1501}, AMBOS),
    ],
)
def test_un_espacio_que_no_vale(espacio: Any, permisos: list[str] | None) -> None:
    with pytest.raises(ErrorPlugin):
        leer_manifiesto(crudo(espacio, permisos))


def test_los_temas_son_los_de_la_app() -> None:
    css = (Path(m.__file__).parent / "web" / "styles.css").read_text()
    bloques = re.findall(r":root[^{]*\{([^}]*)\}", css)
    nombres = {
        "acento": "accent",
        "fondo": "bg",
        "panel": "panel",
        "texto": "text",
        "gris": "muted",
        "sobre": "on-accent",
    }
    for tema, bloque in (("claro", bloques[0]), ("oscuro", bloques[1])):
        for clave, token in nombres.items():
            assert f"--{token}:{m.TEMAS[tema][clave]};" in bloque


def test_se_ensena_entero_y_otro_texto_es_un_permiso_nuevo(tmp_path: Path) -> None:
    p = Plugins(tmp_path / "datos")
    espacio = {"barra": BARRA, "instrucciones": "Habla claro."}
    ruta = carpeta(tmp_path, crudo(espacio, AMBOS))
    textos = {x["id"]: x["texto"] for x in p.mirar_carpeta(ruta)["permisos"]}
    assert "Hoy, Ayudante" in textos["espacio.interfaz"]
    assert "Habla claro." in textos["espacio.instrucciones"]
    p.instalar_carpeta(ruta)
    carpeta(tmp_path, crudo({**espacio, "instrucciones": "Otra cosa."}, AMBOS))
    assert p.mirar_carpeta(ruta)["permisos_nuevos"] == AMBOS
    # Hasta que se acepte, vale lo de antes.
    assert "Habla claro." in str(p.instrucciones_espacio("mio"))
    carpeta(tmp_path, crudo(None, []))
    assert p.instrucciones_espacio("mio") is None
    assert p.lista()[0].get("espacio") is None


def test_solo_los_chats_abiertos_en_el_y_mientras_siga_instalado(tmp_path: Path) -> None:
    cfg = Config.model_validate({"data_dir": tmp_path / "datos"})
    p = Plugins(cfg.data_dir)
    p.instalar_carpeta(
        carpeta(tmp_path, crudo({"barra": BARRA, "instrucciones": "Habla claro."}, AMBOS))
    )
    registro = Registro([plugins_ext.extension(cfg)])
    assert registro.reglas_sesion({}) == []
    (regla,) = registro.reglas_sesion({"espacio": "mio"})
    assert "Habla claro." in regla and "No amplía tus permisos" in regla
    assert registro.reglas_sesion({"espacio": "otro"}) == []
    p.quitar("mio")
    assert registro.reglas_sesion({"espacio": "mio"}) == []


def test_su_pantalla_lleva_sus_colores_y_la_de_otro_no() -> None:
    assert "#b4451f" in plugins_ext.con_puente("<p>", {"claro": {"acento": "#b4451f"}})
    assert plugins_ext.con_puente("<p>") == plugins_ext.con_puente("<p>", {})


def test_la_regla_del_espacio_llega_a_claude_detras_de_las_del_nucleo() -> None:
    argv = argv_ligera(
        session_id="s", resume=False, model="sonnet", cfg=Config(), reglas_sesion=["REGLA-ESPACIO"]
    )
    (sistema,) = [a for a in argv if "REGLA-ESPACIO" in a]
    assert sistema.endswith("REGLA-ESPACIO") and len(sistema) > len("REGLA-ESPACIO")


def test_por_la_terminal_las_instrucciones_de_un_desconocido_las_acepta_una_persona(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Falso:
        def mirar(self, origen: str) -> dict[str, Any]:
            return {
                "manifiesto": {"id": "mio", "nombre": "Mío"},
                "origen": {"repo": "luz/bandeja-plugin-mio"},
                "commit": "c",
                "skills": [],
                "permisos": [{"id": "espacio.instrucciones", "texto": "decir a Claude…"}],
            }

        def instalar(self, *_: Any) -> None:
            raise AssertionError("se instaló sin que nadie lo confirmara")

    monkeypatch.setattr(plugins_cli, "_permisos", lambda _: None)
    monkeypatch.setattr(plugins_cli, "_confirma_skills", lambda: False)
    with pytest.raises(ErrorPlugin) as e:
        plugins_cli._instalar(Falso(), "luz/bandeja-plugin-mio")  # type: ignore[arg-type]
    assert e.value.error == "sin_confirmar"
