#!/usr/bin/env python3
"""Selector de bombas de pulpa: preselección para impulsión de relaves.

Programa de escritorio (Windows y macOS). Solo usa la biblioteca estándar de Python.
Herramienta de preselección: no reemplaza la validación del proveedor.
"""
import contextlib
import csv
import io
import json
import math
import os
import sys
import tempfile
try:  # el cálculo no necesita interfaz: así se puede probar sin pantalla
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:  # pragma: no cover
    tk = ttk = filedialog = messagebox = None  # type: ignore[assignment]

VERSION = "1.1.0"
G = 9.81
MAX_BYTES_CASO = 64 * 1024  # un caso real pesa menos de 1 KB: todo lo grande es sospechoso

# Datos: curvas leídas a mano desde las hojas CNSME (agua limpia).
# 'n' = velocidad (rpm) a la que está leída cada curva. Todas la declaran: antes 6/4 y 8/6 la tomaban del
# modelo que las usaba (1550/1140 rpm en 6/4D-AH y 8/6E-AH, 1800/1300 en las filas "(curva)"), lo que daba
# dos resultados distintos para la misma curva. Con n = 1800 y 1300 la altura a rpm máxima de esos modelos
# (59 y 61,5 m) coincide con su altura máxima publicada (56 y 61 m).
CURVAS = {
    '6/4 AH (metal)': {'h': [6.763036797237495e-08, -0.0001496944431781152, 0.014957838908990594, 79.93631142737847], 'qmax': 528.8585565322352, 'eta': [[0, 0], [97.4, 40], [148, 50], [216.6, 60], [275.5, 65], [332, 68], [429.4, 70], [528.9, 68]], 'n': 1800},
    '8/6 AH (metal)': {'h': [2.2547622418507556e-09, -3.258673366765195e-05, 0.012417545512370176, 80.0510763768679], 'qmax': 1024.6531937195086, 'eta': [[0, 0], [80.9, 20], [207.4, 40], [304.7, 50], [433.2, 60], [522.9, 65], [674.4, 70], [854.9, 72], [1024.7, 70]], 'n': 1300},
    '2/1.5 AH': {'h': [4.2088265276418283e-07, -0.003628923003208052, -0.016468118007578334, 63.075120927053895], 'qmax': 86, 'eta': [[0, 0], [11.5, 20], [20.4, 30], [24.3, 35], [33, 40], [44.6, 45], [65.4, 45], [78, 45], [86, 40]], 'n': 3200, 'bep': 65.4},
    '4/3 AH': {'h': [-4.87565662214064e-08, -0.0002736152697640379, -0.0010721404232184577, 81.98382552736386], 'qmax': 304, 'eta': [[0, 0], [37, 30], [58, 40], [85, 50], [130, 60], [173, 65], [249, 68], [304, 65]], 'n': 2750},
    '4/3 HH': {'h': [-1.6581210548948365e-07, -3.9896173692898205e-05, -0.006707818601766392, 101.42742256925246], 'qmax': 346, 'eta': [[0, 0], [64, 30], [93, 40], [139, 50], [178, 55], [248, 60], [346, 55]], 'n': 1400},
    '12/10 AH': {'h': [-1.3144875455645232e-10, -5.177837438004365e-06, 0.0020323104726448927, 84.58486439427568], 'qmax': 2307, 'eta': [[0, 0], [388, 40], [789, 60], [1098, 70], [1313, 75], [1551, 78], [1999, 80], [2307, 78]], 'n': 900},
    '4/3 AHR': {'h': [1.6787195010559678e-07, -0.0005383805474814668, 0.030298038988176533, 40.94276466005268], 'qmax': 201.6, 'eta': [[0, 0], [24.2, 30], [36, 40], [55.6, 50], [82.5, 60], [105.8, 65], [143.6, 68], [180, 65], [201.6, 60]], 'n': 1950},
    '3 AHF': {'h': [1.9225428704108595e-07, -0.00024516237906998053, 0.029620066505946348, 52.67743683428006], 'qmax': 306, 'eta': [[0, 0], [36.5, 20], [59.5, 30], [88, 40], [108, 45], [122, 50], [146, 55], [181, 60], [225, 62], [262, 60], [306, 55]], 'n': 2200},
    '3/3 TC': {'h': [-3.7357075603188486e-06, 0.0007243781659825386, -0.08398124200353865, 40.037818184288376], 'qmax': 156.5, 'eta': [[0, 0], [14.5, 10], [23, 15], [32, 20], [42, 25], [55, 30], [73, 35], [117, 40], [135, 41], [156.5, 40]], 'n': 1500},
}
# modelo, kW bastidor, Qmin, Qmax, Hmin, Hmax, rpm min, rpm max, efic. max, impulsor mm, fuente, curva
BOMBAS = [
    ['1.5/1B-AH', 15, 12.6, 28.8, 6, 68, 1200, 3800, 40, 152, 'CNSME', None],
    ['2/1.5B-AH', 15, 32.4, 72, 6, 58, 1200, 3200, 45, 184, 'Curva CNSME SMEA02', '2/1.5 AH'],
    ['3/2C-AH', 30, 39.6, 86.4, 12, 64, 1300, 2700, 55, 214, 'CNSME', None],
    ['4/3C-AH', 30, 86.4, 198, 9, 52, 1000, 2200, 71, 245, 'Curva CNSME SMEA04', '4/3 AH'],
    ['6/4D-AH', 60, 162, 360, 12, 56, 800, 1550, 65, 365, 'Curva CNSME SMEA05', '6/4 AH (metal)'],
    ['8/6E-AH', 120, 360, 828, 10, 61, 500, 1140, 72, 510, 'Curva CNSME SMEA06', '8/6 AH (metal)'],
    ['10/8F-AH', 260, 612, 1368, 11, 61, 400, 850, 71, 686, 'CNSME', None],
    ['10/8ST-AH', 560, 612, 1368, 11, 61, 400, 850, 71, 686, 'CNSME', None],
    ['12/10F-AH', 260, 936, 1980, 7, 68, 300, 800, 82, 762, 'Curva CNSME SMEA08', '12/10 AH'],
    ['12/10ST-AH', 560, 936, 1980, 7, 68, 300, 800, 82, 762, 'Curva CNSME SMEA08', '12/10 AH'],
    ['14/12ST-AH', 560, 1260, 2772, 13, 63, 300, 600, 77, 965, 'CNSME', None],
    ['16/14TU-AH', 1200, 1368, 3060, 11, 63, 250, 550, 79, 1067, 'CNSME', None],
    ['3/2D-HH', 60, 68.4, 137, 25, 87, 850, 1400, 47, 457, 'HH otro fabricante', None],
    ['4/3E-HH', 120, 126, 252, 12, 97, 600, 1400, 50, 508, 'Curva CNSME SMEC03', '4/3 HH'],
    ['6/4F-HH', 560, 324, 720, 30, 118, 600, 1000, 64, 711, 'HH otro fabricante', None],
    ['6/4 AH metal (curva)', 300, None, None, None, None, 800, 1800, 70, 365, 'Curva CNSME SMEA05', '6/4 AH (metal)'],
    ['8/6 AH metal (curva)', 560, None, None, None, None, 500, 1300, 72, 510, 'Curva CNSME SMEA06', '8/6 AH (metal)'],
    ['4/3 AHR polímero (curva)', 60, None, None, None, None, 800, 1950, 68, 215, 'Curva CNSME SMEB04', '4/3 AHR'],
    ['3 AHF espuma (curva)', 110, None, None, None, None, 800, 2200, 62, 257, 'Curva CNSME SMEJH02', '3 AHF'],
    ['3/3TC vórtex (curva)', 30, None, None, None, None, 700, 1500, 41, 356, 'Curva CNSME TH02', '3/3 TC'],
]
# Presión máxima de trabajo de carcasa por modelo (bar), a completar con la hoja de datos del proveedor.
# Los modelos que no estén aquí usan el valor general del caso ("pcar").
PCARCASA: dict[str, float] = {}
DN = [63, 75, 90, 110, 125, 140, 160, 180, 200, 225, 250, 280, 315, 355, 400]
DI = {'PN10': [55.4, 66, 79.2, 96.8, 110.2, 123.4, 141, 158.6, 176.2, 198.2, 220.4, 246.8, 277.6, 312.8, 352.6],
      'PN16': [51.4, 61.4, 73.6, 90, 102.2, 114.6, 130.8, 147.2, 163.6, 184, 204.6, 229, 257.8, 290.4, 327.2],
      # PE100 SDR9 (ISO 4427): diámetro interior = DN - 2 x espesor; confirmar con el fabricante de la tubería
      'PN20': [48.8, 58.2, 69.8, 85.4, 97.2, 109.2, 124.2, 139.8, 155.2, 174.6, 194.2, 217.4, 244.6, 275.6, 310.6]}
KS = [['Codo 90°', 0, 0.9], ['Codo 45°', 4, 0.4], ['Ampliación', 0, 0.3], ['Reducción', 0, 0.15], ['Codo radio largo', 4, 0.45], ['T directa', 0, 0.6], ['T lateral', 0, 1.3], ['T bilateral', 0, 1.8], ['Válvula mariposa', 0, 3.6], ['Válvula pinch', 2, 0.45], ['Y bifurcación', 0, 0.1], ['Salida de línea', 1, 1]]
MOT = [5.5, 7.5, 11, 15, 18.5, 22, 30, 37, 45, 55, 75, 90, 110, 132, 160, 200, 250, 315, 355, 400, 450, 500, 560, 630, 710, 800, 900, 1000, 1250]
ESPECIAL = {'3 AHF espuma (curva)': 'Bomba de espuma: no es para impulsión de relaves', '3/3TC vórtex (curva)': 'Impulsor vórtex de baja eficiencia: uso especial'}

