# Prueba en un contenedor limpio

Comprueba que el `.whl` se instala y arranca en un Linux sin git, sin Python y sin `claude`.
No es parte de `pytest` (necesita Docker y red). Se lanza a mano:

```bash
cd bandeja && uv build
d=$(mktemp -d) && cp tests/contenedor/* dist/*.whl "$(command -v uv)" "$d" && docker build -t bandeja-limpio "$d"
docker run --rm bandeja-limpio                       # Python que elija uv
docker run --rm -e UV_PYTHON=3.13 bandeja-limpio     # Python 3.13 fijo
```

Pasos: instalar el `.whl`; `doctor` debe fallar sin `claude`; `init` debe fallar con `claude` sin sesión;
con una sesión simulada (un `claude` falso que solo contesta `auth status`), `init`, `serve`,
`/api/yo` sin login → 401, login malo → 401, login bueno → 200 y `doctor` en verde.
Vale cualquier versión del `.whl` (`bandeja-*.whl`); en la carpeta del `docker build` debe haber solo uno.

## El instalador de un comando (`install.sh`)

A mano (Docker y red): Ubuntu 24.04, Debian 12, Fedora y Alpine, con y sin terminal.

```bash
uv build --wheel && python3 tests/contenedor/instalador.py   # o solo: … instalador.py debian
```
