# Diseño de concreto: vigas de concreto reforzado (NTC 2023)

**Programa de escritorio para el diseño y la revisión de vigas de concreto reforzado a flexión, cortante y torsión, conforme a las *Normas Técnicas Complementarias para Diseño y Construcción de Estructuras de Concreto 2023* (CDMX).**

Programado por el **Ing. David Ollin Soriano Gonzali** · Versión 1

<img width="931" height="772" alt="image" src="https://github.com/user-attachments/assets/9766ec9b-059f-45e4-b3ec-e48959b8ecbf" />


---

## ¿Por qué existe este programa?

Para diseñar una viga de concreto reforzado hay que hacer muchas operaciones repetitivas. Se propone un armado, se calcula la profundidad del eje neutro, se revisa si el acero fluye, se calcula la resistencia a cortante con sus límites máximos y mínimos, se revisa la torsión cuando la hay y se compara todo contra las demandas. Después hay que pasarlo a una memoria de cálculo y a un plano.

Normalmente esto se hace en una hoja de Excel y el dibujo se hace aparte, a mano, en CAD. Cada cambio de armado obliga a recalcular, a volver a dibujar y a reescribir la memoria.

Este programa junta todo en un solo flujo de trabajo: **capturas la sección y el armado, picas *Calcular* y obtienes los resultados, el reporte, la memoria de cálculo en Word y el plano en DXF**, todos consistentes entre sí.

## ¿Qué automatiza?

| Tarea | Antes | Con el programa |
|---|---|---|
| Momento resistente con varios lechos de acero | Iterar el eje neutro a mano o en Excel | Compatibilidad de deformaciones automática, con cualquier número de lechos |
| Cortante con sus límites normativos | Revisar a mano cada tope y cada mínimo | VcR, VsR, Vs máx, Av mín, s máx y VR que rige, todo calculado y marcado |
| Torsión (opcional) | Una hoja aparte | Se habilita con una casilla y se integra al cálculo y a la memoria |
| Factores de utilización | Dividir demanda entre resistencia | Mu/MR, Vu/VR y Tu/TR con CUMPLE / NO CUMPLE |
| Memoria de cálculo | Redactarla en Word | Se genera en .docx con ecuaciones, valores sustituidos, tablas y figuras |
| Plano | Dibujarlo en CAD | DXF con elevación longitudinal y sección transversal, con barras a su grosor real |

## Base teórica

