"""Permisos de `claude -p` en la bandeja.

La bandeja trabaja en modo auto: lo que casa con una regla `allow` o `deny` se resuelve al
instante y el resto lo decide el clasificador de Claude Code. Medido: casi la mitad de los runs
tenían acciones bloqueadas, casi todas inofensivas (`cd … &&`, `printenv`, `uv run --project`,
`git -C …`, escribir en `/tmp` o en los worktrees). Aquí se permite lo inofensivo y se deniega
explícitamente lo grave. Nunca `bypassPermissions`.

Cómo casa Claude Code (https://code.claude.com/docs/en/permissions.md):
- un comando compuesto (`a && b`, `a; b`, `a | b`) se evalúa subcomando a subcomando; un deny en
  cualquiera de las partes lo bloquea todo, y el deny gana siempre al allow;
- una redirección (`> fichero`) se comprueba contra las reglas Edit/Write, no contra Bash: por eso
  escribir en el scratch exige `Edit(//ruta/del/scratch/**)` aunque el comando esté permitido;
- `git push *` no casa `git -C x push`: cada forma lleva su regla;
- `*` casa cualquier texto, espacios incluidos: en un `allow` nunca va antes de la orden
  (`git -C * status*` casaba `git -C x config … status`) ni en el sitio del programa
  (`uv run *` es «cualquier programa»; el modo auto descarta `python3 *` pero no `uv run *`,
  medido). En `deny` sí: solo restringe;
- un prefijo de variable (`VAR=x uv run …`) impide casar `uv run *`; `cd` fuera del cwd se
  bloquea salvo que la carpeta sea de trabajo (`additionalDirectories`);
- una regla de texto no distingue limpiar de perder trabajo: si el `plugin_dir` trae la guarda
  `hooks/guard_limpieza.py`, `git worktree remove --force` y `git branch -D` los decide
  ella, que comprueba el repo, y aquí solo están en `allow`; sin ella (sin `plugin_dir` o con otro
  plugin) se deniegan por regla. La de `bandeja.guardas` se suma a esas reglas, no las levanta;
- hay formas que ninguna regla allow desbloquea (medido con `--permission-mode dontAsk`): bucles
  `for`, `$(…)`, `$?` y `cd … && git …`. El método de autonomía pide evitarlas;
- rutas: `//abs/**` absoluta, `~/x` desde el home. Las rutas con espacios van bien en `--settings`.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from bandeja import codex, git_proyectos, pedir_permiso
from bandeja.bloqueo_pc import NOMBRE_COMPLETO as BLOQUEO_PC
from bandeja.cola_mcp import NOMBRE_COMPLETO as COLA
from bandeja.config import Config, GitPermisos, carpetas_reales, dir_config
from bandeja.pedir_permiso import NOMBRE_COMPLETO as PEDIR_PERMISO
from bandeja.plugins import carpeta_propia
from bandeja.preguntas import NOMBRE_COMPLETO as PREGUNTAR
from bandeja.proyecto_nuevo.desde_chat import NOMBRE_COMPLETO as CREAR_PROYECTO
from bandeja.proyecto_nuevo.quitar_chat import NOMBRE_COMPLETO as QUITAR_PROYECTO
from bandeja.store import Store
from bandeja.visuales import NOMBRE_COMPLETO as MOSTRAR


def herramientas(data: Path, repo: Path | None) -> list[str]:
    """Lo que una sesión hace sin consultar: leer, escribir en sus carpetas y lo básico de git."""
    escribir = [data] + ([repo] if repo else [])
    return [
        "Read",
        "Glob",
        "Grep",
        "Skill",
        "Task",
        "Agent",
        "TodoWrite",
        *(f"{t}(/{p}/**)" for p in escribir for t in ("Edit", "Write")),
        "Bash(date *)",
        "Bash(git status*)",
        "Bash(git diff*)",
        "Bash(git log*)",
        "Bash(git add *)",
        "Bash(git commit *)",
        "Bash(gh issue view *)",
        "Bash(gh issue list *)",
        "Bash(gh pr view *)",
        "Bash(gh pr list *)",
        "WebFetch",
        "WebSearch",
    ]


# `bandeja` va subcomando a subcomando: `gpu usar -- <orden>` corre cualquier programa y por eso no
# está; pasa por la consulta normal. Un subcomando nuevo entra aquí solo si no lanza órdenes ajenas.
_SUBCOMANDOS = (
    "serve",
    "usuario",
    "init",
    "doctor",
    "try",
    "movil",
    "tablero",
    "objetivos",
    "proyectos",
    "coste",
    "consumo",
    "encargos",
    "plugin",
    "gpu estado",
    "versiones",
)
_BANDEJA = tuple(f"uv run bandeja {s}{resto}" for s in _SUBCOMANDOS for resto in ("", " *"))
_BANDEJA += ("uv run bandeja --help", "uv run bandeja --version")

# Comandos inofensivos (o que solo tocan el repo de la rama) que se permiten sin consultar.
_BASH_PERMITIDO = (
    "cd *",
    "printenv*",
    "date*",
    "pwd*",
    "ls*",
    "cat *",
    "head *",
    "tail *",
    "wc *",
    "grep *",
    "rg *",
    "jq *",
    "echo *",
    "mkdir -p *",
    # Solo programas concretos: `uv run python`, `bash`, `git`… los decide el clasificador
    "uv run pytest *",
    "uv run ruff *",
    "bandeja tablero *",
    # Las que dictan las reglas de carpeta del runner, tal cual las dicen (sin `uv run`)
    "bandeja versiones",
    "bandeja versiones *",
    "bandeja plugin nuevo",
    "bandeja plugin nuevo *",
    "export *",
    "git fetch*",
    "git worktree *",
    "git branch*",
    "git show*",
    "git check-ignore*",
    "git rev-parse*",
    "git ls-files*",
    # Trabajo local en la rama (el push y gh salen de `reglas_git`, según el proyecto).
    # Sin esto, un compuesto `git add … && git commit … && git push …` se paraba en el `add`.
    "git status*",
    "git diff*",
    "git log*",
    "git add*",
    "git commit*",
    "git merge*",
    # Solo formas exactas: `git rebase*` dejaba pasar `-ix '<orden>'` y `--exe=`
    "git rebase origin/main",
    "git rebase -q origin/main",
    "git rebase main",
    "git rebase --continue",
    "git rebase --abort",
    "git rebase --skip",
    "git switch*",
    "git stash",
    "git stash list*",
    "git stash push*",
    "git stash pop*",
    "git stash apply*",
    "git stash show*",
    "git pull*",
    "git cherry-pick*",
    # `git remote` solo de lectura: set-url, add o rename redirigirían el push a otro sitio
    "git remote",
    "git remote -v",  # exacto: con `*` casaría `remote -v set-url …`
    "git remote get-url*",
    "git remote show*",
    "git rev-list*",
    "git merge-base*",
    "git for-each-ref*",
)
# Formas de `git push` que se permiten antes del remoto (`-q` y `-u`, juntos o por separado:
# `git push -q -u origin x` no casaba con `git push -u origin *` y paraba la sesión). Nunca
# `--no-verify` (se salta los hooks) ni nada que fuerce: eso es `deny`.
# `git -C <ruta> <orden>` no tiene `allow`: la ruta solo se puede escribir con `*`, que se traga
# otra orden. Lo decide el clasificador.
_PUSH_OPCIONES = (
    "",
    "-q ",
    "--quiet ",
    "-u ",
    "--set-upstream ",
    "-q -u ",
    "-u -q ",
    "-q --set-upstream ",
    "--quiet -u ",
    "--quiet --set-upstream ",
)
_PREFIJOS_PUSH = ("git push", "git -C * push")
_GH_PR_LECTURA = (
    "gh pr view*",
    "gh pr list*",
    "gh pr diff*",
    "gh pr checks*",
    "gh pr status*",
)
# Sobre un PR que ya existe (de otra persona): revisarlo y fusionarlo
_GH_PR_AJENO = ("gh pr comment*", "gh pr edit*", "gh pr ready*")
# Lectura de CI y del repo: no cambia nada y sirve para comprobar el PR.
# `gh auth status` a secas: con `-t`/`--show-token` imprime el token en el transcript del run.
_GH_LECTURA = ("gh run list*", "gh run view*", "gh run watch*", "gh repo view*", "gh auth status")

_RAMAS_PROTEGIDAS = ("main", "master")
# Hook del plugin que decide `git worktree remove --force` y `git branch -D`. Si el
# `plugin_dir` de la config no lo trae, esas dos órdenes se deniegan por regla.
GUARDA_LIMPIEZA = "hooks/guard_limpieza.py"
# Destinos de `rm -rf` que nunca se permiten, sin comodines (un `*` casaría con cualquier ruta,
# también con la de un worktree): la raíz, el home, el cwd y lo que contiene los repos.
_RM_PELIGROSOS = (
    "/",
    "~",
    "~/",
    "$HOME",
    "$HOME/",
    ".",
    "./",
    "..",
    "../",
    "~/Desktop",
    "~/.claude",
)
# Zonas de configuración de Claude Code (`~/.claude/projects` queda libre: ahí vive la memoria de
# las sesiones). Las demás rutas y servicios protegidos salen de la config.
_CLAUDE_PROTEGIDO = (
    "settings*",
    "CLAUDE.md",
    "keybindings.json",
    "plugins/**",
    "skills/**",
    "hooks/**",
    "commands/**",
    "agents/**",
    "daemon/**",
    "backups/**",
)


def _abs(p: Path) -> str:
    return f"/{p}/**"  # `//ruta` = absoluta, y la ruta ya empieza por «/»


def rutas_de_plugin_protegidas(cfg: Config, escribibles: Sequence[Path]) -> list[str]:
    """Reglas `Edit` que cierran las vías de escritura al plugin desplegado.

    El plugin de un run (`<estado>/plugin` y `<estado>/plugin-<proyecto>`) es una carpeta de
    enlaces a `plugin_dir` (que puede ser una copia desplegada). Editar un fichero por el enlace
    modifica esa copia: queda con cambios y deja de poder actualizarse. Por eso se deniega por su
    nombre real y por el del enlace. `plugin_dir` solo se niega si no es una carpeta de trabajo (sin
    `plugin_dir` el plugin es el repo, que sí se edita, en su rama y su worktree)."""
    reglas: list[str] = []
    if cfg.plugin_dir is None:
        return reglas
    base = cfg.runs.parent
    reglas += [f"{_abs(base / 'plugin')}", f"/{base}/plugin-*/**"]
    destino = cfg.plugin_dir
    if not any(destino == e or destino.is_relative_to(e) for e in escribibles):
        reglas.append(_abs(destino))
    return reglas


def carpetas_escribibles(cfg: Config, data: Path, repo: Path | None) -> list[Path]:
    """Donde la bandeja puede editar: datos, carpetas de los proyectos, las de `add_dirs`
    (worktrees…) y scratch: `cfg.scratch` si está definido y, si no, todo `/tmp`."""
    candidatas = [data, *([repo] if repo else []), *(s.repo for s in cfg.scopes.values())]
    candidatas += [*cfg.add_dirs, cfg.scratch or Path("/tmp"), carpeta_propia()]
    vistas: list[Path] = []
    for p in candidatas:
        if p not in vistas:
            vistas.append(p)
    return vistas


def _pr_indirecto() -> list[str]:
    """Las otras formas de abrir un PR, además de `gh pr create`: la opción delante, la API REST y
    GraphQL, y cualquiera de ellas dentro de `sh -c`. Son reglas de texto, no un muro."""
    # `gh -R repo pr create` y `gh pr -R repo create`
    orden = ["gh pr create*", "gh pr new*"]
    orden += [f"gh {a} {o}*" for a in ("-* pr", "pr -*") for o in ("create", "new")]
    # Con el paréntesis: `createPullRequestReview` revisa un PR, no lo abre
    orden += [
        f"gh api*{m}{e}(*" for m in ("createPullRequest", "revertPullRequest") for e in ("", " ")
    ]
    # REST: `gh api` hace POST si lleva campos o cuerpo. Solo la colección `…/pulls`: lo que cuelga
    # de un PR (`/pulls/3/comments`) se lee y se escribe como antes
    escritura: tuple[str, ...] = ("-f", "-F", "--field", "--raw-field", "--input")
    escritura += tuple(f"{o}*{m}" for o in ("-X", "--method") for m in ("POST", "post"))
    dentro = [*orden]
    for f in escritura:
        for c in ("", "'", '"'):  # la ruta, suelta o entre comillas, y la opción detrás
            orden += [f"gh api*/pulls{c} {f}*", f"gh api*/pulls{c} * {f}*"]
        orden.append(f"gh api* {f}*/pulls")  # la opción delante
        orden += [f"gh api* {f}*/pulls{c}*" for c in (" ", "'", '"')]
        # dentro de `sh -c` basta una forma más ancha: ahí solo se pierde escribir en un PR
        dentro += [f"gh api*/pulls* {f}*", f"gh api* {f}*/pulls*"]
    # `*sh -*c ` son `sh -c`, `bash -lc`, `/bin/zsh -c`…; `xargs` con opciones no se quita al casar
    return [*orden, *(f"*sh -*c *{r}" for r in dentro), "xargs*gh*pr create*", "xargs*gh*pr new*"]


def _fusion_indirecta() -> list[str]:
    """Con la fusión apagada, los rodeos de `gh pr merge` y de lo demás que apaga (comentar, editar,
    marcar listo): la opción delante, la API REST y GraphQL, y cualquiera dentro de `sh -c`."""
    verbos = [p.removeprefix("gh pr ") for p in (*_GH_PR_AJENO, "gh pr merge*")]
    orden = [f"gh {a} {v}" for a in ("-* pr", "pr -*") for v in verbos]
    orden += [
        f"gh api*{m}{e}(*"
        for m in ("mergePullRequest", "enablePullRequestAutoMerge", "enqueuePullRequest")
        for e in ("", " ")
    ]
    # REST: sin opción de escritura, `…/pulls/N/merge` solo dice si ya está fusionado
    escritura: tuple[str, ...] = ("-f", "-F", "--field", "--raw-field", "--input")
    escritura += tuple(f"{o}*{m}" for o in ("-X", "--method") for m in ("PUT", "put"))
    for f in escritura:
        orden += [f"gh api*/pulls/*/merge* {f}*", f"gh api* {f}*/pulls/*/merge*"]
    dentro = [*_GH_PR_AJENO, "gh pr merge*", *orden]
    return [*orden, *(f"*sh -*c *{r}" for r in dentro)]


def _admin_indirecto() -> list[str]:
    """Con la fusión encendida, `--admin` tampoco por un rodeo."""
    formas = ("gh pr merge", "gh -* pr merge", "gh pr -* merge")
    directas = [f"{f}*--admin*" for f in formas]
    return [*directas, *(f"*sh -*c *{r}" for r in directas)]


def reglas_git(git: GitPermisos) -> tuple[list[str], list[str]]:
    """Reglas `allow` y `deny` de git push y gh de un proyecto.

    Lo que el proyecto permite pasa sin preguntar; lo que desactiva se deniega (no «se pregunta»:
    una sesión sin nadie delante no puede responder). El push forzado y borrar ramas remotas se
    deniegan siempre (`reglas_deny`)."""
    allow: list[str] = []
    deny: list[str] = []
    if git.push:
        for op in _PUSH_OPCIONES:
            allow += [f"git push {op}".rstrip()]  # sin remoto: sube la rama a su upstream
            allow += [f"git push {op}{git.remote}", f"git push {op}{git.remote} *"]
    else:
        deny += [f"{pref}*" for pref in _PREFIJOS_PUSH]
    # `-c`/`--config-env` antes de `push` (`-c remote.origin.mirror=true`…)
    # cambia a dónde y cómo sube sin que lo vea ninguna otra regla; `git -C * push` también casa
    # `git -C x -c … push`.
    deny += ["git -c*push*", "git -C * -c*push*", "git*--config-env*push*"]
    # Nada de saltarse los hooks de git, vaya donde vaya la opción
    deny += [f"{pref}*--no-verify*" for pref in _PREFIJOS_PUSH]
    # `xargs` (Claude Code lo quita antes de casar) añade argumentos que ninguna regla ve:
    # `echo +feat:main | xargs git push origin` casaría con `git push origin`
    deny += ["xargs*git*push*", "xargs*gh*pr merge*"]
    # El token de gh no se imprime ni se lee
    deny += ["gh auth status*-t*", "gh auth status*--show-token*", "gh auth token*"]
    # `git remote` de escritura y descartar el stash (irreversible, en un checkout compartido)
    for pref in ("git", "git -C *"):
        for o in ("set-url", "add", "rename", "remove", "rm"):
            # `-v`/`--verbose` delante no cambia lo que hace el subcomando
            deny += [f"{pref} remote {o}*", f"{pref} remote -v* {o}*"]
            deny.append(f"{pref} remote --verbose* {o}*")
        deny += [f"{pref} stash {o}*" for o in ("clear", "drop")]
        # Opciones de órdenes permitidas que ejecutan otro programa. git acepta la opción
        # abreviada (`--upload-pac`, `--exe`): se deniega desde el primer prefijo sin ambigüedad
        deny += [f"{pref} {o}*--upl*" for o in ("fetch", "pull")]
        deny += [f"{pref} push*--rece*", f"{pref} push*--exe*"]
        deny += [f"{pref} rebase*--ex*", f"{pref} rebase* -x*"]
    # Push forzado de cualquier rama (no solo de main): una rama que se reescribe se rehace nueva
    for pref in _PREFIJOS_PUSH:
        deny += [f"{pref}*--force*", f"{pref} -f*", f"{pref}* -f*"]
        deny += [f"{pref} -{a}f*" for a in "uqvn"] + [f"{pref}* -{a}f*" for a in "uqvn"]
    # Scroll Builder publica sin PR: no hay ajuste que lo permita (`new` es un alias de `create`)
    deny += _pr_indirecto()
    if git.push or git.merge:
        allow += [*_GH_PR_LECTURA, *_GH_LECTURA]
    if git.merge:
        allow += [*_GH_PR_AJENO, "gh pr merge*"]
        deny += _admin_indirecto()  # se salta las protecciones de la rama
    else:
        deny += [*_GH_PR_AJENO, "gh pr merge*", *_fusion_indirecta()]
    return [f"Bash({r})" for r in dict.fromkeys(allow)], [f"Bash({r})" for r in dict.fromkeys(deny)]


def ordenes_git_denegadas(git: GitPermisos) -> list[str]:
    """Las órdenes de git y gh que un run no puede lanzar, sin el envoltorio `Bash(…)`: las mismas
    de un run de Claude, para los motores que casan la orden por texto (OpenCode)."""
    deny = [*reglas_git(git)[1], *(r for r in reglas_deny() if " push" in r)]
    return list(dict.fromkeys(r.removeprefix("Bash(").removesuffix(")") for r in deny))


def reglas_deny(
    protegidas: tuple[Path, ...] = (),
    servicios: tuple[str, ...] | list[str] = ("bandeja",),
    rutas: tuple[str, ...] | list[str] = (),
    con_guarda_limpieza: bool = True,
) -> list[str]:
    """Reglas `deny`. `con_guarda_limpieza`: el plugin del run trae la guarda de limpieza (sin ella,
    `reglas_nucleo` pasa False y vuelven las reglas de worktree --force y branch -D)."""
    deny: list[str] = []
    for pref in ("git push", "git -C * push"):
        for rama in _RAMAS_PROTEGIDAS:
            deny.append(f"Bash({pref}*+{rama}*)")  # refspec con «+» = forzado
            for f in ("--force", "-f"):
                deny += [
                    f"Bash({pref} {f}*{rama}*)",
                    f"Bash({pref} * {f}*{rama}*)",
                    f"Bash({pref} *{rama}* {f}*)",
                ]
    for pref in ("git push", "git -C * push"):
        # Red de seguridad por texto: no sustituye a proteger las ramas en el remoto
        deny += [
            f"Bash({pref}*--mirror*)",
            f"Bash({pref}*+*)",
            f"Bash({pref}*--delete*)",
            f"Bash({pref}* :*)",
            f"Bash({pref} origin -*)",
            f"Bash({pref} origin * -*)",
        ]
    for pref in ("git", "git -C *"):
        deny.append(f"Bash({pref} reset --hard*)")
    # `git worktree remove --force` y `git branch -D`: con la guarda del plugin (`GUARDA_LIMPIEZA`)
    # no se deniegan por texto, pasan solo si la guarda comprueba que no se pierde
    # trabajo (sus formas están en `allow`: `git worktree *`, `git branch*` y sus `git -C *`). Sin
    # ella no hay quien lo compruebe: se deniegan como antes.
    if not con_guarda_limpieza:
        for pref in ("git", "git -C *"):
            deny += [
                f"Bash({pref} worktree remove*--force*)",
                # con espacio delante: `*-f*` deniega también `worktree remove ../rama-final`
                f"Bash({pref} worktree remove -f*)",
                f"Bash({pref} worktree remove * -f*)",
                f"Bash({pref} branch -D*)",
                f"Bash({pref} branch * -D*)",
                f"Bash({pref} branch -d -f*)",
                f"Bash({pref} branch*--delete*--force*)",
            ]
    for flags in (
        *("-rf", "-fr", "-r -f", "-f -r", "--recursive --force", "--force --recursive"),
        *("-Rf", "-fR", "-R -f", "-f -R"),  # `-R` es lo mismo que `-r`
    ):
        for destino in (
            *_RM_PELIGROSOS,
            *(str(p) for p in protegidas),
            *(f"{p}/" for p in protegidas),
        ):
            deny.append(f"Bash(rm {flags} {destino})")
    deny += ["Bash(find * -delete*)", "Bash(find * -exec rm*)"]
    # `rg --pre <programa>` lanza un programa por cada fichero (`--pre-glob` sí pasa)
    deny += [f"Bash(rg {a}--pre{s}*)" for a in ("", "* ") for s in (" ", "=")]
    for accion in ("stop", "disable", "mask"):
        for srv in servicios:
            deny.append(f"Bash(systemctl --user {accion} {srv}*)")
    for herr in ("Edit",):  # `Edit(...)` ya cubre a Write; una regla `Write(...)` no casa
        deny += [f"{herr}(~/.claude/{p})" for p in _CLAUDE_PROTEGIDO]
        deny += [f"{herr}({p})" for p in rutas]
    return deny


def _para_bash(ruta: Path) -> list[str]:
    """Cómo se nombra una ruta en una orden: desde el home (`~/…`, `$HOME/…` y la absoluta llevan
    esa cola). Un fichero suelto del home se deniega con `~/` o entero, nunca por el nombre solo:
    un proyecto puede tener su propio `auth.json` u `opencode.json`."""
    casa = Path.home()
    if not ruta.is_relative_to(casa):
        return [str(ruta)]
    rel = ruta.relative_to(casa)
    return [str(rel)] if len(rel.parts) > 1 else [str(ruta), f"~/{rel}"]


def _como_se_nombra(ruta: Path) -> list[Path]:
    """La ruta, la de destino si pasa por un enlace y la que usa ese enlace. La config guarda las
    rutas ya resueltas: con `~/.config` enlazada, `~/.config/bandeja/…` hay que rehacerla."""
    formas = [ruta, ruta.resolve()]
    reales = [p for real in carpetas_reales()[:1] for p in (real, real.parent)]
    for base in (dir_config(), dir_config().parent, *reales, Path.home()):
        real = base.resolve()
        if real != base and formas[1].is_relative_to(real):
            formas.append(base / formas[1].relative_to(real))
    return list(dict.fromkeys(formas))


def _ficheros_secretos(cfg: Config) -> list[Path]:
    """Los de esta bandeja y, en la prueba, también los de la instalación de verdad."""
    ficheros = [cfg.auth_path, cfg.claves_opencode, cfg.push]
    for real in carpetas_reales()[:1]:
        ficheros += [real / "auth.json", real / "webpush.json"]
    return ficheros


def secretos_rutas(cfg: Config) -> list[Path]:
    """Las mismas rutas secretas, como rutas (para la sandbox de Codex)."""
    ficheros = _ficheros_secretos(cfg)
    carpetas = [dir_config() / "secretos", cfg.auth_path.parent / "secretos"]
    carpetas += [real / "secretos" for real in carpetas_reales()[:1]]
    carpetas += [f.parent for f in (cfg.claves_path, *ficheros) if f.parent.name == "secretos"]
    return list(dict.fromkeys([*ficheros, *carpetas]))


def secretos_deny(cfg: Config) -> list[str]:
    """Lo secreto de la bandeja que una sesión no lee ni nombra en Bash: el login (con su clave se
    firma la cookie de la web), las claves de OpenCode y del push y las carpetas de secretos (ahí
    está el token del túnel) y la credencial de Codex. Por ruta, no por nombre. De mejor esfuerzo,
    como las claves."""
    ficheros = (*_ficheros_secretos(cfg), codex.casa() / "auth.json")
    carpetas = [r for r in secretos_rutas(cfg) if r.name == "secretos"]
    reglas: list[str] = []
    for ruta in (f for fichero in ficheros for f in _como_se_nombra(fichero)):
        reglas += [f"Read(/{ruta})", *(f"Bash(*{t}*)" for t in _para_bash(ruta))]
    for carpeta in (f for c in carpetas for f in _como_se_nombra(c)):
        reglas += [f"Read(/{carpeta}/**)", *(f"Bash(*{t}*)" for t in _para_bash(carpeta))]
    return list(dict.fromkeys(reglas))


def reglas_nucleo(
    cfg: Config,
    data: Path,
    repo: Path | None,
    scope: str | None = None,
    store: Store | None = None,
    allow_extra: Sequence[str] = (),
    deny_extra: Sequence[str] = (),
    sesion: str | None = None,
) -> dict[str, Any]:
    """`permissions` del `--settings` de cada run de la bandeja. `scope` es el proyecto del run:
    de él salen los permisos de git y gh (`cfg.git_de` y, encima, el override de Ajustes del
    proyecto guardado en el `store`); sin él, el estándar. `allow_extra` y `deny_extra`
    son las reglas que añaden las extensiones (`Extension.permisos_allow` y `permisos_deny`).
    `sesion` es la conversación del run: sus permisos concedidos y los «siempre»
    (`pedir_permiso.py`) se suman al `allow`, salvo los que una `deny` cubra."""
    # `Edit(...)` ya cubre a Write; las reglas `Write(...)` de `herramientas()` no casan
    allow = [r for r in herramientas(data, repo) if not r.startswith("Write(")]
    allow.append(PREGUNTAR)  # las preguntas con botones de la bandeja
    allow.append(MOSTRAR)  # los visuales que Claude enseña al usuario
    allow.append(PEDIR_PERMISO)  # pedir una regla estrecha al usuario en vez de rendirse
    allow.append(BLOQUEO_PC)  # avisar de lo que solo el usuario puede hacer en su PC
    allow.append(CREAR_PROYECTO)  # crear un proyecto cuando el usuario lo pide
    allow.append(COLA)  # publicar por la cola, si la persona la encendió
    allow.append(QUITAR_PROYECTO)  # solo deja la tarjeta: se hace al pulsar el botón
    allow += [f"Edit({_abs(p)})" for p in carpetas_escribibles(cfg, data, repo)]
    allow += [f"Bash({c})" for c in _BASH_PERMITIDO]
    # Un prefijo de variable impide casar la regla; con la ruta literal, sin `*`
    allow += [f"Bash({c})" for c in _BANDEJA]
    allow += [f"Bash(BANDEJA_DATA_DIR={data} {c})" for c in _BANDEJA]
    allow_git, deny_git = reglas_git(git_proyectos.efectivo(cfg, store, scope))
    allow += allow_git
    allow += allow_extra
    # Nunca `rm -rf` sobre el home, el repo de datos ni las carpetas de los proyectos
    protegidas = (Path.home(), data, carpeta_propia(), *(s.repo for s in cfg.scopes.values()))
    # Sin esto, `cd ../_worktrees/x && …` o `cd /tmp && …` (fuera del cwd) se bloquea aunque `cd`
    # esté permitido: Claude Code no deja cambiar a una carpeta que no sea de trabajo.
    carpetas = [str(p) for p in carpetas_escribibles(cfg, data, repo) if p not in (data, repo)]
    # El store se lee y escribe con `bandeja tablero`, nunca abriendo el SQLite a mano (las
    # extensiones pueden guardar datos personales de terceros). De mejor esfuerzo.
    sqlite = [f"Read(**/{cfg.store_path.name}*)", f"Bash(*{cfg.store_path.name}*)"]
    # La cola: quién aprobó qué no se lee ni se escribe a mano.
    sqlite += ["Read(**/cola/cola.db*)", "Bash(*cola/cola.db*)"]
    # Las claves de los proveedores (voz…): ni leerlas ni copiarlas.
    claves = [
        f"Read(/{cfg.claves_path})",  # `//ruta` = absoluta
        f"Read(**/{cfg.claves_path.name})",
        f"Bash(*{cfg.claves_path.name}*)",
        *secretos_deny(cfg),
    ]
    guarda = cfg.plugin_dir is not None and (cfg.plugin_dir / GUARDA_LIMPIEZA).is_file()
    rutas = [
        *cfg.rutas_protegidas,
        *rutas_de_plugin_protegidas(cfg, carpetas_escribibles(cfg, data, repo)),
    ]
    deny = reglas_deny(protegidas, cfg.servicios_protegidos, rutas, guarda)
    deny_final = list(dict.fromkeys([*deny, *deny_git, *sqlite, *claves, *deny_extra]))
    if store is not None:  # Lo que el usuario concedió; la deny gana siempre
        allow += [
            r
            for r in pedir_permiso.concedidas(store, sesion)
            if pedir_permiso.cubierta_por_deny(r, deny_final) is None
        ]
    return {
        "allow": list(dict.fromkeys(allow)),
        "deny": deny_final,
        "additionalDirectories": carpetas,
    }