# Constantes de las verificaciones nuevas
K_LIQ, K_SOL = 2.2e9, 4.0e10   # módulo de compresibilidad del líquido y del sólido (Pa)
E_HDPE = 1.0e9                  # módulo de corto plazo del PE100 (Pa)
FACTOR_ARIETE = 1.5             # presión transitoria máxima admitida: 1,5 x PN (sobrepresión ocasional)
FACTOR_CIERRE = 1.1             # altura a válvula cerrada ~ altura máxima publicada x 1,1 (según las curvas cargadas)
MARGEN_NPSH = 1.3               # NPSHa / NPSHr mínimo recomendado

# Límites de cada entrada: (mínimo, máximo, entero, etiqueta). Rechaza NaN, infinitos y valores absurdos.
CAMPOS = {
    "th": (0.1, 50000, False, "t/h secas"), "cw": (1, 85, False, "% sólidos"), "ss": (1.01, 12, False, "SG sólido"),
    "sl": (0.5, 1.6, False, "SG líquido"), "d50": (1, 100000, False, "d50 (µm)"), "nl": (1, 3, True, "N° de líneas"),
    "np": (1, 4, True, "N° de bombas"), "L": (1, 200000, False, "Largo por línea (m)"),
    "z": (-1000, 5000, False, "Desnivel (m)"), "niv": (-50, 1000, False, "Nivel estanque (m)"),
    "pfin": (0, 10000, False, "Presión final (psi)"), "fl": (0.3, 2, False, "FL de Durand"),
    "eps": (0, 0.01, False, "Rugosidad (m)"), "mu": (1e-4, 1, False, "Viscosidad del líquido (Pa·s)"),
    "etat": (30, 100, False, "Transmisión (%)"), "marg": (0, 100, False, "Margen motor (%)"),
    "alt": (-500, 6000, False, "Altitud (m.s.n.m.)"), "temp": (0, 95, False, "Temperatura (°C)"),
    "ls": (0, 2000, False, "Largo de succión (m)"), "ds": (20, 1500, False, "Diámetro interior de succión (mm)"),
    "kss": (0, 100, False, "K total de succión"), "nss": (2000, 20000, False, "Velocidad específica de succión"),
    "tc": (0, 3600, False, "Tiempo de cierre (s)"), "pcar": (1, 300, False, "Presión máx. de carcasa (bar)"),
    "x2": (0, 200000, False, "Posición bomba 2 (m)"), "x3": (0, 200000, False, "Posición bomba 3 (m)"),
    "x4": (0, 200000, False, "Posición bomba 4 (m)"),
    "dz2": (-1000, 5000, False, "Desnivel bomba 2 a descarga (m)"), "dz3": (-1000, 5000, False, "Desnivel bomba 3 a descarga (m)"),
    "dz4": (-1000, 5000, False, "Desnivel bomba 4 a descarga (m)"),
}
OPCIONES = {"arr": ("ser", "par"), "boost": ("junto", "linea"), "dzm": ("lin", "man"), "pn": tuple(DI), "dn": tuple(DN)}


def interp(t, x):
    for i in range(1, len(t)):
        if x <= t[i][0]:
            (a, b), (c, d) = t[i - 1], t[i]
            return b + (d - b) * (x - a) / (c - a)
    return t[-1][1]


def h0(c, q):
    h = c["h"]
    return h[0] * q**3 + h[1] * q**2 + h[2] * q + h[3]


def bep(c):
    if c.get("bep"):
        return c["bep"]
    best = c["eta"][0]
    for p in c["eta"]:
        if p[1] > best[1]:
            best = p
    return best[0]


# ---------- validación de entradas ----------
def _numero(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("no es un número")
    if not math.isfinite(v):
        raise ValueError("no es finito")
    return float(v)


def errores_caso(p):
    """Lista de problemas de un caso (vacía si es válido). No lanza excepciones."""
    err = []
    try:
        for k, (lo, hi, ent, et) in CAMPOS.items():
            if k not in p:
                err.append(f"Falta: {et}")
                continue
            try:
                v = _numero(p[k])
            except ValueError:
                err.append(f"{et}: debe ser un número finito")
                continue
            if ent and v != int(v):
                err.append(f"{et}: debe ser entero")
            elif not lo <= v <= hi:
                err.append(f"{et}: debe estar entre {lo:g} y {hi:g}")
        for k, ops in OPCIONES.items():
            if p.get(k) not in ops or isinstance(p.get(k), bool):
                err.append(f"Opción no válida: {k}")
        ks = p.get("ks")
        if not isinstance(ks, list) or len(ks) != len(KS):
            err.append("Singularidades: lista incompleta")
        else:
            for x in ks:
                try:
                    if not 0 <= _numero(x) <= 1000:
                        err.append("Singularidades: cantidades entre 0 y 1000")
                        break
                except ValueError:
                    err.append("Singularidades: cantidades numéricas")
                    break
        if not err and not p["ss"] > p["sl"]:
            err.append("SG sólido debe ser mayor que SG líquido")
        if not err and p["arr"] == "ser" and p["boost"] == "linea" and p["np"] > 1:
            xs = [0.0] + [p[k] for k in ("x2", "x3", "x4")][:p["np"] - 1]
            if any(b <= a for a, b in zip(xs, xs[1:], strict=False)) or xs[-1] >= p["L"]:
                err.append("Posición de las bombas: deben ir en orden creciente, dentro del largo de la línea (la bomba 1 está en 0 m)")
    except (TypeError, KeyError):
        err.append("Caso mal formado")
    return err


def leer_caso(raw):
    """Convierte el contenido de un archivo en un caso validado. Lanza ValueError si no sirve."""
    if len(raw) > MAX_BYTES_CASO:
        raise ValueError("archivo demasiado grande para ser un caso")

    def rechazar(c):
        raise ValueError(f"constante no permitida: {c}")

    try:
        datos = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw, parse_constant=rechazar)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as e:
        raise ValueError("no es JSON válido") from e
    if not isinstance(datos, dict):
        raise ValueError("el caso debe ser un objeto JSON")
    p = {k: datos[k] for k in DEF if k in datos}          # claves desconocidas se descartan
    p = dict(DEF, **p)
    p["ks"] = list(p["ks"]) if isinstance(p["ks"], list) else p["ks"]
    for k in ("nl", "np", "dn"):                           # 2.0 -> 2, para que sirva como clave de lista/combo
        if isinstance(p.get(k), float) and p[k] == int(p[k]):
            p[k] = int(p[k])
    fallas = errores_caso(p)
    if fallas:
        raise ValueError("; ".join(fallas[:4]))
    return p


# ---------- hidráulica ----------
def factor_f(Re, rel):
    """Factor de fricción de Darcy: laminar 64/Re; turbulento Colebrook con semilla de Swamee-Jain."""
    if Re < 2300:
        return 64 / Re
    f = 0.25 / math.log10(rel / 3.7 + 5.74 / Re**0.9) ** 2
    for _ in range(30):
        n = (-2 * math.log10(rel / 3.7 + 2.51 / Re / math.sqrt(f))) ** -2
        if abs(n - f) < 1e-10:
            return n
        f = n
    return f


def perdida(Q, D, L, K, sg, mu, eps, nlin=1):
    """Pérdidas en una tubería: Q total (m3/h) repartido en nlin líneas. Devuelve v, Re, hf, hk (m de pulpa)."""
    v = Q / nlin / 3600 / (math.pi * D * D / 4)
    if v <= 0:
        return {"v": 0.0, "Re": 0.0, "hf": 0.0, "hk": 0.0}
    Re = sg * 1000 * v / mu * D
    hv = v * v / (2 * G)
    return {"v": v, "Re": Re, "hf": factor_f(Re, eps / D) * L / D * hv, "hk": K * hv}


def sistema(p, dn=None):
    """Hidráulica de la línea: caudal, velocidades y altura total."""
    dn = dn or p["dn"]
    cw = p["cw"] / 100
    Q = p["th"] * ((1 - cw) / cw / p["sl"] + 1 / p["ss"])
    den = p["ss"] * (1 - cw) + p["sl"] * cw
    cv = cw * p["sl"] / den
    sg = p["ss"] * p["sl"] / den
    mu = (1 + 2.5 * cv + 10.05 * cv * cv + 0.00273 * math.exp(16.6 * cv)) * p["mu"]
    D = DI[p["pn"]][DN.index(dn)] / 1000
    K = sum(q * KS[i][2] for i, q in enumerate(p["ks"]))
    HR = min(1, max(0.5, 1 - 0.00038 * p["cw"] * (p["ss"] - 1) * math.log(p["d50"] / 25)))
    VL = p["fl"] * math.sqrt(2 * G * D * (p["ss"] / p["sl"] - 1))
    est = p["z"] - p["niv"] + p["pfin"] * 0.703 / sg

    def altura(qt):
        r = perdida(qt, D, p["L"], K, sg, mu, p["eps"], p["nl"])
        return {**r, "H": est + r["hf"] + r["hk"]}

    a = altura(Q)
    return {"Q": Q, "cv": cv, "sg": sg, "mu": mu, "D": D, "HR": HR, "VL": VL, "K": K, "est": est,
            "altura": altura, **a, "Hw": a["H"] / HR}


def presion_bar(s, H):
    """Presión (bar) de una columna de H metros de pulpa."""
    return s["sg"] * 1000 * G * max(H, 0) / 1e5


def etapas_en_linea(p):
    return p["np"] if p["arr"] == "ser" and p["boost"] == "linea" else 1


def posiciones(p):
    """Posición (m desde la bomba 1) de cada bomba en serie. Juntas, en paralelo o una sola: todas en 0."""
    if p["arr"] == "ser" and p["boost"] == "linea":
        return [0.0] + [float(p[k]) for k in ("x2", "x3", "x4")][:p["np"] - 1]
    return [0.0] * p["np"]


def _bar(s, h):
    """Presión (bar, con signo) de una columna de h m de pulpa."""
    return s["sg"] * 1000 * G * h / 1e5


