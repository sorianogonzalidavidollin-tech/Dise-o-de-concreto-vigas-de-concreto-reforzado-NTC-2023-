# -*- coding: utf-8 -*-
"""
Diseño de vigas de concreto reforzado a flexión (NTC-Concreto CDMX 2023).

Requiere:  pip install PyQt6
Ejecutar:  python diseno_vigas.py

Hipótesis de cálculo (NTC 2023, flexión):
  - Deformación unitaria máxima del concreto: ecu = 0.003
  - Bloque equivalente de esfuerzos: f''c = 0.85 f'c, profundidad a = beta1 * c
  - beta1 = 0.85 si f'c <= 280 kg/cm2; si no, beta1 = 1.05 - f'c/1400 >= 0.65
  - Acero elastoplástico: fs = Es * es, limitado a +/- fy
  - Compatibilidad de deformaciones por lecho (cada lecho a su profundidad d_i)
  - MR = FR * Mn
"""

import os
import sys
import math
from datetime import datetime

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QFont
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QDialog, QLabel, QPushButton,
    QSpinBox, QDoubleSpinBox, QComboBox, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox, QMessageBox,
    QHeaderView, QDialogButtonBox, QLineEdit, QFileDialog, QCheckBox,
)

# ----------------------------------------------------------------------------
# Datos
# ----------------------------------------------------------------------------
VERSION = "1"
VARILLAS = list(range(3, 15))  # números 3 a 14 (diámetro en octavos de pulgada)


def area_varilla(numero: int) -> float:
    """Área de una varilla en cm2. Diámetro = numero/8 pulgadas."""
    diametro_cm = numero / 8.0 * 2.54
    return math.pi * diametro_cm ** 2 / 4.0


class Propiedades:
    """Propiedades de materiales con sus valores por defecto."""

    def __init__(self):
        self.FR = 0.9          # factor de resistencia (phi)
        self.fy = 4200.0       # kg/cm2
        self.Es = 2.1e6        # kg/cm2
        self.fc = 250.0        # f'c, kg/cm2
        self.fyv = 4200.0      # fy del estribo, kg/cm2
        self.FRv = 0.75        # factor de resistencia a cortante (NTC 2023, 3.7)

    @property
    def fcc(self) -> float:
        """f''c = 0.85 f'c"""
        return 0.85 * self.fc

    @property
    def beta1(self) -> float:
        if self.fc <= 280.0:
            return 0.85
        return max(1.05 - self.fc / 1400.0, 0.65)


# ----------------------------------------------------------------------------
# Cálculo
# ----------------------------------------------------------------------------
ECU = 0.003


def momento_nominal(b, h, lechos, props: Propiedades):
    """
    b, h en cm. lechos = lista de (As_cm2, d_cm) medido desde la fibra superior
    (fibra en compresión). Devuelve dict con Mn (kg·cm), c, a y detalle.
    """
    fcc, beta1, Es, fy = props.fcc, props.beta1, props.Es, props.fy

    def fuerzas(c):
        a = min(beta1 * c, h)
        Cc = fcc * a * b                      # compresión del concreto (+)
        detalle = []
        suma = Cc
        for As, d in lechos:
            es = ECU * (c - d) / c            # (+) compresión, (-) tensión
            fs = max(min(Es * es, fy), -fy)
            # si el lecho queda dentro del bloque en compresión, descontar el
            # concreto desplazado
            if fs > 0 and d <= a:
                fs_neta = fs - fcc
            else:
                fs_neta = fs
            F = As * fs_neta
            suma += F
            detalle.append((es, fs, F))
        return suma, a, Cc, detalle

    # Bisección sobre c: suma de fuerzas = 0
    lo, hi = 1e-6, 10.0 * h
    f_lo = fuerzas(lo)[0]
    f_hi = fuerzas(hi)[0]
    if f_lo * f_hi > 0:
        raise ValueError("No se encontró equilibrio. Revisa los datos de la sección.")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        f_mid = fuerzas(mid)[0]
        if f_lo * f_mid <= 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
        if hi - lo < 1e-9:
            break
    c = 0.5 * (lo + hi)
    _, a, Cc, detalle = fuerzas(c)

    # Momento respecto a la fibra superior (válido porque ΣF = 0)
    Mn = -Cc * a / 2.0
    for (As, d), (_, _, F) in zip(lechos, detalle):
        Mn -= F * d
    return {"Mn": Mn, "c": c, "a": a, "Cc": Cc, "detalle": detalle}


# ----------------------------------------------------------------------------
# Cortante y torsión (NTC-Concreto 2023, elementos no presforzados, concreto
# de peso normal λ = 1, estribos verticales). Unidades kg y cm.
# Coeficientes en sistema gravitacional (kg/cm²), juntos aquí para poder
# ajustarlos si tu copia de la norma difiere.
# ----------------------------------------------------------------------------
CORTANTE = {
    "k_vc_a": 0.50,      # VcR = FR (0.50 λ √f'c) b d                 (5.5.3.1.1.a)
    "k_vc_b": 2.0,       # VcR = FR (2.0 λ ρ^(1/3) √f'c) b d          (5.5.3.1.1.b)
    "k_vc_max": 1.25,    # VcR ≤ FR (1.25 λ √f'c) b d
    "k_vs_max": 2.1,     # Vs ≤ 2.1 √f'c b d   (compresión diagonal)
    "k_avmin_1": 0.20,   # Av,mín/s = 0.20 √f'c b / fyt
    "k_avmin_2": 3.5,    # Av,mín/s = 3.5 b / fyt
    "k_sep": 1.1,        # si Vs > 1.1 √f'c b d  →  s ≤ mín(d/4, 30 cm)
    "s_max_1": 60.0,     # cm, caso Vs ≤ 1.1 √f'c b d (con d/2)
    "s_max_2": 30.0,     # cm, caso Vs > 1.1 √f'c b d (con d/4)
    "lam": 1.0,          # λ, concreto de peso normal
}

FLEXION_MIN = {
    "k1": 0.80,          # As,mín = 0.80 √f'c / fy · b d               (6.3.5.1.2)
    "k2": 14.0,          # As,mín = 14 / fy · b d
}

TORSION = {
    "k_tch": 0.27,       # Tch = 0.27 λ √f'c Acp² / pcp
    "k_aplast": 2.0,     # √[(Vu/bd)² + (Tu ph/1.7Aoh²)²] ≤ FR (Vc/bd + 2.0 √f'c)
    "k_ao": 0.85,        # Ao = 0.85 Aoh
    "k_almin": 0.88,     # Al,mín = 0.88 √f'c Acp / fy − (At/s) ph fyt/fy
    "k_ats_min": 1.75,   # At/s ≥ 1.75 b / fyt  (sólo en la fórmula de Al,mín)
    "s_max": 30.0,       # cm; s ≤ mín(ph/8, 30 cm)
    "k_db": 0.042,       # diámetro mínimo de barra longitudinal ≥ 0.042 s
}


def as_minimo(b, d, props: Propiedades):
    rc = math.sqrt(props.fc)
    a1 = FLEXION_MIN["k1"] * rc / props.fy * b * d
    a2 = FLEXION_MIN["k2"] / props.fy * b * d
    return {"As_min_1": a1, "As_min_2": a2, "As_min": max(a1, a2)}


def cortante(b, h, d, p, Av, s, props: Propiedades):
    """Resistencia a cortante con la sección y los estribos dados."""
    K = CORTANTE
    FR, fc, fyt, lam = props.FRv, props.fc, props.fyv, K["lam"]
    rc = math.sqrt(fc)
    r = {"FR": FR, "d": d, "p": p, "Av": Av, "s": s, "raiz_fc": rc}

    # Refuerzo mínimo
    r["Avs_min_1"] = K["k_avmin_1"] * rc * b / fyt
    r["Avs_min_2"] = K["k_avmin_2"] * b / fyt
    r["Av_min"] = max(r["Avs_min_1"], r["Avs_min_2"]) * s
    r["cumple_avmin"] = Av >= r["Av_min"]

    # Concreto
    r["VcR_a"] = FR * K["k_vc_a"] * lam * rc * b * d
    r["VcR_b"] = FR * K["k_vc_b"] * lam * p ** (1.0 / 3.0) * rc * b * d
    r["VcR_max"] = FR * K["k_vc_max"] * lam * rc * b * d
    if r["cumple_avmin"]:
        vcr = max(r["VcR_a"], r["VcR_b"])
        r["vcr_criterio"] = ("Av ≥ Av,mín: se permite cualquiera de las dos opciones; "
                             "se toma la mayor")
    else:
        vcr = r["VcR_a"]
        r["vcr_criterio"] = "Av < Av,mín: se toma la opción A (ecuación general)"
    r["VcR"] = min(vcr, r["VcR_max"])
    r["VcR_topado"] = vcr > r["VcR_max"]
    r["Vc"] = r["VcR"] / FR

    # Acero transversal
    r["Vs_calc"] = Av * fyt * d / s
    r["Vs_max"] = K["k_vs_max"] * rc * b * d
    r["Vs"] = min(r["Vs_calc"], r["Vs_max"])
    r["Vs_topado"] = r["Vs_calc"] > r["Vs_max"]
    r["VsR"] = FR * r["Vs"]

    # Separaciones
    r["V_lim_sep"] = K["k_sep"] * rc * b * d
    if r["Vs"] <= r["V_lim_sep"]:
        r["s_max"] = min(d / 2.0, K["s_max_1"])
        r["s_max_txt"] = f"mín(d/2, {K['s_max_1']:.0f} cm)"
    else:
        r["s_max"] = min(d / 4.0, K["s_max_2"])
        r["s_max_txt"] = f"mín(d/4, {K['s_max_2']:.0f} cm)"
    r["cumple_smax"] = s <= r["s_max"]

    r["VR"] = r["VcR"] + r["VsR"]
    return r


def torsion(b, h, d, Tu, Vu, rec, n_est, ramas, s, VcR, props: Propiedades):
    """
    Revisión por torsión. Tu en kg·cm, Vu en kg, rec = recubrimiento libre al
    estribo (cm). Usa los estribos de la sección (las 2 ramas exteriores son
    cerradas y toman la torsión).
    """
    K = TORSION
    FR, fc, fy, fyt = props.FRv, props.fc, props.fy, props.fyv
    lam = CORTANTE["lam"]
    rc = math.sqrt(fc)
    db_e = n_est / 8.0 * 2.54
    Ab = area_varilla(n_est)
    r = {"Tu": Tu, "Vu": Vu, "rec": rec, "FR": FR}

    r["Acp"] = b * h
    r["pcp"] = 2.0 * (b + h)
    r["Tch"] = K["k_tch"] * lam * rc * r["Acp"] ** 2 / r["pcp"]
    r["FR_Tch"] = FR * r["Tch"]
    r["se_desprecia"] = Tu < r["FR_Tch"]

    x1 = b - 2.0 * rec - db_e
    y1 = h - 2.0 * rec - db_e
    r["x1"], r["y1"] = x1, y1
    r["Aoh"] = x1 * y1
    r["ph"] = 2.0 * (x1 + y1)
    r["Ao"] = K["k_ao"] * r["Aoh"]

    # Aplastamiento del alma
    r["Vc"] = VcR / FR
    r["aplast_izq"] = math.hypot(Vu / (b * d), Tu * r["ph"] / (1.7 * r["Aoh"] ** 2))
    r["aplast_der"] = FR * (r["Vc"] / (b * d) + K["k_aplast"] * rc)
    r["cumple_aplast"] = r["aplast_izq"] <= r["aplast_der"]

    # Refuerzo requerido
    r["Ats_req"] = Tu / (2.0 * FR * r["Ao"] * fyt)                  # una rama
    r["Avs_req"] = max(Vu - VcR, 0.0) / (FR * fyt * d)              # todas las ramas
    r["Avts_req"] = r["Avs_req"] + 2.0 * r["Ats_req"]
    r["Avts_min"] = max(CORTANTE["k_avmin_1"] * rc * b / fyt, CORTANTE["k_avmin_2"] * b / fyt)
    r["Avts_dis"] = max(r["Avts_req"], r["Avts_min"])
    r["Avts_prov"] = ramas * Ab / s
    r["cumple_estribos"] = r["Avts_prov"] >= r["Avts_dis"]
    r["s_req"] = ramas * Ab / r["Avts_dis"] if r["Avts_dis"] > 0 else float("inf")

    r["s_max"] = min(r["ph"] / 8.0, K["s_max"])
    r["cumple_smax"] = s <= r["s_max"]

    # Resistencia a torsión con lo que sobra de estribo después del cortante
    Ats_disp = max((r["Avts_prov"] - r["Avs_req"]) / 2.0, 0.0)
    Ats_disp = min(Ats_disp, Ab / s)
    r["Ats_disp"] = Ats_disp
    r["TR"] = 2.0 * FR * r["Ao"] * Ats_disp * fyt

    # Acero longitudinal
    r["Al"] = r["Ats_req"] * r["ph"] * fyt / fy
    ats_m = max(r["Ats_req"], K["k_ats_min"] * b / fyt)
    r["Al_min"] = max(K["k_almin"] * rc * r["Acp"] / fy - ats_m * r["ph"] * fyt / fy, 0.0)
    r["Al_dis"] = max(r["Al"], r["Al_min"])

    r["db_min"] = max(K["k_db"] * s, 3 / 8.0 * 2.54)
    return r


