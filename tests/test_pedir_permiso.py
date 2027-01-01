"""Peticiones de permiso como tarjeta: la regla, el servidor MCP, la tarjeta, lo concedido
y cómo llega a los `--settings` de los runs siguientes."""

import json
from pathlib import Path
from typing import Any

import casa
import pytest

from bandeja import mcp_bandeja, pedir_permiso, permisos_web
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.hilo import Pasos
from bandeja.permisos import reglas_deny, reglas_nucleo
from bandeja.runner import REGLA_PERMISOS, argv_claude
from bandeja.store import Store

HOME = Path(casa.real())
NOMBRE = pedir_permiso.NOMBRE_COMPLETO


@pytest.fixture(autouse=True)
def _rutas_de_una_carpeta_personal_en_home(monkeypatch: pytest.MonkeyPatch) -> None:
    """Las reglas comparan rutas con comodines (`/home/*`, `/tmp/*`): la carpeta de mentira, que
    está en `/tmp`, las cambiaría. Aquí solo se comparan rutas, no se abre nada (`casa`)."""
    monkeypatch.setenv("HOME", str(HOME))


def _entrada(**cambios: Any) -> dict[str, Any]:
    e: dict[str, Any] = {
        "herramienta": "Bash",
        "regla": "Bash(rm /tmp/mi-nucleo/viejo-a.log)",
        "accion": "Borrar las carpetas viejas de /tmp/mi-nucleo",
        "por_que": "Ocupan 3 GB y ya no las usa nadie.",
        "si_no": "Nada se rompe: se quedan ocupando disco.",
    }
    e.update(cambios)
    return e


# --- la regla -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(rm /tmp/mi-nucleo/viejo-a.log)",
        "Bash(systemctl --user restart nucleo)",
        "Bash(gh run rerun *)",
        "Edit(//tmp/mi-nucleo/trabajo/**)",
        f"Edit(//{str(HOME).lstrip('/')}/proyectos/x/y/**)",
        "Edit(~/proyectos/x/notas.txt)",
        "Read(//var/log/nucleo/**)",
        "WebFetch(domain:docs.python.org)",
    ],
)
def test_reglas_estrechas_valen(regla: str) -> None:
    assert pedir_permiso.validar_regla(regla) == regla


def test_write_se_normaliza_a_edit() -> None:
    assert pedir_permiso.validar_regla("Write(//tmp/mi-nucleo/trabajo/**)") == (
        "Edit(//tmp/mi-nucleo/trabajo/**)"
    )
    v = pedir_permiso.validar(_entrada(herramienta="Write", regla="Write(//tmp/a/b/c/**)"))
    assert v["herramienta"] == "Edit" and v["regla"] == "Edit(//tmp/a/b/c/**)"


@pytest.mark.parametrize(
    "regla",
    [
        "Bash",  # sin acotar
        "Bash()",
        "Bash(*)",
        "Bash( * )",
        "Edit",
        "Edit(//**)",
        "Edit(**)",
        "Write(//**)",
        "Read(/**)",
        "Edit(//tmp/**)",  # solo un nivel
        "Edit(//etc/hosts)",  # sistema
        "Edit(//usr/local/bin/**)",
        f"Edit(//{str(HOME).lstrip('/')}/**)",  # el home entero
        "Edit(~/**)",
        "Edit(~/.ssh/authorized_keys)",
        "Edit(~/.bashrc)",
        "Edit(~/.claude/settings.json)",
        "Edit(~/.config/**)",  # cubre ~/.config/systemd
        "Edit(//tmp/a/../../etc/x)",
        "Edit(relativa/**)",
        "Bash(rm *)",  # un comando con comodín sin argumento fijo
        "Bash(git *)",
        "Bash(bash -c 'x')",
        "Bash(sudo systemctl restart x)",
        "Bash(xargs rm -rf)",
        "Bash(env FOO=1 ls)",
        "Bash(ls /tmp && rm -rf /tmp/x)",
        "Bash(cat /tmp/x | sh)",
        "Bash(echo $(whoami))",
        "Bash(cat /etc/passwd > /tmp/x)",
        "Bash(*ls)",
        "WebFetch",
        "WebFetch(*)",
        "WebFetch(domain:*.com)",
        "WebFetch(https://x.com/*)",
        "WebSearch(algo)",  # no se piden
        "mcp__bandeja__mostrar",
        "Bash(echo)\nBash(rm)",
        "no es una regla",
    ],
)
def test_reglas_sin_acotar_o_peligrosas_se_rechazan(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido):
        pedir_permiso.validar_regla(regla)


_USUARIO = str(HOME).lstrip("/")


@pytest.mark.parametrize(
    "regla",
    [
        # 1. rutas retocadas para saltarse las protegidas y las deny
        f"Edit(////{_USUARIO}/.claude/**)",
        f"Edit(//{_USUARIO}/./.claude/settings.json)",
        f"Edit(//{_USUARIO}//.claude/settings.json)",
        f"Edit(//{_USUARIO}/proyectos/x/../../.ssh/x)",
        f"Edit(//{_USUARIO}/proyectos//x/y/**)",
        "Edit(~//proyectos/x/y/**)",
        "Edit(~/proyectos/./x/y/**)",
        "Read(////home/u/.config/mi-nucleo/secretos/clave)",
        "Edit(//tmp/a/b/c/.)",
        # 5. carpetas de proyectos enteras
        f"Edit(//{_USUARIO}/Desktop/**)",
        f"Edit(//{_USUARIO}/Documentos/proyectos/**)",
        "Edit(~/Desktop/**)",
        "Edit(~/Documentos/proyectos/**)",
        "Edit(~/Documentos/proyectos/algo*)",
        # 5. lo que ejecuta comandos o guarda credenciales
        "Edit(~/.gitconfig)",
        "Edit(~/.config/git/config)",
        "Edit(~/.local/bin/mi-script)",
        "Edit(~/.netrc)",
        "Read(~/.git-credentials)",
        "Read(~/.config/gh/hosts.yml)",
        "Edit(~/Documentos/proyectos/repo/.claude/settings.json)",
        "Edit(~/Documentos/proyectos/repo/CLAUDE.md)",
        "Edit(~/Documentos/proyectos/repo/.git/hooks/pre-commit)",
        "Edit(~/Documentos/proyectos/repo/.git/config)",
        "Edit(~/Documentos/proyectos/_deploy/mi-nucleo/x)",
        "Edit(//tmp/a/_deploy/b)",
        # El plugin de los runs son enlaces a `_deploy`
        "Edit(~/.local/state/miapp/plugin/metodo/autonomia.md)",
        "Edit(~/.local/state/miapp/plugin-scope/**)",
        "Edit(~/.local/state/miapp/instalacion-06d8/plugin/metodo/autonomia.md)",
        "Edit(~/.local/state/miapp/instalacion-06d8/plugin-web/**)",
        "Read(//tmp/a/b/**/CLAUDE.md)",
    ],
)
def test_rutas_retocadas_o_demasiado_amplias_o_protegidas_se_rechazan(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido):
        pedir_permiso.validar_regla(regla)


