"""Lo que ve quien no programa: el permiso de escuchar, el aviso de «Mi Negocio» y el tema."""

import contextlib
import json
import threading
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor
from plugins_falsos import SHA, GitHubFalso, ficheros

import bandeja
from bandeja import plugins_ext
from bandeja.extensiones import Registro
from bandeja.plugins import ErrorPlugin, Plugins
from bandeja.store import Store

pytestmark = requiere_playwright
SIN_HORA = {"cliente": "Ana", "servicio": "", "fecha": "2026-12-24", "hora": "", "importe": 0}


def test_permiso_sin_json_aviso_con_nombre_y_tema_en_vivo(tmp_path: Path) -> None:
    """Si el permiso enseña JSON o se come campos, el aviso no dice de quién es, o cambiar el tema
    deja el plugin como estaba (o lo recarga y borra lo escrito)."""
    cfg = config(tmp_path)
    p = Plugins(cfg.data_dir)
    fin = threading.Event()

    def chat() -> None:  # Claude oye una cita en cuanto el plugin está instalado
        while not fin.wait(0.1):
            with contextlib.suppress(ErrorPlugin):
                p.oir("mi-negocio", {"citas": [SIN_HORA]}, "s1")
                return

    hilo = threading.Thread(target=chat, daemon=True)
    hilo.start()
    store = Store(tmp_path / "t.db")
    ext = Registro([plugins_ext.extension(cfg)])
    try:
        with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
            x = guion("plugins_permiso_tema_navegador.js", url, carpeta_capturas(tmp_path), 120)
    finally:
        fin.set()
        hilo.join(5)
    assert x["errores"] == []
    incluido = Path(bandeja.__file__).parent / "plugins_incluidos" / "mi-negocio"
    manifiesto = json.loads((incluido / "bandeja-plugin.json").read_text())
    for ficha in (x["antes"], x["instalado"]):
        assert ficha["plegado"] is True
        # Un punto por permiso y uno por sus propios datos; lo plegado se lee entero al abrirlo.
        assert ficha["puntos"] == len(manifiesto["permisos"]) + 1
        assert ficha["entero"] == manifiesto["espacio"]["instrucciones"]
        assert "{" not in ficha["vista"] and "Con esta forma" not in ficha["vista"]
        assert ficha["detalle"] == [
            "citas: cliente: Ana, servicio: Corte, fecha: 2026-12-24, hora: 17:30, importe: 20"
        ]
    assert x["aviso"] == "La cita de Ana no ha quedado clara: revísala."
    assert [x[k]["tema"] for k in ("claro", "oscuro", "vuelta")] == ["claro", "oscuro", "claro"]
    assert x["claro"]["fondo"] != x["oscuro"]["fondo"]
    assert x["oscuro"]["escrito"] == x["vuelta"]["escrito"] == "A medio escribir"


def test_el_permiso_mas_largo_se_lee_entero(tmp_path: Path) -> None:
    """Si la pantalla recorta el permiso, lo del final va a Claude sin que nadie lo haya visto."""
    # Lo máximo del manifiesto: 5 listas, «que» de 200 letras y ejemplo de 600.
    hueco = 600 - len(json.dumps({"texto": ""}))
    datos = {
        f"lista{i}": {
            "que": f"{'q' * 196}QUE{i}",
            "ejemplo": {"texto": f"{'e' * (hueco - 4)}FIN{i}"},
        }
        for i in range(1, 6)
    }
    gh = GitHubFalso()
    repo = "luz/bandeja-plugin-largo"
    gh.repos[repo] = (SHA, ficheros("largo", permisos=["datos.ver"], datos=datos))
    gh.items = [{"full_name": repo, "description": "x", "private": False}]
    cfg = config(tmp_path)
    store = Store(tmp_path / "t.db")
    ext = Registro([plugins_ext.extension(cfg, github=gh)])
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        x = guion("plugins_permiso_limite_navegador.js", url, carpeta_capturas(tmp_path), 90)
    assert x["errores"] == []
    for texto in (x["antes"], x["instalado"]):
        for i in range(1, 6):
            assert f"QUE{i}" in texto and f"FIN{i}" in texto
