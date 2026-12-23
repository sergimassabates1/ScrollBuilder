"""La entrada de un `claude` que sobrevive al reinicio del núcleo.

`python entrada_viva.py <fifo> <claude> <args…>` deja un proceso pequeño que pasa lo que llega a la
FIFO (una tubería con nombre) al stdin de `claude`, y se convierte en `claude` (mismo pid). Con una
tubería normal, al morir el núcleo se cerraba: lo que el usuario escribía después de un despliegue
esperaba a que acabara todo el trabajo en marcha. Con la FIFO, el núcleo nuevo la abre y sigue
escribiendo. El stdin de `claude` se cierra con el byte `FIN`, que nunca sale en una línea de JSON.

Se ejecuta como fichero suelto, con `-I -S`: solo biblioteca estándar.
"""

import contextlib
import os
import select
import sys

FIN = b"\x04"
REVISAR_MS = 30_000  # cada cuánto mira si `claude` sigue, por si el sistema no avisa de su salida


def pasar(fifo: int, salida: int, claude: int) -> None:
    """De la FIFO al stdin de `claude` hasta `FIN` o hasta que `claude` salga. Guarda lo que
    `claude` aún no ha leído, para que el núcleo no se quede esperando al escribir."""
    os.set_blocking(fifo, False)
    os.set_blocking(salida, False)
    pendiente = bytearray()
    fin = False
    while pendiente or not fin:
        sondeo = select.poll()
        # Sin pedir nada, avisa igual (POLLERR) cuando nadie lee ya: `claude` ha salido.
        sondeo.register(salida, select.POLLOUT if pendiente else 0)
        if not fin:
            sondeo.register(fifo, select.POLLIN)
        listos = sondeo.poll(REVISAR_MS)
        if not listos:
            try:
                os.kill(claude, 0)
            except ProcessLookupError:
                return
        for fd, evento in listos:
            if fd == fifo:
                with contextlib.suppress(BlockingIOError):
                    datos, corte, _ = os.read(fifo, 65536).partition(FIN)
                    pendiente += datos
                    fin = bool(corte)
            elif evento & (select.POLLERR | select.POLLHUP | select.POLLNVAL):
                return
            elif evento & select.POLLOUT:
                try:
                    del pendiente[: os.write(salida, pendiente)]
                except BlockingIOError:
                    pass
                except BrokenPipeError:
                    return


def main(ruta: str, argv: list[str]) -> None:
    # También para escribir: así nunca ve el final aunque no quede ningún núcleo conectado.
    fifo = os.open(ruta, os.O_RDWR | os.O_NOFOLLOW)
    lee, escribe = os.pipe()
    claude = os.getpid()  # el mismo tras el exec
    hijo = os.fork()
    if hijo == 0:
        if os.fork():  # el nieto queda huérfano: `claude` no ve un hijo que no es suyo
            os._exit(0)
        try:
            os.close(lee)
            nulo = os.open(os.devnull, os.O_RDWR)
            for fd in (0, 1, 2):  # no retiene el log del run
                os.dup2(nulo, fd)
            pasar(fifo, escribe, claude)
        finally:
            os._exit(0)
    os.waitpid(hijo, 0)
    os.dup2(lee, 0)
    os.execvp(argv[0], argv)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