# ----------------------------------------------------------------------------
# Ventana de propiedades
# ----------------------------------------------------------------------------
class DialogoPropiedades(QDialog):
    def __init__(self, props: Propiedades, parent=None):
        super().__init__(parent)
        self.props = props
        self.setWindowTitle("Definir propiedades")
        self.setModal(True)

        self.sp_fr = QDoubleSpinBox(decimals=2, minimum=0.1, maximum=1.0, singleStep=0.05)
        self.sp_fy = QDoubleSpinBox(decimals=0, minimum=1, maximum=20000, singleStep=100)
        self.sp_es = QDoubleSpinBox(decimals=0, minimum=1, maximum=1e8, singleStep=10000)
        self.sp_fc = QDoubleSpinBox(decimals=0, minimum=1, maximum=2000, singleStep=10)
        self.sp_fyv = QDoubleSpinBox(decimals=0, minimum=1, maximum=20000, singleStep=100)
        self.sp_fyv.setSuffix(" kg/cm²")
        self.sp_fy.setSuffix(" kg/cm²")
        self.sp_es.setSuffix(" kg/cm²")
        self.sp_fc.setSuffix(" kg/cm²")
        self.cargar()

        form = QFormLayout()
        form.addRow("Factor de resistencia FR (φ):", self.sp_fr)
        form.addRow("Esfuerzo de fluencia fy:", self.sp_fy)
        form.addRow("Módulo de elasticidad del acero Es:", self.sp_es)
        form.addRow("Resistencia del concreto f'c:", self.sp_fc)
        form.addRow("Esfuerzo de fluencia del estribo fyv:", self.sp_fyv)

        btn_def = QPushButton("Valores por defecto")
        btn_def.clicked.connect(self.valores_defecto)
        btn_aplicar = QPushButton("Aplicar")
        btn_aplicar.setDefault(True)
        btn_aplicar.clicked.connect(self.aplicar)
        btn_cerrar = QPushButton("Cerrar")
        btn_cerrar.clicked.connect(self.close)

        botones = QHBoxLayout()
        botones.addWidget(btn_def)
        botones.addStretch()
        botones.addWidget(btn_aplicar)
        botones.addWidget(btn_cerrar)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(botones)

    def cargar(self):
        self.sp_fr.setValue(self.props.FR)
        self.sp_fy.setValue(self.props.fy)
        self.sp_es.setValue(self.props.Es)
        self.sp_fc.setValue(self.props.fc)
        self.sp_fyv.setValue(self.props.fyv)

    def valores_defecto(self):
        d = Propiedades()
        self.sp_fr.setValue(d.FR)
        self.sp_fy.setValue(d.fy)
        self.sp_es.setValue(d.Es)
        self.sp_fc.setValue(d.fc)
        self.sp_fyv.setValue(d.fyv)

    def aplicar(self):
        self.props.FR = self.sp_fr.value()
        self.props.fy = self.sp_fy.value()
        self.props.Es = self.sp_es.value()
        self.props.fc = self.sp_fc.value()
        self.props.fyv = self.sp_fyv.value()
        QMessageBox.information(
            self, "Propiedades",
            "Dichas propiedades se han aplicado.\n"
            "Ya puedes cerrar esta ventana y volver a la ventana principal para calcular.")


# ----------------------------------------------------------------------------
# Ventana de ruta de guardado
# ----------------------------------------------------------------------------
class DialogoRuta(QDialog):
    def __init__(self, ruta_actual, parent=None):
        super().__init__(parent)
        self.ruta = ruta_actual
        self.setWindowTitle("Ruta de guardado")
        self.setModal(True)
        self.resize(560, 120)

        self.ed = QLineEdit(ruta_actual or "")
        self.ed.setPlaceholderText("Pega aquí la carpeta donde se exportarán los datos")
        btn_exa = QPushButton("Examinar...")
        btn_exa.clicked.connect(self.examinar)
        fila = QHBoxLayout()
        fila.addWidget(self.ed)
        fila.addWidget(btn_exa)

        btn_aplicar = QPushButton("Aplicar")
        btn_aplicar.setDefault(True)
        btn_aplicar.clicked.connect(self.aplicar)
        btn_cerrar = QPushButton("Cerrar")
        btn_cerrar.clicked.connect(self.close)
        botones = QHBoxLayout()
        botones.addStretch()
        botones.addWidget(btn_aplicar)
        botones.addWidget(btn_cerrar)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Ruta de guardado para exportar datos:"))
        lay.addLayout(fila)
        lay.addLayout(botones)

    def examinar(self):
        carpeta = QFileDialog.getExistingDirectory(self, "Selecciona la carpeta", self.ed.text() or os.path.expanduser("~"))
        if carpeta:
            self.ed.setText(carpeta)

    def aplicar(self):
        ruta = self.ed.text().strip().strip('"')
        if not ruta:
            QMessageBox.warning(self, "Ruta de guardado", "No has escrito ninguna ruta.")
            return
        if not os.path.isdir(ruta):
            QMessageBox.warning(self, "Ruta de guardado", f"No existe la ruta:\n{ruta}")
            return
        self.ruta = ruta
        QMessageBox.information(self, "Ruta de guardado", f"La ruta de guardado se ha aplicado:\n{ruta}")


# ----------------------------------------------------------------------------
# Ventana de diseño por torsión
# ----------------------------------------------------------------------------
class DialogoTorsion(QDialog):
    """cfg: dict con habilitada, Tu (t·m), Vu (t), rec (cm)."""

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("Diseño por torsión")
        self.setModal(True)

        self.chk = QCheckBox("Habilitar revisión por torsión")
        self.chk.setChecked(cfg["habilitada"])
        self.sp_tu = QDoubleSpinBox(decimals=3, minimum=0, maximum=10000, singleStep=0.1, suffix=" t·m")
        self.sp_vu = QDoubleSpinBox(decimals=3, minimum=0, maximum=100000, singleStep=0.5, suffix=" t")
        self.sp_rec = QDoubleSpinBox(decimals=1, minimum=0.5, maximum=20, singleStep=0.5, suffix=" cm")
        self.sp_tu.setValue(cfg["Tu"])
        self.sp_vu.setValue(cfg["Vu"])
        self.sp_rec.setValue(cfg["rec"])

        form = QFormLayout()
        form.addRow("Momento torsionante último Tu:", self.sp_tu)
        form.addRow("Fuerza cortante última Vu (en la misma sección):", self.sp_vu)
        form.addRow("Recubrimiento libre al estribo:", self.sp_rec)

        nota = QLabel("Se usan b, h, el estribo, sus ramas y su separación de la ventana principal.\n"
                      "Las 2 ramas exteriores del estribo deben ser cerradas.")
        nota.setWordWrap(True)

        btn_aplicar = QPushButton("Aplicar")
        btn_aplicar.setDefault(True)
        btn_aplicar.clicked.connect(self.aplicar)
        btn_cerrar = QPushButton("Cerrar")
        btn_cerrar.clicked.connect(self.close)
        botones = QHBoxLayout()
        botones.addStretch()
        botones.addWidget(btn_aplicar)
        botones.addWidget(btn_cerrar)

        lay = QVBoxLayout(self)
        lay.addWidget(self.chk)
        lay.addLayout(form)
        lay.addWidget(nota)
        lay.addLayout(botones)

    def aplicar(self):
        self.cfg["habilitada"] = self.chk.isChecked()
        self.cfg["Tu"] = self.sp_tu.value()
        self.cfg["Vu"] = self.sp_vu.value()
        self.cfg["rec"] = self.sp_rec.value()
        msg = ("Se habilitó el diseño por torsión." if self.cfg["habilitada"]
               else "El diseño por torsión quedó deshabilitado.")
        QMessageBox.information(self, "Diseño por torsión", msg + "\nYa puedes cerrar esta ventana.")


# ----------------------------------------------------------------------------
# Ventana de parámetros del dibujo
# ----------------------------------------------------------------------------
class DialogoDibujo(QDialog):
    """cfg: dict con los parámetros del dibujo (cm) o None si no se han definido."""

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.aplicado = False
        self.setWindowTitle("Parámetros del dibujo")
        self.setModal(True)

        d = cfg or {}
        def sp(val, mx=5000, dec=1, step=1.0):
            w = QDoubleSpinBox(decimals=dec, minimum=0.0, maximum=mx, singleStep=step, suffix=" cm")
            w.setValue(val)
            return w

        self.sp_L = sp(d.get("L", 500.0), 10000, step=10)
        self.sp_Lc = sp(d.get("Lc", self.sp_L.value() / 4.0), 10000, step=5)
        self._lc_auto = "Lc" not in d
        self.sp_sc = sp(d.get("sc", 10.0), 100, step=0.5)
        self.sp_snc = sp(d.get("snc", 20.0), 100, step=0.5)
        self.sp_rec = sp(d.get("rec", 4.0), 20, step=0.5)
        self.sp_e1 = sp(d.get("e1", 5.0), 50, step=0.5)
        self.sp_apoyo = sp(d.get("apoyo", 30.0), 300, step=5)
        self.sp_g90 = QDoubleSpinBox(decimals=1, minimum=0, maximum=50, value=d.get("gancho90_db", 12), suffix=" db")
        self.sp_g135 = QDoubleSpinBox(decimals=1, minimum=0, maximum=50, value=d.get("gancho135_db", 6), suffix=" db")
        self.sp_texto = sp(d.get("texto", 2.5), 50, step=0.5)

        self.sp_L.valueChanged.connect(self._actualizar_lc)
        self.sp_Lc.valueChanged.connect(self._lc_editada)

        form = QFormLayout()
        form.addRow("Longitud libre de la viga L:", self.sp_L)
        form.addRow("Longitud de zona confinada (en cada extremo):", self.sp_Lc)
        form.addRow("Separación de estribos en zona confinada:", self.sp_sc)
        form.addRow("Separación de estribos en zona no confinada:", self.sp_snc)
        form.addRow("Recubrimiento libre al estribo:", self.sp_rec)
        form.addRow("Primer estribo desde el paño del apoyo:", self.sp_e1)
        form.addRow("Ancho de los apoyos (columnas) en el dibujo:", self.sp_apoyo)
        form.addRow("Gancho a 90° de la barra longitudinal (extensión recta):", self.sp_g90)
        form.addRow("Gancho a 135° del estribo (extensión recta, mín. 7.5 cm):", self.sp_g135)
        form.addRow("Altura de texto:", self.sp_texto)

        nota = QLabel("La base, el peralte, los lechos, las varillas y el estribo se toman del cálculo.\n"
                      "La longitud de zona confinada empieza en L/4 hasta que la cambies.")
        nota.setWordWrap(True)

        btn_aplicar = QPushButton("Aplicar")
        btn_aplicar.setDefault(True)
        btn_aplicar.clicked.connect(self.aplicar)
        btn_cerrar = QPushButton("Cerrar")
        btn_cerrar.clicked.connect(self.close)
        botones = QHBoxLayout()
        botones.addStretch()
        botones.addWidget(btn_aplicar)
        botones.addWidget(btn_cerrar)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(nota)
        lay.addLayout(botones)

    def _actualizar_lc(self, L):
        if self._lc_auto:
            self.sp_Lc.blockSignals(True)
            self.sp_Lc.setValue(L / 4.0)
            self.sp_Lc.blockSignals(False)

    def _lc_editada(self, _):
        self._lc_auto = False

    def aplicar(self):
        L, Lc = self.sp_L.value(), self.sp_Lc.value()
        sc, snc = self.sp_sc.value(), self.sp_snc.value()
        if L <= 0 or sc <= 0 or snc <= 0:
            QMessageBox.warning(self, "Parámetros del dibujo", "L y las separaciones deben ser mayores que cero.")
            return
        if 2 * Lc > L:
            QMessageBox.warning(self, "Parámetros del dibujo",
                                "Las dos zonas confinadas (2 × Lc) no caben en la longitud L.")
            return
        self.cfg = {
            "L": L, "Lc": Lc, "sc": sc, "snc": snc, "rec": self.sp_rec.value(),
            "e1": self.sp_e1.value(), "apoyo": self.sp_apoyo.value(),
            "gancho90_db": self.sp_g90.value(), "gancho135_db": self.sp_g135.value(),
            "texto": self.sp_texto.value(),
        }
        self.aplicado = True
        QMessageBox.information(self, "Parámetros del dibujo",
                                "Dichos parámetros se han aplicado.\nYa puedes exportar como DXF desde Archivo > Exportar.")