def desniveles(p):
    """Desnivel (m, + = la bomba está más abajo) de cada bomba a la descarga. La bomba 1 usa el desnivel de la línea.
    Modo 'lin': la cota sube en línea recta; modo 'man': los valores ingresados para las bombas 2 a 4."""
    xs = posiciones(p)
    if p["dzm"] == "man" and etapas_en_linea(p) > 1:
        return [float(p["z"])] + [float(p[k]) for k in ("dz2", "dz3", "dz4")][:p["np"] - 1]
    return [p["z"] * (1 - x / p["L"]) if i else float(p["z"]) for i, x in enumerate(xs)]


def perfil(p, s):
    """Distancias y presiones en cada bomba. Supuestos: la fricción (y las pérdidas singulares) se reparte uniforme sobre
    el largo L, la cota entre bombas sale de los desniveles (lineal o ingresados) y todas las bombas entregan la misma
    altura (H/N). Cada fila: x, dx (a la anterior), presión de succión/descarga (m y bar), NPSHa, distancia máxima
    admisible a la bomba anterior y desnivel a la descarga."""
    n = p["np"]
    xs = posiciones(p)
    dzs = desniveles(p)
    su = succion(p, s, caudal_succion(s, p))
    hp = s["H"] / (n if p["arr"] == "ser" else 1)
    gf = (s["hf"] + s["hk"]) / p["L"]                      # m de pérdida por m de línea
    grad = gf + p["z"] / p["L"]
    base = (patm_kpa(p["alt"]) - pvap_kpa(p["temp"])) * 1000 / (s["sg"] * 1000 * G)
    filas, suc, dis = [], p["niv"] - su["perdida"], None
    for i in range(n if p["arr"] == "ser" else 1):
        dx = xs[i] - xs[i - 1] if i else 0.0
        dmax = None
        if i:
            subida = dzs[i - 1] - dzs[i]                    # cota que gana la línea entre las dos bombas
            suc = dis - gf * dx - subida
            if p["dzm"] == "man":
                dmax = (dis - subida) / gf if gf > 0 else None
            else:
                dmax = dis / grad if grad > 0 else None     # con cota lineal la subida crece con la distancia
        dis = suc + hp
        filas.append({"i": i + 1, "x": xs[i], "dx": dx, "dmax": dmax, "suc_m": suc, "dis_m": dis,
                      "suc_bar": _bar(s, suc), "dis_bar": _bar(s, dis), "npsha": base + suc, "dz": dzs[i]})
    return {"filas": filas, "grad": grad, "hp": hp, "pmax": max(f["dis_bar"] for f in filas),
            "psuc_min": min(f["suc_bar"] for f in filas[1:]) if len(filas) > 1 else None}


def patm_kpa(alt):
    return 101.325 * (1 - 2.25577e-5 * alt) ** 5.25588


def pvap_kpa(temp):
    return 0.61078 * math.exp(17.27 * temp / (temp + 237.3))


def caudal_succion(s, p, np_=None, arr=None):
    """Caudal que ve la succión de una bomba: todo en serie; el reparto en paralelo."""
    np_ = np_ or p["np"]
    arr = arr or p["arr"]
    return s["Q"] / np_ if arr == "par" and np_ > 1 else s["Q"]


def succion(p, s, Qs):
    """NPSH disponible (m de pulpa) en la primera bomba, desde un estanque a presión atmosférica."""
    D = p["ds"] / 1000
    r = perdida(Qs, D, p["ls"], p["kss"], s["sg"], s["mu"], p["eps"])
    rho = s["sg"] * 1000
    npsha = (patm_kpa(p["alt"]) - pvap_kpa(p["temp"])) * 1000 / (rho * G) + p["niv"] - r["hf"] - r["hk"]
    vl = p["fl"] * math.sqrt(2 * G * D * (p["ss"] / p["sl"] - 1))
    return {"npsha": npsha, "v": r["v"], "vl": vl, "perdida": r["hf"] + r["hk"],
            "pgauge": max(0.0, rho * G * (p["niv"] - r["hf"] - r["hk"]) / 1e5)}


def npshr_est(rpm, Qb, nss):
    """NPSHr estimado (m) con la velocidad específica de succión: NPSHr = (n·√Q / Nss)^(4/3), n en rpm, Q en gpm, ft."""
    gpm = Qb * 4.402868
    return ((rpm * math.sqrt(gpm) / nss) ** (4 / 3)) * 0.3048


def ariete(p, s):
    """Sobrepresión por golpe de ariete en la tubería HDPE: Joukowsky (cierre instantáneo) o Michaud (cierre lento)."""
    D = s["D"]
    e = (p["dn"] - DI[p["pn"]][DN.index(p["dn"])]) / 2000
    rho = s["sg"] * 1000
    km = 1 / ((1 - s["cv"]) / K_LIQ + s["cv"] / K_SOL)
    a = math.sqrt(km / rho / (1 + km * D / (E_HDPE * e)))
    tcrit = 2 * p["L"] / a
    v = s["v"]
    if p["tc"] > tcrit:
        dp, metodo = 2 * rho * p["L"] * v / p["tc"] / 1e5, "Michaud"
    else:
        dp, metodo = rho * a * v / 1e5, "Joukowsky"
    bar = presion_bar(s, s["H"] / etapas_en_linea(p))
    if etapas_en_linea(p) > 1:
        bar = max(bar, perfil(p, s)["pmax"])        # las bombas siguientes descargan sobre la presión residual
    return {"a": a, "tcrit": tcrit, "dp": dp, "metodo": metodo, "pop": bar, "pmax": bar + dp,
            "limite": FACTOR_ARIETE * int(p["pn"][2:])}


def presion_carcasa(p, s, np_, arr, h_cierre):
    """Presión (bar) en la carcasa de la última bomba con la descarga cerrada.
    En serie, cada bomba suma su altura a válvula cerrada; en paralelo solo cuenta una."""
    suc = succion(p, s, caudal_succion(s, p, np_, arr))
    n = np_ if arr == "ser" else 1
    return suc["pgauge"] + n * presion_bar(s, h_cierre)


def punto(c, nmin, nmax, Q, H):
    """Velocidad necesaria para entregar la altura H (m de agua) al caudal Q."""
    n = c.get("n") or nmax
    rmax, rmin = nmax / n, nmin / n
    rlo = max(rmin, Q / c["qmax"])

    def top(r):
        return r * r * h0(c, Q / r)

    if rlo > rmax:
        return {"motivo": "Caudal sobre el fin de curva"}
    if top(rmax) < H:
        return {"motivo": "No alcanza la altura ni a rpm máxima"}
    if top(rlo) > H:
        return {"motivo": "Punto fuera de curva (a la derecha)" if rlo > rmin
                else "Sobra altura incluso a rpm mínima"}
    a, b = rlo, rmax
    for _ in range(45):
        m = (a + b) / 2
        if top(m) < H:
            a = m
        else:
            b = m
    r = (a + b) / 2
    q0 = Q / r
    return {"r": r, "rpm": r * n, "eta": interp(c["eta"], q0), "fbep": q0 / bep(c), "h_cierre": r * r * h0(c, 0)}


def _zona(o, b, Qb, Hb):
    """Compara el punto con la curva (modelos con curva) o con el rango publicado. Devuelve el motivo de rechazo o None."""
    qa, qb, ha, hb, nmin, nmax, etamax, cv = b[2], b[3], b[4], b[5], b[6], b[7], b[8], b[11]
    if cv:
        pt = punto(CURVAS[cv], nmin, nmax, Qb, Hb)
        if "motivo" in pt:
            return pt["motivo"]
        o.update(pt)
        ok = 0.5 <= pt["fbep"] <= 1.15
        o["estado"] = "ok" if ok else "alerta"
        o["motivo"] = ("En zona de operación" if ok else
                       f"Opera a {pt['fbep'] * 100:.0f}% del caudal de mejor eficiencia")
        return None
    m = [t for malo, t in ((Qb < qa, "caudal bajo el rango"), (Qb > qb, "caudal sobre el rango"),
                           (Hb < ha, "altura bajo el rango"), (Hb > hb, "altura sobre el rango")) if malo]
    if m:
        return ", ".join(m).capitalize()
    o.update(eta=etamax, estado="rango", motivo="Dentro del rango; falta validar con curva")
    return None


def _potencia(o, s, p, kw):
    """Elige el motor. Devuelve el motivo de rechazo o None."""
    P_eje = s["sg"] * 1000 * G * (o["Qb"] / 3600) * o["Hb"] / (o["eta"] / 100) / 1000
    req = P_eje / (p["etat"] / 100) * (1 + p["marg"] / 100)
    o["motor"] = next((x for x in MOT if x >= req), None)
    if not o["motor"] or o["motor"] > kw:
        return f"Potencia requerida ({req:.0f} kW) supera el bastidor"
    if o["fbep"] is not None and o["fbep"] < 0.3:
        return f"Sobredimensionada: opera a {o['fbep'] * 100:.0f}% del caudal de mejor eficiencia"
    return None


def _npsh(o, s, p):
    """NPSH en la primera bomba (la crítica: las siguientes en serie reciben presión). Devuelve motivo de rechazo o None."""
    o["npsha"] = succion(p, s, caudal_succion(s, p, o["np"], o["arr"]))["npsha"]
    if not o["rpm"]:
        return f"NPSHa negativo ({o['npsha']:.1f} m)" if o["npsha"] <= 0 else None
    o["npshr"] = npshr_est(o["rpm"], o["Qb"], p["nss"])
    razon = o["npsha"] / o["npshr"] if o["npshr"] > 0 else math.inf
    if razon < 1:
        return f"Cavita: NPSHa {o['npsha']:.1f} m < NPSHr estimado {o['npshr']:.1f} m"
    if razon < MARGEN_NPSH:
        o["avisos"].append(f"NPSHa {o['npsha']:.1f} m con poco margen sobre el NPSHr estimado {o['npshr']:.1f} m")
    return None


