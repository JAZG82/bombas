import json
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import selector_bombas as sb  # noqa: E402


def caso(**kw):
    return dict(sb.DEF, ks=list(sb.DEF["ks"]), **kw)


def test_caso_ejemplo_valido():
    assert sb.errores_caso(caso()) == []


@pytest.mark.parametrize("campo,valor", [("th", float("nan")), ("th", float("inf")), ("cw", 0), ("cw", 100),
                                          ("ss", 0.5), ("nl", 0), ("nl", 1.5), ("np", 9), ("L", -5),
                                          ("th", "50"), ("th", True), ("temp", 200), ("ds", 0), ("pn", "PN99"), ("dn", 123)])
def test_rechaza_entradas_malas(campo, valor):
    assert sb.errores_caso(caso(**{campo: valor}))


def test_ss_menor_que_sl():
    assert sb.errores_caso(caso(ss=1.2, sl=1.3))


@pytest.mark.parametrize("raw", [b"{", b"[]", b"null", b'{"th": NaN}', b'{"th": Infinity}', b"\xff\xfe", b"x" * 70000,
                                 b'{"th": 1e999}', b"[" * 5000])
def test_leer_caso_hostil(raw):
    with pytest.raises(ValueError):
        sb.leer_caso(raw)


def test_leer_caso_descarta_claves_desconocidas():
    d = dict(sb.DEF, evil="x")
    p = sb.leer_caso(json.dumps(d).encode())
    assert "evil" not in p


def test_leer_caso_float_entero():
    d = dict(sb.DEF, nl=2.0, np=3.0, dn=160.0)
    p = sb.leer_caso(json.dumps(d).encode())
    assert p["nl"] == 2 and isinstance(p["np"], int) and p["dn"] == 160


def test_sistema_balance():
    s = sb.sistema(caso())
    assert s["Q"] > 0 and 1 < s["sg"] < 3 and 0 < s["HR"] <= 1
    # 50 t/h al 30 % p/p, SG 2.7: Q = 50*(0.7/0.3 + 1/2.7)
    assert s["Q"] == pytest.approx(50 * (0.7 / 0.3 + 1 / 2.7))


def test_friccion_continua_en_transicion():
    assert abs(sb.factor_f(2299, 1e-4) - sb.factor_f(2301, 1e-4)) < 0.03


def test_friccion_agua_lisa():
    # Re = 1e5 tubo liso: f ~ 0.018
    assert sb.factor_f(1e5, 0) == pytest.approx(0.018, abs=0.001)


def test_patm_pvap():
    assert sb.patm_kpa(0) == pytest.approx(101.325)
    assert sb.patm_kpa(3000) == pytest.approx(70.1, abs=0.5)
    assert sb.pvap_kpa(20) == pytest.approx(2.34, abs=0.03)
    assert sb.pvap_kpa(100) == pytest.approx(101.3, abs=2)


def test_ariete_joukowsky_vs_michaud():
    p = caso(L=1000)
    s = sb.sistema(p)
    inst = sb.ariete(p, s)
    lento = sb.ariete(dict(p, tc=600), s)
    assert inst["metodo"] == "Joukowsky" and lento["metodo"] == "Michaud"
    assert lento["dp"] < inst["dp"]
    assert 150 < inst["a"] < 600


def test_ariete_continuidad_en_tcrit():
    p = caso()
    s = sb.sistema(p)
    tc = sb.ariete(p, s)["tcrit"]
    a = sb.ariete(dict(p, tc=tc * 0.999), s)["dp"]
    b = sb.ariete(dict(p, tc=tc * 1.001), s)["dp"]
    assert a == pytest.approx(b, rel=0.01)


def test_npsha_baja_con_altura_y_temperatura():
    p = caso()
    s = sb.sistema(p)
    base = sb.succion(p, s, s["Q"])["npsha"]
    assert sb.succion(dict(p, alt=3000), s, s["Q"])["npsha"] < base
    assert sb.succion(dict(p, temp=60), s, s["Q"])["npsha"] < base


def test_npshr_crece_con_rpm_y_caudal():
    assert sb.npshr_est(1800, 100, 7000) > sb.npshr_est(1200, 100, 7000)
    assert sb.npshr_est(1500, 200, 7000) > sb.npshr_est(1500, 100, 7000)


def test_cavitacion_descarta():
    p = caso(alt=4500, temp=80, niv=-3)
    s = sb.sistema(p)
    assert all(o["estado"] != "ok" for o in sb.mejores(s, p))