# ----------------------------------------------------------------------------
# Ventana de demandas
# ----------------------------------------------------------------------------
class DialogoDemandas(QDialog):
    def __init__(self, dem, parent=None):
        super().__init__(parent)
        self.dem = dem
        self.cargado = False
        self.setWindowTitle("Demandas")
        self.setModal(True)
        self.sp_mu = QDoubleSpinBox(decimals=3, minimum=0, maximum=100000, singleStep=0.5, suffix=" t·m")
        self.sp_vu = QDoubleSpinBox(decimals=3, minimum=0, maximum=100000, singleStep=0.5, suffix=" t")
        self.sp_tu = QDoubleSpinBox(decimals=3, minimum=0, maximum=100000, singleStep=0.1, suffix=" t·m")
        self.sp_mu.setValue(dem["Mu"])
        self.sp_vu.setValue(dem["Vu"])
        self.sp_tu.setValue(dem["Tu"])
        form = QFormLayout()
        form.addRow("Momento último Mu:", self.sp_mu)
        form.addRow("Cortante último Vu:", self.sp_vu)
        form.addRow("Torsión última Tu:", self.sp_tu)
        nota = QLabel("Fuerzas de diseño ya factorizadas. Vu y Tu también se usan en la revisión por torsión.")
        nota.setWordWrap(True)
        btn = QPushButton("Cargar demandas")
        btn.setDefault(True)
        btn.clicked.connect(self.cargar)
        btn_c = QPushButton("Cerrar")
        btn_c.clicked.connect(self.close)
        fila = QHBoxLayout()
        fila.addStretch()
        fila.addWidget(btn)
        fila.addWidget(btn_c)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(nota)
        lay.addLayout(fila)

    def cargar(self):
        self.dem.update(Mu=self.sp_mu.value(), Vu=self.sp_vu.value(), Tu=self.sp_tu.value(), cargadas=True)
        self.cargado = True
        QMessageBox.information(self, "Demandas", "Las demandas se han cargado.\n"
                                "Después de calcular se habilita Archivo > Exportar > Exportar memoria de cálculo.")


def factores_utilizacion(dem, MR, VR, tor):
    if not dem["cargadas"]:
        return None
    fu = {"flex": dem["Mu"] * 1e5 / MR if MR > 0 else float("inf"),
          "cort": dem["Vu"] * 1e3 / VR if VR > 0 else float("inf"),
          "tor": None}
    if tor is not None and not tor["se_desprecia"]:
        fu["tor"] = tor["Tu"] / tor["TR"] if tor["TR"] > 0 else float("inf")
    return fu


# ----------------------------------------------------------------------------
# Ventana principal
# ----------------------------------------------------------------------------
COL_LECHO, COL_VAR, COL_CANT, COL_D, COL_AS = range(5)