def _carcasa(o, s, p, hb):
    """Presión de carcasa con la descarga cerrada. Sin curva se aproxima desde la altura máxima publicada."""
    h_cierre = o.get("h_cierre") or hb * FACTOR_CIERRE
    o["pcar"] = presion_carcasa(p, s, o["np"], o["arr"], h_cierre)
    o["plim"] = PCARCASA.get(o["nom"], p["pcar"])
    if o["pcar"] > o["plim"]:
        o["avisos"].append(f"Presión de carcasa con descarga cerrada {o['pcar']:.1f} bar > límite {o['plim']:.0f} bar")


def evaluar(b, s, p, np_, arr):
    """Evalúa un modelo con np_ bombas en el arreglo arr. estado: ok / rango / alerta / no."""
    nom, kw, hb, fuente = b[0], b[1], b[5], b[10]
    Qb = s["Q"] / np_ if arr == "par" else s["Q"]
    Hb = s["Hw"] if arr == "par" else s["Hw"] / np_
    o = {"nom": nom, "fuente": fuente, "Qb": Qb, "Hb": Hb, "np": np_, "arr": arr,
         "rpm": None, "r": None, "eta": None, "motor": None, "fbep": None,
         "npsha": None, "npshr": None, "pcar": None, "plim": None, "avisos": []}
    motivo = _zona(o, b, Qb, Hb) or _potencia(o, s, p, kw) or _npsh(o, s, p)
    if motivo:
        o.update(estado="no", motivo=motivo)
        return o
    _carcasa(o, s, p, hb)
    if nom in ESPECIAL:
        o["avisos"].append(ESPECIAL[nom])
    if o["avisos"]:
        if o["estado"] == "ok":
            o["estado"] = "alerta"
        o["motivo"] = f"{o['motivo']}. " + ". ".join(o["avisos"])
    return o


ORDEN = {"ok": 0, "rango": 1, "alerta": 2, "no": 3}


def mejores(s, p):
    """Por modelo, la menor cantidad de bombas (1 a 4) que sirve."""
    out = []
    for b in BOMBAS:
        best = None
        for n in range(1, 5):
            for arr in (["par"] if n == 1 else ["ser", "par"]):
                o = evaluar(b, s, p, n, arr)
                if o["estado"] == "no":
                    continue
                if best is None or (ORDEN[o["estado"]], o["np"], o["motor"]) < (ORDEN[best["estado"]], best["np"], best["motor"]):
                    best = o
        if best:
            out.append(best)
    out.sort(key=lambda o: (ORDEN[o["estado"]], o["np"] * o["motor"]))
    return out


def verificaciones(p, s):
    """Filas (verificación, valor, criterio, estado) del sistema: tubería, golpe de ariete y succión."""
    ar = ariete(p, s)
    su = succion(p, s, caudal_succion(s, p))
    pn = int(p["pn"][2:])
    f = lambda x, d=1: fm(x, d)
    filas = [
        ("Presión de operación en la tubería (bar)", f(ar["pop"]), f"≤ {p['pn']} ({pn} bar)", "ok" if ar["pop"] <= pn else "no"),
        ("Velocidad de la onda de presión (m/s)", f(ar["a"], 0), "HDPE: 250 a 400 típico", "ok"),
        (f"Sobrepresión de ariete, {ar['metodo']} (bar)", f(ar["dp"]),
         "cierre instantáneo (peor caso)" if ar["metodo"] == "Joukowsky" else f"cierre de {f(p['tc'], 0)} s (> 2L/a = {f(ar['tcrit'], 1)} s)", "ok"),
        ("Presión máxima transitoria (bar)", f(ar["pmax"]), f"≤ {FACTOR_ARIETE:g} x PN = {f(ar['limite'], 0)} bar",
         "ok" if ar["pmax"] <= ar["limite"] else "no"),
        ("NPSH disponible, primera bomba (m de pulpa)", f(su["npsha"]), "> 0; margen contra NPSHr de cada modelo",
         "ok" if su["npsha"] > 0 else "no"),
        ("Velocidad en la succión (m/s)", f(su["v"], 2), f"entre {f(su['vl'], 2)} (límite) y 3,0",
         "ok" if su["vl"] <= su["v"] <= 3 else "alerta"),
    ]
    if etapas_en_linea(p) > 1:
        pf = perfil(p, s)
        d = ", ".join(fm(f["dx"], 0) for f in pf["filas"][1:])
        filas += [("Distancia entre bombas (m)", d, "según las posiciones ingresadas", "ok"),
                  ("Presión de succión mínima, bombas 2 a N (bar)", f(pf["psuc_min"]), "≥ 0 (sin vacío en la línea)",
                   "ok" if pf["psuc_min"] >= 0 else "no")]
    return filas


DEF = {"th": 50, "cw": 30, "ss": 2.7, "sl": 1.0, "d50": 100, "nl": 1, "np": 2, "arr": "ser",
       "boost": "junto", "dn": 160, "pn": "PN16", "L": 1000, "z": 30, "niv": 1, "pfin": 0,
       "fl": 1.0, "eps": 0.000007, "mu": 0.00107, "etat": 90, "marg": 20, "ks": [k[1] for k in KS],
       "alt": 0, "temp": 20, "ls": 10, "ds": 200, "kss": 2.0, "nss": 7000, "tc": 0, "pcar": 14,
       "x2": 250, "x3": 500, "x4": 750, "dzm": "lin", "dz2": 20, "dz3": 10, "dz4": 5}
NOM = {"ok": "Sirve", "rango": "Por rango", "alerta": "Con reparo", "no": "No sirve"}
COLOR = {"ok": "#1d7a3c", "rango": "#0b6e69", "alerta": "#9a6400", "no": "#b3261e"}
ARR = {"ser": "Booster (serie)", "par": "Paralelo"}
BOOST = {"junto": "Juntas", "linea": "En la línea"}
DZM = {"lin": "Calculado (lineal)", "man": "Ingresado"}
SUPUESTOS = """Pérdidas: Darcy-Weisbach con Colebrook y coeficientes K. Viscosidad de pulpa: Thomas.

Velocidad límite: FL·√(2gD(S−1)). FL = 1,0 es un supuesto; confirmar con el gráfico de Durand.

Corrección por sólidos: HR = ER = 1 − 0,00038·Cw·(SG−1)·ln(d50/25), acotada entre 0,5 y 1.

Curvas leídas a mano desde las hojas CNSME (agua limpia), escaladas por leyes de afinidad: tolerancia estimada de algunos por ciento. Cada curva declara la velocidad a la que fue leída.

Modelos sin curva: se comparan solo contra el rango publicado (3/2D-HH y 6/4F-HH son de otro fabricante). El rango es rectangular y puede aprobar puntos que la curva real no cubre.

La zona recomendada (50 a 115 % del caudal de mejor eficiencia) es un criterio práctico, no del fabricante.

NPSH: NPSHa = (Patm − Pv)/(ρg) + nivel − pérdidas de succión, con el estanque a presión atmosférica (Patm según altitud, Pv del agua a la temperatura dada; el nivel es el mínimo operativo sobre el eje de la bomba). NPSHr se ESTIMA con la velocidad específica de succión (Nss, por defecto 7000 en unidades US): es un supuesto, hay que confirmarlo con la curva NPSHr del proveedor. Solo se evalúa la primera bomba y solo en modelos con curva. Rechaza si NPSHa < NPSHr y avisa bajo 1,3 x NPSHr.

Golpe de ariete: velocidad de onda de Korteweg con la compresibilidad de la mezcla (Wood) y el módulo corto plazo del PE100 (1 GPa). Cierre instantáneo: Joukowsky (peor caso, cota superior). Si ingresas un tiempo de cierre mayor que 2L/a se usa Michaud. Criterio: presión de operación + sobrepresión ≤ 1,5 x PN (ocasional); confirmar con el fabricante de la tubería. No modela el perfil del terreno, la separación de columna ni el aire atrapado.

Distancia entre bombas (booster en la línea): la bomba 1 está en 0 m y tú ingresas la posición de las demás. Se supone gradiente hidráulico uniforme (pérdidas + subida de cota repartidas parejo sobre el largo; no hay perfil de terreno, así que el desnivel de cada bomba a la descarga es Desnivel x (1 − posición/largo), salvo que lo ingreses) y que todas las bombas entregan la misma altura (H/N). La "distancia máxima" es hasta donde la presión de descarga alcanza a cubrir la pérdida antes de llegar a 0 bar en la succión siguiente. El esquema no está a escala vertical; el número de líneas (N° de líneas) no se dibuja: se muestra una línea.\n\nPresión de carcasa: con la descarga cerrada cada bomba en serie suma su altura de cierre (de la curva a la velocidad de operación; sin curva, 1,1 x altura máxima publicada). Se compara con el límite general del caso (14 bar por defecto: bomba AH con revestimiento de goma según Weir, boletín técnico 21) o con el límite por modelo si se completa PCARCASA con la hoja de datos. Excederlo deja el modelo "Con reparo".

PN20 (PE100 SDR9) usa espesores ISO 4427; confirmar con el fabricante. No se corrige por temperatura ni por desgaste de la pared.

No verifica tamaño máximo de partícula ni vibración.

Herramienta de preselección: no reemplaza la validación del proveedor. No está afiliada a CNSME."""


def fm(x, d=1):
    return f"{x:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------- esquema de la línea ----------
