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


SIN_SESION = """#!/bin/sh
if [ "$2" = status ]; then echo '{"loggedIn": false}'; exit 0; fi
read -r codigo
echo "$codigo" > "$HOME/codigo"
"""


def _con_ventana(
    tmp_path: Path, install: str, cuenta: str = "", bandeja: str = ""
) -> subprocess.CompletedProcess[str]:
    casa, bin_ = tmp_path / "casa", tmp_path / "bin"
    _ejecutable(bin_ / "claude", SIN_SESION)
    _ejecutable(bin_ / "uv", "#!/bin/sh\n")
    _ejecutable(tmp_path / "share/install.sh", install)
    casa.mkdir()
    _ejecutable(bin_ / "curl", CURL_APP)
    _ejecutable(bin_ / "sleep", "#!/bin/sh\n")
    if bandeja:
        _ejecutable(bin_ / "bandeja", bandeja)
    return subprocess.run(
        ["sh", str(SETUP), str(tmp_path / "share")],
        env={"HOME": str(casa), "PATH": f"{bin_}:{os.defpath}", "SCROLLBUILDER_UI": "1"},
        input="go\ncodigo-de-ejemplo\n" + cuenta,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _marcas(salida: str) -> list[str]:
    return [linea for linea in salida.splitlines() if linea.startswith("@")]


def test_con_ventana_no_pregunta_nada_y_dice_por_donde_va(tmp_path: Path) -> None:
    r = _con_ventana(tmp_path, '#!/bin/sh\necho "$@" > "$HOME/opciones"\n')
    assert r.returncode == 0, r.stdout + r.stderr
    assert _marcas(r.stdout) == ["@step signin", "@step app", "@step account"]
    assert (tmp_path / "casa/codigo").read_text().strip() == "codigo-de-ejemplo"
    assert "--no-interactive" in (tmp_path / "casa/opciones").read_text()


# `init` crea la cuenta y apunta con qué; `vincular` sale como diga $HOME/google.
BANDEJA_FALSA = """#!/bin/sh
if [ "$1" = vincular ]; then
  echo "@url https://cuentas.ejemplo.com/entrar"
  [ -f "$HOME/../google" ]
  exit
fi
echo "$@" > "$HOME/init"
cat > "$HOME/clave"
mkdir -p "$HOME/.config/bandeja" && : > "$HOME/.config/bandeja/auth.json"
[ -f "$HOME/.config/bandeja/config.toml" ] || echo 'port = 8791' > "$HOME/.config/bandeja/config.toml"
[ -f "$HOME/../no-arranca" ] || : > "$HOME/viva"
"""
# La app contesta (en el 8791) solo si `init` la ha dejado en marcha.
CURL_APP = """#!/bin/sh
for u in "$@"; do :; done
[ -f "$HOME/viva" ] && [ "$u" = http://127.0.0.1:8791/api/salud ] && echo '{"bandeja":true}'
"""


def test_con_ventana_la_cuenta_con_usuario_va_por_la_entrada(tmp_path: Path) -> None:
    cuenta = "password\nana\n contraseña con espacios \\n\n"
    r = _con_ventana(tmp_path, "#!/bin/sh\n", cuenta, BANDEJA_FALSA)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _marcas(r.stdout)[-2:] == ["@step account", "@done http://127.0.0.1:8791"]
    assert "--usuario ana" in (tmp_path / "casa/init").read_text()
    assert "espacios" not in (tmp_path / "casa/init").read_text() + r.stdout
    assert (tmp_path / "casa/clave").read_text() == " contraseña con espacios \\n\n"


def test_con_ventana_si_google_falla_no_crea_nada_y_vuelve_a_preguntar(tmp_path: Path) -> None:
    r = _con_ventana(tmp_path, "#!/bin/sh\n", "google\n", BANDEJA_FALSA)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _marcas(r.stdout)[-3:] == [
        "@url https://cuentas.ejemplo.com/entrar",
        "@google-failed",
        "@step account",
    ]
    assert not (tmp_path / "casa/init").exists()


def test_con_ventana_con_google_la_contrasena_es_al_azar(tmp_path: Path) -> None:
    (tmp_path / "google").touch()
    r = _con_ventana(tmp_path, "#!/bin/sh\n", "google\n", BANDEJA_FALSA)
    assert _marcas(r.stdout)[-1] == "@done http://127.0.0.1:8791", r.stdout + r.stderr
    assert len((tmp_path / "casa/clave").read_text().strip()) >= 40


def test_con_ventana_no_dice_listo_si_la_app_no_responde(tmp_path: Path) -> None:
    (tmp_path / "no-arranca").touch()  # `init` acaba bien sin arrancar nada (sin systemd)
    r = _con_ventana(tmp_path, "#!/bin/sh\n", "password\nana\ncontraseña-larga\n", BANDEJA_FALSA)
    assert r.returncode == 1, r.stdout + r.stderr
    assert _marcas(r.stdout)[-1] == "@error Scroll Builder did not start."
    assert not any(m.startswith("@done") for m in _marcas(r.stdout))


def test_con_ventana_un_fallo_no_espera_a_una_tecla(tmp_path: Path) -> None:
    r = _con_ventana(tmp_path, "#!/bin/sh\nexit 1\n")
    assert r.returncode == 1
    assert _marcas(r.stdout)[-1] == "@error Scroll Builder did not install."
    assert "Press Enter" not in r.stdout