class VentanaPrincipal(QMainWindow):
    def __init__(self):
        super().__init__()
        self.props = Propiedades()
        self.ruta_guardado = None
        self.ultimo = None          # último cálculo, para exportar
        self.torsion_cfg = {"habilitada": False, "Tu": 0.0, "Vu": 0.0, "rec": 4.0}
        self.dibujo_cfg = None      # parámetros del dibujo (None = no definidos)
        self.demandas = {"Mu": 0.0, "Vu": 0.0, "Tu": 0.0, "cargadas": False}
        self.setWindowTitle("Diseño de vigas de concreto reforzado - NTC 2023")
        self.resize(1000, 820)
        self._crear_menu()

        central = QWidget()
        self.setCentralWidget(central)
        lay = QVBoxLayout(central)

        titulo = QLabel("DISEÑO DE VIGAS DE CONCRETO REFORZADO")
        f = QFont()
        f.setPointSize(16)
        f.setBold(True)
        titulo.setFont(f)
        titulo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(titulo)

        self.lbl_torsion_on = QLabel("Se habilitó el diseño por torsión: se revisará al calcular.")
        self.lbl_torsion_on.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_torsion_on.setStyleSheet("color: #b35900; font-weight: bold;")
        self.lbl_torsion_on.setVisible(False)
        lay.addWidget(self.lbl_torsion_on)

        # --- Sección
        g_sec = QGroupBox("Sección")
        fs = QHBoxLayout(g_sec)
        self.sp_b = QDoubleSpinBox(decimals=1, minimum=5, maximum=500, value=25, suffix=" cm")
        self.sp_h = QDoubleSpinBox(decimals=1, minimum=10, maximum=500, value=50, suffix=" cm")
        fs.addWidget(QLabel("Base b:"))
        fs.addWidget(self.sp_b)
        fs.addSpacing(20)
        fs.addWidget(QLabel("Peralte total h:"))
        fs.addWidget(self.sp_h)
        fs.addSpacing(30)
        fs.addWidget(QLabel("Estribo:"))
        self.cb_estribo = QComboBox()
        self.cb_estribo.addItems([f"#{v}" for v in VARILLAS])
        self.cb_estribo.setCurrentText("#3")
        fs.addWidget(self.cb_estribo)
        fs.addSpacing(10)
        fs.addWidget(QLabel("Ramas:"))
        self.sp_ramas = QSpinBox(minimum=1, maximum=10, value=2)
        fs.addWidget(self.sp_ramas)
        fs.addSpacing(10)
        fs.addWidget(QLabel("Separación s:"))
        self.sp_s = QDoubleSpinBox(decimals=1, minimum=1, maximum=200, value=15, suffix=" cm")
        fs.addWidget(self.sp_s)
        fs.addStretch()
        lay.addWidget(g_sec)

        # --- Lechos
        g_lec = QGroupBox("Acero de refuerzo")
        ll = QVBoxLayout(g_lec)
        fila = QHBoxLayout()
        fila.addWidget(QLabel("Número de lechos:"))
        self.cb_lechos = QComboBox()
        self.cb_lechos.addItems([str(i) for i in range(1, 21)])
        self.cb_lechos.setEditable(True)  # se puede escribir cualquier número
        fila.addWidget(self.cb_lechos)
        self.btn_generar = QPushButton("Generar lechos")
        self.btn_generar.clicked.connect(self.generar_tabla)
        fila.addWidget(self.btn_generar)
        fila.addStretch()
        ll.addLayout(fila)

        self.tabla = QTableWidget(0, 5)
        self.tabla.setHorizontalHeaderLabels(
            ["Lecho", "Número de varilla", "Cantidad", "Profundidad d (cm)", "Área de acero (cm²)"])
        self.tabla.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabla.verticalHeader().setVisible(False)
        ll.addWidget(self.tabla)

        self.lbl_total = QLabel("Área total de acero: 0.00 cm²")
        ll.addWidget(self.lbl_total)
        lay.addWidget(g_lec, stretch=1)

        # --- Calcular
        self.btn_calcular = QPushButton("Calcular")
        self.btn_calcular.setEnabled(False)
        self.btn_calcular.setMinimumHeight(36)
        self.btn_calcular.clicked.connect(self.calcular)
        self.btn_exportar = QPushButton("Exportar resultados en TXT")
        self.btn_exportar.setEnabled(False)
        self.btn_exportar.setMinimumHeight(36)
        self.btn_exportar.clicked.connect(self.exportar_txt)
        fila_btn = QHBoxLayout()
        fila_btn.addWidget(self.btn_calcular, stretch=1)
        fila_btn.addWidget(self.btn_exportar, stretch=1)
        lay.addLayout(fila_btn)

        # --- Resultados
        g_res = QGroupBox("Resultados a flexión")
        fr = QFormLayout(g_res)
        big = QFont()
        big.setPointSize(12)
        big.setBold(True)
        self.lbl_mn = QLabel("—")
        self.lbl_mr = QLabel("—")
        self.lbl_mn.setFont(big)
        self.lbl_mr.setFont(big)
        self.lbl_c = QLabel("—")
        self.lbl_estado = QLabel("—")
        self.lbl_estado.setWordWrap(True)
        fr.addRow("Momento nominal MN:", self.lbl_mn)
        fr.addRow("Momento resistente MR = FR·MN:", self.lbl_mr)
        fr.addRow("Eje neutro c / bloque a:", self.lbl_c)
        fr.addRow("Lecho más profundo:", self.lbl_estado)
        self.lbl_asmin = QLabel("—")
        self.lbl_asmin.setWordWrap(True)
        fr.addRow("As mínimo (6.3.5.1.2):", self.lbl_asmin)

        g_cor = QGroupBox("Resultados a cortante (NTC 2023)")
        fc_ = QFormLayout(g_cor)
        self.lbl_cort = {}
        filas = [
            ("dp", "d y p para cortante:"),
            ("vcr", "VcR (concreto):"),
            ("vsr", "VsR (estribos):"),
            ("avmin", "Av mínimo:"),
            ("smax", "Separación máxima:"),
            ("vr", "VR = VcR + VsR (rige):"),
        ]
        for k, t in filas:
            lb = QLabel("—")
            lb.setWordWrap(True)
            self.lbl_cort[k] = lb
            fc_.addRow(t, lb)
        self.lbl_cort["vr"].setFont(big)

        fila_res = QHBoxLayout()
        fila_res.addWidget(g_res, stretch=1)
        fila_res.addWidget(g_cor, stretch=1)
        lay.addLayout(fila_res)

        self.g_tor = QGroupBox("Resultados a torsión (NTC 2023)")
        lt = QVBoxLayout(self.g_tor)
        self.lbl_tor = QLabel("—")
        self.lbl_tor.setWordWrap(True)
        self.lbl_tor.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lt.addWidget(self.lbl_tor)
        self.g_tor.setVisible(False)
        lay.addWidget(self.g_tor)

        self.lbl_fu = QLabel("")
        self.lbl_fu.setStyleSheet("font-weight: bold;")
        self.lbl_fu.setWordWrap(True)
        lay.addWidget(self.lbl_fu)

    # ---------------- Menú
    def _crear_menu(self):
        mb = self.menuBar()

        m_arch = mb.addMenu("Archivo")
        m_exp = m_arch.addMenu("Exportar")
        self.a_dxf = QAction("Exportar como DXF...", self)
        self.a_dxf.triggered.connect(self.exportar_dxf)
        self.a_dxf.setEnabled(False)
        m_exp.addAction(self.a_dxf)
        self.a_memoria = QAction("Exportar memoria de cálculo...", self)
        self.a_memoria.setEnabled(False)      # se habilita al calcular y cargar demandas
        self.a_memoria.triggered.connect(self.exportar_memoria)
        m_exp.addAction(self.a_memoria)

        m_def = mb.addMenu("Definir")
        a_prop = QAction("Definir propiedades...", self)
        a_prop.triggered.connect(self.abrir_propiedades)
        m_def.addAction(a_prop)
        m_guard = m_def.addMenu("Opciones de guardado")
        a_ruta = QAction("Ruta de guardado...", self)
        a_ruta.triggered.connect(self.abrir_ruta)
        m_guard.addAction(a_ruta)
        a_dem = QAction("Demandas...", self)
        a_dem.triggered.connect(self.abrir_demandas)
        m_def.addAction(a_dem)
        a_tor = QAction("Diseño por torsión...", self)
        a_tor.triggered.connect(self.abrir_torsion)
        m_def.addAction(a_tor)
        self.a_dibujo = QAction("Parámetros del dibujo...", self)
        self.a_dibujo.triggered.connect(self.abrir_dibujo)
        self.a_dibujo.setEnabled(False)       # se habilita después de calcular
        m_def.addAction(self.a_dibujo)

        m_ayuda = mb.addMenu("Ayuda")
        a_ayuda = QAction("Cómo usar el programa", self)
        a_ayuda.triggered.connect(self.mostrar_ayuda)
        m_ayuda.addAction(a_ayuda)

        m_acerca = mb.addMenu("Acerca de")
        a_acerca = QAction("Acerca de este programa", self)
        a_acerca.triggered.connect(self.mostrar_acerca)
        m_acerca.addAction(a_acerca)

    def abrir_propiedades(self):
        DialogoPropiedades(self.props, self).exec()

    def abrir_ruta(self):
        dlg = DialogoRuta(self.ruta_guardado, self)
        dlg.exec()
        self.ruta_guardado = dlg.ruta

    def abrir_demandas(self):
        dlg = DialogoDemandas(self.demandas, self)
        dlg.exec()
        if dlg.cargado:
            # las demandas Vu y Tu también alimentan la revisión por torsión
            self.torsion_cfg["Vu"] = self.demandas["Vu"]
            self.torsion_cfg["Tu"] = self.demandas["Tu"]
            if self.ultimo is not None:
                self.calcular()
        self._actualizar_menu_dxf()

    def abrir_torsion(self):
        DialogoTorsion(self.torsion_cfg, self).exec()
        self.demandas["Vu"] = self.torsion_cfg["Vu"]
        self.demandas["Tu"] = self.torsion_cfg["Tu"]
        self.lbl_torsion_on.setVisible(self.torsion_cfg["habilitada"])
        if not self.torsion_cfg["habilitada"]:
            self.g_tor.setVisible(False)

    def abrir_dibujo(self):
        dlg = DialogoDibujo(self.dibujo_cfg, self)
        dlg.exec()
        if dlg.aplicado:
            self.dibujo_cfg = dlg.cfg
        self._actualizar_menu_dxf()

    def _actualizar_menu_dxf(self):
        self.a_dibujo.setEnabled(self.ultimo is not None)
        self.a_dxf.setEnabled(self.ultimo is not None and self.dibujo_cfg is not None)
        self.a_memoria.setEnabled(self.ultimo is not None and self.demandas["cargadas"])

    def mostrar_ayuda(self):
        QMessageBox.information(self, "Ayuda", (
            "1. (Opcional) Definir > Definir propiedades: cambia FR, fy, Es, f'c y fy del estribo "
            "y pulsa Aplicar. Si no, se usan FR = 0.9, fy = 4200, Es = 2.1×10⁶, f'c = 250 y "
            "fyv = 4200 kg/cm².\n\n"
            "2. Definir > Opciones de guardado > Ruta de guardado: pega la carpeta donde se "
            "exportarán los resultados y pulsa Aplicar.\n\n"
            "3. (Opcional) Definir > Diseño por torsión: marca 'Habilitar', escribe Tu, Vu y el "
            "recubrimiento y pulsa Aplicar.\n\n"
            "4. Escribe b, h y los datos del estribo (número, ramas y separación).\n\n"
            "5. Elige el número de lechos y pulsa 'Generar lechos'. En cada lecho elige la varilla, "
            "la cantidad y la profundidad d medida desde la fibra superior.\n\n"
            "6. Pulsa 'Calcular' (flexión, cortante y, si está habilitada, torsión).\n\n"
            "7. 'Exportar resultados en TXT' guarda datos, ecuaciones y resultados.\n\n"
            "8. Definir > Parámetros del dibujo (se habilita después de calcular) y luego "
            "Archivo > Exportar > Exportar como DXF para dibujar las secciones transversal y longitudinal.\n\n"
            "9. Definir > Demandas: escribe Mu, Vu y Tu y pulsa 'Cargar demandas'. Se muestran los factores "
            "de utilización y se habilita Archivo > Exportar > Exportar memoria de cálculo (Word).\n\n"
            "Para cortante, d es el centroide del acero en tensión y p = As(tensión) / (b d)."))

    def mostrar_acerca(self):
        QMessageBox.about(self, "Acerca de", (
            f"<h3>Diseño de concreto: flexión</h3>"
            f"Flexión, cortante y torsión de vigas según las NTC para Diseño y Construcción de "
            f"Estructuras de Concreto 2023.<br><br>"
            f"Programado por el <b>Ing. David Ollin Soriano Gonzali</b>.<br><br>"
            f"<b>Nota de responsabilidad:</b> el uso de este programa y la interpretación de sus "
            f"resultados son responsabilidad de quien lo utilice. El autor no se hace responsable "
            f"de los usos que se le puedan dar.<br><br>"
            f"Versión {VERSION}"))

    # ---------------- Tabla
    def generar_tabla(self):
        try:
            n = int(self.cb_lechos.currentText())
            if n < 1 or n > 200:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Número de lechos", "Escribe un número entero de lechos (1 a 200).")
            return

        h = self.sp_h.value()
        self.tabla.setRowCount(n)
        for i in range(n):
            it = QTableWidgetItem(str(i + 1))
            it.setFlags(Qt.ItemFlag.ItemIsEnabled)
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tabla.setItem(i, COL_LECHO, it)

            cb = QComboBox()
            cb.addItems([f"#{v}" for v in VARILLAS])
            cb.setCurrentText("#6")
            cb.currentIndexChanged.connect(self.actualizar_areas)
            self.tabla.setCellWidget(i, COL_VAR, cb)

            sp = QSpinBox(minimum=0, maximum=100, value=2)
            sp.valueChanged.connect(self.actualizar_areas)
            self.tabla.setCellWidget(i, COL_CANT, sp)

            # profundidad sugerida: lechos repartidos hacia abajo desde h - 5 cm
            d = QDoubleSpinBox(decimals=1, minimum=0.5, maximum=1000, singleStep=0.5)
            d.setValue(max(h - 5.0 - 5.0 * (n - 1 - i), 0.5))
            self.tabla.setCellWidget(i, COL_D, d)

            it_as = QTableWidgetItem("")
            it_as.setFlags(Qt.ItemFlag.ItemIsEnabled)
            it_as.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tabla.setItem(i, COL_AS, it_as)

        self.actualizar_areas()
        self.btn_calcular.setEnabled(True)

    def actualizar_areas(self):
        total = 0.0
        for i in range(self.tabla.rowCount()):
            cb = self.tabla.cellWidget(i, COL_VAR)
            sp = self.tabla.cellWidget(i, COL_CANT)
            if cb is None or sp is None:
                continue
            num = VARILLAS[cb.currentIndex()]
            As = area_varilla(num) * sp.value()
            total += As
            self.tabla.item(i, COL_AS).setText(f"{As:.2f}")
        self.lbl_total.setText(f"Área total de acero: {total:.2f} cm²")

    # ---------------- Cálculo
    def calcular(self):
        b, h = self.sp_b.value(), self.sp_h.value()
        lechos = []
        for i in range(self.tabla.rowCount()):
            num = VARILLAS[self.tabla.cellWidget(i, COL_VAR).currentIndex()]
            cant = self.tabla.cellWidget(i, COL_CANT).value()
            d = self.tabla.cellWidget(i, COL_D).value()
            if cant == 0:
                continue
            if d >= h:
                QMessageBox.warning(self, "Datos", f"La profundidad del lecho {i + 1} debe ser menor que h = {h} cm.")
                return
            lechos.append((area_varilla(num) * cant, d))

        if not lechos:
            QMessageBox.warning(self, "Datos", "Pon al menos una varilla en algún lecho.")
            return

        try:
            r = momento_nominal(b, h, lechos, self.props)
        except ValueError as e:
            QMessageBox.warning(self, "Cálculo", str(e))
            return

        Mn = r["Mn"]
        MR = self.props.FR * Mn
        self.lbl_mn.setText(f"{Mn / 1e5:,.2f} t·m   ({Mn:,.0f} kg·cm)")
        self.lbl_mr.setText(f"{MR / 1e5:,.2f} t·m   ({MR:,.0f} kg·cm)")
        self.lbl_c.setText(f"c = {r['c']:.2f} cm,   a = {r['a']:.2f} cm   (β₁ = {self.props.beta1:.3f})")

        # lecho más profundo
        idx = max(range(len(lechos)), key=lambda k: lechos[k][1])
        es = r["detalle"][idx][0]
        ey = self.props.fy / self.props.Es
        if -es >= ey:
            txt = f"εs = {-es:.4f} ≥ εy = {ey:.4f}: el acero de tensión fluye (falla dúctil)."
        else:
            txt = f"εs = {-es:.4f} < εy = {ey:.4f}: el acero de tensión NO fluye (sección sobrerreforzada)."
        self.lbl_estado.setText(txt)

        # ---------- As mínimo
        tens = [(As, dd) for (As, dd), det in zip(lechos, r["detalle"]) if det[0] < 0]
        if not tens:
            QMessageBox.warning(self, "Cortante", "Ningún lecho quedó en tensión; no se puede revisar cortante.")
            return
        As_t = sum(A for A, _ in tens)
        d_v = sum(A * dd for A, dd in tens) / As_t
        p_v = As_t / (b * d_v)
        amin = as_minimo(b, d_v, self.props)
        amin["cumple"] = As_t >= amin["As_min"]
        amin["cumple_43"] = True  # informativo (excepción 6.3.5.1.3 no se evalúa sin As requerida)
        ok = lambda c: "cumple" if c else "NO cumple"
        self.lbl_asmin.setText(f"As tensión = {As_t:.2f} cm² vs As,mín = {amin['As_min']:.2f} cm²: {ok(amin['cumple'])}")

        # ---------- Cortante
        n_est = VARILLAS[self.cb_estribo.currentIndex()]
        ramas = self.sp_ramas.value()
        Av = ramas * area_varilla(n_est)
        s_est = self.sp_s.value()
        v = cortante(b, h, d_v, p_v, Av, s_est, self.props)

        t = lambda x: f"{x / 1000:,.2f} t  ({x:,.0f} kg)"
        L = self.lbl_cort
        L["dp"].setText(f"d = {d_v:.2f} cm,  As = {As_t:.2f} cm²,  ρ = {p_v:.4f}")
        L["vcr"].setText(f"{t(v['VcR'])}   (A: {v['VcR_a'] / 1000:,.2f} t, B: {v['VcR_b'] / 1000:,.2f} t, "
                         f"máx {v['VcR_max'] / 1000:,.2f} t)")
        top = "  ← Vs topado a 2.1√f'c bd" if v["Vs_topado"] else ""
        L["vsr"].setText(f"{t(v['VsR'])}   (Vs = {v['Vs_calc'] / 1000:,.2f} t, "
                         f"Vs máx = {v['Vs_max'] / 1000:,.2f} t){top}")
        L["avmin"].setText(f"Av = {Av:.2f} cm² ({ramas} ramas #{n_est}) vs Av,mín = {v['Av_min']:.2f} cm²: "
                           f"{ok(v['cumple_avmin'])}")
        L["smax"].setText(f"s = {s_est:.1f} cm; s máx = {v['s_max_txt']} = {v['s_max']:.1f} cm: "
                          f"{ok(v['cumple_smax'])}")
        L["vr"].setText(t(v["VR"]))

        # ---------- Torsión
        tor = None
        cfg = self.torsion_cfg
        if cfg["habilitada"]:
            tor = torsion(b, h, d_v, cfg["Tu"] * 1e5, cfg["Vu"] * 1e3, cfg["rec"], n_est, ramas,
                          s_est, v["VcR"], self.props)
            lin = [f"Tu = {cfg['Tu']:.3f} t·m,  Vu = {cfg['Vu']:.3f} t,  Acp = {tor['Acp']:.0f} cm²,  "
                   f"pcp = {tor['pcp']:.0f} cm,  Aoh = {tor['Aoh']:.0f} cm²,  ph = {tor['ph']:.1f} cm,  "
                   f"Ao = {tor['Ao']:.0f} cm²",
                   f"FR·Tch = {tor['FR_Tch'] / 1e5:.3f} t·m  →  "
                   + ("Tu < FR·Tch: la torsión se puede despreciar." if tor["se_desprecia"]
                      else "Tu ≥ FR·Tch: se requiere refuerzo por torsión.")]
            if not tor["se_desprecia"]:
                lin += [
                    f"Aplastamiento del alma: {tor['aplast_izq']:.2f} ≤ {tor['aplast_der']:.2f} kg/cm²: "
                    f"{ok(tor['cumple_aplast'])}",
                    f"At/s = {tor['Ats_req']:.4f} cm²/cm (una rama);  Av/s = {tor['Avs_req']:.4f};  "
                    f"(Av+2At)/s requerido = {tor['Avts_dis']:.4f}  vs  proporcionado = {tor['Avts_prov']:.4f}: "
                    f"{ok(tor['cumple_estribos'])}  (s requerida = {tor['s_req']:.1f} cm)",
                    f"s máx = mín(ph/8, 30) = {tor['s_max']:.1f} cm: {ok(tor['cumple_smax'])};   "
                    f"TR disponible = {tor['TR'] / 1e5:.3f} t·m",
                    f"Acero longitudinal adicional Al = {tor['Al_dis']:.2f} cm² (Al = {tor['Al']:.2f}, "
                    f"Al,mín = {tor['Al_min']:.2f});  diámetro mínimo de barra = {tor['db_min']:.2f} cm",
                ]
            self.lbl_tor.setText("\n".join(lin))
            self.g_tor.setVisible(True)
        else:
            self.g_tor.setVisible(False)

        fu = factores_utilizacion(self.demandas, MR, v["VR"], tor)
        if fu is None:
            self.lbl_fu.setText("Para ver los factores de utilización carga las demandas en Definir > Demandas.")
        else:
            partes = [f"Flexión Mu/MR = {fu['flex']:.3f}", f"Cortante Vu/VR = {fu['cort']:.3f}"]
            if fu.get("tor") is not None:
                partes.append(f"Torsión Tu/TR = {fu['tor']:.3f}" if fu["tor"] != float("inf")
                              else "Torsión Tu/TR = sin capacidad (TR = 0)")
            ok_all = all(x is None or x <= 1.0 for x in fu.values())
            self.lbl_fu.setText("Factores de utilización:  " + "   |   ".join(partes)
                                + ("   →  CUMPLE" if ok_all else "   →  NO CUMPLE"))
        self.ultimo = {
            "fu": fu, "dem": dict(self.demandas),
            "b": b, "h": h, "lechos": lechos, "flex": r, "Mn": Mn, "MR": MR, "ey": ey,
            "n_est": n_est, "ramas": ramas, "s": s_est, "cort": v, "As_t": As_t, "amin": amin,
            "tor": tor, "tor_cfg": dict(cfg),
            "props": dict(FR=self.props.FR, fy=self.props.fy, Es=self.props.Es,
                          fc=self.props.fc, fyv=self.props.fyv, FRv=self.props.FRv,
                          fcc=self.props.fcc, beta1=self.props.beta1),
            "tabla": self._leer_tabla(),
        }
        self.btn_exportar.setEnabled(True)
        self._actualizar_menu_dxf()

    def _leer_tabla(self):
        """Lechos con número de varilla y cantidad (para el dibujo)."""
        filas = []
        for i in range(self.tabla.rowCount()):
            num = VARILLAS[self.tabla.cellWidget(i, COL_VAR).currentIndex()]
            cant = self.tabla.cellWidget(i, COL_CANT).value()
            d = self.tabla.cellWidget(i, COL_D).value()
            if cant > 0:
                filas.append({"num": num, "cant": cant, "d": d})
        return filas

    # ---------------- Exportar
    def _revisar_ruta(self):
        if not self.ruta_guardado:
            QMessageBox.warning(self, "Exportar", "El usuario no ha definido una ruta.\n"
                                "Ve a Definir > Opciones de guardado > Ruta de guardado.")
            return False
        if not os.path.isdir(self.ruta_guardado):
            QMessageBox.warning(self, "Exportar", f"No existe la ruta:\n{self.ruta_guardado}")
            return False
        if self.ultimo is None:
            QMessageBox.warning(self, "Exportar", "Primero pulsa Calcular.")
            return False
        return True

    def exportar_txt(self):
        if not self._revisar_ruta():
            return
        nombre = datetime.now().strftime("resultados_viga_%Y%m%d_%H%M%S.txt")
        archivo = os.path.join(self.ruta_guardado, nombre)
        try:
            with open(archivo, "w", encoding="utf-8") as f:
                f.write(generar_reporte(self.ultimo))
        except OSError as e:
            QMessageBox.warning(self, "Exportar", f"No se pudo guardar el archivo:\n{e}")
            return
        QMessageBox.information(self, "Exportar", f"Resultados exportados en:\n{archivo}")

    def exportar_dxf(self):
        if not self._revisar_ruta():
            return
        if self.dibujo_cfg is None:
            QMessageBox.warning(self, "Exportar DXF", "Primero define Definir > Parámetros del dibujo.")
            return
        try:
            import ezdxf  # noqa: F401
        except ImportError:
            QMessageBox.warning(self, "Exportar DXF", "Falta la librería ezdxf.\nInstálala con:  pip install ezdxf")
            return
        nombre = datetime.now().strftime("viga_%Y%m%d_%H%M%S.dxf")
        archivo = os.path.join(self.ruta_guardado, nombre)
        try:
            avisos = dibujar_dxf(self.ultimo, self.dibujo_cfg, archivo)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Exportar DXF", f"No se pudo generar el DXF:\n{e}")
            return
        msg = f"Dibujo exportado en:\n{archivo}"
        if avisos:
            msg += "\n\nAvisos:\n- " + "\n- ".join(avisos)
        QMessageBox.information(self, "Exportar DXF", msg)

    def exportar_memoria(self):
        if not self._revisar_ruta():
            return
        if not self.demandas["cargadas"]:
            QMessageBox.warning(self, "Memoria de cálculo", "Primero carga las demandas en Definir > Demandas.")
            return
        try:
            import docx  # noqa: F401
        except ImportError:
            QMessageBox.warning(self, "Memoria de cálculo",
                                "Falta la librería python-docx.\nInstálala con:  pip install python-docx")
            return
        sello = datetime.now().strftime("%Y%m%d_%H%M%S")
        imagenes, nota_img = None, None
        if self.dibujo_cfg is not None:
            try:
                imagenes = imagenes_dibujo(self.ultimo, self.dibujo_cfg, self.ruta_guardado, f"figura_{sello}")
            except ImportError:
                nota_img = "No se insertaron las figuras: falta matplotlib (pip install matplotlib)."
            except Exception as e:  # noqa: BLE001
                nota_img = f"No se pudieron generar las figuras: {e}"
        else:
            nota_img = "No se definieron los parámetros del dibujo (Definir > Parámetros del dibujo)."
        archivo = os.path.join(self.ruta_guardado, f"memoria_viga_{sello}.docx")
        try:
            generar_memoria(self.ultimo, self.dibujo_cfg, imagenes, nota_img, archivo)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Memoria de cálculo", f"No se pudo generar la memoria:\n{e}")
            return
        msg = f"Memoria de cálculo exportada en:\n{archivo}"
        if nota_img:
            msg += f"\n\nAviso: {nota_img}"
        QMessageBox.information(self, "Memoria de cálculo", msg)


