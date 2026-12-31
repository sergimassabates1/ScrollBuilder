"""Las ventanas del instalador (Windows y Mac) comparten textos, colores y protocolo con `setup.sh`.
Las ventanas en sí solo se pueden probar en un Windows o un Mac."""

import json
import re
from pathlib import Path

RAIZ = Path(__file__).parent.parent
TEXTOS = json.loads((RAIZ / "installers/ui/textos.json").read_text(encoding="utf-8"))
SETUP = (RAIZ / "installers/setup.sh").read_text(encoding="utf-8")
PS1 = (RAIZ / "installers/windows/setup.ps1").read_text(encoding="utf-8")
MAC = (RAIZ / "installers/mac/window.js").read_text(encoding="utf-8")
RESPONSABLE = "telemetria_responsable.json"


def test_cada_texto_esta_en_los_dos_idiomas() -> None:
    for nombre, estado in TEXTOS["states"].items():
        for pieza in ("title", "text", "button", "link", "link2"):
            if pieza in estado:
                assert estado[pieza]["es"] and estado[pieza]["en"], (nombre, pieza)
    for grupo in ("words", "reasons"):
        assert all(v["es"] and v["en"] for v in TEXTOS[grupo].values())


def test_cada_error_de_setup_tiene_su_motivo_en_llano() -> None:
    errores = re.findall(r'stop "([^"]+)"', SETUP)
    assert errores and set(errores) <= set(TEXTOS["reasons"])


def test_las_ventanas_solo_piden_textos_que_existen() -> None:
    for codigo in (PS1, MAC):
        assert set(re.findall(r"(?:Show-State|show\() ?'(\w+)'", codigo)) <= set(TEXTOS["states"])
        assert set(re.findall(r"(?:Word |word\()'(\w+)'", codigo)) <= set(TEXTOS["words"])


def test_los_dos_idiomas_de_powershell_no_se_pisan() -> None:
    # PowerShell no distingue mayúsculas: `$s` dentro de una función taparía `$S`.
    nombres: dict[str, set[str]] = {}
    for n in re.findall(r"(?<!`)\$(\w+)", PS1):
        nombres.setdefault(n.lower(), set()).add(n)
    assert {k: v for k, v in nombres.items() if len(v) > 1} == {}
    assert PS1.isascii()  # Windows PowerShell 5.1 lee un fichero sin BOM en la página local


def test_al_terminar_se_abre_entrando_con_la_cuenta() -> None:
    # Con Google nadie conoce la contraseña: `#cuenta` es lo que hace que `cuenta.js` entre solo.
    assert 'Start-Process "$url/#cuenta"; $win.Close()' in PS1
    assert "openURL(S.app + '/#cuenta'); app.terminate(null)" in MAC


def test_abrir_usa_la_direccion_que_da_setup_y_no_un_puerto_fijo() -> None:
    assert 'echo "@done $(address)"' in SETUP
    for codigo in (PS1, MAC):
        assert r"@done (http:\/\/127\.0\.0\.1:\d+)" in codigo.replace("//", r"\/\/")
    assert "$script:url = $Matches[1]" in PS1 and "S.app = m[1]" in MAC
    # Al volver a abrirlo ya instalado (menú Inicio), Windows usa la misma dirección.
    assert "$url = [IO.File]::ReadAllText($urlFile).Trim()" in PS1
    cuenta = (RAIZ / "src/bandeja/web/cuenta.js").read_text(encoding="utf-8")
    assert 'location.hash === "#cuenta"' in cuenta


def test_la_ventana_tu_cuenta_dice_quien_responde_y_enlaza_la_privacidad() -> None:
    cuenta = TEXTOS["states"]["account"]
    for lang in ("es", "en"):
        assert "{who}" in cuenta["text"][lang]
    assert cuenta["link2"] == {"es": "Privacidad y tus derechos", "en": "Privacy and your rights"}
    # El enlace solo abre el navegador: no cambia de ventana ni manda nada a setup.sh.
    url = "https://app.scrollbuilder.dev/privacidad"
    assert f"'account' {{ Start-Process '{url}' }}" in PS1
    assert f"else if (S.state === 'account') openURL('{url}');" in MAC


def test_el_nombre_del_responsable_viaja_con_los_dos_instaladores() -> None:
    # El nombre solo está escrito en ese fichero: cada ventana lo lee y rellena `{who}`.
    assert json.loads((RAIZ / "src/bandeja" / RESPONSABLE).read_text(encoding="utf-8"))["nombre"]
    assert f"(Join-Path $here '{RESPONSABLE}')" in PS1 and ".Replace('{who}', $who)" in PS1
    assert f"read(res + '/{RESPONSABLE}')" in MAC and ".replace('{who}', who)" in MAC
    nsi = (RAIZ / "installers/windows/scrollbuilder.nsi").read_text(encoding="utf-8")
    assert f'File "${{ROOT}}/src/bandeja/{RESPONSABLE}"' in nsi
    mac = (RAIZ / "installers/mac/build.sh").read_text(encoding="utf-8")
    assert f'cp "$root/src/bandeja/{RESPONSABLE}" "$app/Resources/"' in mac