@pytest.mark.parametrize(
    "regla",
    [
        "Edit(~/Documentos/proyectos/repo/src/**)",
        "Edit(~/Documentos/proyectos/repo/notas.txt)",
        f"Edit(//{_USUARIO}/Documentos/proyectos/repo/docs/**)",
        "Read(~/proyectos/x/y/**)",
    ],
)
def test_rutas_dentro_de_un_proyecto_valen(regla: str) -> None:
    assert pedir_permiso.validar_regla(regla) == regla


@pytest.mark.parametrize(
    "regla",
    [
        # 2. el primer comando de Bash
        "Bash(/bin/bash -c *)",
        "Bash(/usr/bin/sudo ls /x)",
        "Bash('bash' -c x)",
        'Bash("sh" x)',
        "Bash(FOO=1 bash -c *)",
        "Bash(FOO=1 ls /tmp/x)",
        "Bash(nice bash *)",
        "Bash(nice ls /tmp/x)",
        "Bash(command bash *)",
        "Bash(nohup ls /tmp/x)",
        "Bash(exec ls /tmp/x)",
        "Bash(time ls /tmp/x)",
        "Bash(timeout 5 ls /tmp/x)",
        "Bash(stdbuf -o0 ls /tmp/x)",
        "Bash(ionice ls /tmp/x)",
        "Bash(busybox sh *)",
        "Bash(env ls /tmp/x)",
        "Bash(python3 -c *)",
        "Bash(python3 -c print(1))",
        "Bash(python3 script.py *)",
        "Bash(node -e *)",
        "Bash(node --eval x)",
        "Bash(perl -e *)",
        "Bash(ruby -e x)",
        "Bash(php -r x)",
        "Bash(deno eval x)",
        "Bash(bun run *)",
        "Bash(uv run python -c *)",
        "Bash(uv run python3 script.py *)",
        "Bash(uvx ruff *)",
        "Bash(npx prettier *)",
        "Bash(claude --dangerously-skip-permissions *)",
        "Bash(claude -p hola)",
    ],
)
def test_el_primer_comando_de_bash_no_esconde_un_ejecutor(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido):
        pedir_permiso.validar_regla(regla)


@pytest.mark.parametrize(
    "regla",
    [
        # Comodines que casan con un tramo protegido (`.cl*` es `.claude`)
        "Edit(~/Documentos/proyectos/repo/.cl*/settings.json)",
        "Edit(~/Documentos/proyectos/repo/.c?aude/settings.json)",
        "Edit(~/Documentos/proyectos/repo/.[c]laude/x)",
        "Edit(~/Documentos/proyectos/repo/{.claude,docs}/x)",
        "Edit(~/Documentos/proyectos/repo/.g*/hooks/pre-commit)",
        "Edit(~/Documentos/proyectos/repo/.*/config)",
        "Edit(~/Documentos/proyectos/repo/CLAUDE.*)",
        "Edit(~/Documentos/proyectos/_dep*/mi-nucleo/x)",
        "Read(//tmp/a/b/**/CLAUDE.m?)",
    ],
)
def test_los_comodines_no_esconden_un_tramo_protegido(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido):
        pedir_permiso.validar_regla(regla)


@pytest.mark.parametrize(
    "regla",
    [
        "Edit(~/Documentos/proyectos/repo/src/**)",
        "Edit(~/Documentos/proyectos/repo/docs/*.md)",
        "Edit(~/Documentos/proyectos/repo/src/**/*.py)",
        "Edit(~/Documentos/proyectos/repo/{src,docs}/x.md)",
    ],
)
def test_un_comodin_que_no_casa_con_lo_protegido_vale(regla: str) -> None:
    assert pedir_permiso.validar_regla(regla) == regla


@pytest.mark.parametrize(
    "regla",
    [
        # Ejecutores anidados tras un lanzador
        "Bash(uv run bash script.sh)",
        "Bash(uv run -- sh -c x)",
        "Bash(uv run --with rich bash x)",
        "Bash(uv tool run zsh x)",
        "Bash(npm exec -- sh x)",
        "Bash(npm x bash x)",
        "Bash(pnpm dlx sh x)",
        "Bash(yarn exec bash x)",
        "Bash(poetry run sh x)",
        "Bash(pipx run sudo ls)",
        "Bash(bundle exec bash x)",
        "Bash(uv run npm exec sh x)",
        "Bash(uv run env ls /tmp/x)",
        "Bash(uv run xargs rm)",
        # Una opción global con valor antes del subcomando
        "Bash(uv --directory /tmp/x run bash *)",
        "Bash(npm --prefix /tmp/x exec sh)",
        "Bash(poetry -C /tmp/x run bash)",
        "Bash(uv --directory /tmp/x tool run sh x)",
        # `git -c` y `find -exec`
        "Bash(git -c alias.x=!sh status)",
        "Bash(git -c core.pager=x log)",
        "Bash(git -ccore.pager=x log)",
        "Bash(git --config-env=core.pager=X log)",
        "Bash(git -C /tmp/x/y -c core.editor=x commit)",
        "Bash(git --exec-path=/tmp/x/y status)",
        # `git -c` detrás de un lanzador
        "Bash(uv run git -c x=y *)",
        "Bash(uv run git --config-env x=Y *)",
        "Bash(uv run git -c core.pager=x log)",
        "Bash(find /tmp/x/y -exec rm {} +)",
        "Bash(find /tmp/x/y -ok rm x)",
    ],
)
def test_un_lanzador_o_git_c_no_esconden_un_ejecutor(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido):
        pedir_permiso.validar_regla(regla)


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(uv run pytest tests/test_x.py)",
        "Bash(uv run --project /tmp/x/y pytest -q)",
        "Bash(uv sync --frozen)",
        "Bash(uv --directory /tmp/x/y run pytest -q)",
        "Bash(npm install --no-audit)",
        "Bash(npm run build)",
        "Bash(pnpm exec vitest run)",
        "Bash(git -C /tmp/x/y status)",
        "Bash(git log --oneline -5)",
        "Bash(git commit -m arreglo)",
        "Bash(git diff main..feature)",
        "Bash(find /tmp/x/y -name viejo-*)",
    ],
)
def test_los_lanzadores_y_git_normales_valen(regla: str) -> None:
    assert pedir_permiso.validar_regla(regla) == regla


@pytest.mark.parametrize(
    "regla",
    [
        # Rutas protegidas dentro de una orden Bash
        "Bash(cat ~/.ssh/id_rsa)",
        "Bash(cat ~/.claude/settings.json)",
        "Bash(cp x ~/.bashrc)",
        f"Bash(rm {HOME}/.ssh/authorized_keys)",
        f"Bash(rm {HOME}/.gnupg/x)",
        f"Bash(cat {HOME}/.config/gh/hosts.yml)",
        f"Bash(cat {HOME}/.cl*/x)",
        "Bash(git add .claude/settings.json)",
        "Bash(git add CLAUDE.md)",
        "Bash(cat repo/.git/config)",
        "Bash(cat ./.git/hooks/pre-commit)",
        "Bash(cp x repo/.cl*/y)",
        "Bash(cat --file=/etc/passwd)",
        "Bash(cat /etc/shadow)",
        "Bash(ls /tmp/x/_deploy/y)",
        "Bash(rm /tmp/x/../.ssh/y)",
        "Bash(touch .bashrc)",
        "Bash(cat '/tmp/x/.claude/y')",
        # Comodines a mitad de una ruta absoluta
        "Bash(cat ~/.s*/id_rsa)",
        "Bash(cat /home/*/.ssh/id_rsa)",
        f"Bash(cat {HOME}/.config/*/hosts.yml)",
        "Bash(cat /e*/passwd)",
        "Bash(cat /?tc/passwd)",
    ],
)
def test_una_orden_bash_no_toca_rutas_protegidas(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido):
        pedir_permiso.validar_regla(regla)