def generar_reporte(u):
    P, r, v = u["props"], u["flex"], u["cort"]
    b, h = u["b"], u["h"]
    L = []
    w = L.append
    linea = "=" * 78
    w(linea)
    w("DISEÑO DE VIGAS DE CONCRETO REFORZADO  -  NTC-Concreto 2023 (CDMX)")
    w(f"Fecha: {datetime.now():%Y-%m-%d %H:%M:%S}")
    w(linea)
    w("")
    w("1. DATOS DE ENTRADA")
    w("-" * 78)
    w(f"  Base b                          = {b:.2f} cm")
    w(f"  Peralte total h                 = {h:.2f} cm")
    w(f"  f'c                             = {P['fc']:.0f} kg/cm²")
    w(f"  fy (refuerzo longitudinal)      = {P['fy']:.0f} kg/cm²")
    w(f"  fyv (estribos)                  = {P['fyv']:.0f} kg/cm²")
    w(f"  Es                              = {P['Es']:,.0f} kg/cm²")
    w(f"  FR flexión                      = {P['FR']:.2f}")
    w(f"  FR cortante                     = {P['FRv']:.2f}")
    w(f"  Estribo                         = #{u['n_est']}  ({u['ramas']} ramas) @ {u['s']:.1f} cm")
    w("")
    w("  Lechos (d medida desde la fibra superior):")
    w("    Lecho     As (cm²)     d (cm)")
    for i, (As, d) in enumerate(u["lechos"], 1):
        w(f"    {i:>5}   {As:>10.2f}   {d:>8.2f}")
    w(f"    Total   {sum(a for a, _ in u['lechos']):>10.2f}")
    w("")
    w("2. FLEXIÓN")
    w("-" * 78)
    w("  Hipótesis (NTC 2023): secciones planas, εcu = 0.003, concreto sin tensión,")
    w("  acero elastoplástico, bloque equivalente de esfuerzos.")
    w(f"    f''c = 0.85 f'c = {P['fcc']:.2f} kg/cm²")
    w(f"    β1 = 0.85 si f'c ≤ 280; si no 1.05 − f'c/1400 ≥ 0.65   →  β1 = {P['beta1']:.3f}")
    w("  Procedimiento: se busca c (bisección) tal que ΣF = 0 con")
    w("    εsi = 0.003 (c − di)/c,  fsi = Es εsi  con |fsi| ≤ fy")
    w("    Cc = f''c · a · b,  a = β1 c")
    w("    (si un lecho en compresión queda dentro de a se descuenta f''c)")
    w(f"  Resultado: c = {r['c']:.3f} cm,  a = {r['a']:.3f} cm,  Cc = {r['Cc']:,.0f} kg")
    w("")
    w("    Lecho      εs          fs (kg/cm²)     F (kg)      Estado")
    for i, ((As, d), (es, fs, F)) in enumerate(zip(u["lechos"], r["detalle"]), 1):
        estado = ("compresión" if es > 0 else "tensión") + (", fluye" if abs(es) >= u["ey"] else "")
        w(f"    {i:>5}   {es:>+9.5f}   {fs:>+12.1f}   {F:>+12.0f}   {estado}")
    w("")
    w("    Mn = Σ Fi·di (respecto a la fibra superior) − Cc·a/2")
    w(f"    MN = {u['Mn']:,.0f} kg·cm = {u['Mn'] / 1e5:,.3f} t·m")
    w(f"    MR = FR · MN = {P['FR']:.2f} × {u['Mn'] / 1e5:,.3f} = {u['MR'] / 1e5:,.3f} t·m")
    w("")
    am = u["amin"]
    w("  Acero mínimo a tensión (6.3.5.1.2):")
    w(f"    As,mín = máx(0.80 √f'c / fy · b d ; 14 / fy · b d)   con d = {u['cort']['d']:.2f} cm")
    w(f"           = máx({am['As_min_1']:.2f} ; {am['As_min_2']:.2f}) = {am['As_min']:.2f} cm²")
    w(f"    As tensión = {u['As_t']:.2f} cm²: " + ("cumple" if am["cumple"] else "NO cumple")
      + "  (6.3.5.1.3: no es necesario si As ≥ 4/3 de la requerida por análisis)")
    w("    Recordatorio 6.3.5.1.1: al menos dos barras corridas del No. 4.")
    w("")
    w("3. CORTANTE  (5.5, elementos no presforzados, concreto de peso normal λ = 1, estribos verticales)")
    w("-" * 78)
    w(f"  d = centroide del acero en tensión = {v['d']:.2f} cm")
    w(f"  ρ = As/(b d) = {u['As_t']:.2f}/({b:.1f}×{v['d']:.2f}) = {v['p']:.5f}")
    w(f"  √f'c = {v['raiz_fc']:.3f}      FR = {v['FR']:.2f}")
    w("")
    w("  3.1 Refuerzo transversal mínimo")
    w(f"    Av,mín/s = máx(0.20 √f'c b / fyt ; 3.5 b / fyt) = máx({v['Avs_min_1']:.4f} ; {v['Avs_min_2']:.4f})"
      " cm²/cm")
    w(f"    Av,mín = {v['Av_min']:.3f} cm²  (s = {v['s']:.1f} cm)")
    w(f"    Av = {u['ramas']} × a(#{u['n_est']}) = {v['Av']:.3f} cm²: "
      + ("cumple" if v["cumple_avmin"] else "NO cumple"))
    w("")
    w("  3.2 Contribución del concreto (5.5.3.1.1)")
    w(f"    Opción A: VcR = FR (0.50 λ √f'c) b d            = {v['VcR_a']:,.0f} kg")
    w(f"    Opción B: VcR = FR (2.0 λ ρ^(1/3) √f'c) b d     = {v['VcR_b']:,.0f} kg")
    w(f"    Límite:   VcR ≤ FR (1.25 λ √f'c) b d            = {v['VcR_max']:,.0f} kg")
    w(f"    Criterio: {v['vcr_criterio']}" + ("; se topa al límite" if v["VcR_topado"] else ""))
    w(f"    VcR = {v['VcR']:,.0f} kg = {v['VcR'] / 1000:,.3f} t")
    w("")
    w("  3.3 Contribución del acero transversal (5.5.3.6.1)")
    w("    Vs = Av fyt d / s ;  VsR = FR Vs")
    w(f"    Vs = {v['Av']:.3f} × {P['fyv']:.0f} × {v['d']:.2f} / {v['s']:.1f} = {v['Vs_calc']:,.0f} kg")
    w(f"    Vs máx = 2.1 √f'c b d = {v['Vs_max']:,.0f} kg  (compresión diagonal)")
    if v["Vs_topado"]:
        w("    Vs > Vs máx: SECCIÓN INSUFICIENTE, se topa Vs = Vs máx. Aumentar b, d o f'c.")
    w(f"    VsR = {v['FR']:.2f} × {v['Vs']:,.0f} = {v['VsR']:,.0f} kg = {v['VsR'] / 1000:,.3f} t")
    w("")
    w("  3.4 Separación máxima (tabla 6.3.7.6.2.2)")
    w(f"    1.1 √f'c b d = {v['V_lim_sep']:,.0f} kg;  Vs = {v['Vs']:,.0f} kg  →  s máx = {v['s_max_txt']}"
      f" = {v['s_max']:.2f} cm")
    w(f"    s = {v['s']:.1f} cm: " + ("cumple" if v["cumple_smax"] else "NO cumple"))
    w("    Primer estribo a no más de 5 cm del paño del apoyo.")
    w("")
    w("  3.5 Resistencia total")
    w("    VR = VcR + VsR    (debe cumplirse VR ≥ Vu)")
    w(f"    VR = {v['VcR']:,.0f} + {v['VsR']:,.0f} = {v['VR']:,.0f} kg = {v['VR'] / 1000:,.3f} t   ← RIGE")
    w("")
    w("4. TORSIÓN  (5.8 y 6.3.7.5)")
    w("-" * 78)
    tor, tc = u["tor"], u["tor_cfg"]
    if tor is None:
        w("  No se habilitó la revisión por torsión: no se presentó torsión en esta viga.")
    else:
        w(f"  Tu = {tc['Tu']:.3f} t·m = {tor['Tu']:,.0f} kg·cm;   Vu = {tc['Vu']:.3f} t;   "
          f"recubrimiento libre = {tc['rec']:.1f} cm")
        w(f"  Acp = b h = {tor['Acp']:.1f} cm²;  pcp = 2(b + h) = {tor['pcp']:.1f} cm")
        w(f"  Tch = 0.27 λ √f'c Acp²/pcp = {tor['Tch']:,.0f} kg·cm;  FR·Tch = {tor['FR_Tch']:,.0f} kg·cm "
          f"= {tor['FR_Tch'] / 1e5:.3f} t·m")
        if tor["se_desprecia"]:
            w("  Tu < FR·Tch  →  se permite despreciar la torsión.")
        else:
            w("  Tu ≥ FR·Tch  →  se requiere refuerzo por torsión.")
            w(f"  x1 = {tor['x1']:.2f} cm, y1 = {tor['y1']:.2f} cm (eje del estribo)")
            w(f"  Aoh = x1 y1 = {tor['Aoh']:.1f} cm²;  ph = 2(x1 + y1) = {tor['ph']:.2f} cm;  "
              f"Ao = 0.85 Aoh = {tor['Ao']:.1f} cm²")
            w("")
            w("  4.1 Aplastamiento del alma (5.8.3.1.2.a)")
            w("    √[(Vu/bd)² + (Tu ph / 1.7 Aoh²)²] ≤ FR (Vc/bd + 2.0 √f'c),  Vc = VcR/FR")
            w(f"    {tor['aplast_izq']:.2f} ≤ {tor['aplast_der']:.2f} kg/cm²: "
              + ("cumple" if tor["cumple_aplast"] else "NO cumple: aumentar la sección"))
            w("")
            w("  4.2 Refuerzo transversal (5.8.3.2.2)")
            w(f"    At/s = Tu / (2 FR Ao fyt) = {tor['Ats_req']:.5f} cm²/cm  (una rama)")
            w(f"    Av/s = (Vu − VcR)/(FR fyt d) = {tor['Avs_req']:.5f} cm²/cm")
            w(f"    (Av + 2At)/s = {tor['Avts_req']:.5f};  mínimo = {tor['Avts_min']:.5f};  "
              f"de diseño = {tor['Avts_dis']:.5f} cm²/cm")
            w(f"    Proporcionado = {u['ramas']} × a(#{u['n_est']}) / s = {tor['Avts_prov']:.5f} cm²/cm: "
              + ("cumple" if tor["cumple_estribos"] else "NO cumple"))
            w(f"    Separación requerida con este estribo = {tor['s_req']:.2f} cm")
            w(f"    s máx = mín(ph/8, 30 cm) = {tor['s_max']:.2f} cm: "
              + ("cumple" if tor["cumple_smax"] else "NO cumple"))
            w(f"    TR = 2 FR Ao (At/s) fyt con el estribo disponible = {tor['TR']:,.0f} kg·cm "
              f"= {tor['TR'] / 1e5:.3f} t·m")
            w("")
            w("  4.3 Refuerzo longitudinal adicional (5.8.3.2.3)")
            w(f"    Al = (At/s) ph (fyt/fy) = {tor['Al']:.2f} cm²")
            w(f"    Al,mín = 0.88 √f'c Acp / fy − (At/s) ph (fyt/fy), con At/s ≥ 1.75 b/fyt = {tor['Al_min']:.2f} cm²")
            w(f"    Al de diseño = {tor['Al_dis']:.2f} cm², repartido en el perímetro, una barra en cada esquina,")
            w(f"    separación ≤ 30 cm, diámetro ≥ máx(0.042 s, #3) = {tor['db_min']:.2f} cm.")
            w("    Extender el refuerzo por torsión bt + d más allá del punto teórico.")
    w("")
    w(linea)
    w("RESUMEN")
    w(f"  MR = {u['MR'] / 1e5:,.3f} t·m      VR = {v['VR'] / 1000:,.3f} t")
    if tor is not None and not tor["se_desprecia"]:
        w(f"  TR = {tor['TR'] / 1e5:,.3f} t·m      Al adicional = {tor['Al_dis']:.2f} cm²")
    fu, dem = u.get("fu"), u.get("dem")
    if fu is not None:
        w(f"  Demandas: Mu = {dem['Mu']:.3f} t·m, Vu = {dem['Vu']:.3f} t, Tu = {dem['Tu']:.3f} t·m")
        w(f"  Factores de utilización: Mu/MR = {fu['flex']:.3f}, Vu/VR = {fu['cort']:.3f}"
          + (f", Tu/TR = {fu['tor']:.3f}" if fu["tor"] is not None else ""))
    w(linea)
    return "\n".join(L) + "\n"


