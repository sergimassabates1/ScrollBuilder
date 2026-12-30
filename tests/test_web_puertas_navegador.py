"""Las vistas de un proyecto en un navegador, a 390 y a 1280: uno con datos y otro sin nada.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import json
import struct
import zlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    png,
    requiere_playwright,
    servidor,
)

from bandeja import (
    aprendizajes,
    coste,
    mazo_ext,
    objetivos_cambiar,
    objetivos_ext,
    plugins,
    plugins_ext,
)
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.store import Store
from bandeja.transcripts import codificar
from bandeja.visuales import Visuales

pytestmark = requiere_playwright


def _iso(dias: float) -> str:
    return (datetime.now(UTC) - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%SZ")


Color = tuple[int, int, int]
TINTA, CREMA, BARRO = (59, 42, 32), (244, 239, 230), (200, 100, 60)


def _lamina(ruta: Path, w: int, h: int, pinta: Callable[[float, float], Color]) -> None:
    """Un PNG dibujado punto a punto (de -1 a 1 en cada eje), sin dependencias."""
    filas = b"".join(
        b"\x00" + bytes(v for x in range(w) for v in pinta(2 * x / w - 1, 2 * y / h - 1))
        for y in range(h)
    )

    def trozo(tipo: bytes, datos: bytes) -> bytes:
        cuerpo = tipo + datos
        return struct.pack(">I", len(datos)) + cuerpo + struct.pack(">I", zlib.crc32(cuerpo))

    cabecera = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    ruta.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + trozo(b"IHDR", cabecera)
        + trozo(b"IDAT", zlib.compress(filas))
        + trozo(b"IEND", b"")
    )


def _taza(fondo: Color, taza: Color) -> Callable[[float, float], Color]:
    def pinta(x: float, y: float) -> Color:
        cuerpo = -0.45 < x < 0.25 and y > -0.15 and x * x * 1.2 + (y + 0.05) ** 2 < 0.34
        asa = 0.04 < (x - 0.3) ** 2 + (y - 0.1) ** 2 < 0.09 and x > 0.25
        vapor = any(abs(x - c - 0.06 * ((y * 9) % 2 - 1)) < 0.035 for c in (-0.25, 0.02))
        return taza if cuerpo or asa or (vapor and -0.6 < y < -0.25) else fondo

    return pinta


def _marca(tmp_path: Path, cfg: Config) -> None:
    """La marca inventada de «Café Norte» en «Lanza tu Marca», con su calendario de este mes."""
    caja = plugins.Plugins(cfg.data_dir)
    visto = caja.mirar_incluido("incluido:lanza-tu-marca")
    caja.instalar("incluido:lanza-tu-marca", None, visto["manifiesto"]["permisos"])
    medios = {
        "logo.png": (400, 400, _taza(CREMA, TINTA)),
        "logo-oscuro.png": (400, 400, _taza(TINTA, CREMA)),
        "mascota.png": (240, 240, _taza((255, 255, 255), BARRO)),
        "poster-1.png": (480, 600, _taza(BARRO, CREMA)),
        "poster-2.png": (480, 600, _taza((74, 94, 82), CREMA)),
        "poster-3.png": (480, 600, _taza(CREMA, BARRO)),
    }
    for nombre, (w, h, pinta) in medios.items():
        _lamina(tmp_path / nombre, w, h, pinta)
        caja.poner_medio("lanza-tu-marca", tmp_path / nombre)
    hoy = datetime.now().date()

    def dia(n: int) -> str:
        # Dentro del mes de hoy, para que la captura del mes salga llena
        d = hoy + timedelta(days=n)
        return (d if d.month == hoy.month else hoy - timedelta(days=n)).isoformat()

    textos = [
        (-9, "Abrimos el segundo local", "publicado", "poster-1.png"),
        (-5, "Así tostamos cada lunes", "publicado", "poster-2.png"),
        (-2, "La carta de invierno", "listo", "poster-3.png"),
        (0, "Tres cafés para empezar el año", "listo", "poster-1.png"),
        (0, "Horario de las fiestas", "borrador", ""),
        (1, "Conoce a quien te sirve", "borrador", "poster-2.png"),
    ]
    marca = {
        "nombre": "Café Norte",
        "proyecto": "cafe",
        "lema": "El café de tu esquina",
        "descripcion": "Tostamos en el barrio y lo servimos sin prisas. Hablamos claro, como en "
        "la barra, y preferimos enseñar el grano a contar historias sobre él.",
        "logo": "logo.png",
        "logos": [
            {"nombre": "Principal", "medio": "logo.png", "fondo": "#f4efe6"},
            {"nombre": "Sobre oscuro", "medio": "logo-oscuro.png", "fondo": "#3b2a20"},
        ],
        "colores": [
            {"nombre": "Tueste", "hex": "#3b2a20", "uso": "Texto"},
            {"nombre": "Leche", "hex": "#f4efe6", "uso": "Fondo"},
            {"nombre": "Barro", "hex": "#c8643c", "uso": "Acento"},
            {"nombre": "Hoja", "hex": "#4a5e52", "uso": "Apoyo"},
        ],
        "tipografias": [
            {"nombre": "Fraunces", "uso": "Titulares"},
            {"nombre": "Inter", "uso": "Texto"},
        ],
        "personajes": [
            {
                "nombre": "Grano",
                "descripcion": "Una taza despierta que explica cada café.",
                "reglas": ["Nunca habla de prisas", "Siempre lleva su vapor"],
                "poses": [{"nombre": "Saluda", "medio": "mascota.png"}],
            }
        ],
        "voz": {
            "si": ["Cercano y concreto", "El precio, a la vista", "De tú"],
            "no": ["Palabras de catador", "Promesas que no se ven"],
        },
    }
    piezas = [
        {"id": f"MV-{i}", "titulo": t, "poster": m} for i, (_, t, _, m) in enumerate(textos) if m
    ]
    pubs = [
        {
            "id": f"p{i}",
            "pieza": f"MV-{i}" if m else "",
            "red": "x",
            "titulo": t,
            "fecha": dia(n),
            "hora": f"{10 + i}:00",
            "estado": e,
            "texto": f"{t}. Pásate por la barra y pruébalo.",
        }
        for i, (n, t, e, m) in enumerate(textos)
    ]
    entrega = {"para": "cafe-norte", "marca": marca, "piezas": piezas, "publicaciones": pubs}
    caja.entregar("lanza-tu-marca", json.dumps(entrega).encode())


def _arbol(store: Store) -> None:
    """Destino, semana y un propuesto, sobre el del mes que ya hay; el día queda por poner."""
    metas = {
        "g0": ("destino", "Ser el café de referencia del barrio", "activo", "2031-12-31"),
        "g2": ("semana", "Cerrar la licencia de obra", "activo", "2030-06-07"),
        "g3": ("mes", "Llegar a 40 desayunos al día", "propuesto", "2030-07-31"),
        "g4": ("semana", "Abrir también los domingos", "propuesto", "2030-06-14"),
    }
    for gid, (hz, titulo, estado, due) in metas.items():
        data = {"scope": "cafe", "type": "goal", "horizon": hz, "title": titulo, "status": estado}
        padre = {"g2": "g1", "g3": "g0"}.get(gid)
        mas = {"parent": padre} if padre else {}
        store.set("goals", gid, {**data, **mas, "due": due, "order": 2}, None)
    store.update("goals", "g1", {"parent": "g0", "order": 1}, 1)
    for i, (titulo, estado) in enumerate(
        (("Juntar el proyecto técnico", "done"), ("Pagar la tasa", "frontier"))
    ):
        tarea = {"title": titulo, "scope": "cafe", "status": estado, "goal": "g2"}
        store.set("tasks", f"CAF-{i + 20}", tarea, None)
    for texto, proyecto in (
        ("Siempre enseña el precio en los carteles", "cafe"),
        ("Nunca publiques en domingo", "cafe"),
        ("Las propuestas, con dos opciones", "cafe"),
        ("Nunca uses palabras en inglés si hay una en español", None),
    ):
        aprendizajes.apuntar(store, texto, proyecto)


def _datos(tmp_path: Path, store: Store, cfg: Config) -> None:
    """«Café Norte» tiene de todo; «Huerta Viva», nada. Todo inventado."""
    objetivos_cambiar.cambiar(
        store,
        "g1",
        {"scope": "cafe", "title": "Abrir el segundo local en junio", "due": "2030-06-30"},
        by="yo",
        motivo="prueba",
        origen="persona",
        ahora=datetime.now(UTC) - timedelta(days=30),
        if_version=None,
    )
    almacen = Visuales(cfg.visuales, [tmp_path])
    vistas = []
    for i, titulo in enumerate(("Cartel de apertura", "Carta de invierno", "Vídeo del tostado")):
        png(tmp_path / f"{i}.png", i + 1)
        meta = almacen.guardar_fichero(tmp_path / f"{i}.png", titulo, "", de_confianza=True)
        vistas.append(meta["id"])
    tareas: list[tuple[str, str, dict[str, Any]]] = [
        ("Buscar local en el barrio", "done", {"doneAt": _iso(1)}),
        ("Diseñar el cartel", "done", {"doneAt": _iso(2), "deliverable": {"visuales": vistas}}),
        ("Pedir licencia de obra", "frontier", {}),
        ("Calcular el coste de la reforma", "frontier", {"area": "finanzas"}),
        ("Comparar dos préstamos", "done", {"doneAt": _iso(3), "area": "finanzas"}),
        ("Escribir la carta", "running", {"lane": {"beatAt": _iso(0)}}),
    ]
    for i, (titulo, estado, mas) in enumerate(tareas):
        t = {"title": titulo, "scope": "cafe", "status": estado, "goal": "g1", **mas}
        store.set("tasks", f"CAF-{i + 1}", t, None)
    identidad = {
        "colores": ["#3b2a20", "#f4efe6", "#c8643c"],
        "texto": "Cercana y sin rodeos. Hablamos como en la barra.",
        "logo": {"v": "1"},
    }
    store.set("scopes", "cafe", {"name": "Café Norte", "identidad": identidad}, None)
    store.set("scopes", "huerta", {"name": "Huerta Viva"}, None)
    _arbol(store)
    _marca(tmp_path, cfg)
    # Tokens: una conversación inventada en la carpeta de Claude de las pruebas (nunca la real).
    carpeta = coste.PROYECTOS_CLAUDE / codificar(cfg.scopes["cafe"].repo)
    carpeta.mkdir(parents=True, exist_ok=True)
    lineas = []
    for n, dias in enumerate((0.01, 8)):
        uso = {"input_tokens": 180_000 * (n + 1), "output_tokens": 42_000}
        mensaje = {"id": f"msg-{n}", "model": "claude-sonnet-5", "usage": uso}
        lineas.append(
            json.dumps({"type": "assistant", "timestamp": _iso(dias), "message": mensaje})
        )
    (carpeta / "prueba-puertas.jsonl").write_text("\n".join(lineas) + "\n", "utf-8")


def test_las_vistas_de_un_proyecto(tmp_path: Path) -> None:
    """Si falla, una pantalla desborda, no se vuelve, o sale una cifra que la app no tiene."""
    store = Store(tmp_path / "t.db")
    base = config(tmp_path).model_dump(exclude_unset=True)
    base.pop("scopes", None)
    for sid in ("cafe", "huerta"):
        (tmp_path / sid).mkdir()
    base["proyectos"] = {
        "cafe": {"repo": str(tmp_path / "cafe"), "name": "Café Norte"},
        "huerta": {"repo": str(tmp_path / "huerta"), "name": "Huerta Viva"},
    }
    cfg = Config.model_validate(base)
    _datos(tmp_path, store, cfg)
    registro = Registro(
        [mazo_ext.extension(cfg), objetivos_ext.extension(cfg), plugins_ext.extension(cfg)]
    )
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res = guion("puertas_navegador.js", url, carpeta_capturas(tmp_path), timeout=200)

    assert res["errores"] == [] and res["desbordan"] == []
    assert res["foco"] == "puerta:aprendizajes"
    assert res["publicacionAtras"] == [True] * 4  # atrás y volver: al calendario
    assert [n.rstrip("\u203a") for n in res["puertas"]] == [
        "Objetivos",
        "Marca",
        "Contenido",
        "Trabajo",
        "Finanzas",
        "Aprendizajes",
    ]
    assert "Huerta Viva" in res["pedido"]
    textos = res["textos"]
    assert "#3B2A20" in textos["lleno-marca"] and "Grano" in textos["lleno-marca"]
    assert "Propuesto" in textos["lleno-objetivos"]
    assert "Poner objetivo" in textos["lleno-objetivos"]
    assert res["descartar"] == ["propuesto", "propuesto", "abandonado"]  # un toque no basta
    assert res["aceptado"] == ["activo", "activo"]  # en los dos anchos, sin salir de la vista
    assert res["nuevo"] == "Llamar al gestor" and res["cambiado"] == "Cerrar la licencia ya"
    assert res["aprendizaje"] == ["pausado", "activo"]
    assert "Tres cafés para empezar el año" in res["publicacion"]
    assert not any(red in "".join(textos.values()) for red in ("LinkedIn", "Instagram"))
    assert "Comparar dos préstamos" in textos["lleno-finanzas"]
    assert "Cartel de apertura" in textos["lleno-contenido"]
    assert "Nunca publiques en domingo" in textos["lleno-aprendizajes"]
    assert "Tokens esta semana".lower() in textos["lleno-trabajo"].lower()
    for puerta in ("objetivos", "marca", "finanzas", "contenido", "trabajo"):
        if puerta == "objetivos":
            assert "Ponle un objetivo" in textos[f"vacio-{puerta}"]
            continue
        assert "Pedírselo a Claude" in textos[f"vacio-{puerta}"]
    # Sin nada suyo, valen los generales
    assert "Para todos tus proyectos" in textos["vacio-aprendizajes"]
    assert "€" not in "".join(textos.values())