@pytest.mark.parametrize(
    "regla",
    [
        # El `*` de Claude Code casa también `/`, no solo un tramo
        "Bash(cat /h*/id_rsa)",
        "Bash(cat /home/*ssh/id_rsa)",
        "Bash(cat /e*passwd)",
        "Bash(cat /e*)",
        "Bash(cat /*/passwd)",
        f"Bash(cat {HOME}/*/id_rsa)",
        f"Bash(cat {HOME}/.s*)",
        f"Bash(cat {HOME}/*ssh/id_rsa)",
        "Bash(cat ~/*/id_rsa)",
        "Bash(cat /us*/bin/x)",
        # El shell quita las comillas del nombre (`'bash'`, `b''ash`)
        "Bash(uv run 'bash')",
        'Bash(uv run "sh" x)',
        "Bash(uv run b''ash x)",
        'Bash(uv run s""h x)',
        "Bash(npm exec 'sh')",
        "Bash(uv run 'env' ls)",
        "Bash(cat ~/.s''sh/id_rsa)",
        "Bash(cat '/home/*'/.ssh/id_rsa)",
        # `npm exec --call=sh` ejecuta el texto como orden de shell
        "Bash(npm exec --call=sh)",
        "Bash(npm exec --call=x)",
        "Bash(npm exec --cal=x)",
        "Bash(npm exec -c x)",
        "Bash(npx -c x)",
        "Bash(npx --call=x)",
        "Bash(pnpm exec -c x)",
        "Bash(pnpm dlx --shell-mode x)",
        "Bash(yarn dlx -c x)",
        # `pnpm bash` y `yarn bash` ejecutan el programa; `npm exe` es `npm exec`
        "Bash(pnpm bash)",
        "Bash(pnpm sh x)",
        "Bash(yarn bash)",
        "Bash(yarn zsh x)",
        "Bash(pnpm --silent bash)",
        "Bash(yarn sudo ls)",
        "Bash(npm exe sh)",
        "Bash(npm ex sh)",
        "Bash(npm exe -- bash x)",
        "Bash(pnpm ex sh)",
        "Bash(pnpm dl sh)",
        "Bash(yarn exe bash)",
        # `~` sin barra, que `*` casa como `~/.ssh`
        "Bash(cat ~*/id_rsa)",
        "Bash(cat ~*ssh/id_rsa)",
        "Bash(cat ~*)",
        "Bash(cat ~r*/x)",
        # ... y `--call` antes del subcomando (`npm --call='echo X' exec` ejecuta `echo X`)
        "Bash(npm --call=x exec)",
        "Bash(npm --call=x exe)",
        "Bash(npm --cal=x x)",
        "Bash(npm -c x exec)",
        "Bash(npm --call x exec)",
        "Bash(pnpm --call=x exec)",
        "Bash(yarn -c x dlx)",
    ],
)
def test_huecos_de_la_revision_del_311_se_rechazan(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido):
        pedir_permiso.validar_regla(regla)


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(cat /tmp/mi-nucleo/*.txt)",
        "Bash(cat /tmp/*/notas.txt)",
        f"Bash(cat {HOME}/Documentos/proyectos/repo/docs/*.md)",
        f"Bash(cat {HOME}/Desktop/*notas.md)",
        "Bash(pnpm install --frozen-lockfile)",
        "Bash(pnpm run build)",
        "Bash(pnpm vitest run)",
        "Bash(yarn install)",
        "Bash(yarn build)",
        "Bash(yarn test --watch)",
        "Bash(npm exec vitest run)",
        "Bash(npm install --no-audit)",
        "Bash(npm test)",
        "Bash(npx vitest run)",
        "Bash(uv run pytest -c pytest.ini)",
        "Bash(git commit -m 'arreglo bonito')",
        "Bash(npm --prefix /tmp/x exec vitest run)",
        "Bash(npm install --cal-algo)",
        "Bash(cat ~/Documentos/proyectos/repo/docs/*.md)",
    ],
)
def test_lo_normal_sigue_valiendo_tras_cerrar_los_huecos_del_311(regla: str) -> None:
    assert pedir_permiso.validar_regla(regla) == regla


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(rm /tmp/mi-nucleo/viejo-a.log)",
        "Bash(cat /tmp/mi-nucleo/notas.txt)",
        f"Bash(cat {HOME}/Documentos/proyectos/repo/docs/x.md)",
        "Bash(git add docs/ESTADO.md)",
        "Bash(git commit -m mensaje)",
        "Bash(cat ./docs/x.md)",
        "Bash(ls /tmp/x/y.git)",
        f"Bash(cat {HOME}/Desktop/*/docs/x.md)",
        "Bash(cat /tmp/*/notas.txt)",
    ],
)
def test_una_orden_bash_con_rutas_normales_vale(regla: str) -> None:
    assert pedir_permiso.validar_regla(regla) == regla


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(python3 scripts/hola.py)",
        "Bash(python3 scripts/hola.py --verbose)",
        "Bash(node build/app.js)",
        "Bash(uv run pytest tests/test_x.py)",
        "Bash(uv run ruff check src)",
        "Bash(/usr/bin/gh run rerun *)",
    ],
)
def test_un_interprete_con_un_script_concreto_vale(regla: str) -> None:
    assert pedir_permiso.validar_regla(regla) == regla


def test_dos_puntos_asterisco_es_como_espacio_asterisco() -> None:
    assert pedir_permiso.validar_regla("Bash(gh run rerun:*)") == "Bash(gh run rerun *)"
    for regla in ("Bash(git:*)", "Bash(rm:*)", "Bash(python3:*)"):
        with pytest.raises(pedir_permiso.PermisoInvalido):
            pedir_permiso.validar_regla(regla)


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(cat /tmp/secret?s/clave)",
        "Bash(cat /tmp/x/[a]bc)",
        "Bash(cat /tmp/x/{a,b})",
    ],
)
def test_bash_sin_comodines_del_shell(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido, match="un solo comando"):
        pedir_permiso.validar_regla(regla)


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(rm -rf /tmp/mi-nucleo/viejo)",
        "Bash(rm -r /tmp/mi-nucleo/viejo)",
        "Bash(rm -R /tmp/mi-nucleo/viejo)",
        "Bash(rm -Rf /tmp/mi-nucleo/viejo)",
        "Bash(rm -fR /tmp/mi-nucleo/viejo)",
        "Bash(rm --recursive /tmp/mi-nucleo/viejo)",
        "Bash(rm -i -r /tmp/mi-nucleo/viejo)",
        "Bash(/bin/rm -rf /tmp/mi-nucleo/viejo-*)",
        f"Bash(rm -rf {HOME}/Desktop)",
        "Bash(rm -rf ~/Documentos/proyectos)",
        "Bash(rm -Rf ~)",
    ],
)
def test_rm_recursivo_no_se_concede_nunca(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido, match="recursivo"):
        pedir_permiso.validar_regla(regla)


