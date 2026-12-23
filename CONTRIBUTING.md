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

`./ci-local.sh` runs the same steps as CI on a clean clone of your last commit.

## Core, plugin or extension?

- **Plugin** (most new views): build it with `scrollbuilder plugin nuevo <id>` and publish it from your own
  GitHub account with `scrollbuilder plugin publicar <id>`. It is public by default and shows up in everybody's
  catalogue. No pull request and no permission needed.
- **Extension**: Python code for your own setup (routes, providers, scheduled jobs, rules). It lives in
  your own package, outside this repository. See [docs/extensiones.md](docs/extensiones.md).
- **Core** (`src/bandeja/`): bug fixes (with a test) and improvements useful to everybody.

For a large change, open an issue first. If a change is visible, attach before/after screenshots. The UI and docs are in Spanish; code identifiers mix Spanish
(domain) and English. Follow [DESIGN.md](DESIGN.md) for anything visible. Never commit secrets or
personal data.

## This repository is a mirror

Development happens in a source repository and is exported here. A pull request is therefore not
merged with the button: accepted changes are applied to the source, **keeping your authorship**, and
arrive here with the next export. The pull request is then closed with a note.

Contributions are accepted under the [MIT license](LICENSE).

---

## En español

`uv sync` y las cuatro comprobaciones de arriba (no hace falta cuenta de Claude). Una vista nueva
va como **plugin**, publicada en tu cuenta (`scrollbuilder plugin nuevo`); al núcleo van los arreglos (con test) y lo útil para cualquiera. Si el cambio
se ve, adjunta capturas de antes y después. Este repositorio es un
espejo: lo aceptado se incorpora en la fuente conservando tu autoría y llega con la siguiente
exportación. Las aportaciones se publican con licencia MIT.