# ----------------------------------------------------------------------------
# Dibujo DXF (unidades: cm). Requiere:  pip install ezdxf
# Barras y estribos se dibujan con su grosor real (polilíneas con ancho) y
# con los dobleces curvos según el diámetro interior de doblado.
# ----------------------------------------------------------------------------
BULGE_90 = math.tan(math.radians(90) / 4.0)


def diam_varilla(num):
    return num / 8.0 * 2.54


def diam_doblez_long(num):
    """Diámetro interior de doblado de barras longitudinales (en db)."""
    if num <= 8:
        return 6.0
    if num <= 11:
        return 8.0
    return 10.0


def posiciones_estribos(L, e1, Lc, sc, snc):
    """Posiciones x de los estribos medidas desde el paño izquierdo."""
    izq = []
    x = e1
    while x <= Lc + 1e-6 and x <= L / 2.0:
        izq.append(x)
        x += sc
    der = [L - xi for xi in izq]
    ini = izq[-1] if izq else e1
    fin = der[-1] if der else L - e1
    centro = []
    x = ini + snc
    while x < fin - 0.5 * snc + 1e-6:
        centro.append(x)
        x += snc
    pos = sorted(set(round(p, 3) for p in izq + centro + der))
    return pos, len(izq), len(centro)


class _Lienzo:
    """Utilidades de dibujo sobre un modelspace de ezdxf."""

    def __init__(self, msp, th):
        from ezdxf.enums import TextEntityAlignment
        self.msp, self.th, self.TA = msp, th, TextEntityAlignment

    def linea(self, p1, p2, capa):
        self.msp.add_line(p1, p2, dxfattribs={"layer": capa})

    def rect(self, x0, y0, x1, y1, capa):
        self.msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True,
                                dxfattribs={"layer": capa})

    def barra(self, puntos, ancho, capa, cerrada=False):
        """puntos = [(x, y, bulge), ...] por el eje de la barra; ancho = diámetro."""
        pl = self.msp.add_lwpolyline(puntos, format="xyb", close=cerrada,
                                     dxfattribs={"layer": capa, "const_width": ancho})
        return pl

    def texto(self, t, x, y, alt=None, al=None, capa="TEXTO"):
        al = al or self.TA.MIDDLE_CENTER
        self.msp.add_text(t, height=alt or self.th, dxfattribs={"layer": capa}).set_placement((x, y), align=al)

    def cota(self, p1, p2, base, angulo=0):
        th = self.th
        dim = self.msp.add_linear_dim(
            base=base, p1=p1, p2=p2, angle=angulo, dimstyle="EZDXF",
            override={"dimtxt": th, "dimasz": th * 0.8, "dimexo": th * 0.4, "dimexe": th * 0.5,
                      "dimgap": th * 0.3, "dimdec": 1, "dimtad": 1, "dimlfac": 1.0},
            dxfattribs={"layer": "COTAS"})
        dim.render()

    def circulo_relleno(self, x, y, r, capa="VARILLAS", color=1):
        self.msp.add_circle((x, y), r, dxfattribs={"layer": capa})
        hatch = self.msp.add_hatch(color=color, dxfattribs={"layer": capa})
        hatch.paths.add_edge_path().add_arc((x, y), r, 0, 360)


def _nuevo_doc():
    import ezdxf
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.CM
    for nombre, color in [("CONCRETO", 7), ("ESTRIBOS", 3), ("VARILLAS", 1), ("COTAS", 4),
                          ("TEXTO", 2), ("APOYOS", 8), ("EJES", 6)]:
        doc.layers.add(nombre, color=color)
    return doc


def _dibujar_elevacion(lz, u, cfg, avisos):
    b, h = u["b"], u["h"]
    L, Lc, sc, snc = cfg["L"], cfg["Lc"], cfg["sc"], cfg["snc"]
    rec, e1, ap, th = cfg["rec"], cfg["e1"], cfg["apoyo"], cfg["texto"]
    n_est, ramas = u["n_est"], u["ramas"]
    db_e = diam_varilla(n_est)
    filas, P = u["tabla"], u["props"]
    TA = lz.TA

    sobre = max(h * 0.6, 30.0)
    lz.rect(-ap, -sobre, 0, h + sobre, "APOYOS")
    lz.rect(L, -sobre, L + ap, h + sobre, "APOYOS")
    lz.linea((-ap, 0), (L + ap, 0), "CONCRETO")
    lz.linea((-ap, h), (L + ap, h), "CONCRETO")
    lz.linea((0, 0), (0, h), "CONCRETO")
    lz.linea((L, 0), (L, h), "CONCRETO")
    # ejes de apoyos
    for xe in (-ap / 2.0, L + ap / 2.0):
        lz.linea((xe, -sobre - 2 * th), (xe, h + sobre + 2 * th), "EJES")

    # varillas longitudinales con su grosor y gancho a 90°
    for f in filas:
        db = diam_varilla(f["num"])
        y = h - f["d"]
        rb = diam_doblez_long(f["num"]) * db / 2.0 + db / 2.0      # radio al eje
        ext = cfg["gancho90_db"] * db
        x0, x1 = -ap + rec + db_e + db / 2.0, L + ap - rec - db_e - db / 2.0
        abajo = f["d"] > h / 2.0                                    # gancho hacia arriba
        sg = 1.0 if abajo else -1.0
        bul = BULGE_90 if abajo else -BULGE_90
        if ext > 0:
            pts = [(x0, y + sg * (rb + ext), 0), (x0, y + sg * rb, bul), (x0 + rb, y, 0),
                   (x1 - rb, y, bul), (x1, y + sg * rb, 0), (x1, y + sg * (rb + ext), 0)]
        else:
            pts = [(x0, y, 0), (x1, y, 0)]
        lz.barra(pts, db, "VARILLAS")

    # estribos con su grosor
    pos, n_conf, n_cen = posiciones_estribos(L, e1, Lc, sc, snc)
    for x in pos:
        lz.barra([(x, rec + db_e / 2.0, 0), (x, h - rec - db_e / 2.0, 0)], db_e, "ESTRIBOS")

    # corte A-A al centro
    xa = L / 2.0 + snc / 2.0
    for yy, sgn in ((-sobre * 0.6, -1), (h + sobre * 0.6, 1)):
        lz.linea((xa, yy), (xa, yy - sgn * sobre * 0.3), "EJES")
        lz.texto("A", xa + th, yy, alt=th * 1.2)

    lz.cota((0, 0), (L, 0), (0, -sobre - 3 * th))
    lz.cota((0, h), (Lc, h), (0, h + sobre * 0.5))
    lz.cota((L - Lc, h), (L, h), (0, h + sobre * 0.5))
    lz.cota((-ap, 0), (-ap, h), (-ap - 4 * th, 0), angulo=90)
    ytxt = h + sobre * 0.5 + 3 * th
    lz.texto(f"{n_conf} E#{n_est} @ {sc:g} cm", Lc / 2.0, ytxt)
    lz.texto(f"{n_conf} E#{n_est} @ {sc:g} cm", L - Lc / 2.0, ytxt)
    lz.texto(f"{n_cen} E#{n_est} @ {snc:g} cm", L / 2.0, ytxt)
    lz.texto(f"Primer estribo a {e1:g} cm del paño", L / 2.0, ytxt + 2 * th, alt=th * 0.8)
    lz.texto("ELEVACIÓN LONGITUDINAL", L / 2.0, -sobre - 9 * th, alt=th * 1.6)
    lz.texto(f"Total: {len(pos)} estribos #{n_est} de {ramas} ramas", L / 2.0, -sobre - 12 * th)

    yl = -sobre - 16 * th
    lz.texto("ARMADO LONGITUDINAL", -ap, yl, al=TA.LEFT, alt=th * 1.2)
    for i, f in enumerate(filas, 1):
        yl -= 2 * th
        lz.texto(f"Lecho {i}: {f['cant']} varillas #{f['num']}  (d = {f['d']:g} cm), "
                 f"gancho a 90 grados de {cfg['gancho90_db']:g} db", -ap, yl, al=TA.LEFT)
    yl -= 3 * th
    lz.texto(f"f'c = {P['fc']:g} kg/cm2   fy = {P['fy']:g} kg/cm2   fyt = {P['fyv']:g} kg/cm2   "
             f"Recubrimiento libre = {rec:g} cm   Acotaciones en cm", -ap, yl, al=TA.LEFT)