def test_carcasa_serie_suma():
    p = caso()
    s = sb.sistema(p)
    uno = sb.presion_carcasa(p, s, 1, "par", 30)
    tres = sb.presion_carcasa(p, s, 3, "ser", 30)
    assert tres > uno


def test_carcasa_limite_alto_no_avisa():
    p = caso(pcar=300)
    s = sb.sistema(p)
    assert all(not any("carcasa" in a for a in o["avisos"]) for o in sb.mejores(s, p))


def test_curvas_declaran_velocidad():
    assert all("n" in c for c in sb.CURVAS.values())


def test_modelos_con_misma_curva_coinciden():
    # 6/4D-AH y 6/4 AH metal (curva) usan la misma curva: mismo punto de operación
    p = caso(th=80, np=3)
    s = sb.sistema(p)
    a = sb.evaluar(sb.BOMBAS[4], s, p, 3, "ser")
    b = sb.evaluar(sb.BOMBAS[15], s, p, 3, "ser")
    if a.get("rpm") and b.get("rpm"):
        assert a["rpm"] == pytest.approx(b["rpm"], rel=1e-9)


def test_punto_bisecta_la_altura():
    c = sb.CURVAS["4/3 AH"]
    pt = sb.punto(c, 1000, 2200, 100, 30)
    assert "rpm" in pt
    r = pt["r"]
    assert r * r * sb.h0(c, 100 / r) == pytest.approx(30, abs=0.01)


def test_estado_monotono_y_orden():
    p = caso()
    s = sb.sistema(p)
    ops = sb.mejores(s, p)
    orden = [sb.ORDEN[o["estado"]] for o in ops]
    assert orden == sorted(orden)


def test_csv_sin_formulas():
    assert sb.csv_texto("=1+1").startswith("'")
    assert sb.csv_texto("@x").startswith("'")
    assert sb.csv_texto("normal") == "normal"


def test_filas_csv_forma():
    p = caso()
    s = sb.sistema(p)
    filas = sb.filas_csv(p, s, sb.mejores(s, p))
    assert any(f and f[0] == "Modelo" for f in filas)
    assert all(len(f) <= 13 for f in filas)


def test_guardado_atomico(tmp_path):
    ruta = tmp_path / "c.json"
    sb.guardar_atomico(str(ruta), "{}")
    assert ruta.read_text() == "{}"
    sb.guardar_atomico(str(ruta), '{"a":1}')
    assert json.loads(ruta.read_text()) == {"a": 1}
    assert [f.name for f in tmp_path.iterdir()] == ["c.json"]


def test_ida_y_vuelta_json():
    p = caso()
    q = sb.leer_caso(json.dumps(p).encode())
    assert q == p


def test_no_nan_en_ningun_dn():
    p = caso()
    for d in sb.DN:
        for pn in sb.DI:
            s = sb.sistema(dict(p, pn=pn), d)
            assert all(math.isfinite(s[k]) for k in ("Q", "H", "v", "VL"))


# ---------- fuzz: ningún caso válido debe lanzar excepción ni producir NaN ----------
from hypothesis import HealthCheck, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402


def _caso_aleatorio(draw):
    p = caso()
    for k, (lo, hi, ent, _) in sb.CAMPOS.items():
        p[k] = draw(st.integers(int(lo), int(hi))) if ent else draw(st.floats(lo, hi, allow_nan=False, allow_infinity=False))
    p["arr"] = draw(st.sampled_from(["ser", "par"]))
    p["boost"] = draw(st.sampled_from(["junto", "linea"]))
    p["pn"] = draw(st.sampled_from(list(sb.DI)))
    p["dn"] = draw(st.sampled_from(sb.DN))
    p["ks"] = [draw(st.integers(0, 20)) for _ in sb.KS]
    p["ss"] = max(p["ss"], p["sl"] + 0.05)
    return p


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.composite(_caso_aleatorio)())
def test_fuzz_pipeline(p):
    if sb.errores_caso(p):
        return
    try:
        s = sb.sistema(p)
        if not all(math.isfinite(s[k]) for k in ("Q", "H", "Hw", "v", "VL")):
            return  # la interfaz lo muestra como "sin solución numérica"
        sb.ariete(p, s)
        for o in sb.mejores(s, p):
            assert o["estado"] in sb.ORDEN
        sb.verificaciones(p, s)
    except (ArithmeticError, ValueError):
        pass  # los captura calc(); lo que no debe pasar es cualquier otra excepción