def esquema(p, s, o, W=1100, H=490):
    """Primitivas gráficas (listas de dicts) del esquema de la línea y las bombas; sirve para Tk y para SVG.
    Esquema sin escala: la posición horizontal sí es proporcional a la distancia; la cota es solo ilustrativa."""
    pf = perfil(p, s)
    n, L = p["np"], p["L"]
    out = []

    def T(x, y, txt, size=11, bold=False, anchor="center", color="#222222"):
        out.append({"t": "text", "x": x, "y": y, "txt": txt, "size": size, "bold": bold, "anchor": anchor, "color": color})

    def Ln(pts, color="#333333", w=2, dash=None, arrow=False):
        out.append({"t": "line", "pts": pts, "color": color, "w": w, "dash": dash, "arrow": arrow})

    def R(x0, y0, x1, y1, fill="", color="#333333", dash=None):
        out.append({"t": "rect", "box": (x0, y0, x1, y1), "fill": fill, "color": color, "dash": dash})

    def Ov(x, y, r, fill="#dbeafe", color="#1d4ed8"):
        out.append({"t": "oval", "box": (x - r, y - r, x + r, y + r), "fill": fill, "color": color})

    serie_linea = etapas_en_linea(p) > 1
    xl, xr = 90, W - 140
    y0 = 160
    pts = [(0.0, 0.0)] + ([(f["x"], p["z"] - f["dz"]) for f in pf["filas"][1:]] if serie_linea else []) + [(float(L), float(p["z"]))]
    sv = 70 / max(1.0, max(abs(e) for _, e in pts))        # escala vertical ilustrativa
    def Y(x):
        for (xa, ea), (xb, eb) in zip(pts, pts[1:], strict=False):
            if xa <= x <= xb and xb > xa:
                return y0 - sv * (ea + (eb - ea) * (x - xa) / (xb - xa))
        return y0 - sv * pts[-1][1]
    dz = sv * p["z"]
    def X(m): return xl + (xr - xl) * m / L

    tit = "Esquema de la línea (horizontal proporcional a la distancia; cota ilustrativa)"
    T(W / 2, 16, tit, 12, True)
    # estanque
    R(xl - 70, y0 - 70, xl - 20, y0 + 6, "#e0f2fe", "#0369a1")
    R(xl - 70, y0 - 30, xl - 20, y0 + 6, "#7dd3fc", "#0369a1")
    T(xl - 45, y0 + 22, "Estanque", 10)
    T(xl - 45, y0 + 35, f"nivel {fm(p['niv'])} m", 9, color="#555555")
    # tubería
    Ln([(xl - 20, y0 - 3), (xl, y0 - 3)] + [(X(xx), Y(xx) - 3) for xx, _ in pts[1:]], "#475569", 4)
    ann = f"HDPE DN{p['dn']} {p['pn']}  ·  L = {fm(L, 0)} m  ·  {fm(s['v'], 2)} m/s  ·  Q = {fm(s['Q'], 0)} m³/h"
    T((xl + xr) / 2, y0 - dz / 2 - 78, ann, 10, color="#334155")
    # descarga
    R(xr, Y(L) - 28, xr + 105, Y(L) + 12, "#fef9c3", "#a16207")
    T(xr + 52, Y(L) - 15, "Descarga", 10, True)
    T(xr + 52, Y(L) - 2, f"+{fm(p['z'], 0)} m  ·  {fm(p['pfin'], 0)} psi", 9)
    # bombas
    if p["arr"] == "par" and n > 1:
        bx = xl + 40
        for i in range(n):
            by = y0 - 3 + (i - (n - 1) / 2) * 52
            Ov(bx, by, 18)
            T(bx, by + 4, f"B{i + 1}", 10, True)
            Ln([(bx - 18, by), (bx - 40, by), (bx - 40, y0 - 3)], "#475569", 3)
            Ln([(bx + 18, by), (bx + 40, by), (bx + 40, y0 - 3)], "#475569", 3)
        T(bx, y0 - 3 + (n / 2) * 52 + 4, "Bombas en paralelo (mismo punto)", 9, color="#555555")
        pos = [(bx, y0 - 3)]
    elif serie_linea:
        pos = []
        for i, f in enumerate(pf["filas"]):
            px, py = X(f["x"]), Y(f["x"]) - 3
            Ov(px, py, 18)
            T(px, py + 4, f"B{i + 1}", 10, True)
            pos.append((px, py))
        for a, b, f in zip(pos, pos[1:], pf["filas"][1:], strict=False):          # cotas de distancia
            yd = max(a[1], b[1]) + 52
            Ln([(a[0], yd), (b[0], yd)], "#b45309", 1.5, arrow=True)
            Ln([(b[0], yd), (a[0], yd)], "#b45309", 1.5, arrow=True)
            Ln([(a[0], a[1] + 18), (a[0], yd + 6)], "#b45309", 1, (3, 3))
            Ln([(b[0], b[1] + 18), (b[0], yd + 6)], "#b45309", 1, (3, 3))
            T((a[0] + b[0]) / 2, yd - 9, f"{fm(f['dx'], 0)} m", 11, True, color="#b45309")
        x_last = pf["filas"][-1]["x"]
        if L - x_last > 0:
            T((X(x_last) + xr) / 2, Y((x_last + L) / 2) + 24, f"{fm(L - x_last, 0)} m hasta la descarga", 9, color="#555555")
    else:
        w = 52
        R(xl - 8, y0 - 3 - 30, xl + w * n + 6, y0 - 3 + 30, "", "#64748b", (4, 3))
        pos = []
        for i in range(n):
            px = xl + 18 + i * w
            Ov(px, y0 - 3, 18)
            T(px, y0 - 3 + 4, f"B{i + 1}", 10, True)
            pos.append((px, y0 - 3))
        T(xl - 8, y0 + 50, "Bombas juntas en la misma estación: distancia entre ejes 0 m (no se modela)" if n > 1
          else "Una bomba", 9, anchor="w", color="#555555")
    # tarjetas por bomba
    nb = len(pf["filas"]) if p["arr"] == "ser" else 1
    nb = n if p["arr"] == "par" else nb
    cw = min(230, (W - 40) / max(nb, 1) - 10)
    for i in range(nb):
        f = pf["filas"][i] if i < len(pf["filas"]) else pf["filas"][0]
        cx = 20 + (W - 40) * (i + 0.5) / nb
        top = 285
        R(cx - cw / 2, top, cx + cw / 2, top + 192, "#f8fafc", "#94a3b8")
        T(cx, top + 14, f"Bomba {i + 1}", 12, True)
        lin = [o["nom"],
               f"{fm(o['Qb'], 0)} m³/h  ·  {fm(o['Hb'], 0)} m agua",
               (f"{fm(o['rpm'], 0)} rpm  ·  η {fm(o['eta'], 0)} %" if o["rpm"] else "rpm: sin curva"),
               (f"motor {o['motor']} kW" if o["motor"] else ""),
               f"P succión {fm(f['suc_bar'], 2)} bar",
               f"P descarga {fm(f['dis_bar'], 2)} bar",
               f"NPSHa {fm(f['npsha'])} m" + (f"  ·  NPSHr {fm(o['npshr'])} m" if o["npshr"] else ""),
               f"Desnivel a la descarga {fm(f['dz'], 0)} m",
               (f"a {fm(f['dx'], 0)} m de la bomba {i}" if (serie_linea and i) else "")]
        k = 0
        for j, t in enumerate(lin):
            if t:
                T(cx, top + 38 + k * 18, t if len(t) <= 34 else t[:33] + "…", 10, anchor="center",
                  color=("#b91c1c" if j == 4 and f["suc_bar"] < 0 else "#222222"))
                k += 1
        if i < len(pos) and p["arr"] != "par":
            Ln([pos[i], (pos[i][0], top)], "#cbd5e1", 1, (2, 3))
    return out


def esquema_svg(prims, W=1100, H=490):
    """Convierte las primitivas del esquema en un SVG autocontenido."""
    from xml.sax.saxutils import escape
    d = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Arial, Helvetica, sans-serif">',
         f'<rect width="{W}" height="{H}" fill="white"/>',
         '<defs><marker id="f" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#b45309"/></marker></defs>']
    for g in prims:
        if g["t"] == "line":
            pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in g["pts"])
            da = f' stroke-dasharray="{g["dash"][0]},{g["dash"][1]}"' if g["dash"] else ""
            mk = ' marker-end="url(#f)"' if g["arrow"] else ""
            d.append(f'<polyline points="{pts}" fill="none" stroke="{g["color"]}" stroke-width="{g["w"]}"{da}{mk}/>')
        elif g["t"] in ("rect", "oval"):
            x0, y0, x1, y1 = g["box"]
            fill = g.get("fill") or "none"
            if g["t"] == "rect":
                da = f' stroke-dasharray="{g["dash"][0]},{g["dash"][1]}"' if g.get("dash") else ""
                d.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" fill="{fill}" stroke="{g["color"]}"{da}/>')
            else:
                d.append(f'<ellipse cx="{(x0 + x1) / 2:.1f}" cy="{(y0 + y1) / 2:.1f}" rx="{(x1 - x0) / 2:.1f}" ry="{(y1 - y0) / 2:.1f}" fill="{fill}" stroke="{g["color"]}" stroke-width="2"/>')
        else:
            anc = {"center": "middle", "w": "start", "e": "end"}.get(g["anchor"], "middle")
            peso = ' font-weight="bold"' if g["bold"] else ""
            d.append(f'<text x="{g["x"]:.1f}" y="{g["y"] + g["size"] * 0.35:.1f}" font-size="{g["size"] + 1}" text-anchor="{anc}" '
                     f'fill="{g["color"]}"{peso}>{escape(g["txt"])}</text>')
    d.append("</svg>")
    return "\n".join(d)


def csv_texto(t):
    """Evita que Excel interprete como fórmula un texto que empieza con = + - @."""
    t = str(t)
    return "'" + t if t[:1] in ("=", "+", "-", "@", "\t", "\r") else t


