"""Una pregunta por publicación: las de una misma consulta salen sueltas y se envían juntas con la
última; las imágenes de una pregunta son un carrusel que se arrastra con el ratón.
Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import aprendizajes, parciales, valoraciones
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


def test_tres_preguntas_son_tres_publicaciones_y_un_envio(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    portadas = [
        {"label": nombre, "description": "Una portada.", "imagen": letra * 32}
        for nombre, letra in (("Azul", "a"), ("Teja", "b"), ("Verde", "c"))
    ]
    dos = [{"label": "Uno"}, {"label": "Dos"}]
    preguntas = [
        {"question": "¿Qué portada usamos?", "header": "Portada", "options": portadas},
        {"question": "¿De qué color va el botón?", "header": "Color", "options": dos},
        {"question": "¿Qué tamaño de letra usamos?", "header": "Letra", "options": dos},
    ]
    otra = [{"question": "¿Y el pie de página?", "header": "Pie", "options": dos}]
    store.set("sessions", "s1", {"scope": "demo", "title": "Página", "createdAt": at}, None)
    pasos = [{"id": "t1", "pregunta": preguntas}, {"id": "t2", "pregunta": otra}]
    store.set("runs", "previo", {"session": "s1", "status": "done", "steps": pasos}, None)
    pendiente = {"run": "previo", "tool": "t2", "tambien": ["t1"], "at": at}
    store.update("sessions", "s1", {"preguntaPendiente": pendiente}, 1)

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("feed_una_pregunta_navegador.js", url, carpeta_capturas(tmp_path))

    assert res["errores"] == []
    textos = [q["question"] for q in (*preguntas, *otra)]
    assert sorted(res["titulos"]) == sorted(textos)
    assert res["arrastre"] == [1, True]
    assert res["poco"] == [1, True]
    assert res["vuelve"] == [0, True]
    assert res["abreAlArrastrar"] == 0
    assert res["flecha"] == 1
    assert res["abreAlPulsar"] is True
    a_la_vista, escondido, al_pasar = res["nombre"]
    assert a_la_vista == ["2 de 3", "B · Teja", "1", True]
    assert escondido[2] == "0"
    assert al_pasar == ["3 de 3", "C · Verde", "1", True]
    assert res["nombreLargo"] == ["1", True, [36, True]]
    assert "faltan 2" in res["aviso"]
    assert sorted(res["enMovil"]) == sorted(textos[1:])
    assert res["foco"] == [True, True]
    assert res["regla"] == 200
    (aprendido,) = aprendizajes.listar(store)
    assert "color va el botón" in aprendido["data"]["texto"]
    # guardar, deshacer, guardar, la regla y, con la última, un solo mensaje con las tres
    assert [ruta for ruta, _ in res["envios"]] == ["parcial"] * 4 + ["mensajes"]
    mensaje = res["envios"][-1][1]
    assert mensaje["respondeA"] == "t1"
    elegidas = [r["elegidas"] for r in mensaje["respuestas"]]
    assert elegidas == [["Azul"], ["Que decida el equipo"], ["Uno"]]
    assert res["envio"] == 200
    assert parciales.leer(store, "t2") == {}


def test_contestar_desde_dos_dispositivos_y_los_avisos_entre_preguntas(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    dos = [{"label": "Uno"}, {"label": "Dos"}]
    colores = [
        {"question": "¿Qué color?", "header": "Color", "options": dos},
        {"question": "¿Qué letra?", "header": "Letra", "options": dos},
    ]
    aviso = {"question": "La copia ya está hecha", "header": "Copia", "informativo": True}
    otro = {"question": "El aviso legal ya está puesto", "header": "Legal", "informativo": True}
    mezcla = [aviso, otro, {"question": "¿Seguimos?", "header": "Seguir", "options": dos}]
    for s, preguntas in (("s1", colores), ("s2", mezcla)):
        tool = f"t{s[1]}"
        store.set("sessions", s, {"scope": "demo", "title": "Página", "createdAt": at}, None)
        paso = {"id": tool, "pregunta": preguntas}
        store.set("runs", f"p{s}", {"session": s, "status": "done", "steps": [paso]}, None)
        pendiente = {"run": f"p{s}", "tool": tool, "at": at}
        store.update("sessions", s, {"preguntaPendiente": pendiente}, 1)

    registro = Registro([extension(config(tmp_path))])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro) as url:
        res = guion("feed_dos_dispositivos_navegador.js", url, tmp_path)

    assert res["errores"] == []
    # el ordenador no sabía que la otra ya estaba contestada en el móvil: aun así sale el mensaje
    assert [ruta for ruta, _, _ in res["dos"]] == ["parcial", "parcial", "mensajes"]
    assert [r["elegidas"] for r in res["dos"][-1][2]["respuestas"]] == [["Uno"], ["Dos"]]
    # un aviso con 👍 guarda la nota; apartado desde el menú, cuenta como leído
    assert [e[1] for e in (*res["dos"], *res["avisos"])] == [200] * (3 + len(res["avisos"]))
    assert res["avisos"][-1][0] == "mensajes"
    respuestas = res["avisos"][-1][2]["respuestas"]
    assert [r["elegidas"] for r in respuestas] == [["Visto"], ["Visto"], ["Uno"]]
    (nota,) = valoraciones.recientes(store)
    assert (nota["que"]["id"], nota["voto"]) == ("c:t2~0", "like")