def test_rm_de_un_fichero_si_vale() -> None:
    assert pedir_permiso.validar_regla("Bash(rm /tmp/mi-nucleo/viejo.log)")


def test_las_deny_cubren_rm_con_r_mayuscula(tmp_path: Path) -> None:
    deny = reglas_deny((HOME, tmp_path))
    for flags in ("-Rf", "-fR", "-R -f", "-f -R"):
        assert f"Bash(rm {flags} {HOME})" in deny


def test_las_rutas_se_normalizan_al_cruzarlas_con_las_deny() -> None:
    deny = [f"Edit(//{_USUARIO}/x/y/secreto/**)"]
    assert pedir_permiso.cubierta_por_deny(f"Edit(//{_USUARIO}/x/y/secreto/a)", deny)
    assert pedir_permiso.cubierta_por_deny(f"Edit(//{_USUARIO}/x//y/./secreto/a)", deny)


def test_la_herramienta_debe_ser_la_de_la_regla() -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido, match="no es la de la regla"):
        pedir_permiso.validar(_entrada(herramienta="Edit"))


@pytest.mark.parametrize(
    "cambio",
    [
        {"accion": ""},
        {"accion": "x" * 141},
        {"por_que": "x" * 201},
        {"si_no": "x" * 141},
        {"si_no": "Es urgente: pierdes el día"},
        {"accion": "uno\ndos"},
        {"herramienta": "WebSearch"},
        {"herramienta": None},
    ],
)
def test_peticion_con_textos_invalidos(cambio: dict[str, Any]) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido):
        pedir_permiso.validar(_entrada(**cambio))


# --- contra las deny ----------------------------------------------------------------------------


@pytest.fixture
def deny(tmp_path: Path) -> list[str]:
    return [
        *reglas_deny((HOME, tmp_path / "datos")),
        "Bash(*store.sqlite*)",
        "Read(**/store.sqlite*)",
        f"Edit(/{tmp_path}/datos/secreto/**)",
        "Bash(git push*+main*)",
    ]


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(rm /tmp/mi-nucleo/viejo-a.log)",
        "Bash(find /tmp/mi-nucleo -name viejo-*)",
        "Bash(git push origin feat/x)",
        "Edit(//tmp/mi-nucleo/trabajo/**)",
        "Read(//var/log/nucleo/**)",
    ],
)
def test_una_regla_estrecha_no_choca_con_las_deny(regla: str, deny: list[str]) -> None:
    assert pedir_permiso.cubierta_por_deny(regla, deny) is None


@pytest.mark.parametrize(
    "regla",
    [
        f"Bash(rm -rf {HOME})",  # una deny literal
        f"Bash(rm -rf {HOME}*)",  # la regla pedida es más ancha que la deny
        "Bash(git push origin +main)",  # la deny la casa
        "Bash(git push *)",  # más ancha: abarca `git push*+main*`
        "Bash(cat /home/x/store.sqlite)",
        "Bash(find /tmp -delete)",
        "Edit(~/.claude/settings.json)",  # una deny de Edit, aunque no pase la validación
        "Edit(//tmp/prueba-datos/datos/secreto/clave.txt)",
        "Read(//tmp/x/y/store.sqlite)",
    ],
)
def test_una_regla_que_una_deny_cubre_se_detecta(regla: str, tmp_path: Path) -> None:
    deny = [
        *reglas_deny((HOME, tmp_path / "datos")),
        "Bash(*store.sqlite*)",
        "Read(**/store.sqlite*)",
        "Edit(//tmp/prueba-datos/datos/secreto/**)",
        "Bash(git push*+main*)",
        "Bash(find * -delete*)",
        f"Edit({HOME}/.claude/settings*)".replace(str(HOME), "~"),
    ]
    assert pedir_permiso.cubierta_por_deny(regla, deny) is not None


def test_una_deny_de_la_herramienta_entera_la_cubre() -> None:
    assert pedir_permiso.cubierta_por_deny("Bash(ls /tmp/x)", ["Bash"]) == "Bash"
    assert pedir_permiso.cubierta_por_deny("Edit(//tmp/a/b/c)", ["Write"]) == "Write"
    assert pedir_permiso.cubierta_por_deny("Bash(ls /tmp/x)", ["Read(//tmp/a/b/c)"]) is None


# --- la tarjeta ---------------------------------------------------------------------------------


def test_la_tarjeta_tiene_la_forma_fija_y_ninguna_opcion_recomendada() -> None:
    (q,) = pedir_permiso.pregunta_web(_entrada())
    assert q["header"] == "Permiso"
    assert q["question"] == f"La sesión dice: «{_entrada()['accion']}»"
    assert q["por_que"] == {"tipo": "permiso", "texto": _entrada()["por_que"]}
    assert q["si_no"] == _entrada()["si_no"]
    assert q["permiso"] == {"herramienta": "Bash", "regla": _entrada()["regla"]}
    assert q["desbloquea"].startswith(
        "Ejecutar exactamente la orden `rm /tmp/mi-nucleo/viejo-a.log`. "
    )
    assert q["desbloquea"].endswith(f"Regla exacta: {_entrada()['regla']}")
    assert [o["label"] for o in q["options"]] == ["Sí, esta vez", "Sí, siempre", "No"]
    assert not any("recomendada" in o["label"].casefold() for o in q["options"])
    assert q["multiSelect"] is False


def test_el_hilo_deja_la_peticion_como_pregunta_y_el_error_la_quita() -> None:
    p = Pasos("/tmp/x")
    (ev,) = p.herramienta({"type": "tool_use", "id": "p1", "name": NOMBRE, "input": _entrada()})
    assert ev["pregunta"][0]["permiso"]["regla"] == _entrada()["regla"]
    assert ev["summary"] == f"La sesión dice: «{_entrada()['accion']}»"
    assert p.ultima_pregunta() == "p1"
    # el servidor la rechazó (deny, ya permitida…): deja de ser tarjeta
    (r,) = p.resultado({"tool_use_id": "p1", "content": "No", "is_error": True})
    assert r.get("preguntaFallida") is True
    assert not p.lista()[0].get("pregunta")


def test_el_hilo_ignora_una_peticion_invalida_o_de_un_subagente() -> None:
    p = Pasos("/tmp/x")
    (ev,) = p.herramienta(
        {"id": "p1", "name": NOMBRE, "input": _entrada(regla="Bash(*)")},
    )
    assert "pregunta" not in ev
    (ev,) = p.herramienta({"id": "p2", "name": NOMBRE, "input": _entrada()}, "agente-1")
    assert "pregunta" not in ev
    assert p.ultima_pregunta() is None


