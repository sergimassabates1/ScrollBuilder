# Contributing

*Resumen en español al final.*

## Set up and check

You need Python 3.13 (uv downloads it), [uv](https://docs.astral.sh/uv/) and git. You do not need a
Claude account to run the tests: they use a fake `claude`.

```bash
uv sync
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

`./ci-local.sh` runs the same steps as CI on a clean clone of your last commit, browser tests included: it
needs Node and Playwright (it tells you how to install it), or `--sin-navegador` to skip them. `./entrega.py` says how far
your branch is on its way to production and what the next step is.

Browser tests run on Chromium. `SB_MOTOR=webkit` runs the same scripts on Safari's engine, as an iPhone, and
`tests/webkit.sh` runs the short set of main screens that way (run it by hand when you touch `web/`; it needs
`playwright install webkit` once). What that engine cannot measure is skipped with its cause
(`sin_webkit` in `tests/navegador.py`); the workarounds, and why each one, are in `tests/fixtures/motor_webkit/`.

## Core, plugin or extension?

- **Plugin** (most new views): build it with `scrollbuilder plugin nuevo <id>` and publish it from your own
  GitHub account with `scrollbuilder plugin publicar <id>`. It is public by default and shows up in everybody's
  catalogue. No pull request and no permission needed.
- **Extension**: Python code for your own setup (routes, providers, scheduled jobs, rules). It lives in
  your own package, outside this repository. See [docs/extensiones.md](docs/extensiones.md).
- **Core** (`src/bandeja/`): bug fixes (with a test) and improvements useful to everybody.

For a large change, open an issue first. If a change is visible, attach before/after screenshots
**made with invented data**. Follow [DESIGN.md](DESIGN.md) for anything visible.

## Pull requests

The maintainer pushes their own changes straight to `main` after testing them locally; everyone else
goes through a pull request:

- One topic per pull request, from your fork. CI must be green.
- Workflows from outside contributors wait for a maintainer to approve them before they run.
- A maintainer reviews every pull request; a new push needs a new review. The `revision` check stays pending
  until they comment `APROBADO <full commit sha>` (all 40 characters) on the first line.
- Maintainers publish a version by raising `version` in `pyproject.toml` and closing "Sin publicar" in the
  changelog; a workflow tags it after CI passes on `main` and starts the desktop installers on that tag.
  It uses the workflow's own token. Signing is separate (see below): with signers listed and no signing key, the
  workflow leaves the version untagged so that `./tras-publicar.sh` can sign it.
- The macOS check is its own workflow, run on `main` and by hand: GitHub sometimes has no Mac to give it.
  Tagging does not wait for it, but refuses while the last macOS run that actually executed steps failed.
  To clear that, merge a fix (or re-run macOS), then re-run CI on `main`.
- **Signed versions.** Installed copies only update on their own to tags signed with a key listed in
  `src/bandeja/firmantes`. `./tras-publicar.sh` signs when the maintainer's computer has the private key in
  `~/.config/scrollbuilder/firma-versiones`. The key never goes into the repository.
- **With the publish queue on**, the maintainer's computer also tags: the queue runs `./tras-publicar.sh`
  after pushing to `main`, so it does not depend on GitHub running anything. It also creates the Release
  (`installers/release.sh`), and `bandeja cola version-activar` raises the version every 12 hours.
- **If neither ran** (no tag), a maintainer runs `./tras-publicar.sh` from a checkout of the published commit,
  or tags by hand. Take the commit on `main`'s first-parent line that raised the version, check that the last macOS run on
  `main` that executed steps did not fail, and run:

  ```bash
  git fetch origin
  git ls-remote --tags origin refs/tags/vX.Y.Z   # must print nothing
  ./ci-local.sh --ref <commit>                   # must be green; it does not cover macOS or Windows
  git tag vX.Y.Z <commit>
  git push origin refs/tags/vX.Y.Z
  ```

  Pushing the tag yourself starts the desktop installers, which also create the Release. If no run appears,
  create it yourself (below); when GitHub runs workflows again: `gh workflow run installers.yml --ref vX.Y.Z`.
- **Never create a version's Release by hand**: the website's download buttons point at the latest one. Run
  `installers/release.sh vX.Y.Z` (also repairs a Release without installers): it publishes only once the
  Windows and Mac installers (the previous ones unless you pass tried new ones with `--from`), the tag's `.deb`
  and its `install.sh` are on it. It needs `dpkg-deb`.
- Add a line under "Sin publicar" in [CHANGELOG.md](CHANGELOG.md) if users will notice the change.

Never commit secrets or personal data: everything you push, including commit messages, branch names
and pull request text, is public at once and may be cached.

Contributions are accepted under the [MIT license](LICENSE).

---

## En español

`uv sync` y las cuatro comprobaciones de arriba (no hace falta cuenta de Claude). Una vista nueva va
como **plugin**; al núcleo van los arreglos (con test) y lo útil para cualquiera. Un PR por tema, desde
tu copia del repo, con el CI en verde; alguien lo revisa y cada push nuevo se vuelve a revisar. Las
capturas, con datos inventados. Todo lo que subes (también mensajes y nombres de rama) es público al
momento. Las aportaciones se publican con licencia MIT. Si GitHub no ejecuta el flujo que etiqueta una
versión nueva, quien mantiene el repo la etiqueta a mano (los comandos, arriba).