def _dibujar_seccion(lz, u, cfg, ox, oy, avisos):
    b, h = u["b"], u["h"]
    rec, th = cfg["rec"], cfg["texto"]
    n_est, ramas = u["n_est"], u["ramas"]
    db_e = diam_varilla(n_est)
    filas = u["tabla"]
    TA = lz.TA

    lz.rect(ox, oy, ox + b, oy + h, "CONCRETO")

    # estribo: rectángulo de esquinas redondeadas por el eje de la barra
    # diámetro interior de doblado = 4 db (estribos)
    r_in = 2.0 * db_e
    rc = r_in + db_e / 2.0                 # radio al eje
    xa, ya = ox + rec + db_e / 2.0, oy + rec + db_e / 2.0
    xb, yb = ox + b - rec - db_e / 2.0, oy + h - rec - db_e / 2.0
    rc = min(rc, (xb - xa) / 2.0, (yb - ya) / 2.0)
    B = BULGE_90
    pts = [(xa + rc, ya, 0), (xb - rc, ya, B), (xb, ya + rc, 0), (xb, yb - rc, B),
           (xb - rc, yb, 0), (xa + rc, yb, B), (xa, yb - rc, 0), (xa, ya + rc, B)]
    lz.barra(pts, db_e, "ESTRIBOS", cerrada=True)

    # ganchos a 135° en la esquina superior izquierda (dos extremos del estribo)
    ext = max(cfg["gancho135_db"] * db_e, 7.5)
    cxc, cyc = xa + rc, yb - rc            # centro del doblez de esquina
    d45 = 1.0 / math.sqrt(2.0)
    for k, sgn in ((0, 1.0), (1, -1.0)):
        # punto de arranque sobre el arco, desplazado medio diámetro a cada lado
        px = cxc - rc * d45 + sgn * db_e * 0.55 * d45
        py = cyc + rc * d45 + sgn * db_e * 0.55 * d45
        lz.barra([(px, py, 0), (px + ext * d45, py - ext * d45, 0)], db_e, "ESTRIBOS")

    # ramas interiores (grapas) si hay más de 2
    for j in range(1, ramas - 1):
        xr = xa + (xb - xa) * j / (ramas - 1)
        lz.barra([(xr, ya, 0), (xr, yb, 0)], db_e, "ESTRIBOS")
        lz.barra([(xr, yb, 0), (xr + ext * d45, yb - ext * d45, 0)], db_e, "ESTRIBOS")

    # varillas longitudinales
    for i, f in enumerate(filas, 1):
        db = diam_varilla(f["num"])
        r = db / 2.0
        y = oy + h - f["d"]
        xmin = ox + rec + db_e + r
        xmax = ox + b - rec - db_e - r
        n = f["cant"]
        if xmax < xmin:
            avisos.append(f"Lecho {i}: la varilla #{f['num']} no cabe dentro del estribo.")
            xmin = xmax = ox + b / 2.0
        if n == 1:
            xs = [ox + b / 2.0]
        else:
            xs = [xmin + (xmax - xmin) * j / (n - 1) for j in range(n)]
            libre = (xmax - xmin) / (n - 1) - db
            if libre < max(db, 2.5):
                avisos.append(f"Lecho {i}: separación libre entre varillas = {libre:.1f} cm "
                              f"(< máx(db, 2.5 cm)). Revisa el número de varillas por lecho.")
        if y < oy + rec + db_e + r - 0.05 or y > oy + h - rec - db_e - r + 0.05:
            avisos.append(f"Lecho {i}: con d = {f['d']:g} cm la varilla queda fuera del estribo "
                          f"(revisa d o el recubrimiento).")
        for x in xs:
            lz.circulo_relleno(x, y, r)
        xt = ox + b + 4 * th
        lz.linea((xs[-1] + r, y), (xt - th * 0.5, y), "TEXTO")
        lz.texto(f"{n} #{f['num']}", xt, y, al=TA.MIDDLE_LEFT)

    lz.cota((ox, oy), (ox + b, oy), (ox, oy - 3 * th))
    lz.cota((ox, oy), (ox, oy + h), (ox - 4 * th, oy), angulo=90)
    lz.texto(f"E#{n_est} @ {cfg['sc']:g} / {cfg['snc']:g} cm, {ramas} ramas",
             ox + b / 2.0, oy + h + 2.5 * th)
    lz.texto(f"Ganchos a 135 grados de {ext:.1f} cm", ox + b / 2.0, oy + h + 4.5 * th, alt=th * 0.8)
    lz.texto("SECCIÓN A-A", ox + b / 2.0, oy - 9 * th, alt=th * 1.6)


def dibujar_dxf(u, cfg, archivo):
    doc = _nuevo_doc()
    lz = _Lienzo(doc.modelspace(), cfg["texto"])
    avisos = []
    _dibujar_elevacion(lz, u, cfg, avisos)
    ox = cfg["L"] + cfg["apoyo"] + max(60.0, 3 * u["b"])
    _dibujar_seccion(lz, u, cfg, ox, 0.0, avisos)
    doc.saveas(archivo)
    return avisos