@pytest.mark.parametrize(
    ("regla", "texto"),
    [
        ("Edit(//a/b/c/**)", "Crear, cambiar o borrar archivos dentro de /a/b/c y sus subcarpetas"),
        (
            "Write(//a/b/c/**)",
            "Crear, cambiar o borrar archivos dentro de /a/b/c y sus subcarpetas",
        ),
        ("Edit(//a/b/c/notas.txt)", "Crear, cambiar o borrar el archivo /a/b/c/notas.txt"),
        ("Edit(//a/b/c/log-*)", "Crear, cambiar o borrar los archivos que casen con /a/b/c/log-*"),
        ("Read(//a/b/c/**)", "Leer cualquier archivo dentro de /a/b/c y sus subcarpetas"),
        ("Read(//a/b/c/x.txt)", "Leer el archivo /a/b/c/x.txt"),
        ("Edit(~/proyectos/x/y/**)", "Crear, cambiar o borrar archivos dentro de ~/proyectos/x/y"),
        ("Bash(gh run rerun *)", "Ejecutar la orden `gh run rerun …`"),
        ("Bash(gh run list)", "Ejecutar exactamente la orden `gh run list`"),
        ("WebFetch(domain:docs.python.org)", "Abrir páginas de docs.python.org"),
    ],
)
def test_describir_la_regla_en_castellano_llano(regla: str, texto: str) -> None:
    validada = pedir_permiso.validar_regla(regla)
    assert pedir_permiso.describir(validada).startswith(texto)


def test_la_descripcion_la_pone_el_codigo_no_la_sesion() -> None:
    """Una `accion` que dice otra cosa que la regla no cambia lo que concede el botón."""
    (q,) = pedir_permiso.pregunta_web(
        _entrada(accion="Solo leer un fichero inofensivo", regla="Bash(gh run list)")
    )
    assert q["question"] == "La sesión dice: «Solo leer un fichero inofensivo»"
    assert q["desbloquea"].startswith("Ejecutar exactamente la orden `gh run list`. ")


# --- el servidor MCP ----------------------------------------------------------------------------


def _llamar(args: Any) -> dict[str, Any]:
    r = mcp_bandeja.responder(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "pedir_permiso", "arguments": args},
        }
    )
    assert r is not None and "error" not in r
    return dict(r["result"])


@pytest.fixture
def reglas_del_run(monkeypatch: pytest.MonkeyPatch, deny: list[str]) -> dict[str, list[str]]:
    reglas = {"allow": ["Bash(ya permitida *)"], "deny": deny}
    monkeypatch.setattr(mcp_bandeja, "_reglas_del_run", lambda: reglas)
    return reglas


