import subprocess
from pathlib import Path

import pytest

from bandeja import respaldo
from bandeja.respaldo import respaldar
from bandeja.store import Store


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "datos"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    (r / "README.md").write_text("x")
    _git(r, "add", ".")
    _git(r, "commit", "-qm", "init")
    return r


def test_respaldo_commitea(tmp_path: Path, repo: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    sha = respaldar(store, repo, push=False)
    assert sha is not None
    assert (repo / "tablero" / "docs" / "tasks" / "A.json").is_file()
    assert _git(repo, "log", "-1", "--format=%s").startswith("tablero: respaldo ")
    assert _git(repo, "status", "--porcelain") == ""


def test_respaldo_sin_cambios_none(tmp_path: Path, repo: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    respaldar(store, repo, push=False)
    assert respaldar(store, repo, push=False) is None


def test_respaldo_no_mete_otros_ficheros(tmp_path: Path, repo: Path) -> None:
    (repo / "suelto.txt").write_text("no es mío")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    respaldar(store, repo, push=False)
    assert "suelto.txt" in _git(repo, "status", "--porcelain")


def test_push_fallido_lanza_y_el_siguiente_intento_sube_el_commit_pendiente(
    tmp_path: Path, repo: Path
) -> None:
    """Un respaldo que no llega a GitHub no cuenta como hecho (el planificador avisa a la segunda);
    el commit local queda y el siguiente intento lo sube aunque no haya cambios nuevos."""
    remoto = tmp_path / "remoto.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remoto)], check=True)
    _git(repo, "remote", "add", "origin", str(remoto))
    _git(repo, "push", "-q", "-u", "origin", "main")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    remoto.rename(tmp_path / "remoto-roto.git")  # el remoto «desaparece»
    with pytest.raises(RuntimeError, match="push"):
        respaldar(store, repo, push=True)
    assert _git(repo, "rev-list", "--count", "@{u}..HEAD") == "1"  # el commit local queda
    (tmp_path / "remoto-roto.git").rename(remoto)
    assert respaldar(store, repo, push=True) is None  # sin cambios nuevos, pero sube lo pendiente
    assert _git(repo, "rev-list", "--count", "@{u}..HEAD") == "0"


def test_respaldo_con_la_marca_antigua_sb_volcado_funciona(tmp_path: Path, repo: Path) -> None:
    """La carpeta real (`tablero/docs`) tiene `.sb-volcado`; antes el respaldo fallaba cada hora."""
    docs = repo / "tablero" / "docs"
    docs.mkdir(parents=True)
    (docs / ".sb-volcado").write_text("marca vieja\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "carpeta con marca antigua")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    assert respaldar(store, repo, push=False) is not None
    assert (docs / "tasks" / "A.json").is_file()


def test_commit_fallido_lanza_en_vez_de_darse_por_bueno(tmp_path: Path, repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    with pytest.raises(RuntimeError, match="commit"):
        respaldar(store, repo, push=False)


@pytest.fixture
def otro(tmp_path: Path, repo: Path) -> Path:
    """Otra copia del mismo remoto: hace de PR fusionado en GitHub."""
    remoto = tmp_path / "remoto.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remoto)], check=True)
    _git(repo, "remote", "add", "origin", str(remoto))
    _git(repo, "push", "-q", "-u", "origin", "main")
    _git(tmp_path, "clone", "-q", str(remoto), "otro")
    o = tmp_path / "otro"
    _git(o, "config", "user.email", "o@o")
    _git(o, "config", "user.name", "o")
    return o


def _publicar(otro: Path, fichero: str, texto: str) -> None:
    (otro / fichero).write_text(texto)
    _git(otro, "add", ".")
    _git(otro, "commit", "-qm", "desde GitHub")
    _git(otro, "push", "-q")


def test_si_el_remoto_avanzo_une_y_sube_sin_tocar_lo_que_esta_a_medias(
    tmp_path: Path, repo: Path, otro: Path
) -> None:
    """Si no uniera, el primer PR fusionado en GitHub pararía todos los respaldos siguientes."""
    _publicar(otro, "nuevo.md", "del PR")
    (repo / "README.md").write_text("a medias")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    assert respaldar(store, repo) is not None
    assert _git(repo, "rev-list", "--count", "--left-right", "@{u}...HEAD") == "0\t0"
    assert (repo / "nuevo.md").read_text() == "del PR"
    assert (repo / "README.md").read_text() == "a medias"


def test_con_un_choque_lanza_con_el_fichero_y_no_toca_nada(
    tmp_path: Path, repo: Path, otro: Path
) -> None:
    """Si uniera a medias, dejaría marcas de conflicto en ficheros que producción está leyendo."""
    _publicar(otro, "README.md", "del PR")
    (repo / "README.md").write_text("local")
    _git(repo, "commit", "-qam", "local")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    with pytest.raises(RuntimeError, match=r"README\.md"):
        respaldar(store, repo)
    assert (repo / "README.md").read_text() == "local"
    assert _git(repo, "status", "--porcelain") == ""


def test_no_toca_una_union_que_otro_tiene_a_medias(tmp_path: Path, repo: Path, otro: Path) -> None:
    """Si la abortara, borraría lo que una persona está resolviendo a mano."""
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    respaldar(store, repo, push=False)
    _git(repo, "checkout", "-qb", "rama", "HEAD~1")
    (repo / "README.md").write_text("rama")
    _git(repo, "commit", "-qam", "rama")
    _git(repo, "checkout", "-q", "main")
    _git(repo, "merge", "-q", "--no-commit", "--no-ff", "rama")
    (repo / "README.md").write_text("resuelto a mano")
    _publicar(otro, "nuevo.md", "del PR")
    with pytest.raises(RuntimeError, match="a medias"):
        respaldar(store, repo)
    assert (repo / "README.md").read_text() == "resuelto a mano"
    assert (repo / ".git" / "MERGE_HEAD").exists()


@pytest.mark.parametrize("ya_traido", [False, True])
def test_no_resucita_lo_que_se_borro_de_la_historia_del_remoto(
    tmp_path: Path, repo: Path, otro: Path, ya_traido: bool
) -> None:
    """Si uniera, volvería a publicar un secreto que alguien quitó de GitHub reescribiéndola."""
    (repo / "secreto.txt").write_text("clave")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "con secreto")
    _git(repo, "push", "-q")
    (otro / "limpio.md").write_text("x")
    _git(otro, "add", ".")
    _git(otro, "commit", "-qm", "sin secreto")
    _git(otro, "push", "-qf")
    if ya_traido:  # otro proceso hizo `fetch` antes que el respaldo
        _git(repo, "fetch", "-q")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    for _ in range(2):  # tampoco en el reintento
        with pytest.raises(RuntimeError, match="reescribió"):
            respaldar(store, repo)
    _git(otro, "pull", "-q")
    assert not (otro / "secreto.txt").exists()


def test_con_un_git_antiguo_lanza_sin_escribir_marcas_de_conflicto(
    tmp_path: Path, repo: Path, otro: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si uniera a ciegas cuando `merge-tree` no existe, un choque ensuciaría el árbol en uso."""
    real = respaldo._git

    def antiguo(r: Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
        if args[0] == "merge-tree":
            return subprocess.CompletedProcess(args, 129, "", "usage: git merge-tree")
        return real(r, *args, timeout=timeout)

    monkeypatch.setattr(respaldo, "_git", antiguo)
    _publicar(otro, "nuevo.md", "del PR")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    with pytest.raises(RuntimeError, match=r"2\.38"):
        respaldar(store, repo)
    assert not (repo / "nuevo.md").exists()


def test_no_pisa_un_fichero_a_medias_que_tambien_cambio_en_el_remoto(
    tmp_path: Path, repo: Path, otro: Path
) -> None:
    """Con `merge.autoStash` en la configuración del usuario, git dejaría marcas de conflicto."""
    _git(repo, "config", "merge.autoStash", "true")
    _publicar(otro, "README.md", "del PR")
    (repo / "README.md").write_text("a medias")
    store = Store(tmp_path / "t.db")
    store.set("tasks", "A", {"a": 1}, None)
    with pytest.raises(RuntimeError, match="no pude unir"):
        respaldar(store, repo)
    assert (repo / "README.md").read_text() == "a medias"