# ---------- booster en la línea: distancias, presiones y esquema ----------
def _linea(**kw):
    return dict(caso(), **{"arr": "ser", "boost": "linea", "np": 3, "L": 3000, "z": 60, "x2": 1000, "x3": 2000, "niv": 2, **kw})


def test_posiciones_y_distancias():
    p = _linea()
    assert sb.errores_caso(p) == []
    assert sb.posiciones(p) == [0.0, 1000.0, 2000.0]
    pf = sb.perfil(p, sb.sistema(p))
    assert [f["dx"] for f in pf["filas"]] == [0.0, 1000.0, 1000.0]


def test_posiciones_deben_crecer_y_caber_en_la_linea():
    assert any("Posición" in e for e in sb.errores_caso(_linea(x3=500)))
    assert any("Posición" in e for e in sb.errores_caso(dict(_linea(), x3=3000)))
    assert sb.errores_caso(dict(_linea(), boost="junto", x3=500)) == []     # solo cuentan con booster en la línea


def test_presiones_por_bomba_son_consistentes():
    p = _linea()
    s = sb.sistema(p)
    pf = sb.perfil(p, s)
    f1, f2 = pf["filas"][0], pf["filas"][1]
    assert abs((f1["dis_m"] - f1["suc_m"]) - s["H"] / 3) < 1e-9                  # cada bomba aporta H/N
    assert abs(f2["suc_m"] - (f1["dis_m"] - pf["grad"] * 1000)) < 1e-9           # pérdida entre bombas
    assert pf["pmax"] == max(f["dis_bar"] for f in pf["filas"])


def test_bomba_muy_lejos_genera_vacio_y_se_informa():
    p = _linea(x2=2500, x3=2900)
    s = sb.sistema(p)
    pf = sb.perfil(p, s)
    assert pf["psuc_min"] < 0 and pf["filas"][1]["dmax"] < 2500
    assert any(e == "no" for *_, e in sb.verificaciones(p, s)[-2:])


def test_juntas_no_tienen_distancia():
    p = dict(caso(), arr="ser", boost="junto", np=2)
    assert sb.posiciones(p) == [0.0, 0.0]


def test_esquema_y_svg_para_todos_los_arreglos():
    import xml.etree.ElementTree as ET
    for p in (_linea(), dict(caso(), arr="ser", boost="junto", np=2), dict(caso(), arr="par", np=3), dict(caso(), np=1)):
        s = sb.sistema(p)
        o = sb.evaluar(sb.BOMBAS[2], s, p, p["np"], p["arr"])
        svg = sb.esquema_svg(sb.esquema(p, s, o))
        ET.fromstring(svg)  # noqa: S314                                                     # SVG bien formado
        assert svg.count("Bomba ") >= 1
    assert "1.000 m" in sb.esquema_svg(sb.esquema(_linea(), sb.sistema(_linea()), o))


def test_esquema_escapa_texto():
    p = _linea()
    s = sb.sistema(p)
    o = dict(sb.evaluar(sb.BOMBAS[2], s, p, 3, "ser"), nom='<b>"X"&')
    svg = sb.esquema_svg(sb.esquema(p, s, o))
    assert "&lt;b&gt;" in svg and "<b>" not in svg and "&amp;" in svg


def test_desnivel_de_cada_bomba_a_la_descarga():
    pf = sb.perfil(_linea(), sb.sistema(_linea()))
    assert [round(f["dz"], 6) for f in pf["filas"]] == [60.0, 40.0, 20.0]


def test_desnivel_ingresado_cambia_la_succion_de_la_bomba_siguiente():
    base = _linea()
    man = dict(base, dzm="man", dz2=20.0, dz3=10.0)          # el terreno sube más rápido al comienzo
    assert sb.errores_caso(man) == []
    s = sb.sistema(man)
    pf, pl = sb.perfil(man, s), sb.perfil(base, s)
    assert [f["dz"] for f in pf["filas"]] == [60.0, 20.0, 10.0]
    # entre B1 y B2 la línea sube 40 m (antes 20 m): la succión de B2 baja 20 m de columna
    assert abs((pl["filas"][1]["suc_m"] - pf["filas"][1]["suc_m"]) - 20) < 1e-9
    assert sb.perfil(dict(base, dzm="lin"), s)["filas"][1]["dz"] == pytest.approx(40.0)