### Flexión
- Secciones planas, deformación máxima del concreto εcu = 0.003, concreto sin resistencia a tensión y acero elastoplástico.
- Bloque equivalente de esfuerzos: f''c = 0.85 f'c, a = β₁c, con β₁ = 0.85 si f'c ≤ 280 kg/cm² y β₁ = 1.05 − f'c/1400 ≥ 0.65 en otro caso.
- **Compatibilidad de deformaciones por lecho.** Cada lecho tiene su propia profundidad d, así que los lechos superiores trabajan automáticamente como acero de compresión. El eje neutro se encuentra por bisección, imponiendo ΣF = 0.
- MR = FR · MN, con FR = 0.9.
- Acero mínimo: As,mín = máx(0.80√f'c / fy · bd ; 14 / fy · bd).

### Cortante (vigas no presforzadas, concreto de peso normal, estribos verticales)
- VcR = FR (0.50 λ √f'c) bd, o bien FR (2.0 λ ρ^(1/3) √f'c) bd, con tope de FR (1.25 λ √f'c) bd.
- VsR = FR Av fyt d / s, con Vs ≤ 2.1 √f'c bd.
- Av,mín / s = máx(0.20 √f'c b / fyt ; 3.5 b / fyt).
- s máx = mín(d/2, 60 cm), o mín(d/4, 30 cm) cuando Vs > 1.1 √f'c bd.
- VR = VcR + VsR, con FR = 0.75.

### Torsión (opcional)
- Umbral: Tch = 0.27 λ √f'c Acp² / pcp. La torsión se desprecia si Tu < FR·Tch.
- Revisión de aplastamiento del alma por cortante y torsión combinados.
- At/s = Tu / (2 FR Ao fyt), refuerzo combinado (Av + 2At)/s, s máx = mín(ph/8, 30 cm).
- Acero longitudinal adicional Al y Al,mín, más los requisitos de detallado.

> ⚠️ **Importante:** todos los coeficientes de cortante, torsión y acero mínimo están en sistema gravitacional (kg, cm) y agrupados al inicio de `diseno_vigas.py`, en los diccionarios `CORTANTE`, `TORSION` y `FLEXION_MIN`. **Verifícalos contra el texto oficial de las NTC-Concreto 2023 antes de usar el programa en un proyecto real.** Si tu edición de la norma difiere, se ajustan en un solo lugar.

## Instalación

Requiere Python 3.9 o superior.

```bash
git clone https://github.com/<tu-usuario>/<tu-repositorio>.git
cd <tu-repositorio>
pip install -r requirements.txt
python diseno_vigas.py
```

Dependencias:
- **PyQt6**: interfaz gráfica.
- **ezdxf**: exportación a DXF.
- **python-docx**: memoria de cálculo en Word.
- **matplotlib**: imágenes del dibujo que se insertan en la memoria.

### Crear un ejecutable (.exe) para Windows

```bash
pip install pyinstaller
python -m PyInstaller --clean --onefile --windowed --name DisenoVigas --exclude-module PySide6 --exclude-module PyQt5 --exclude-module PySide2 diseno_vigas.py
```

El ejecutable queda en `dist/DisenoVigas.exe`. Los `--exclude-module` evitan conflictos cuando hay otras librerías de Qt instaladas, por ejemplo en Anaconda.

## Cómo se usa

1. **Definir → Definir propiedades.** Vienen precargados FR = 0.9, fy = 4200, Es = 2.1×10⁶, f'c = 250 y fyt = 4200 kg/cm². Solo se cambian si hace falta y luego se pica *Aplicar*.
2. **Definir → Opciones de guardado → Ruta de guardado.** Pega o busca con *Examinar* la carpeta donde se exportará todo.
3. **Captura la sección.** Base b, peralte h, número de estribo, número de ramas y separación.
4. **Número de lechos → Generar lechos.** En la tabla eliges para cada lecho el número de varilla (#3 a #14, en octavos de pulgada), la cantidad y la profundidad d. El área de acero se calcula sola.
5. **(Opcional) Definir → Diseño por torsión.** Marca *Habilitar*, captura los datos y aplica. La ventana principal avisa que la torsión se revisará.
6. **Calcular.** Muestra MN, MR, eje neutro, fluencia del acero, As mínimo, VcR, VsR, VR, límites y separaciones, y la torsión si está habilitada.
7. **Definir → Demandas.** Captura Mu, Vu y Tu y pica *Cargar demandas*. Aparecen los factores de utilización.
8. **Exportar.**
   - **Exportar resultados en TXT**: reporte con datos, ecuaciones, valores sustituidos y resultados.
   - **Definir → Parámetros del dibujo** y luego **Archivo → Exportar → Exportar como DXF**: plano de la viga.
   - **Archivo → Exportar → Exportar memoria de cálculo**: documento de Word.

Si no se ha definido una ruta, o la ruta ya no existe, el programa lo avisa antes de exportar. Las opciones de exportación aparecen en gris hasta que se cumplen sus requisitos (cálculo hecho, parámetros del dibujo definidos o demandas cargadas).

## Lo que genera

### Plano DXF
Elevación longitudinal con apoyos, zonas confinada y no confinada, número de estribos por zona, ganchos a 90° de las barras longitudinales, cotas y corte A-A. Sección transversal con estribo de esquinas redondeadas, ganchos a 135°, varillas con su diámetro real y etiquetas por lecho. Todo va en capas separadas (CONCRETO, VARILLAS, ESTRIBOS, COTAS, TEXTO, APOYOS, EJES) y en centímetros. Si una varilla no cabe o queda fuera del estribo, el programa lo avisa.

<img width="1713" height="692" alt="image" src="https://github.com/user-attachments/assets/b32c8ece-c0de-4f7f-8d5d-669756d74a37" />


<img width="492" height="761" alt="image" src="https://github.com/user-attachments/assets/0ee1b968-64ff-427b-b08c-ef5713eea4c2" />


### Memoria de cálculo (.docx)
Documento sobrio en Times New Roman, con estos apartados:
1. Datos generales: materiales, geometría, demandas y la tabla de lechos.
2. Diseño por flexión.
3. Diseño por cortante.
4. Diseño por torsión, o una nota de que no se consideró.
5. Resumen de resultados con los factores de utilización.
6. Esquema del armado, con la elevación y la sección como figuras numeradas.


## Nota de responsabilidad

El uso de este programa y la interpretación de sus resultados son responsabilidad de quien lo utilice. El autor no se hace responsable de los usos que se le puedan dar. Los resultados deben revisarlos un ingeniero estructurista calificado y compararse con la normativa vigente.

---

**Autor:** Ing. David Ollin Soriano Gonzali
