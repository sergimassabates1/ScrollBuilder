"""Lo que pide el paso «Conecta GitHub»: qué falta y con qué orden se arregla."""

from collections.abc import Sequence

import pytest

from bandeja import github_estado

SECRETO = "ghp_secreto-de-prueba"


def _equipo(monkeypatch: pytest.MonkeyPatch, **que: tuple[int, str]) -> None:
    def falso(argv: Sequence[str], entrada: str = "") -> tuple[int, str]:
        orden = " ".join(argv)
        for clave, marca in (
            ("git", "git --version"),
            ("xcode", "xcode-select"),
            ("version", "gh --version"),
            ("cuenta", "gh api user"),
            ("protocolo", "git_protocol"),
            ("credencial", "credential fill"),
            ("nombre", "user.name"),
            ("correo", "user.email"),
        ):
            if marca in orden:
                return que.get(clave, (1, ""))
        raise AssertionError(orden)

    monkeypatch.setattr(github_estado, "ejecutar", falso)


BIEN = {
    "git": (0, "git version 2"),
    "xcode": (0, "/Library"),
    "version": (0, "gh version 2"),
    "cuenta": (0, "ana"),
    "credencial": (0, f"username=ana\npassword={SECRETO}"),
    "nombre": (0, "Ana"),
    "correo": (0, "ana@ejemplo.test"),
}


def test_todo_listo_sin_devolver_la_credencial(monkeypatch: pytest.MonkeyPatch) -> None:
    _equipo(monkeypatch, **BIEN)
    res = github_estado.comprobar()
    assert res["listo"] and [p["ordenes"] for p in res["pasos"]] == [[], [], [], [], []]
    assert SECRETO not in str(res)


def test_por_ssh_no_hace_falta_credencial(monkeypatch: pytest.MonkeyPatch) -> None:
    _equipo(monkeypatch, **{**BIEN, "credencial": (128, ""), "protocolo": (0, "ssh")})
    assert github_estado.comprobar()["listo"]


@pytest.mark.parametrize(
    ("roto", "paso"),
    [("cuenta", "sesion"), ("credencial", "subir"), ("nombre", "firma"), ("correo", "firma")],
)
def test_dice_que_falta(monkeypatch: pytest.MonkeyPatch, roto: str, paso: str) -> None:
    _equipo(monkeypatch, **{**BIEN, roto: (1, "")})
    res = github_estado.comprobar()
    assert not res["listo"]
    assert [p["id"] for p in res["pasos"] if not p["ok"]] == [paso]


def test_sin_gh(monkeypatch: pytest.MonkeyPatch) -> None:
    _equipo(monkeypatch, **{**BIEN, "version": (127, ""), "cuenta": (127, "")})
    pasos = {p["id"]: p["ok"] for p in github_estado.comprobar()["pasos"]}
    assert pasos["gh"] is False and pasos["sesion"] is False


@pytest.mark.parametrize(
    ("respuesta", "ofrece_entrar"),
    [((4, "gh auth login"), True), ((1, "HTTP 401"), True), ((1, "dial tcp: no route"), False)],
)
def test_sin_red_no_manda_iniciar_sesion(
    monkeypatch: pytest.MonkeyPatch, respuesta: tuple[int, str], ofrece_entrar: bool
) -> None:
    _equipo(monkeypatch, **{**BIEN, "cuenta": respuesta})
    sesion = next(p for p in github_estado.comprobar()["pasos"] if p["id"] == "sesion")
    assert not sesion["ok"] and bool(sesion["ordenes"]) is ofrece_entrar


def test_sin_git_no_ofrece_ordenes_de_git(monkeypatch: pytest.MonkeyPatch) -> None:
    _equipo(monkeypatch, **{**BIEN, "git": (127, "")})
    pasos = {p["id"]: p["ok"] for p in github_estado.comprobar()["pasos"]}
    assert not pasos["git"] and not pasos["subir"] and not pasos["firma"]


def test_el_plazo_agotado_corta_el_comando(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()  # el `ejecutar` de verdad, no el que aísla los tests
    monkeypatch.setattr(github_estado, "PLAZO_S", 0.2)
    assert github_estado.ejecutar(["sh", "-c", "sleep 30 & wait"]) == (124, "")
