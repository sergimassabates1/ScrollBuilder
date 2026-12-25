"""El índice de transcripts: sigue lo que crece y olvida lo viejo."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from bandeja.transcripts import Indice

AHORA = datetime(2026, 12, 2, 12, tzinfo=UTC)
_ids = iter(range(10**6))


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def _fila(ts: datetime, modelo: str, out: int, cr: int = 0, entry: str = "sdk-cli") -> str:
    return json.dumps(
        {
            "type": "assistant",
            "timestamp": _iso(ts),
            "entrypoint": entry,
            "message": {
                "id": f"m{next(_ids)}",
                "model": modelo,
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": out,
                    "cache_read_input_tokens": cr,
                    "cache_creation_input_tokens": 0,
                },
            },
        }
    )


def _escribir(
    raiz: Path, proyecto: str, sid: str, filas: list[str], sub: str | None = None
) -> None:
    carpeta = raiz / proyecto
    if sub:
        carpeta = carpeta / sid / "subagents"
        carpeta.mkdir(parents=True, exist_ok=True)
        (carpeta / f"{sub}.jsonl").write_text("\n".join(filas) + "\n")
    else:
        carpeta.mkdir(parents=True, exist_ok=True)
        (carpeta / f"{sid}.jsonl").write_text("\n".join(filas) + "\n")


def test_indice_sigue_los_ficheros_que_crecen(tmp_path: Path) -> None:
    raiz = tmp_path / "p"
    f = raiz / "-p" / "a.jsonl"
    _escribir(raiz, "-p", "a", [_fila(AHORA, "claude-opus-5-5", 1)])
    ind = Indice(raiz)
    desde = AHORA - timedelta(days=30)
    ind.refrescar(desde)
    assert len(ind.sesiones()["a"]) == 1
    repetido = _fila(AHORA, "claude-opus-5-5", 2)
    with f.open("a") as fh:
        fh.write(repetido + "\n" + repetido + "\n")  # streaming: el mismo id dos veces
        fh.write('{"type":"assistant","parcial')  # línea a medias: se lee la próxima vez
    ind.refrescar(desde)
    assert len(ind.sesiones()["a"]) == 2
    # un fichero que no se ha tocado desde `desde` no se abre
    ind2 = Indice(raiz)
    ind2.refrescar(datetime.now(UTC) + timedelta(days=1))
    assert ind2.sesiones() == {}


def test_indice_poda_lo_viejo_y_lo_borrado(tmp_path: Path) -> None:
    raiz = tmp_path / "p"
    _escribir(raiz, "-p", "viejo", [_fila(AHORA, "claude-opus-5-5", 1)])
    _escribir(raiz, "-p", "borrado", [_fila(AHORA, "claude-opus-5-5", 1)])
    _escribir(raiz, "-p", "nuevo", [_fila(AHORA, "claude-opus-5-5", 1)])
    ind = Indice(raiz)
    ind.refrescar(AHORA - timedelta(days=30))
    assert set(ind.sesiones()) == {"viejo", "borrado", "nuevo"}
    antiguo = datetime.now(UTC).timestamp() - 90 * 86400
    os.utime(raiz / "-p" / "viejo.jsonl", (antiguo, antiguo))
    (raiz / "-p" / "borrado.jsonl").unlink()
    ind.refrescar(AHORA - timedelta(days=30))
    assert set(ind.sesiones()) == {"nuevo"}
    assert ind.info("nuevo")[1] == "-p" and ind.info("viejo") == (None, "")
