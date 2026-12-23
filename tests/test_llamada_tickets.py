"""Tickets de un solo uso de la llamada: caducan, no se repiten y no crecen sin tope."""

from bandeja.llamada.tickets import Tickets


def test_un_ticket_se_canjea_una_vez_y_caduca() -> None:
    t = Tickets(vida_s=60, maximo=5)
    ahora = [100.0]
    cfg = {"x": 1}
    a = t.emitir(cfg, reloj=lambda: ahora[0])
    assert t.canjear(a, reloj=lambda: ahora[0]) is cfg
    assert t.canjear(a, reloj=lambda: ahora[0]) is None
    b = t.emitir(cfg, reloj=lambda: ahora[0])
    ahora[0] += 61
    assert t.canjear(b, reloj=lambda: ahora[0]) is None
    assert t.canjear("no existe") is None


def test_con_el_tope_lleno_sale_el_que_caduca_antes() -> None:
    t = Tickets(vida_s=60, maximo=2)
    primero = t.emitir({"n": 1}, reloj=lambda: 1.0)
    segundo = t.emitir({"n": 2}, reloj=lambda: 2.0)
    tercero = t.emitir({"n": 3}, reloj=lambda: 3.0)
    assert t.canjear(primero, reloj=lambda: 4.0) is None
    assert t.canjear(segundo, reloj=lambda: 4.0) == {"n": 2}
    assert t.canjear(tercero, reloj=lambda: 4.0) == {"n": 3}


def test_los_caducados_se_limpian_al_emitir() -> None:
    t = Tickets(vida_s=10, maximo=10)
    viejo = t.emitir({}, reloj=lambda: 0.0)
    t.emitir({}, reloj=lambda: 100.0)
    assert viejo not in t._vivos
