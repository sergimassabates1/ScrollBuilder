"""`bandeja consumo`: el informe de consumo de la suscripción.

bandeja consumo informe [--semana AAAA-Wnn] [--semanas N] [--out DIR] [--verificar]
bandeja consumo linea-base --desde AAAA-MM-DD --hasta AAAA-MM-DD --out FICHERO
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bandeja import consumo_informe as ci
from bandeja import i18n

if TYPE_CHECKING:
    from bandeja.config import Config


def registrar(sub: Any) -> None:
    c = sub.add_parser("consumo", help=i18n.t("Informe semanal de consumo de la suscripción"))
    acc = c.add_subparsers(dest="action", required=True)
    inf = acc.add_parser("informe", help=i18n.t("Genera el CSV y la página HTML de una semana"))
    inf.add_argument("--semana", help=i18n.t("AAAA-Wnn (por defecto, la semana en curso)"))
    inf.add_argument(
        "--semanas", type=int, default=4, help=i18n.t("Semanas de la tendencia (con la pedida)")
    )
    inf.add_argument(
        "--out", type=Path, help=i18n.t("Carpeta de salida (por defecto, <datos>/consumo)")
    )
    inf.add_argument("--proyectos", type=Path, help=i18n.t("Transcripts de Claude Code"))
    inf.add_argument(
        "--verificar",
        action="store_true",
        help=i18n.t("Cuadra con `bandeja coste` sesión a sesión"),
    )
    inf.add_argument("--base", type=Path, help=i18n.t("CSV de una línea base para comparar"))
    lb = acc.add_parser("linea-base", help=i18n.t("Congela la línea base de un periodo"))
    lb.add_argument("--desde", required=True)
    lb.add_argument("--hasta", required=True, help=i18n.t("Exclusiva (AAAA-MM-DD, 00:00 UTC)"))
    lb.add_argument("--out", type=Path, required=True)
    lb.add_argument("--proyectos", type=Path)


def semana_en_curso() -> str:
    iso = datetime.now(UTC).isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _sacar(datos: dict[str, Any]) -> None:
    print(json.dumps(datos, indent=2, ensure_ascii=False))


def main(args: argparse.Namespace, cfg: Config) -> int:
    fuente = ci.fuente_de(cfg)
    if args.action == "linea-base":
        _sacar(ci.linea_base(fuente, args.desde, args.hasta, args.out, proyectos=args.proyectos))
        return 0
    try:
        resumen = ci.generar(
            fuente,
            args.semana or semana_en_curso(),
            args.out or cfg.data_dir / ci.CARPETA,
            semanas=args.semanas,
            proyectos=args.proyectos,
            verificar_con_coste=args.verificar,
            base=args.base,
        )
    except ValueError as exc:
        print(f"{i18n.t('error')}: {exc}")
        return 2
    _sacar(resumen)
    return 0 if resumen.get("verificacion", {"cuadra": True})["cuadra"] else 1
