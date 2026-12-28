"""Lo que no hereda otro plugin que ocupa el mismo id: instrucciones de chats e historial."""

from pathlib import Path

from plugins_falsos import carpeta
from test_redes import Banco

from bandeja import plugins_ext
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins

ESPACIO = {
    "permisos": ["espacio.interfaz", "espacio.instrucciones"],
    "espacio": {"barra": [{"vista": "plugin", "nombre": "Hoy"}], "instrucciones": "Habla claro."},
}


def _huella(p: Plugins) -> str:
    (uno,) = p.lista()
    return str(uno["de"])


def test_el_chat_de_uno_no_lleva_las_instrucciones_del_que_ocupa_su_id(tmp_path: Path) -> None:
    cfg = Config.model_validate({"data_dir": tmp_path / "datos"})
    p = Plugins(cfg.data_dir)
    p.instalar_carpeta(carpeta(tmp_path / "a", "mio", **ESPACIO))
    chat = {"espacio": "mio", "espacio_origen": _huella(p)}
    registro = Registro([plugins_ext.extension(cfg)])
    assert len(registro.reglas_sesion(chat)) == 1
    p.quitar("mio")
    p.instalar_carpeta(carpeta(tmp_path / "b", "mio", **ESPACIO))
    assert registro.reglas_sesion(chat) == []
    p.quitar("mio")
    p.instalar_carpeta(tmp_path / "a")  # vuelve el suyo
    assert len(registro.reglas_sesion(chat)) == 1


def test_lo_publicado_va_con_su_origen(tmp_path: Path) -> None:
    b = Banco(tmp_path)
    cuenta = b.conecta("x")
    pide = ("plug", "x", cuenta, "hola", None, "a/1")
    visto = b.r.preparar(*pide, de=("aaaa",))
    b.espera(b.r.publicar(*pide, visto["huella"], de=("aaaa",))["id"])

    def publicadas(de: str) -> int:
        return len(b.r.para_plugin("plug", ("x",), (de,))["publicadas"])

    assert (publicadas("aaaa"), publicadas("bbbb")) == (1, 0)
    assert b.r.preparar(*pide, de=("bbbb",))["previo"] is None
    assert b.r.preparar(*pide, de=("bbbb", "aaaa"))["previo"] is not None


def test_al_cambiar_al_de_scroll_builder_se_queda_con_el_historial(tmp_path: Path) -> None:
    p = Plugins(tmp_path / "datos")
    p.instalar_carpeta(carpeta(tmp_path / "a", "competidores"))
    (antes,) = p.procedencia("competidores")
    permisos = p.mirar_incluido("incluido:competidores")["manifiesto"]["permisos"]
    p.instalar("incluido:competidores", None, permisos, cambiar=True)
    despues = p.procedencia("competidores")
    assert despues[0] != antes and antes in despues
    p.quitar("competidores")
    p.instalar("incluido:competidores", None, permisos)
    assert p.procedencia("competidores") == despues
    p.quitar("competidores")
    p.instalar_carpeta(carpeta(tmp_path / "c", "competidores"))
    assert len(p.procedencia("competidores")) == 1  # otro cualquiera no hereda nada