def imagenes_dibujo(u, cfg, carpeta, prefijo):
    """Genera PNG (fondo blanco, en negro) de la elevación y de la sección.
    Requiere matplotlib. Devuelve (ruta_elevacion, ruta_seccion)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import RenderContext, Frontend
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy

    rutas = []
    for vista, tam in (("elevacion", (16, 5)), ("seccion", (6, 7))):
        doc = _nuevo_doc()
        if vista == "elevacion":
            # texto más grande para que se lea en la figura de la memoria
            cfg_e = dict(cfg, texto=max(cfg["texto"], (cfg["L"] + 2 * cfg["apoyo"]) / 110.0))
            lz = _Lienzo(doc.modelspace(), cfg_e["texto"])
            _dibujar_elevacion(lz, u, cfg_e, [])
        else:
            lz = _Lienzo(doc.modelspace(), cfg["texto"])
            _dibujar_seccion(lz, u, cfg, 0.0, 0.0, [])
        fig = plt.figure(figsize=tam)
        ax = fig.add_axes([0, 0, 1, 1])
        conf = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK)
        Frontend(RenderContext(doc), MatplotlibBackend(ax), config=conf).draw_layout(doc.modelspace())
        ax.margins(0.03)
        ruta = os.path.join(carpeta, f"{prefijo}_{vista}.png")
        fig.savefig(ruta, dpi=250, facecolor="white")
        plt.close(fig)
        rutas.append(ruta)
    return tuple(rutas)


# ----------------------------------------------------------------------------
# Memoria de cálculo en Word (.docx). Requiere:  pip install python-docx
# ----------------------------------------------------------------------------
def generar_memoria(u, cfg_dib, imagenes, nota_img, archivo):
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml.ns import qn

    P, r, v, tor = u["props"], u["flex"], u["cort"], u["tor"]
    fu, dem = u["fu"], u["dem"]
    b, h = u["b"], u["h"]
    FUENTE = "Times New Roman"

    doc = Document()
    for sec in doc.sections:
        sec.top_margin = sec.bottom_margin = Cm(2.5)
        sec.left_margin = sec.right_margin = Cm(2.5)

    def fijar_fuente(estilo, tam=None, negrita=None):
        estilo.font.name = FUENTE
        estilo.font.color.rgb = RGBColor(0, 0, 0)
        if tam:
            estilo.font.size = Pt(tam)
        if negrita is not None:
            estilo.font.bold = negrita
        rpr = estilo.element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(rf)
        for att in list(rf.attrib):
            if "Theme" in att:
                del rf.attrib[att]
        for k in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rf.set(qn(k), FUENTE)

    fijar_fuente(doc.styles["Normal"], 11)
    doc.styles["Normal"].paragraph_format.space_after = Pt(4)
    fijar_fuente(doc.styles["Heading 1"], 13, True)
    fijar_fuente(doc.styles["Heading 2"], 12, True)
    fijar_fuente(doc.styles["Caption"], 10, False)
    doc.styles["Caption"].font.italic = True

    def par(texto, negrita=False, cursiva=False, centro=False, tam=None):
        p = doc.add_paragraph()
        run = p.add_run(texto)
        run.bold, run.italic = negrita, cursiva
        if tam:
            run.font.size = Pt(tam)
        if centro:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        return p

    def ec(texto):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(texto)
        run.italic = True
        return p

    def titulo(texto, nivel=1):
        doc.add_heading(texto, level=nivel)

    n_tabla = [0]
    n_fig = [0]

    def tabla(enc, filas, leyenda):
        n_tabla[0] += 1
        cap = doc.add_paragraph(f"Tabla {n_tabla[0]}. {leyenda}", style="Caption")
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        t = doc.add_table(rows=1, cols=len(enc))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, e in enumerate(enc):
            c = t.rows[0].cells[i]
            c.text = ""
            run = c.paragraphs[0].add_run(e)
            run.bold = True
            c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        for fila in filas:
            cs = t.add_row().cells
            for i, val in enumerate(fila):
                cs[i].text = str(val)
                cs[i].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        # mantener la tabla completa en una sola página
        for fila in t.rows[:-1]:
            for c in fila.cells:
                for pp in c.paragraphs:
                    pp.paragraph_format.keep_with_next = True
        cap.paragraph_format.keep_with_next = True
        doc.add_paragraph()
        return t

    def estado(fu_val):
        if fu_val is None:
            return "—"
        return "Cumple" if fu_val <= 1.0 else "No cumple"

    def cumple(c):
        return "cumple" if c else "no cumple"

    # ---------------- Portada / título
    par("DISEÑO DE VIGA O ELEMENTO ____", negrita=True, centro=True, tam=16)
    par("Memoria de cálculo", centro=True, tam=12)
    par("Normas Técnicas Complementarias para Diseño y Construcción de Estructuras de Concreto 2023",
        cursiva=True, centro=True)
    par(f"Fecha: {datetime.now():%d/%m/%Y}", centro=True)

    # ---------------- 1. Datos generales
    titulo("1. Datos generales")
    tabla(["Propiedad", "Símbolo", "Valor"], [
        ["Resistencia a compresión del concreto", "f'c", f"{P['fc']:g} kg/cm²"],
        ["Esfuerzo de fluencia del acero longitudinal", "fy", f"{P['fy']:g} kg/cm²"],
        ["Esfuerzo de fluencia del acero transversal", "fyt", f"{P['fyv']:g} kg/cm²"],
        ["Módulo de elasticidad del acero", "Es", f"{P['Es']:,.0f} kg/cm²"],
        ["Factor de resistencia a flexión", "FR", f"{P['FR']:.2f}"],
        ["Factor de resistencia a cortante y torsión", "FR", f"{P['FRv']:.2f}"],
    ], "Propiedades de los materiales.")
    tabla(["Concepto", "Valor"], [
        ["Base b", f"{b:g} cm"], ["Peralte total h", f"{h:g} cm"],
        ["Estribo", f"#{u['n_est']} de {u['ramas']} ramas @ {u['s']:g} cm"],
    ] + ([["Longitud libre L", f"{cfg_dib['L']:g} cm"],
          ["Recubrimiento libre", f"{cfg_dib['rec']:g} cm"]] if cfg_dib else []),
        "Geometría de la sección.")
    tabla(["Demanda", "Símbolo", "Valor"], [
        ["Momento flexionante último", "Mu", f"{dem['Mu']:.3f} t·m"],
        ["Fuerza cortante última", "Vu", f"{dem['Vu']:.3f} t"],
        ["Momento torsionante último", "Tu", f"{dem['Tu']:.3f} t·m"],
    ], "Demandas de diseño (factorizadas).")
    filas_l = []
    for i, f in enumerate(u["tabla"], 1):
        As = area_varilla(f["num"]) * f["cant"]
        filas_l.append([i, f"#{f['num']}", f["cant"], f"{f['d']:g}", f"{As:.2f}"])
    filas_l.append(["Total", "", sum(f["cant"] for f in u["tabla"]), "",
                    f"{sum(a for a, _ in u['lechos']):.2f}"])
    tabla(["Lecho", "Varilla", "Cantidad", "d (cm)", "As (cm²)"], filas_l,
          "Refuerzo longitudinal por lecho (d medida desde la fibra extrema en compresión).")

    # ---------------- 2. Flexión
    titulo("2. Diseño por flexión")
    par("Se aplican las hipótesis de las NTC-Concreto 2023: las secciones planas permanecen planas, "
        "la deformación unitaria máxima del concreto en compresión es εcu = 0.003, se desprecia la "
        "resistencia a tensión del concreto, el acero tiene comportamiento elastoplástico y la zona de "
        "compresión se representa con un bloque equivalente de esfuerzos. La profundidad del eje neutro "
        "se obtiene por compatibilidad de deformaciones en cada lecho, igualando a cero la suma de fuerzas.")
    ec("f''c = 0.85 f'c = 0.85 × %g = %.2f kg/cm²" % (P["fc"], P["fcc"]))
    ec("β1 = 0.85 si f'c ≤ 280 kg/cm²;  β1 = 1.05 − f'c/1400 ≥ 0.65  →  β1 = %.3f" % P["beta1"])
    ec("εsi = 0.003 (c − di) / c ;    fsi = Es εsi ,  |fsi| ≤ fy")
    ec("Cc = f''c · a · b ,   a = β1 c ;    Σ F = Cc + Σ Asi fsi = 0")
    par(f"Resolviendo el equilibrio se obtiene c = {r['c']:.2f} cm y a = {r['a']:.2f} cm, con "
        f"Cc = {r['Cc']:,.0f} kg.")
    filas_e = []
    for i, ((As, d), (es, fs, F)) in enumerate(zip(u["lechos"], r["detalle"]), 1):
        est = ("Compresión" if es > 0 else "Tensión") + (", fluye" if abs(es) >= u["ey"] else "")
        filas_e.append([i, f"{d:g}", f"{As:.2f}", f"{es:+.5f}", f"{fs:+.0f}", f"{F:+,.0f}", est])
    tabla(["Lecho", "d (cm)", "As (cm²)", "εs", "fs (kg/cm²)", "F (kg)", "Estado"], filas_e,
          "Deformaciones, esfuerzos y fuerzas en el acero.")
    ec("MN = Σ Fi · di − Cc · a/2   (momentos respecto a la fibra superior)")
    ec(f"MN = {u['Mn']:,.0f} kg·cm = {u['Mn'] / 1e5:.3f} t·m")
    ec(f"MR = FR · MN = {P['FR']:.2f} × {u['Mn'] / 1e5:.3f} = {u['MR'] / 1e5:.3f} t·m")
    am = u["amin"]
    par("Acero mínimo a tensión (inciso 6.3.5.1.2):")
    ec("As,mín = máx( 0.80 √f'c / fy · b d ;  14 / fy · b d )")
    ec(f"As,mín = máx( {am['As_min_1']:.2f} ; {am['As_min_2']:.2f} ) = {am['As_min']:.2f} cm²")
    par(f"El acero a tensión proporcionado es As = {u['As_t']:.2f} cm², por lo que {cumple(am['cumple'])} "
        f"con el acero mínimo. El acero del lecho más profundo "
        + ("fluye, por lo que la falla es dúctil." if -r["detalle"][max(range(len(u['lechos'])), key=lambda k: u['lechos'][k][1])][0] >= u["ey"]
           else "no fluye (sección sobrerreforzada)."))
    par(f"Factor de utilización: FU = Mu / MR = {dem['Mu']:.3f} / {u['MR'] / 1e5:.3f} = {fu['flex']:.3f}  "
        f"→  {estado(fu['flex'])}.", negrita=True)

    # ---------------- 3. Cortante
    titulo("3. Diseño por cortante")
    par("Se revisa la viga como elemento no presforzado de concreto de peso normal (λ = 1.0) con estribos "
        f"verticales. Se toma d = {v['d']:.2f} cm (centroide del acero en tensión) y "
        f"ρ = As/(b d) = {v['p']:.5f}.")
    par("Refuerzo transversal mínimo:")
    ec("Av,mín / s = máx( 0.20 √f'c b / fyt ;  3.5 b / fyt )")
    ec(f"Av,mín = {v['Av_min']:.3f} cm²   vs   Av = {v['Av']:.3f} cm²  →  {cumple(v['cumple_avmin'])}")
    par("Contribución del concreto (inciso 5.5.3.1.1):")
    ec(f"Opción A:  VcR = FR (0.50 λ √f'c) b d = {v['VcR_a']:,.0f} kg")
    ec(f"Opción B:  VcR = FR (2.0 λ ρ^(1/3) √f'c) b d = {v['VcR_b']:,.0f} kg")
    ec(f"Límite:  VcR ≤ FR (1.25 λ √f'c) b d = {v['VcR_max']:,.0f} kg")
    par(f"{v['vcr_criterio']}. Se adopta VcR = {v['VcR']:,.0f} kg = {v['VcR'] / 1000:.3f} t.")
    par("Contribución del acero transversal (inciso 5.5.3.6.1):")
    ec("Vs = Av fyt d / s ;    VsR = FR Vs ;    Vs ≤ 2.1 √f'c b d")
    ec(f"Vs = {v['Av']:.3f} × {P['fyv']:g} × {v['d']:.2f} / {v['s']:g} = {v['Vs_calc']:,.0f} kg ;   "
       f"Vs,máx = {v['Vs_max']:,.0f} kg")
    ec(f"VsR = {v['FR']:.2f} × {v['Vs']:,.0f} = {v['VsR']:,.0f} kg")
    par(f"Separación máxima: con Vs {'≤' if v['Vs'] <= v['V_lim_sep'] else '>'} 1.1 √f'c b d = "
        f"{v['V_lim_sep']:,.0f} kg, s,máx = {v['s_max_txt']} = {v['s_max']:.1f} cm. La separación "
        f"proporcionada s = {v['s']:g} cm {cumple(v['cumple_smax'])}.")
    ec(f"VR = VcR + VsR = {v['VcR']:,.0f} + {v['VsR']:,.0f} = {v['VR']:,.0f} kg = {v['VR'] / 1000:.3f} t")
    par(f"Factor de utilización: FU = Vu / VR = {dem['Vu']:.3f} / {v['VR'] / 1000:.3f} = {fu['cort']:.3f}  "
        f"→  {estado(fu['cort'])}.", negrita=True)

    # ---------------- 4. Torsión
    titulo("4. Diseño por torsión")
    if tor is None:
        par("No se habilitó la revisión por torsión: el elemento no presenta momento torsionante, por lo "
            "que este efecto no se consideró en el diseño.")
    else:
        par(f"Tu = {tor['Tu'] / 1e5:.3f} t·m, Vu = {tor['Vu'] / 1e3:.3f} t, recubrimiento libre = "
            f"{tor['rec']:g} cm.")
        ec(f"Acp = b h = {tor['Acp']:.0f} cm² ;   pcp = 2 (b + h) = {tor['pcp']:.0f} cm")
        ec(f"Tch = 0.27 λ √f'c Acp² / pcp = {tor['Tch']:,.0f} kg·cm ;   FR Tch = {tor['FR_Tch'] / 1e5:.3f} t·m")
        if tor["se_desprecia"]:
            par("Como Tu < FR Tch, se permite despreciar los efectos de torsión.")
        else:
            par("Como Tu ≥ FR Tch, se requiere refuerzo por torsión.")
            ec(f"Aoh = x1 y1 = {tor['x1']:.2f} × {tor['y1']:.2f} = {tor['Aoh']:.1f} cm² ;   "
               f"ph = 2 (x1 + y1) = {tor['ph']:.2f} cm ;   Ao = 0.85 Aoh = {tor['Ao']:.1f} cm²")
            par("Revisión de las dimensiones (aplastamiento del alma):")
            ec("√[ (Vu / b d)² + (Tu ph / 1.7 Aoh²)² ] ≤ FR ( Vc / b d + 2.0 √f'c )")
            ec(f"{tor['aplast_izq']:.2f} ≤ {tor['aplast_der']:.2f} kg/cm²  →  {cumple(tor['cumple_aplast'])}")
            par("Refuerzo transversal:")
            ec(f"At / s = Tu / (2 FR Ao fyt) = {tor['Ats_req']:.5f} cm²/cm ;   "
               f"Av / s = (Vu − VcR) / (FR fyt d) = {tor['Avs_req']:.5f} cm²/cm")
            ec(f"(Av + 2At) / s = {tor['Avts_dis']:.5f} cm²/cm (requerido)  vs  "
               f"{tor['Avts_prov']:.5f} cm²/cm (proporcionado)  →  {cumple(tor['cumple_estribos'])}")
            par(f"Separación requerida con el estribo #{u['n_est']}: {tor['s_req']:.1f} cm. "
                f"Separación máxima por torsión: mín(ph/8, 30 cm) = {tor['s_max']:.1f} cm, que "
                f"{cumple(tor['cumple_smax'])} con s = {u['s']:g} cm.")
            ec(f"TR = 2 FR Ao (At/s) fyt = {tor['TR'] / 1e5:.3f} t·m")
            par("Refuerzo longitudinal adicional:")
            ec(f"Al = (At/s) ph (fyt/fy) = {tor['Al']:.2f} cm² ;   "
               f"Al,mín = 0.88 √f'c Acp / fy − (At/s) ph (fyt/fy) = {tor['Al_min']:.2f} cm²")
            par(f"Se requiere Al = {tor['Al_dis']:.2f} cm², distribuido en el perímetro del estribo, con al "
                f"menos una barra en cada esquina, separación no mayor de 30 cm y diámetro no menor de "
                f"{tor['db_min']:.2f} cm.")
            par(f"Factor de utilización: FU = Tu / TR = {fu['tor']:.3f}  →  {estado(fu['tor'])}.", negrita=True)

    # ---------------- 5. Resumen
    titulo("5. Resumen de resultados")
    filas_r = [["Flexión", f"Mu = {dem['Mu']:.3f} t·m", f"MR = {u['MR'] / 1e5:.3f} t·m",
                f"{fu['flex']:.3f}", estado(fu["flex"])],
               ["Cortante", f"Vu = {dem['Vu']:.3f} t", f"VR = {v['VR'] / 1000:.3f} t",
                f"{fu['cort']:.3f}", estado(fu["cort"])]]
    if fu["tor"] is not None:
        filas_r.append(["Torsión", f"Tu = {dem['Tu']:.3f} t·m", f"TR = {tor['TR'] / 1e5:.3f} t·m",
                        f"{fu['tor']:.3f}", estado(fu["tor"])])
    else:
        filas_r.append(["Torsión", f"Tu = {dem['Tu']:.3f} t·m", "—", "—", "No se consideró"
                        if tor is None else "Despreciable"])
    tabla(["Revisión", "Demanda", "Resistencia", "FU", "Estado"], filas_r, "Factores de utilización.")
    peor = max(x for x in (fu["flex"], fu["cort"], fu["tor"]) if x is not None)
    par(f"El factor de utilización que rige es {peor:.3f}; la viga "
        + ("CUMPLE con las revisiones realizadas." if peor <= 1.0 else "NO CUMPLE con las revisiones realizadas."),
        negrita=True)

    # ---------------- 6. Esquema
    doc.add_page_break()
    titulo("6. Esquema del armado")
    if imagenes:
        for ruta, ley, ancho in ((imagenes[0], "Elevación longitudinal de la viga.", 16.0),
                                 (imagenes[1], "Sección transversal A-A.", 7.0)):
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(ruta, width=Cm(ancho))
            n_fig[0] += 1
            cap = doc.add_paragraph(f"Figura {n_fig[0]}. {ley}", style="Caption")
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    else:
        par(nota_img or "No se incluyó el esquema del armado.")

    doc.add_paragraph()
    par(f"Memoria generada con Diseño de concreto, versión {VERSION}. El uso de este programa y la "
        "interpretación de sus resultados son responsabilidad de quien lo utilice.", cursiva=True, tam=9)
    doc.save(archivo)


def main():
    app = QApplication(sys.argv)
    w = VentanaPrincipal()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
