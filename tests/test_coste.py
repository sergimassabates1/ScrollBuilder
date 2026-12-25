import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bandeja.cli import main
from bandeja.coste import find_transcripts, measure

ROOT = Path(__file__).parent / "fixtures" / "coste" / "projects"
T0 = datetime(2026, 11, 16, 10, 0, tzinfo=UTC)
T1 = datetime(2026, 11, 16, 11, 0, tzinfo=UTC)
T0S = "2026-11-16T10:00:00Z"
T1S = "2026-11-16T11:00:00Z"


def test_find_transcripts_main_and_subagents_only_jsonl():
    found = find_transcripts("s1", ROOT)
    assert sorted(p.name for p in found) == ["agent-x.jsonl", "s1.jsonl"]
    assert find_transcripts("nope", ROOT) == []


def test_dedupes_by_message_id():
    c = measure("s1", T0, T1, ROOT)
    assert c["byModel"]["claude-opus-5-5"]["output"] == 100


def test_copia_no_cuenta_los_mensajes_de_su_base(tmp_path: Path):
    """El registro de un `--fork-session` repite los mensajes de la sesión base."""
    proj = tmp_path / "p"
    proj.mkdir()

    def msg(mid: str) -> str:
        fila = {"id": mid, "model": "m", "usage": {"cache_creation_input_tokens": 100}}
        return json.dumps({"type": "assistant", "timestamp": T0S, "message": fila}) + "\n"

    (proj / "base.jsonl").write_text(msg("a"))
    origen = {"type": "derived-from", "sessions": [{"id": "base", "via": "fork"}]}
    (proj / "copia.jsonl").write_text(json.dumps(origen) + "\n" + msg("a") + msg("b"))
    assert measure("copia", T0, T1, tmp_path)["total"]["cacheWrite"] == 100


def test_includes_subagents():
    assert measure("s1", T0, T1, ROOT)["byModel"]["claude-sonnet-5-5"] == {
        "input": 0,
        "output": 40,
        "cacheRead": 500,
        "cacheWrite": 0,
    }


def test_window_excludes_outside():
    c = measure("s1", T0, T1, ROOT)
    assert c["total"]["output"] == 140
    assert c["total"]["cacheRead"] == 1500
    assert c["wallSeconds"] == 3600
    assert c["naturaleza"] == "medido"
    assert c["sessions"] == [
        {"id": "s1", "from": T0S, "to": T1S, "source": "transcript", "shared": False}
    ]


def test_ignores_non_assistant_and_bad_lines():
    measure("s1", T0, T1, ROOT)  # no lanza excepción


def test_missing_session_is_supuesto():
    c = measure("nope", T0, T1, ROOT)
    assert c["naturaleza"] == "supuesto" and c["byModel"] == {}
    assert c["reason"] == "sin registro de la sesión"


def test_empty_window_is_supuesto():
    c = measure("s1", T1, T1 + timedelta(hours=1), ROOT)
    assert c["naturaleza"] == "supuesto"
    assert c["byModel"] == {}
    assert c["reason"] == "sin mensajes en la ventana"


def test_shared_split():
    c = measure("s1", T0, T1, ROOT, share=2)
    assert c["byModel"]["claude-opus-5-5"]["output"] == 50
    assert c["sessions"][0]["shared"] is True


def test_cli_prints_json(capsys):
    args = ["coste", "s1", "--desde", T0S, "--hasta", T1S, "--projects", str(ROOT)]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["naturaleza"] == "medido"


def test_cli_hasta_defaults_to_now(capsys):
    before = datetime.now(UTC)
    args = ["coste", "s1", "--desde", T0S, "--projects", str(ROOT)]
    assert main(args) == 0
    sess = json.loads(capsys.readouterr().out)["sessions"][0]
    to = datetime.fromisoformat(sess["to"])
    assert sess["to"].endswith("Z")
    assert before.replace(microsecond=0) <= to <= datetime.now(UTC)


def test_ignores_synthetic_model(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    rows = [
        {
            "type": "assistant",
            "timestamp": "2026-11-16T10:10:00.000Z",
            "message": {
                "id": "m1",
                "model": "<synthetic>",
                "usage": {"input_tokens": 0, "output_tokens": 0},
            },
        },
        {
            "type": "assistant",
            "timestamp": "2026-11-16T10:11:00.000Z",
            "message": {
                "id": "m2",
                "model": "claude-sonnet-5-5",
                "usage": {"input_tokens": 1, "output_tokens": 7},
            },
        },
    ]
    (proj / "s9.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    c = measure("s9", T0, T1, tmp_path)
    assert list(c["byModel"]) == ["claude-sonnet-5-5"]
    assert c["total"]["output"] == 7


@pytest.mark.parametrize(
    "extra",
    [
        ["--desde", "ayer", "--hasta", T1S],
        ["--desde", T0S, "--hasta", "mañana"],
        ["--desde", T1S, "--hasta", T0S],
        ["--desde", T0S, "--hasta", T1S, "--compartir", "0"],
        ["--desde", T0S, "--hasta", T1S, "--compartir", "-2"],
    ],
)
def test_cli_bad_input_exits_1_without_traceback(extra, capsys):
    assert main(["coste", "s1", *extra, "--projects", str(ROOT)]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("error: ")
    assert "Traceback" not in captured.err
    assert captured.out == ""
