"""`installers/setup.sh` (el instalador de Windows y Mac) sin red: curl, claude y uv son falsos."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SETUP = Path(__file__).resolve().parents[1] / "installers" / "setup.sh"
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="el caso es de Ubuntu en WSL")

BUENO = "#!/bin/sh\necho '{\"loggedIn\": true}'\n"
DE_WINDOWS = "#!/bin/sh\necho 'node: not found' >&2\nexit 127\n"
CURL = """#!/bin/sh
echo "curl $*" >> "$HOME/llamadas"
cat << 'X'
mkdir -p "$HOME/.local/bin"
cp "$HOME/claude-bueno" "$HOME/.local/bin/claude"
X
"""


def _ejecutable(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")
    ruta.chmod(0o755)


@pytest.mark.parametrize("ya_en_ubuntu", [False, True])
def test_no_usa_el_claude_de_windows(tmp_path: Path, ya_en_ubuntu: bool) -> None:
    casa, bin_, windows = tmp_path / "casa", tmp_path / "bin", tmp_path / "mnt/c/npm"
    _ejecutable(windows / "claude", DE_WINDOWS)
    _ejecutable(casa / "claude-bueno", BUENO)
    _ejecutable(bin_ / "curl", CURL)
    _ejecutable(bin_ / "uv", "#!/bin/sh\n")
    if ya_en_ubuntu:
        _ejecutable(casa / ".local/bin/claude", BUENO)
    _ejecutable(tmp_path / "share/install.sh", '#!/bin/sh\ncommand -v claude > "$HOME/usa"\n')
    r = subprocess.run(
        ["sh", str(SETUP), str(tmp_path / "share")],
        env={"HOME": str(casa), "PATH": f"{windows}:{bin_}:{os.defpath}"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert (casa / "usa").read_text().strip() == str(casa / ".local/bin/claude")
    assert (casa / "llamadas").exists() is not ya_en_ubuntu