def guardar_atomico(ruta, texto):
    """Escribe en un temporal del mismo directorio y reemplaza: un corte no deja el archivo a medias."""
    carpeta = os.path.dirname(os.path.abspath(ruta))
    fd, tmp = tempfile.mkstemp(dir=carpeta, prefix=".caso_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(texto)
        os.replace(tmp, ruta)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def filas_csv(p, s, ops):
    """Contenido del CSV de resultados como lista de filas (sin I/O)."""
    filas = [["Caudal m3/h", fm(s["Q"]), "Altura m", fm(s["H"]), "Equiv. agua m", fm(s["Hw"])],
             ["Verificación", "Valor", "Criterio", "Estado"]]
    filas += [[csv_texto(a), b, csv_texto(c), NOM.get(e, e) if e != "ok" else "Cumple"] for a, b, c, e in verificaciones(p, s)]
    filas.append(["Modelo", "Bombas", "Arreglo", "Estado", "m3/h por bomba", "m por bomba",
                  "rpm", "Eficiencia %", "Motor kW", "NPSHa m", "NPSHr est. m", "P carcasa bar", "Observación"])
    for o in ops:
        filas.append([csv_texto(o["nom"]), o["np"], ARR[o["arr"]] if o["np"] > 1 else "1 bomba", NOM[o["estado"]],
                      fm(o["Qb"], 0), fm(o["Hb"], 0), fm(o["rpm"], 0) if o["rpm"] else "",
                      fm(o["eta"], 0) if o["eta"] else "", o["motor"],
                      fm(o["npsha"]) if o["npsha"] is not None else "", fm(o["npshr"]) if o["npshr"] else "",
                      fm(o["pcar"]) if o["pcar"] is not None else "", csv_texto(o["motivo"])])
    return filas


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"Selector de bombas de pulpa {VERSION}")
        root.geometry("1280x780")
        root.minsize(1120, 680)
        self.p = dict(DEF, ks=list(DEF["ks"]))
        self.modelo = None
        self.vars = {}
        self._pend = None
        self._pend_g = None
        self.actual = None
        st = ttk.Style()
        if "clam" in st.theme_names() and st.theme_use() == "default":
            st.theme_use("clam")

        left = ttk.Frame(root, padding=8)
        left.pack(side="left", fill="y")
        right = ttk.Frame(root, padding=(0, 8, 8, 8))
        right.pack(side="left", fill="both", expand=True)
        self._entradas(left)

        kp = ttk.LabelFrame(right, text="Sistema", padding=6)
        kp.pack(fill="x")
        self.kpi = []
        for i in range(8):
            f = ttk.Frame(kp, padding=4)
            f.grid(row=i // 4, column=i % 4, sticky="w")
            kp.columnconfigure(i % 4, weight=1)
            t, v = ttk.Label(f), ttk.Label(f, font=("TkDefaultFont", 15, "bold"))
            t.pack(anchor="w"); v.pack(anchor="w")
            self.kpi.append((t, v))
        self.alerta = tk.Label(right, anchor="w", justify="left", fg=COLOR["no"], wraplength=850)
        self.alerta.pack(fill="x", pady=4)
        right.bind("<Configure>", lambda e: self.alerta.config(wraplength=max(300, e.width - 20)))

        nb = self.nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True)
        t1 = ttk.Frame(nb, padding=6); nb.add(t1, text="Opciones que sirven")
        ttk.Label(t1, text="Menor número de bombas (1 a 4) por modelo; caudal y altura son por bomba. Haz clic en una fila para ver su curva.").pack(anchor="w")
        self.t_ops = self._tabla(t1, True)
        t2 = ttk.Frame(nb, padding=6); nb.add(t2, text="Bomba y curva")
        top = ttk.Frame(t2); top.pack(fill="x")
        ttk.Label(top, text="Modelo").pack(side="left")
        self.cmb = ttk.Combobox(top, state="readonly", width=34, values=[b[0] for b in BOMBAS])
        self.cmb.pack(side="left", padx=6)
        self.cmb.bind("<<ComboboxSelected>>", lambda e: self._elegir(self.cmb.get()))
        self.res = tk.Label(t2, anchor="w", justify="left", wraplength=820)
        self.res.pack(fill="x", pady=4)
        self.cv = tk.Canvas(t2, bg="white", highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Configure>", self._redibujar)
        t3 = ttk.Frame(nb, padding=6); nb.add(t3, text="Diámetros")
        self.t_dn = self._arbol(t3, [("dn", "DN", 70), ("v", "m/s", 80), ("vl", "V límite", 80),
                                     ("h", "Altura m", 90), ("bar", "bar", 70), ("pm", "bar + ariete", 90),
                                     ("r", "Resultado", 200)])
        t6 = ttk.Frame(nb, padding=6); nb.add(t6, text="Verificaciones")
        self.t_ver = self._arbol(t6, [("c", "Verificación", 330), ("v", "Valor", 110), ("k", "Criterio", 330), ("e", "Estado", 90)])
        t7 = ttk.Frame(nb, padding=6); nb.add(t7, text="Línea y bombas")
        bar7 = ttk.Frame(t7); bar7.pack(fill="x")
        self.nota7 = ttk.Label(bar7, foreground="#555555", wraplength=620, justify="left")
        self.nota7.pack(side="left", fill="x", expand=True)
        ttk.Button(bar7, text="Exportar diagrama (SVG)…", command=self.exportar_esquema).pack(side="right")
        self.cv7 = tk.Canvas(t7, bg="white", highlightthickness=0, height=360)
        self.cv7.pack(fill="both", expand=True, pady=4)
        self.cv7.bind("<Configure>", lambda e: self._esquema())
        self.t_pos = self._arbol(t7, [("b", "Bomba", 60), ("x", "Posición m", 90), ("d", "A la anterior m", 110),
                                      ("dm", "Distancia máx. m", 120), ("ps", "P succión bar", 100),
                                      ("pd", "P descarga bar", 110), ("n", "NPSHa m", 80), ("dz", "Desnivel a descarga m", 150),
                                      ("e", "Estado", 90)])
        self.t_pos.configure(height=4)
        self.t_pos.master.pack_configure(expand=False, fill="x")
        t4 = ttk.Frame(nb, padding=6); nb.add(t4, text="Todos los modelos")
        self.t_all = self._tabla(t4, False)
        t5 = ttk.Frame(nb, padding=6); nb.add(t5, text="Supuestos")
        tx = tk.Text(t5, wrap="word", relief="flat", font="TkDefaultFont")
        tx.insert("1.0", SUPUESTOS); tx.config(state="disabled"); tx.pack(fill="both", expand=True)
        self.calc()

    # ---------- entradas ----------
    def _entradas(self, left):
        nb = ttk.Notebook(left)
        nb.pack(fill="both", expand=True)
        tabs = {}
        for n in ["Caso", "Línea", "Pulpa", "Verif.", "K"]:
            tabs[n] = ttk.Frame(nb, padding=8)
            nb.add(tabs[n], text=n)

        def campo(tab, key, texto, opciones=None):
            row = tabs[tab].grid_size()[1]
            ttk.Label(tabs[tab], text=texto).grid(row=row, column=0, sticky="w", pady=3)
            if opciones:
                var = tk.StringVar(value=opciones[self.p[key]])
                w = ttk.Combobox(tabs[tab], textvariable=var, values=list(opciones.values()),
                                 state="readonly", width=15)
            else:
                var = tk.StringVar(value=str(self.p[key]))
                w = ttk.Entry(tabs[tab], textvariable=var, width=17)
            w.grid(row=row, column=1, sticky="e", padx=(8, 0))
            var.trace_add("write", lambda *a: self._leer())
            self.vars[key] = (var, opciones)

        campo("Caso", "th", "t/h secas")
        campo("Caso", "cw", "% sólidos (peso)")
        campo("Caso", "nl", "N° de líneas", {n: str(n) for n in (1, 2, 3)})
        campo("Caso", "np", "N° de bombas", {n: str(n) for n in (1, 2, 3, 4)})
        campo("Caso", "arr", "Arreglo", ARR)
        campo("Caso", "boost", "Ubicación booster", BOOST)
        campo("Caso", "dn", "DN HDPE (mm)", {n: str(n) for n in DN})
        campo("Caso", "pn", "Clase", {k: k for k in DI})
        for k, t in [("L", "Largo por línea (m)"), ("z", "Desnivel (m)"), ("niv", "Nivel estanque (m)"),
                     ("pfin", "Presión final (psi)")]:
            campo("Línea", k, t)
        ttk.Label(tabs["Línea"], text="Booster en la línea: posición de cada bomba\n(m desde la bomba 1, que está en 0 m)",
                  foreground="#555555", justify="left").grid(row=tabs["Línea"].grid_size()[1], column=0, columnspan=2, sticky="w", pady=(10, 2))
        for k, t in [("x2", "Posición bomba 2 (m)"), ("x3", "Posición bomba 3 (m)"), ("x4", "Posición bomba 4 (m)")]:
            campo("Línea", k, t)
        ttk.Label(tabs["Línea"], text="Desnivel de cada bomba a la descarga (m, + = bomba más abajo).\nBomba 1 = Desnivel de la línea.",
                  foreground="#555555", justify="left").grid(row=tabs["Línea"].grid_size()[1], column=0, columnspan=2, sticky="w", pady=(10, 2))
        campo("Línea", "dzm", "Desnivel de las bombas", DZM)
        for k, t in [("dz2", "Desnivel bomba 2 (m)"), ("dz3", "Desnivel bomba 3 (m)"), ("dz4", "Desnivel bomba 4 (m)")]:
            campo("Línea", k, t)
        for k, t in [("ss", "SG sólido"), ("sl", "SG líquido"), ("d50", "d50 (µm)"), ("fl", "FL de Durand"),
                     ("mu", "Visc. agua (Pa·s)"), ("eps", "Rugosidad (m)"), ("etat", "Transmisión (%)"),
                     ("marg", "Margen motor (%)")]:
            campo("Pulpa", k, t)
        for k, t in [("alt", "Altitud (m.s.n.m.)"), ("temp", "Temperatura (°C)"), ("ls", "Largo de succión (m)"),
                     ("ds", "Diám. interior succión (mm)"), ("kss", "K total de succión"),
                     ("nss", "Vel. específica succión"), ("tc", "Cierre/paro (s; 0 = peor caso)"),
                     ("pcar", "Presión máx. carcasa (bar)")]:
            campo("Verif.", k, t)
        ttk.Label(tabs["K"], text="Cantidad por línea").grid(row=0, column=0, columnspan=2, sticky="w")
        self.kvars = []
        for i, (nom, n, k) in enumerate(KS):
            ttk.Label(tabs["K"], text=f"{nom} (K {k})").grid(row=i + 1, column=0, sticky="w", pady=2)
            var = tk.StringVar(value=str(n))
            ttk.Entry(tabs["K"], textvariable=var, width=6).grid(row=i + 1, column=1, padx=(8, 0))
            var.trace_add("write", lambda *a: self._leer())
            self.kvars.append(var)
        for texto, fn in [("Guardar caso…", self.guardar), ("Abrir caso…", self.abrir),
                          ("Exportar resultados (CSV)…", self.exportar),
                          ("Restablecer ejemplo", lambda: self._cargar(DEF))]:
            ttk.Button(left, text=texto, command=fn).pack(fill="x", pady=2)

    def _leer(self):
        """Lee los campos y recalcula. El cálculo se agrupa: una ráfaga de teclas hace un solo cálculo."""
        if getattr(self, "_cargando", False):
            return
        try:
            nuevo = dict(self.p)
            for key, (var, opc) in self.vars.items():
                if opc:
                    nuevo[key] = next(k for k, v in opc.items() if v == var.get())
                else:
                    nuevo[key] = float(var.get().strip().replace(",", "."))
            nuevo["ks"] = [max(0.0, float(v.get().replace(",", ".") or 0)) for v in self.kvars]
        except (ValueError, StopIteration):
            return  # campo a medio escribir
        self.p = nuevo
        if self._pend:
            self.root.after_cancel(self._pend)
        self._pend = self.root.after(120, self._calc_diferido)

    def _calc_diferido(self):
        self._pend = None
        self.calc()

    def _redibujar(self, _e=None):
        if self._pend_g:
            self.root.after_cancel(self._pend_g)
        self._pend_g = self.root.after(60, self._grafico_diferido)

    def _grafico_diferido(self):
        self._pend_g = None
        self._grafico()

    def _cargar(self, datos):
        self._cargando = True
        self.p = dict(DEF, **datos)
        self.p["ks"] = list(self.p["ks"])
        for key, (var, opc) in self.vars.items():
            var.set(opc[self.p[key]] if opc else f"{self.p[key]:g}" if isinstance(self.p[key], float) else str(self.p[key]))
        for var, n in zip(self.kvars, self.p["ks"], strict=False):
            var.set(f"{n:g}")
        self._cargando = False
        self.modelo = None
        self.calc()

    def guardar(self):
        ruta = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("Caso", "*.json")])
        if not ruta:
            return
        try:
            guardar_atomico(ruta, json.dumps(self.p, indent=1))
        except OSError as e:
            messagebox.showerror("Guardar caso", f"No se pudo guardar el archivo.\n{e.strerror or ''}")

    def abrir(self):
        ruta = filedialog.askopenfilename(filetypes=[("Caso", "*.json")])
        if not ruta:
            return
        try:
            with open(ruta, "rb") as f:
                raw = f.read(MAX_BYTES_CASO + 1)
            datos = leer_caso(raw)
        except (OSError, ValueError) as e:
            messagebox.showerror("Abrir caso", f"El archivo no es un caso válido.\n{e}")
            return
        self._cargar(datos)

    def exportar(self):
        ruta = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not ruta:
            return
        if errores_caso(self.p):
            messagebox.showerror("Exportar", "Corrige las entradas antes de exportar.")
            return
        s = sistema(self.p)
        try:
            buf = io.StringIO()
            csv.writer(buf, delimiter=";").writerows(filas_csv(self.p, s, mejores(s, self.p)))
            guardar_atomico(ruta, "\ufeff" + buf.getvalue())
        except OSError as e:
            messagebox.showerror("Exportar", f"No se pudo escribir el archivo.\n{e.strerror or ''}")

    # ---------- tablas ----------
    def _arbol(self, parent, cols):
        f = ttk.Frame(parent); f.pack(fill="both", expand=True)
        t = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings")
        for k, titulo, ancho in cols:
            t.heading(k, text=titulo)
            t.column(k, width=ancho, minwidth=40, anchor="w" if k in ("mod", "arr", "est", "obs", "r", "c", "k", "e") else "e",
                     stretch=k in ("obs", "k"))
        sy = ttk.Scrollbar(f, orient="vertical", command=t.yview)
        sx = ttk.Scrollbar(f, orient="horizontal", command=t.xview)
        t.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        sx.pack(side="bottom", fill="x"); sy.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        for k, c in COLOR.items():
            t.tag_configure(k, foreground=c)
        return t

    def _tabla(self, parent, con_arreglo):
        cols = [("mod", "Modelo", 190)] + ([("arr", "Arreglo", 105)] if con_arreglo else []) + [
            ("est", "Estado", 80), ("q", "m³/h", 60), ("h", "m", 45), ("rpm", "rpm", 50),
            ("eta", "η %", 40), ("kw", "kW", 40), ("npsh", "NPSHa/r", 70), ("pc", "P carc.", 55),
            ("obs", "Observación", 300)]
        t = self._arbol(parent, cols)
        t.con_arreglo = con_arreglo
        t.datos = {}
        t.bind("<ButtonRelease-1>", lambda e: self._clic(t, e))
        return t

    def _llenar(self, t, filas):
        t.delete(*t.get_children())
        t.datos = {}
        for o in filas:
            arr = "1 bomba" if o["np"] == 1 else f"{o['np']} en {'booster' if o['arr'] == 'ser' else 'paralelo'}"
            npsh = "–" if o["npsha"] is None else (fm(o["npsha"]) + (f" / {fm(o['npshr'])}" if o["npshr"] else ""))
            v = [o["nom"]] + ([arr] if t.con_arreglo else []) + [
                NOM[o["estado"]], fm(o["Qb"], 0), fm(o["Hb"], 0), fm(o["rpm"], 0) if o["rpm"] else "–",
                fm(o["eta"], 0) if o["eta"] else "–", o["motor"] or "–", npsh,
                fm(o["pcar"]) if o["pcar"] is not None else "–", o["motivo"]]
            iid = t.insert("", "end", values=v, tags=(o["estado"],))
            t.datos[iid] = o

    def _clic(self, t, e):
        iid = t.identify_row(e.y)
        if not iid:
            return
        o = t.datos.get(iid)
        if not o:
            return
        if t.con_arreglo:
            self._cargando = True
            self.p["np"] = o["np"]
            self.vars["np"][0].set(str(o["np"]))
            if o["np"] > 1:
                self.p["arr"] = o["arr"]
                self.vars["arr"][0].set(ARR[o["arr"]])
            self._cargando = False
        self._elegir(o["nom"])
        self.nb.select(1)

    def _elegir(self, nombre):
        self.modelo = nombre
        self.calc()

    # ---------- cálculo ----------
    def _limpiar(self, mensaje):
        self.alerta.config(text=mensaje)
        for t in (self.t_ops, self.t_all, self.t_dn, self.t_ver, self.t_pos):
            t.delete(*t.get_children())
        self.cv7.delete("all")
        for _, v in self.kpi:
            v.config(text="–")
        self.res.config(text="")
        self.cv.delete("all")
        self.actual = None

    def _alertas(self, p, s, ar):
        al = []
        pn = int(p["pn"][2:])
        if s["v"] < s["VL"]:
            al.append(f"La línea sedimenta: {fm(s['v'], 2)} m/s es menor que la velocidad límite de {fm(s['VL'], 2)} m/s.")
        elif s["v"] > 4:
            al.append("Velocidad sobre 4 m/s: desgaste alto y fricción excesiva.")
        if ar["pop"] > pn:
            al.append(f"La presión de operación ({fm(ar['pop'])} bar) excede la clase {p['pn']} de la tubería.")
        elif ar["pmax"] > ar["limite"]:
            al.append(f"Con golpe de ariete ({ar['metodo']}, +{fm(ar['dp'])} bar) la presión llega a {fm(ar['pmax'])} bar, "
                      f"sobre el límite de {fm(ar['limite'], 0)} bar ({FACTOR_ARIETE:g} x {p['pn']}).")
        if p["cw"] > 45:
            al.append("Sobre 45 % de sólidos la pulpa puede ser no newtoniana: el modelo no es confiable sin reología medida.")
        if p["d50"] < 25:
            al.append("d50 bajo 25 µm: se toma HR = 1 y Durand pierde validez.")
        if etapas_en_linea(p) > 1:
            pf = perfil(p, s)
            for f in pf["filas"][1:]:
                if f["suc_bar"] < 0:
                    al.append(f"Bomba {f['i']}: la presión cae a {fm(f['suc_bar'], 2)} bar en su succión (vacío en la línea). "
                              f"Acércala a la bomba anterior: máximo {fm(f['dmax'], 0)} m desde ella.")
        su = succion(p, s, caudal_succion(s, p))
        if su["npsha"] <= 0:
            al.append(f"NPSH disponible negativo en la succión ({fm(su['npsha'])} m): ninguna bomba funcionará.")
        return al

    def calc(self):
        p = self.p
        err = errores_caso(p)
        if err:
            self._limpiar("Revisa las entradas: " + "; ".join(err[:3]) + ("…" if len(err) > 3 else "."))
            return
        try:
            s = sistema(p)
            if not all(math.isfinite(s[k]) for k in ("Q", "H", "Hw", "v", "VL")):
                raise ArithmeticError
            ar = ariete(p, s)
            ops = mejores(s, p)
        except (ArithmeticError, ValueError):
            self._limpiar("Estas entradas dan un cálculo sin solución numérica: revisa los valores.")
            return
        bar = ar["pop"]
        pn = int(p["pn"][2:])
        datos = [("Caudal de pulpa (m³/h)", fm(s["Q"])), ("SG pulpa  ·  Cv", f"{fm(s['sg'], 3)}  ·  {fm(s['cv'] * 100)} %"),
                 ("Velocidad por línea (m/s)", fm(s["v"], 2)), ("Velocidad límite Durand (m/s)", fm(s["VL"], 2)),
                 ("Altura total (m de pulpa)", fm(s["H"])), (f"Equiv. en agua (m), HR {fm(s['HR'], 3)}", fm(s["Hw"])),
                 ("Fricción + singulares (m)", fm(s["hf"] + s["hk"])),
                 ("Presión máx. (bar)  ·  con ariete", f"{fm(bar)}  ·  {fm(ar['pmax'])}")]
        for (t, v), (a, b) in zip(self.kpi, datos, strict=True):
            t.config(text=a); v.config(text=b)
        self.alerta.config(text="\n".join(self._alertas(p, s, ar)))

        self._llenar(self.t_ops, ops)
        if not ops:
            self.t_ops.insert("", "end", values=["Ningún modelo sirve", "", "", "", "", "", "", "", "", "",
                              "Cambia el diámetro, el número de líneas o la succión"])
        self._llenar(self.t_all, [evaluar(b, s, p, p["np"], p["arr"]) for b in BOMBAS])
        self.t_dn.delete(*self.t_dn.get_children())
        i = DN.index(p["dn"])
        for d in DN[max(0, i - 3):i + 5]:
            t = sistema(p, d)
            pq = dict(p, dn=d)
            at = ariete(pq, t)
            pb = at["pop"]
            res, tag = (("Sedimenta", "no") if t["v"] < t["VL"] else
                        (f"Excede {p['pn']}", "no") if pb > pn else
                        ("Excede con ariete", "alerta") if at["pmax"] > at["limite"] else ("Cumple", "ok"))
            iid = self.t_dn.insert("", "end", values=[d, fm(t["v"], 2), fm(t["VL"], 2), fm(t["H"], 0), fm(pb), fm(at["pmax"]), res], tags=(tag,))
            if d == p["dn"]:
                self.t_dn.selection_set(iid)
        self.t_ver.delete(*self.t_ver.get_children())
        for c, v, k, e in verificaciones(p, s):
            self.t_ver.insert("", "end", values=[c, v, k, "Cumple" if e == "ok" else NOM[e]], tags=(e,))

        nombre = self.modelo or (ops[0]["nom"] if ops else BOMBAS[0][0])
        self.cmb.set(nombre)
        b = next(x for x in BOMBAS if x[0] == nombre)
        o = evaluar(b, s, p, p["np"], p["arr"])
        arr = "1 bomba" if p["np"] == 1 else f"{p['np']} bombas en {'booster' if p['arr'] == 'ser' else 'paralelo'}"
        txt = f"{NOM[o['estado']]} con {arr}: {o['motivo']}.\nPor bomba: {fm(o['Qb'], 0)} m³/h a {fm(o['Hb'], 0)} m de agua"
        if o["rpm"]:
            txt += f"  ·  {fm(o['rpm'], 0)} rpm  ·  η {fm(o['eta'], 0)} %"
        if o["motor"]:
            txt += f"  ·  motor {o['motor']} kW"
        if o["npsha"] is not None:
            txt += f"\nNPSHa {fm(o['npsha'])} m" + (f"  ·  NPSHr estimado {fm(o['npshr'])} m" if o["npshr"] else "  ·  NPSHr: falta la curva")
        if o["pcar"] is not None:
            txt += f"  ·  P carcasa cerrada {fm(o['pcar'])} bar (límite {fm(o['plim'], 0)})"
        self.res.config(text=txt + f"\nFuente: {b[10]}.", fg=COLOR[o["estado"]])
        self.actual = (b, s, o)
        self._grafico()
        self._esquema()

    def _esquema(self):
        cv = self.cv7
        cv.delete("all")
        self.t_pos.delete(*self.t_pos.get_children())
        if not getattr(self, "actual", None):
            return
        b, s, o = self.actual
        p = self.p
        pf = perfil(p, s)
        if etapas_en_linea(p) > 1:
            self.nota7.config(text="Distancias según las posiciones que ingresas (pestaña Línea). Supuestos: gradiente uniforme "
                              "(sin perfil de terreno) y todas las bombas entregan la misma altura. La bomba 1 está en 0 m.")
        elif p["arr"] == "ser" and p["np"] > 1:
            self.nota7.config(text="Bombas juntas en la misma estación: no hay distancia entre ellas. Para distribuirlas elige "
                              "'En la línea' en Ubicación booster e ingresa sus posiciones.")
        else:
            self.nota7.config(text="Sin bombas en serie: no hay distancia entre bombas que calcular.")
        for f in pf["filas"]:
            est = "no" if f["suc_bar"] < 0 else "ok"
            self.t_pos.insert("", "end", values=[f"B{f['i']}", fm(f["x"], 0), fm(f["dx"], 0) if f["i"] > 1 else "–",
                                                 fm(f["dmax"], 0) if f["dmax"] else "–", fm(f["suc_bar"], 2),
                                                 fm(f["dis_bar"], 2), fm(f["npsha"]), fm(f["dz"], 0),
                                                 "Cumple" if est == "ok" else "Vacío"], tags=(est,))
        W = max(cv.winfo_width(), 700)
        sc = W / 1100
        for g in esquema(p, s, o):
            if g["t"] == "text":
                cv.create_text(g["x"] * sc, g["y"] * sc, text=g["txt"], anchor=g["anchor"], fill=g["color"],
                               font=("TkDefaultFont", max(7, round(g["size"] * min(1, sc + 0.15))), "bold" if g["bold"] else "normal"))
            elif g["t"] == "line":
                cv.create_line(*[v * sc for xy in g["pts"] for v in xy], fill=g["color"], width=g["w"], dash=g["dash"],
                               arrow="last" if g["arrow"] else None)
            elif g["t"] == "rect":
                cv.create_rectangle(*[v * sc for v in g["box"]], fill=g["fill"], outline=g["color"], dash=g["dash"])
            else:
                cv.create_oval(*[v * sc for v in g["box"]], fill=g["fill"], outline=g["color"], width=2)
        cv.configure(scrollregion=(0, 0, W, 490 * sc))

    def exportar_esquema(self):
        if not getattr(self, "actual", None):
            messagebox.showerror("Exportar", "Corrige las entradas antes de exportar.")
            return
        ruta = filedialog.asksaveasfilename(defaultextension=".svg", filetypes=[("Imagen SVG", "*.svg")])
        if not ruta:
            return
        b, s, o = self.actual
        try:
            guardar_atomico(ruta, esquema_svg(esquema(self.p, s, o)))
        except OSError as e:
            messagebox.showerror("Exportar", f"No se pudo escribir el archivo.\n{e.strerror or ''}")

    def _grafico(self):
        cv = self.cv
        cv.delete("all")
        if not getattr(self, "actual", None):
            return
        b, s, o = self.actual
        W, H = max(cv.winfo_width(), 300), max(cv.winfo_height(), 220)
        if not b[11]:
            cv.create_text(W / 2, H / 2, width=W - 40, text="Este modelo no tiene curva cargada: solo se compara "
                           "contra el rango publicado. Pide la curva al proveedor.")
            return
        c, nmin, nmax = CURVAS[b[11]], b[6], b[7]
        n = c.get("n") or nmax
        np_, par = self.p["np"], self.p["arr"] == "par"

        def sys_h(q):
            a = s["altura"](q * np_ if par else q)
            return (a["H"] if par else a["H"] / np_) / s["HR"]

        qx = max(c["qmax"] * nmax / n, o["Qb"] * 1.2)
        hx = min(200, max(h0(c, 0) * (nmax / n) ** 2 * 1.15, o["Hb"] * 1.25))
        x0, r_, t, bt = 50, W - 15, 20, H - 76

        def X(q): return x0 + q / qx * (r_ - x0)
        def Y(h): return bt - h / hx * (bt - t)

        for k in range(6):
            q, h = qx * k / 5, hx * k / 5
            cv.create_line(X(q), t, X(q), bt, fill="#dddddd")
            cv.create_line(x0, Y(h), r_, Y(h), fill="#dddddd")
            cv.create_text(X(q), bt + 12, text=f"{q:.0f}")
            cv.create_text(x0 - 8, Y(h), text=f"{h:.0f}", anchor="e")
        cv.create_text((x0 + r_) / 2, bt + 28, text="m³/h por bomba")
        cv.create_text(8, 9, text="m de agua", anchor="w")

        def trazo(fn, a, z, color, **kw):
            pts = []
            for k in range(101):
                q = a + (z - a) * k / 100
                h = fn(q)
                if 0 <= h <= hx:
                    pts += [X(q), Y(h)]
            if len(pts) >= 4:
                cv.create_line(*pts, fill=color, width=2, **kw)

        def curva(r, color, **kw):
            trazo(lambda q: r * r * h0(c, q / r), 0, c["qmax"] * r, color, **kw)

        curva(nmax / n, "#888888", dash=(4, 4))
        curva(nmin / n, "#888888", dash=(4, 4))
        if o["r"]:
            curva(o["r"], COLOR["rango"])
        trazo(sys_h, 0, qx, COLOR["no"])
        x, y = X(o["Qb"]), max(t, Y(o["Hb"]))
        cv.create_oval(x - 5, y - 5, x + 5, y + 5, fill=COLOR["no"], outline="")
        cv.create_text(x0, H - 14, anchor="w", width=W - x0 - 10, text=f"Rojo: sistema y punto requerido. Verde azulado: bomba a la "
                       f"velocidad necesaria. Punteado: rpm mínima ({nmin}) y máxima ({nmax}).")


def main():
    if "--version" in sys.argv:
        print(VERSION)
        return
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (ImportError, AttributeError, OSError):
            pass  # sin soporte DPI: la ventana sale algo borrosa, nada más
    if tk is None:
        sys.exit("Este Python no incluye tkinter: instala Python con soporte Tk.")
    root = tk.Tk()
    App(root)
    if "--prueba" in sys.argv:  # arranque de verificación para la compilación
        root.update()
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
