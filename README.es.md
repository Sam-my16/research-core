# research-core

[English version](README.md)

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-stdlib%20only-informational)

```mermaid
flowchart TD
    P([Paper en PDF]) --> M["Convertir a Markdown<br/>y detectar texto faltante"]
    M --> D["Preparar diapositivas<br/>con citas en Slidev"]
    D --> V["Verificar citas y referencias<br/>con verify_citations.py"]
    M -->|Texto fuente| V
    V -->|Hay errores| F["Corregir el texto o las citas"]
    F --> V
    V -->|Sin errores| H["Revisar afirmaciones y<br/>ecuaciones con el PDF"]
    H --> S(["slides.md"])
    S -.-> E(["Exportar a PDF"])

    classDef source fill:#e0e7ff,stroke:#6366f1,color:#1e1b4b
    classDef core fill:#115e59,stroke:#0f766e,color:#ffffff
    classDef output fill:#ccfbf1,stroke:#0d9488,color:#134e4a
    classDef optional fill:#fef3c7,stroke:#b45309,color:#78350f,stroke-dasharray:5 4
    class P source
    class V core
    class S output
    class E optional
```

Un kit de reglas y chequeos automáticos para trabajar con asistentes de IA
(Claude, Cursor, Copilot, etc.) en un proyecto de investigación: una tesis,
un paper, sin información inventada.

## El problema que resuelve

Los asistentes de IA son muy buenos armando resúmenes y presentaciones de
papers científicos. También inventan citas, cifras y resultados con total
seguridad, y a simple vista una cita falsa se ve igual que una real.

research-core agrega un paso de verificación automático: antes de confiar en
algo que el asistente escribió, un script compara cada cita, palabra por
palabra, contra el paper original.

## Ejemplo

Se tomó una presentación real y se le metieron a propósito cuatro errores
típicos de un asistente que alucina evidencia. El verificador detectó
los cuatro:

| Error inyectado | Detectado |
|---|---|
| Una cifra inventada, sin nada parecido en la fuente | ✅ |
| Una cita real con una palabra cambiada | ✅ (y muestra el texto correcto al lado) |
| Una nota al pie sin su referencia | ✅ |
| Una cita a una fuente no declarada | ✅ |

El objetivo no es confiar en el asistente: es poder comprobarlo.

## Cómo funciona

- Se instala con un solo comando dentro de cualquier proyecto de
  investigación, sin depender de internet ni de paquetes externos.
- Define reglas simples (cuándo preguntar, cuándo no inventar, cuándo
  verificar) que funcionan con cualquier asistente de IA.
- Protege los resultados ya usados en la tesis: una vez que un número entra
  al documento final, el archivo que lo generó queda "congelado" y no se
  puede tocar por error.
- Verifica automáticamente que las citas, cifras y afirmaciones de cada
  presentación existan de verdad en el paper original.
- Lee papers escaneados con su propio paso de OCR: cada página se lee dos veces
  de maneras distintas y se marcan las palabras en que no coinciden. Las citas
  de texto OCR se listan aparte para compararlas con el PDF.
- Trabaja libros enteros por rango de páginas y comprueba que cada cita esté en
  la página que indica.

## Instalar

```bash
python install.py /ruta/al/proyecto --tools claude
```

Para actualizar, agregá `--update`. Conserva los archivos que agregaste o
modificaste en `.agent/`. Si uno cambió en los dos lados, frena sin tocar nada y
te deja elegir: `--conflicts keep` (dejar los tuyos) o `--conflicts replace`.

Convertir PDF necesita `pdftotext`, `pdfinfo` y `pdfimages` (Poppler o MiKTeX).
Las páginas escaneadas necesitan además `pdftoppm` y
[Tesseract](https://github.com/tesseract-ocr/tesseract). En Windows:

```powershell
winget install --id UB-Mannheim.TesseractOCR
```

Las pruebas se corren con `python -m unittest discover -s tests`.

## Origen

Las ideas de base vienen de
[ai-workspace-framework-core](https://github.com/matiaszaldarriaga/ai-workspace-framework-core),
de Matías Zaldarriaga (IAS Princeton), adaptadas aquí para trabajo individual
y con los verificadores automáticos agregados.

## Licencia

[MIT](LICENSE).
