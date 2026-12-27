"""`generar()`: la interfaz única del generador de imágenes concepto.

Valida la petición, elige el proveedor (el activo en Integraciones, salvo que se pase otro),
comprueba el tope mensual **antes** de llamar, escribe cada PNG con un `.json` de metadatos al lado
y anota la llamada en el registro del mes (también la fallida, con lo que pudo cobrar). Dos
llamadas a la vez pueden pasarse del tope en una petición como mucho: no se bloquea el fichero
durante el minuto que tarda una imagen.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bandeja import i18n
from bandeja.imagen import local, proveedores, registro
from bandeja.imagen.proveedores import (
    CALIDADES,
    TIPOS_REFERENCIA,
    ErrorProveedor,
    Peticion,
    Proveedor,
)

if TYPE_CHECKING:
    from bandeja.integraciones import Integraciones

log = logging.getLogger(__name__)
# Carpeta de trabajo de la bandeja (`mostrar`); la misma que lee `bandeja.visuales`.
SALIDA_POR_DEFECTO = Path("/tmp/bandeja-imagen")
PROMPT_MAX = 4000
N_MAX = 4
REFERENCIAS_MAX = 8
REFERENCIA_MAX_BYTES = 25 * 1024 * 1024
LADO_MIN, LADO_MAX = 256, 3840
# El tope se pone en euros y los proveedores cobran en dólares. Un cambio fijo y por arriba (no el
# del día): el tope se juzga con una estimación y es mejor que corte antes que después.
USD_A_EUR = 0.95
_TAMANO = re.compile(r"^(\d{2,4})x(\d{2,4})$")
_EMPRESA = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_REGISTRO = threading.Lock()  # las líneas de una tanda en paralelo, de una en una


class ErrorImagen(RuntimeError):
    """Algo que impide generar; el texto se le enseña tal cual a quien llamó."""


class PeticionInvalida(ErrorImagen, ValueError):
    """La petición no vale (prompt vacío, n fuera de rango, una referencia que no existe…)."""


class SinProveedor(ErrorImagen):
    """No hay proveedor de imagen activo (o no tiene clave)."""


class TopeAlcanzado(ErrorImagen):
    """Con esta petición se pasaría del tope mensual: no se llama."""


@dataclass(frozen=True)
class Resultado:
    ruta: Path
    proveedor: str
    modelo: str
    segundos: float
    coste_usd: float  # estimado, por imagen
    prompt: str
    referencias: tuple[str, ...]
    calidad: str
    tamano: str
    empresa: str | None

    def a_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["ruta"] = str(self.ruta)
        d["referencias"] = list(self.referencias)
        return d


def eur(usd: float) -> float:
    return usd * USD_A_EUR


def euros(valor: float) -> str:
    """«2,00 €» («€2.00» en inglés): como lo lee el usuario."""
    return f"€{valor:.2f}" if i18n.idioma() == "en" else f"{valor:.2f} €".replace(".", ",")


def _tamano(tamano: str) -> tuple[int, int]:
    m = _TAMANO.match(str(tamano).strip())
    if not m:
        mal = i18n.t("tamano debe ser ANCHOxALTO, p. ej. 1024x1024 (no {0})")
        raise PeticionInvalida(mal.format(repr(tamano)))
    ancho, alto = int(m.group(1)), int(m.group(2))
    for lado in (ancho, alto):
        if lado % 16:
            raise PeticionInvalida(i18n.t("tamano: ancho y alto deben ser múltiplos de 16"))
        if not LADO_MIN <= lado <= LADO_MAX:
            lados = i18n.t("tamano: cada lado entre {0} y {1} px")
            raise PeticionInvalida(lados.format(LADO_MIN, LADO_MAX))
    if max(ancho, alto) > 3 * min(ancho, alto):
        raise PeticionInvalida(i18n.t("tamano: la proporción no puede pasar de 3:1"))
    return ancho, alto


def _referencias(referencias: Sequence[Path | str]) -> tuple[Path, ...]:
    if len(referencias) > REFERENCIAS_MAX:
        raise PeticionInvalida(i18n.t("como mucho {0} referencias").format(REFERENCIAS_MAX))
    out = []
    for r in referencias:
        ruta = Path(r).expanduser()
        if ruta.suffix.lower().lstrip(".") not in TIPOS_REFERENCIA:
            mal = i18n.t("la referencia debe ser una imagen png, jpg o webp: {0}")
            raise PeticionInvalida(mal.format(ruta))
        if not ruta.is_file():
            raise PeticionInvalida(i18n.t("la referencia no existe: {0}").format(ruta))
        tamano = ruta.stat().st_size
        if not 0 < tamano <= REFERENCIA_MAX_BYTES:
            mal = i18n.t("la referencia está vacía o supera 25 MB: {0}")
            raise PeticionInvalida(mal.format(ruta))
        out.append(ruta.resolve())
    return tuple(out)


def peticion(
    prompt: str,
    referencias: Sequence[Path | str],
    n: int,
    calidad: str,
    tamano: str,
) -> Peticion:
    if not isinstance(prompt, str) or not prompt.strip():
        raise PeticionInvalida(i18n.t("prompt no puede estar vacío"))
    if len(prompt) > PROMPT_MAX:
        raise PeticionInvalida(i18n.t("prompt supera {0} caracteres").format(PROMPT_MAX))
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= N_MAX:
        raise PeticionInvalida(i18n.t("n debe ser un entero de 1 a {0}").format(N_MAX))
    if calidad not in CALIDADES:
        o = i18n.t(" o ")
        raise PeticionInvalida(i18n.t("calidad debe ser {0}").format(o.join(CALIDADES)))
    ancho, alto = _tamano(tamano)
    return Peticion(
        prompt=prompt.strip(),
        referencias=_referencias(referencias),
        n=n,
        calidad=calidad,  # type: ignore[arg-type]
        ancho=ancho,
        alto=alto,
    )


def _proveedor(
    proveedor: Proveedor | str | None, integ: Integraciones | None
) -> tuple[Proveedor, float]:
    """El proveedor y su tope mensual en euros."""
    from bandeja.imagen.catalogo import TOPE_DEFECTO_EUR, desde_entorno

    if proveedor is not None and not isinstance(proveedor, str):
        tope = integ.tope_eur(proveedor.nombre) if integ is not None else TOPE_DEFECTO_EUR
        return proveedor, tope
    if proveedor == "falso":
        return proveedores.Falso(), TOPE_DEFECTO_EUR
    integ = integ if integ is not None else desde_entorno()
    nombre = proveedor if isinstance(proveedor, str) else integ.imagen_activa()
    if nombre is None:
        raise SinProveedor(
            i18n.t(
                "No hay proveedor de imagen activo: dalo de alta y actívalo en Integraciones de "
                "la bandeja."
            )
        )
    conf = integ.proveedor(nombre)
    if nombre == local.NOMBRE:  # tu servidor: sin clave obligatoria y sin coste
        try:
            return local.Local(conf.get("urlBase"), conf.get("clave"), conf.get("modelo")), 0.0
        except ValueError as exc:
            raise SinProveedor(str(exc)) from None
    if not conf.get("clave"):
        sin = i18n.t("{0} no tiene clave: pégala en Integraciones de Scroll Builder.")
        raise SinProveedor(sin.format(nombre))
    try:
        p = proveedores.crear(nombre, str(conf["clave"]), conf.get("modelo"))
    except (KeyError, ValueError) as exc:
        raise SinProveedor(str(exc).strip("'\"")) from None
    return p, integ.tope_eur(nombre)


def _registro(carpeta: Path | None) -> Path:
    """Dónde se anota el gasto: la que se pase, `BANDEJA_IMAGEN_REGISTRO` o `<datos>/imagenes`."""
    return carpeta if carpeta is not None else registro.carpeta_por_defecto()


# De qué imagen es cada PNG generado. Junto al PNG queda `<png>.origen.json` y, aparte, un
# registro con el sha256 de su contenido: así una copia que perdió el fichero de al lado sigue
# saliendo «generada». Lo escribe el generador, así que todo lo que genera imágenes lo
# comparte. Lo lee `bandeja.visuales` al enseñar una imagen.
SUFIJO_ORIGEN = ".origen.json"
REGISTRO_ORIGEN = "generadas.jsonl"
MODELO_ORIGEN_MAX = 80
_REGISTRO_LINEAS = 5000  # las últimas que se leen


def registro_origen() -> Path:
    salida = os.environ.get("BANDEJA_IMAGEN_SALIDA")
    return Path(salida or SALIDA_POR_DEFECTO) / REGISTRO_ORIGEN


def marcar_generada(ruta: Path, modelo: str, datos: bytes) -> None:
    """Deja constancia de que `datos` (el PNG de `ruta`) lo generó `modelo`."""
    modelo = modelo[:MODELO_ORIGEN_MAX]
    dato = {"origen": "generada", "modelo": modelo}
    _escribir(
        ruta.with_name(ruta.name + SUFIJO_ORIGEN), json.dumps(dato, ensure_ascii=False).encode()
    )
    huella = {"sha256": hashlib.sha256(datos).hexdigest(), "modelo": modelo}
    destino = registro_origen()
    destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with destino.open("a", encoding="utf-8") as f:
        f.write(json.dumps(huella) + "\n")


def modelo_por_huella(sha256: str) -> str | None:
    """El modelo que generó un contenido con ese sha256, o None si no lo generamos."""
    try:
        lineas = registro_origen().read_text("utf-8").splitlines()[-_REGISTRO_LINEAS:]
    except OSError:
        return None
    for linea in reversed(lineas):
        try:
            dato = json.loads(linea)
        except json.JSONDecodeError:
            continue
        if isinstance(dato, dict) and dato.get("sha256") == sha256:
            modelo = dato.get("modelo")
            return modelo if isinstance(modelo, str) and modelo else "?"
    return None


def _escribir(ruta: Path, datos: bytes) -> None:
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(datos)


def generar(
    prompt: str,
    referencias: Sequence[Path | str] = (),
    n: int = 1,
    calidad: str = "media",
    tamano: str = "1024x1024",
    empresa: str | None = None,
    *,
    salida: Path | None = None,
    proveedor: Proveedor | str | None = None,
    integraciones: Integraciones | None = None,
    registro_dir: Path | None = None,
    ahora: datetime | None = None,
) -> list[Resultado]:
    """Genera `n` imágenes (con `referencias`, edita a partir de ellas) y devuelve sus rutas y
    metadatos. `calidad` «media» es el borrador rápido; «alta», la versión casi final. Errores:
    `PeticionInvalida`, `SinProveedor`, `TopeAlcanzado`, `ErrorProveedor`."""
    tanda = generar_tanda(
        [prompt],
        referencias,
        n,
        calidad,
        tamano,
        empresa,
        salida=salida,
        proveedor=proveedor,
        integraciones=integraciones,
        registro_dir=registro_dir,
        ahora=ahora,
    )
    return tanda.resultados[0]


@dataclass(frozen=True)
class Tanda:
    """Lo que dio una tanda, en el orden de sus prompts: las imágenes de cada uno ([] si falló) y
    su error (None si salió). `segundos`, el reloj de pared de toda la tanda."""

    resultados: list[list[Resultado]]
    errores: list[ErrorProveedor | None]
    segundos: float


def generar_tanda(
    prompts: Sequence[str],
    referencias: Sequence[Path | str] = (),
    n: int = 1,
    calidad: str = "media",
    tamano: str = "1024x1024",
    empresa: str | None = None,
    *,
    salida: Path | None = None,
    proveedor: Proveedor | str | None = None,
    integraciones: Integraciones | None = None,
    registro_dir: Path | None = None,
    ahora: datetime | None = None,
) -> Tanda:
    """Varias direcciones a la vez: un hilo por prompt, `n` imágenes de cada uno, como
    mucho `N_MAX` en total. El tope se juzga con la estimación de la tanda entera antes de lanzar
    ninguna. Si alguna falla, las demás salen igual y su error va en `errores`; si fallan todas,
    se lanza el primer error."""
    if not isinstance(prompts, (list, tuple)) or not 1 <= len(prompts) <= N_MAX:
        raise PeticionInvalida(i18n.t("prompts debe ser una lista de 1 a {0} textos").format(N_MAX))
    pets = [peticion(p, referencias, n, calidad, tamano) for p in prompts]
    if len(pets) * n > N_MAX:
        mal = i18n.t("como mucho {0} imágenes por llamada (prompts por n)")
        raise PeticionInvalida(mal.format(N_MAX))
    if empresa is not None and not _EMPRESA.match(str(empresa)):
        raise PeticionInvalida(i18n.t("empresa debe ser el id de un scope (minúsculas y guiones)"))
    prov, tope = _proveedor(proveedor, integraciones)
    carpeta_registro = _registro(registro_dir)
    ahora = ahora or datetime.now(UTC)
    estimados = [prov.estimar_usd(pet) for pet in pets]
    estimado = sum(estimados)
    gastado = eur(registro.gasto_mes(carpeta_registro, ahora).get(prov.nombre, {}).get("usd", 0.0))
    if estimado > 0 and gastado + eur(estimado) > tope + 1e-9:
        tope_alcanzado = i18n.t(
            "Tope mensual de {0} alcanzado: {1}. Llevas {2} este mes y esta petición costaría "
            "unos {3}. Si hace falta, súbelo en Integraciones de Scroll Builder."
        )
        raise TopeAlcanzado(
            tope_alcanzado.format(prov.nombre, euros(tope), euros(gastado), euros(eur(estimado)))
        )
    carpeta = salida or SALIDA_POR_DEFECTO / f"{ahora.astimezone(UTC):%Y-%m-%d}"

    def una(i: int) -> list[Resultado]:
        # Cada hilo con su copia: `ultimo_coste_usd` es de la última llamada de esa instancia.
        p = prov if len(pets) == 1 else copy.copy(prov)
        return _llamar(p, pets[i], estimados[i], empresa, carpeta, carpeta_registro, ahora)

    t0 = time.monotonic()
    resultados: list[list[Resultado]] = []
    errores: list[ErrorProveedor | None] = []
    if len(pets) == 1:
        resultados.append(una(0))  # sin hilo: el error sube tal cual, como siempre
        errores.append(None)
    else:
        with ThreadPoolExecutor(max_workers=len(pets), thread_name_prefix="imagen") as ex:
            futuros = [ex.submit(una, i) for i in range(len(pets))]
        for f in futuros:
            try:
                resultados.append(f.result())
                errores.append(None)
            except ErrorProveedor as exc:
                resultados.append([])
                errores.append(exc)
    segundos = round(time.monotonic() - t0, 2)
    if all(e is not None for e in errores):
        raise errores[0]  # type: ignore[misc]
    return Tanda(resultados, errores, segundos)


def _llamar(
    prov: Proveedor,
    pet: Peticion,
    estimado: float,
    empresa: str | None,
    carpeta: Path,
    carpeta_registro: Path,
    ahora: datetime,
) -> list[Resultado]:
    """Una llamada al proveedor: la anota en el registro (también si falla) y escribe sus PNG."""
    modelo = prov.modelo_para(pet)  # con un perfil (OpenRouter), el de la calidad pedida
    linea: dict[str, Any] = {
        "proveedor": prov.nombre,
        "modelo": modelo,
        "n": pet.n,
        "calidad": pet.calidad,
        "tamano": f"{pet.ancho}x{pet.alto}",
        "referencias": len(pet.referencias),
        "empresa": empresa,
        "costeEstimadoUsd": estimado,
    }
    t0 = time.monotonic()
    try:
        imagenes = prov.generar(pet)
    except ErrorProveedor as exc:
        segundos = round(time.monotonic() - t0, 2)
        # Un 4xx no cobra. Si falló después de generar (timeout, respuesta rota, 2.ª tanda), se
        # anota lo ya cobrado o, sin saberlo, la estimación: el tope no se queda corto.
        perdido = 0.0
        if exc.cobrado:
            perdido = exc.coste_usd if exc.coste_usd is not None else estimado
        fallo = {"segundos": segundos, "costeUsd": perdido, "ok": False, "error": str(exc)}
        with _REGISTRO:
            registro.anotar(carpeta_registro, {**linea, **fallo}, ahora)
        raise
    segundos = round(time.monotonic() - t0, 2)
    modelo = getattr(prov, "ultimo_modelo", None) or modelo  # con respaldo, el que generó de verdad
    linea["modelo"] = modelo
    # El coste real si el proveedor lo da; si no, la estimación (por arriba).
    coste = prov.ultimo_coste_usd if prov.ultimo_coste_usd is not None else estimado
    with _REGISTRO:
        registro.anotar(
            carpeta_registro, {**linea, "segundos": segundos, "costeUsd": coste, "ok": True}, ahora
        )
    carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
    base = f"{ahora.astimezone(UTC):%H%M%S}-{uuid.uuid4().hex[:8]}"
    out = []
    for i, png in enumerate(imagenes, 1):
        res = Resultado(
            ruta=carpeta / f"{base}-{i}.png",
            proveedor=prov.nombre,
            modelo=modelo,
            segundos=segundos,
            coste_usd=round(coste / len(imagenes), 4),
            prompt=pet.prompt,
            referencias=tuple(str(r) for r in pet.referencias),
            calidad=pet.calidad,
            tamano=f"{pet.ancho}x{pet.alto}",
            empresa=empresa,
        )
        _escribir(res.ruta, png)
        try:  # ya está pagada: que no se pueda anotar el origen no la tira
            marcar_generada(res.ruta, modelo, png)
        except OSError:
            log.warning(i18n.t("no se pudo anotar el origen de %s"), res.ruta, exc_info=True)
        meta = {**res.a_dict(), "creadoAt": linea.get("at") or ahora.isoformat(timespec="seconds")}
        _escribir(
            res.ruta.with_suffix(".json"), json.dumps(meta, ensure_ascii=False, indent=2).encode()
        )
        out.append(res)
    return out