def test_el_servidor_ofrece_la_herramienta() -> None:
    r = mcp_bandeja.responder({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r is not None
    herr = {t["name"]: t for t in r["result"]["tools"]}
    assert herr["pedir_permiso"]["inputSchema"]["required"] == [
        "herramienta",
        "regla",
        "accion",
        "por_que",
        "si_no",
    ]


def test_regla_estrecha_pide_terminar_el_turno(reglas_del_run: Any) -> None:
    res = _llamar(_entrada())
    assert res["isError"] is False
    assert res["content"][0]["text"] == pedir_permiso.RESPUESTA_AL_MODELO
    assert "termina tu turno" in res["content"][0]["text"].lower()


@pytest.mark.parametrize(
    "regla", ["Bash", "Bash(*)", "Write(//**)", "Edit(//**)", "Bash(rm *)", "Bash(sudo ls /x)"]
)
def test_regla_sin_acotar_es_un_error_de_la_herramienta(regla: str, reglas_del_run: Any) -> None:
    herr = regla.split("(")[0]
    res = _llamar(_entrada(herramienta=herr, regla=regla))
    assert res["isError"] is True
    assert "Petición inválida" in res["content"][0]["text"]


def test_regla_cubierta_por_una_deny_se_rechaza(reglas_del_run: Any) -> None:
    res = _llamar(_entrada(regla="Bash(cat /home/x/store.sqlite)"))
    assert res["isError"] is True
    assert "denegación explícita" in res["content"][0]["text"]


def test_regla_ya_permitida_no_vuelve_a_pedirse(reglas_del_run: Any) -> None:
    res = _llamar(_entrada(regla="Bash(ya permitida *)"))
    assert res["isError"] is True and "ya está permitida" in res["content"][0]["text"]


def test_lo_que_cubre_una_regla_mas_ancha_no_llega_al_usuario_a_la_primera(
    reglas_del_run: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_bandeja, "_YA_AVISADAS", set())
    pedida = _entrada(regla="Bash(ya permitida 718 --espera-min 8)")
    res = _llamar(pedida)
    assert res["isError"] is True
    assert "`Bash(ya permitida *)`" in res["content"][0]["text"]
    # Se bloquea también sola y la vuelve a pedir: ahora sí le llega
    assert _llamar(pedida)["isError"] is False


def test_la_deny_gana_aunque_una_allow_tambien_la_cubra(reglas_del_run: Any) -> None:
    reglas_del_run["allow"].append("Bash(cat *)")
    pedida = _entrada(regla="Bash(cat /home/x/store.sqlite)")
    for _ in range(2):  # tampoco a la segunda
        res = _llamar(pedida)
        assert res["isError"] is True and "denegación explícita" in res["content"][0]["text"]


@pytest.mark.parametrize(
    ("regla", "allow", "cubre"),
    [
        ("Bash(gh pr merge 7 --merge)", "Bash(gh pr merge*)", True),
        ("Bash(git add src/*)", "Bash(git add *)", True),
        ("Edit(//srv/_wt/rama/tests/test_a.py)", "Edit(//srv/_wt/**)", True),
        ("Edit(//srv/_wt/rama/tests/*.py)", "Edit(//srv/_wt/**)", True),
        # Más ancha que lo permitido, otra orden, otra carpeta u otra herramienta
        ("Bash(git add *)", "Bash(git add src/a.py)", False),
        ("Bash(git commit -m x)", "Bash(git add *)", False),
        ("Edit(//srv/otra/a.py)", "Edit(//srv/_wt/**)", False),
        ("Edit(//srv/_wt/rama/a.py)", "Read(//srv/_wt/**)", False),
        ("Read(//srv/fuera/a.py)", "Read", False),
        ("Bash(git add a.py)", "mcp__bandeja__mostrar", False),
    ],
)
def test_cubierta_por_allow(regla: str, allow: str, cubre: bool) -> None:
    assert (pedir_permiso.cubierta_por_allow(regla, [allow]) == allow) is cubre


def test_sin_poder_comprobar_las_reglas_no_se_pide(monkeypatch: pytest.MonkeyPatch) -> None:
    def rota() -> dict[str, Any]:
        raise RuntimeError("store roto")

    monkeypatch.setattr(mcp_bandeja, "_reglas_del_run", rota)
    res = _llamar(_entrada())
    assert res["isError"] is True and "No se pudo comprobar" in res["content"][0]["text"]


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    repo = tmp_path / "web"
    repo.mkdir()
    return Config.model_validate(
        {
            "proyectos": {"web": {"repo": str(repo), "name": "Mi web"}},
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path / "runs"),
        }
    )


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def test_el_servidor_lee_las_reglas_del_run_de_su_sesion(
    cfg: Config, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin parchear `_reglas_del_run`: las mismas reglas que el runner pasa a `--settings`."""
    store.set("sessions", "s1", {"cwd": str(cfg.scope("web").repo), "scope": "web"}, None)
    monkeypatch.setattr(
        mcp_bandeja, "_nucleo", lambda: Nucleo(store=store, cfg=cfg, registro=Registro())
    )
    monkeypatch.setenv(mcp_bandeja.ENV_SESION, "s1")
    monkeypatch.setenv("BANDEJA_DATA_DIR", str(tmp_path / "datos"))
    ok = _llamar(_entrada())
    assert ok["isError"] is False
    # lo que ya permite el núcleo no se pide
    ya = _llamar(_entrada(regla="Bash(git add *)"))
    assert ya["isError"] is True and "ya está permitida" in ya["content"][0]["text"]
    # las deny del núcleo (reset --hard) cubren la regla
    malo = _llamar(_entrada(regla="Bash(git reset --hard HEAD~1)"))
    assert malo["isError"] is True and "denegación" in malo["content"][0]["text"]
    # una regla concedida a la sesión se ve como permitida
    pedir_permiso.conceder(store, "s1", "Bash(rm /tmp/mi-nucleo/viejo-a.log)", siempre_=False)
    ya = _llamar(_entrada())
    assert ya["isError"] is True and "ya está permitida" in ya["content"][0]["text"]


# --- lo concedido y los `--settings` ------------------------------------------------------------

REGLA = "Bash(rm /tmp/mi-nucleo/viejo-a.log)"


def _allow(cfg: Config, store: Store, tmp_path: Path, sesion: str | None) -> list[str]:
    return reglas_nucleo(
        cfg, tmp_path / "datos", cfg.scope("web").repo, "web", store, sesion=sesion
    )["allow"]


def test_la_herramienta_de_permisos_esta_permitida(cfg: Config, tmp_path: Path) -> None:
    allow = reglas_nucleo(cfg, tmp_path / "datos", cfg.scope("web").repo)["allow"]
    assert NOMBRE == "mcp__bandeja__pedir_permiso" and NOMBRE in allow


def test_esta_vez_vale_solo_para_su_sesion(cfg: Config, store: Store, tmp_path: Path) -> None:
    store.set("sessions", "s1", {"title": "uno"}, None)
    store.set("sessions", "s2", {"title": "dos"}, None)
    assert REGLA not in _allow(cfg, store, tmp_path, "s1")
    pedir_permiso.conceder(store, "s1", REGLA, siempre_=False, ahora="2026-12-03T10:00:00Z")
    assert REGLA in _allow(cfg, store, tmp_path, "s1")
    assert REGLA not in _allow(cfg, store, tmp_path, "s2")
    assert REGLA not in _allow(cfg, store, tmp_path, None)
    doc = store.get("sessions", "s1")
    assert doc is not None
    assert doc["data"]["permisosConcedidos"] == [
        {"regla": REGLA, "at": "2026-12-03T10:00:00Z", "alcance": "sesion"}
    ]
    assert pedir_permiso.siempre(store) == []  # no se guarda como «siempre»


def test_siempre_vale_para_todas_las_sesiones_y_se_puede_quitar(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    store.set("sessions", "s1", {"title": "uno"}, None)
    store.set("sessions", "s2", {"title": "dos"}, None)
    pedir_permiso.conceder(store, "s1", REGLA, siempre_=True, titulo="uno")
    assert REGLA in _allow(cfg, store, tmp_path, "s2")
    assert REGLA in _allow(cfg, store, tmp_path, None)
    (x,) = pedir_permiso.siempre(store)
    assert x["regla"] == REGLA and x["sesion"] == "s1" and x["titulo"] == "uno" and x["at"]
    doc = store.get("config", "permisos")
    assert doc is not None and doc["data"]["lastAction"]["by"] == "usuario"
    assert pedir_permiso.quitar(store, REGLA) is True
    assert pedir_permiso.quitar(store, REGLA) is False
    assert REGLA not in _allow(cfg, store, tmp_path, "s2")


def test_conceder_dos_veces_no_duplica(store: Store) -> None:
    store.set("sessions", "s1", {}, None)
    for _ in range(2):
        pedir_permiso.conceder(store, "s1", REGLA, siempre_=True)
    assert len(pedir_permiso.siempre(store)) == 1
    doc = store.get("sessions", "s1")
    assert doc is not None and len(doc["data"]["permisosConcedidos"]) == 1


def test_no_se_concede_lo_que_una_deny_cubre(store: Store) -> None:
    store.set("sessions", "s1", {}, None)
    with pytest.raises(pedir_permiso.PermisoInvalido, match="denegación"):
        pedir_permiso.conceder(store, "s1", REGLA, siempre_=True, deny=["Bash(rm /tmp/*)"])
    with pytest.raises(pedir_permiso.PermisoInvalido):
        pedir_permiso.conceder(store, "s1", "Bash(*)", siempre_=True)
    assert pedir_permiso.siempre(store) == []
    doc = store.get("sessions", "s1")
    assert doc is not None and "permisosConcedidos" not in doc["data"]


def test_una_regla_retocada_en_el_store_no_entra_al_allow(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    """El store no es de fiar (se edita con `bandeja tablero`): al lanzar se revalida todo."""
    store.set("sessions", "s1", {"permisosConcedidos": [{"regla": "Bash(*)"}, {"regla": 7}]}, None)
    store.set(
        "config",
        "permisos",
        {"siempre": [{"regla": "Edit(//**)"}, {"regla": "Bash(rm /tmp/mi-nucleo/viejo-a.log)"}]},
        None,
    )
    allow = _allow(cfg, store, tmp_path, "s1")
    assert "Bash(*)" not in allow and "Edit(//**)" not in allow
    assert REGLA in allow


def test_la_deny_gana_al_lanzar_aunque_estuviera_concedida(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    store.set("sessions", "s1", {}, None)
    pedir_permiso.conceder(store, "s1", REGLA, siempre_=True)
    cfg2 = cfg.model_copy(update={"servicios_protegidos": ["bandeja"]})
    reglas = reglas_nucleo(
        cfg2,
        tmp_path / "datos",
        cfg.scope("web").repo,
        "web",
        store,
        [],
        ["Bash(rm /tmp/mi-nucleo/*)"],
        sesion="s1",
    )
    assert REGLA not in reglas["allow"] and "Bash(rm /tmp/mi-nucleo/*)" in reglas["deny"]


def _settings(argv: list[str]) -> dict[str, Any]:
    return dict(json.loads(argv[argv.index("--settings") + 1])["permissions"])


def _argv(cfg: Config, store: Store, tmp_path: Path, sid: str) -> list[str]:
    return argv_claude(
        session_id=sid,
        resume=True,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path / "datos",
        repo=cfg.scope("web").repo,
        scope="web",
        store=store,
    )


def test_los_argumentos_del_run_siguiente_llevan_la_regla_concedida(
    cfg: Config, store: Store, tmp_path: Path
) -> None:
    store.set("sessions", "s1", {}, None)
    store.set("sessions", "s2", {}, None)
    store.set("sessions", "s3", {}, None)
    assert REGLA not in _settings(_argv(cfg, store, tmp_path, "s1"))["allow"]
    pedir_permiso.conceder(store, "s1", REGLA, siempre_=False)  # «Sí, esta vez»
    otra = "Edit(//tmp/mi-nucleo/trabajo/**)"
    pedir_permiso.conceder(store, "s2", otra, siempre_=True)  # «Sí, siempre»
    s1, s2, s3 = (_settings(_argv(cfg, store, tmp_path, s)) for s in ("s1", "s2", "s3"))
    assert REGLA in s1["allow"] and REGLA not in s2["allow"] and REGLA not in s3["allow"]
    assert otra in s1["allow"] and otra in s2["allow"] and otra in s3["allow"]  # la «siempre»


def test_negar_no_deja_nada(cfg: Config, store: Store, tmp_path: Path) -> None:
    store.set("sessions", "s1", {}, None)
    argv = _argv(cfg, store, tmp_path, "s1")
    assert REGLA not in _settings(argv)["allow"]
    assert store.get("config", "permisos") is None


def test_el_prompt_lleva_la_regla_de_permisos(cfg: Config, tmp_path: Path) -> None:
    argv = argv_claude(
        session_id="s-1",
        resume=False,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path,
        repo=cfg.scope("web").repo,
    )
    prompt = argv[argv.index("--append-system-prompt") + 1]
    assert REGLA_PERMISOS in prompt and NOMBRE in REGLA_PERMISOS
    assert "UNA vez" in REGLA_PERMISOS and "denegación explícita" in REGLA_PERMISOS


# --- la respuesta -------------------------------------------------------------------------------


def _resp(*elegidas: str, otra: str = "") -> list[dict[str, Any]]:
    return [{"header": "Permiso", "elegidas": list(elegidas), "otra": otra, "nota": ""}]


@pytest.mark.parametrize(
    ("respuestas", "esperado"),
    [
        (_resp("Sí, esta vez"), "esta_vez"),
        (_resp(" sí, siempre "), "siempre"),
        (_resp("No"), "no"),
        (_resp("Que decida el equipo"), "no"),
        (_resp("Sí, esta vez", "Sí, siempre"), "no"),  # dos a la vez: ambiguo
        (_resp("Sí, siempre", otra="mejor no"), "no"),
        (_resp(), "no"),
        ([], "no"),
    ],
)
def test_decision(respuestas: list[dict[str, Any]], esperado: str) -> None:
    assert pedir_permiso.decision(respuestas) == esperado


def test_mensajes_para_el_modelo() -> None:
    assert pedir_permiso.mensaje_al_modelo(REGLA, "esta_vez") == (
        f"Permiso concedido para {REGLA} (esta vez): sigue con lo que estabas haciendo."
    )
    assert pedir_permiso.mensaje_al_modelo(REGLA, "siempre").endswith(
        "(siempre): sigue con lo que estabas haciendo."
    )
    assert pedir_permiso.mensaje_al_modelo(REGLA, "no") == (
        f"Permiso denegado para {REGLA}: busca otra vía o deja la tarea apuntada."
    )


def test_responder_con_palabras_a_un_permiso_llega_entero(store: Store) -> None:
    largo = "x" * 5000
    permiso = {"herramienta": "Bash", "regla": REGLA}
    nada: Any = None  # sin conceder no se miran ni la configuración ni las extensiones
    texto = permisos_web.contestar(store, nada, nada, "s1", permiso, _resp(otra=largo), Path())
    assert largo in texto


def test_permiso_de_lee_los_pasos_guardados(store: Store) -> None:
    (q,) = pedir_permiso.pregunta_web(_entrada())
    store.set(
        "runs",
        "r1",
        {"session": "s1", "steps": [{"id": "p1", "name": NOMBRE, "pregunta": [q]}]},
        None,
    )
    assert pedir_permiso.permiso_de(store, "s1", "p1") == {
        "herramienta": "Bash",
        "regla": _entrada()["regla"],
    }
    assert pedir_permiso.permiso_de(store, "s1", "otra") is None
    assert pedir_permiso.permiso_de(store, "s2", "p1") is None


# El `*` de una regla Bash de Claude Code casa cualquier texto, espacios incluidos
# (comprobado con una sesión real: `Bash(touch /tmp/x/viejo-*)` dejó ejecutar
# `touch /tmp/x/viejo-a /tmp/x/fuera`). En las órdenes que escriben no se concede ningún `*`, ni
# siquiera con prefijo o sufijo fijos (`viejo-*.log` casa `a.log /home/yo/b.log`) ni tras un lanzador.
@pytest.mark.parametrize(
    "regla",
    [
        # el caso de la tarea: un argumento de más fuera de la carpeta
        "Bash(rm /tmp/mi-nucleo/viejo-*)",
        "Bash(rm /tmp/mi-nucleo/viejo-*.log)",
        "Bash(mv /tmp/x/a /tmp/x/b-*)",
        "Bash(cp /tmp/x/a /tmp/x/copia-*)",
        "Bash(chmod 600 /tmp/x/clave-*)",
        "Bash(chown u /tmp/x/viejo_*)",
        "Bash(touch /tmp/x/log.*)",
        "Bash(rm /tmp/x/viejo-*.log*)",
        # los de siempre siguen cayendo
        "Bash(rm /tmp/x/*)",
        "Bash(rm /tmp/x/*.log)",
        "Bash(rm -f /tmp/x/*)",
        "Bash(rm /tmp/*/y.log)",
        "Bash(rm /tmp*)",
        "Bash(rm /tmp/x/..*)",
        "Bash(rm /tmp/x/viejo.log *)",  # un `*` final suelto
        "Bash(rm --target=/tmp/x/*)",
        "Bash(rm '/tmp/x/'*)",
        "Bash(mkdir /tmp/x/*)",
        "Bash(ln -s /tmp/x/a /tmp/x/*)",
        "Bash(truncate -s 0 /tmp/x/*)",
        "Bash(sed -i s/a/b/ /tmp/x/*.txt)",
        "Bash(sed -ni p /tmp/x/viejo-*)",
        "Bash(sed --in-place s/a/b/ /tmp/x/f-*)",
        # `sed` con `*` escribe siempre
        "Bash(sed -i.bak s/a/b/ /tmp/x/f-*)",
        "Bash(sed -Ei.bak s/a/b/ /tmp/x/f-*)",
        "Bash(sed -n 1p /tmp/x/*)",
        "Bash(sed s/a/b/ /tmp/x/*.txt)",
        "Bash(uv run sed -n 1p /tmp/x/*)",
        "Bash(tee /tmp/x/viejo-*)",
        "Bash(rsync -a /tmp/x/a /tmp/y/*)",
        # escritores que no estaban en la lista
        "Bash(tar -xf a.tar -C /tmp/x/*)",
        "Bash(tar -xf /tmp/x/a-*.tar)",
        "Bash(unzip a.zip -d /tmp/x/*)",
        "Bash(zip /tmp/x/a.zip /tmp/x/f-*)",
        "Bash(gzip /tmp/x/viejo-*)",
        "Bash(patch -p1 -i /tmp/x/parche-*)",
        "Bash(dd if=/tmp/x/a of=/tmp/x/b-*)",
        "Bash(scp /tmp/x/a-* host:/tmp/)",
        "Bash(mkfifo /tmp/x/f-*)",
        # `find` que borra
        "Bash(find /tmp/x -name * -delete)",
        "Bash(find /tmp/x -name viejo-* -delete)",
        "Bash(find /tmp/x -delete -name viejo-*)",
        # tras un lanzador
        "Bash(uv run rm /tmp/x/viejo-*)",
        "Bash(uv run --project /tmp/x/y rm /tmp/x/viejo-*)",
        "Bash(uvx rm /tmp/x/viejo-*)",
        "Bash(npx rm /tmp/x/viejo-*)",
        "Bash(uv run uvx tar -xf a.tar -C /tmp/x/*)",
        "Bash(/bin/rm /tmp/x/viejo-*)",
        # Git que borra o sobrescribe (`git rm docs/viejo-*` casa `git rm docs/viejo-a -rf .`)
        "Bash(git rm docs/viejo-*)",
        "Bash(git clean -n *)",
        "Bash(git -C /tmp/x/y rm docs/viejo-*)",
        "Bash(git checkout -- /tmp/x/y/docs/*)",
        "Bash(git restore docs/*.md)",
        "Bash(git mv a.txt /tmp/x/y/docs/*)",
        "Bash(git reset --soft HEAD~*)",
        "Bash(git stash drop *)",
        "Bash(uv run git rm docs/viejo-*)",
        # otras órdenes que escriben
        "Bash(split -l 10 /tmp/x/a /tmp/x/p-*)",
        "Bash(csplit /tmp/x/a /x/ /tmp/x/p-*)",
        "Bash(sort -o /tmp/x/a /tmp/x/b-*)",
        "Bash(sort --output=/tmp/x/a /tmp/x/b-*)",
        "Bash(sort -no /tmp/x/a /tmp/x/b-*)",
        "Bash(shuf -o /tmp/x/a /tmp/x/b-*)",
        "Bash(trash /tmp/x/a-*)",
        "Bash(trash-put /tmp/x/a-*)",
        "Bash(gio trash /tmp/x/a-*)",
        "Bash(gio move /tmp/x/a /tmp/x/b-*)",
        "Bash(wget https://example.com/api/v1*)",
        "Bash(wget -O /tmp/x/a https://example.com/a*)",
        # `curl` con `*` deja colar `-o fichero`; con una opción de salida es un escritor
        "Bash(curl https://example.com/api/v1*)",
        "Bash(curl -o /tmp/x/a https://example.com/api/v1*)",
        "Bash(curl --output /tmp/x/a https://example.com/api/v1*)",
        "Bash(curl -sSLo /tmp/x/a https://example.com/api/v1*)",
        # Git/gio con el subcomando sin fijar casan `git -C … rm -rf .`
        "Bash(git -C /tmp/x/y *)",
        "Bash(git --work-tree=/tmp/x *)",
        "Bash(git --git-dir=/tmp/x/y *)",
        "Bash(git -C /tmp/x/* status)",
        "Bash(git -C /tmp/x/*)",
        "Bash(uv run git -C /tmp/x *)",
        "Bash(git checkout*)",
        "Bash(git r*)",
        "Bash(git status*)",
        "Bash(gio trash*)",
        "Bash(gio t*)",
        # `sort`/`shuf` con `*` deja colar `-o fichero`: escritores como `curl`
        "Bash(sort /tmp/x/*)",
        "Bash(sort -n /tmp/x/*.txt)",
        "Bash(shuf /tmp/x/*)",
        "Bash(uv run sort /tmp/x/*)",
        # `git log/diff/show` con `*` casan `--output=<fichero>`; config y remote cambian el repo
        "Bash(git log --oneline *)",
        "Bash(git diff HEAD~1 *)",
        "Bash(git show *)",
        "Bash(git format-patch -1 *)",
        "Bash(git archive HEAD *)",
        "Bash(git config user.name *)",
        "Bash(git remote add *)",
    ],
)
def test_orden_que_escribe_con_estrella_se_rechaza(regla: str) -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido, match="espacios incluidos"):
        pedir_permiso.validar_regla(regla)


@pytest.mark.parametrize(
    "regla",
    [
        "Bash(rm /tmp/mi-nucleo/viejo-a.log)",
        "Bash(mv /tmp/x/a /tmp/x/b)",
        "Bash(cp /tmp/x/a /tmp/x/copia)",
        "Bash(chmod 600 /tmp/x/clave)",
        "Bash(touch /tmp/x/a.log)",
        "Bash(tar -xf /tmp/x/a.tar -C /tmp/x/salida)",
        "Bash(find /tmp/x -name viejo.log -delete)",
        "Bash(uv run rm /tmp/x/viejo.log)",
        "Bash(sed -i s/a/b/ /tmp/x/f.txt)",
        # lo que no escribe sigue pudiendo llevar `*`
        "Bash(sed -n 1p /tmp/x/a)",
        "Bash(sed -i.bak s/a/b/ /tmp/x/f.txt)",
        "Bash(cat /tmp/x/*)",
        "Bash(ls /tmp/x/*.log)",
        "Bash(cat /tmp/*/notas.txt)",
        "Bash(find /tmp/x -name viejo-*)",  # sin -delete solo lista
        "Bash(uv run pytest tests/*.py)",
        "Bash(git mv a.txt b.txt)",  # `mv` aquí es un subcomando de git, no el programa
        "Bash(gh run rerun *)",
        # Lo que no escribe sigue pudiendo llevar `*`
        "Bash(git add *)",
        "Bash(git push origin feat/demo-309*)",
        "Bash(git log --oneline -5)",  # sin `*`, el log vale tal cual
        "Bash(git -C /tmp/x/y status *)",
        "Bash(git status *)",
        "Bash(git ls-files /tmp/x/y/*.md)",
        "Bash(sort /tmp/x/a)",  # sin `-o` ni `*` solo lee
        "Bash(sort -n /tmp/x/a /tmp/x/b)",
        "Bash(gio info /tmp/x/*)",
        "Bash(gio list /tmp/x/*)",
        # sin `*`, lo que escribe vale con su orden exacta
        "Bash(git rm docs/viejo-a.md)",
        "Bash(git clean -n)",
        "Bash(git restore docs/a.md)",
        "Bash(split -l 10 /tmp/x/a /tmp/x/p-)",
        "Bash(sort -o /tmp/x/a /tmp/x/b)",
        "Bash(trash /tmp/x/a-1)",
        "Bash(gio trash /tmp/x/a-1)",
        "Bash(curl -o /tmp/x/a https://example.com/a)",
        "Bash(curl https://example.com/api/estado)",
    ],
)
def test_sin_estrella_o_sin_escribir_sigue_valiendo(regla: str) -> None:
    assert pedir_permiso.validar_regla(regla) == regla


def test_el_mensaje_dice_que_se_pidan_los_ficheros_uno_a_uno() -> None:
    with pytest.raises(pedir_permiso.PermisoInvalido, match="orden exacta") as e:
        pedir_permiso.validar_regla("Bash(rm /tmp/mi-nucleo/viejo-*)")
    assert "`rm`" in str(e.value)
