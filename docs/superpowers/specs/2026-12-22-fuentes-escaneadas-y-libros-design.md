# Fuentes escaneadas y libros — diseño

Estado: implementado el 2026-12-22.

## Para qué

Que el agente pueda leer y citar dos tipos de fuente que antes no manejaba:

- **Documentos escaneados**, que se detectaban pero no se podían leer.
- **Libros enteros**, que no entran en una lectura y necesitan citas con página.

**Fuera de alcance:** EPUB, traducción, notas al pie enlazadas, RAG, y reconocer
ecuaciones o tablas.

**Sería un fracaso** que el OCR produzca una frase que no existe en el original
y el sistema la dé por verificada sin avisar.

## Enfoques considerados

| Enfoque | A favor | En contra |
|---|---|---|
| Conversor externo completo | Mejor layout | Dependencias pesadas, acopla proyectos |
| Biblioteca de Python con OCR incluido | Menos programas que instalar | Dependencia nueva; no da la confianza por palabra |
| **`pdftoppm` y `tesseract` (elegido)** | Python sigue sin paquetes externos; da posición y confianza por palabra | Peor con ecuaciones y tablas |

## Diseño

### 1. OCR: `scripts/ocr_pages.py`

Tres controles, ninguno corrige el texto:

1. **Dos lecturas.** A lee la página entera a 300 dpi y Tesseract decide las
   columnas. B recorta cada columna del PDF y la lee a 400 dpi. El texto sale de
   B; lo que A leyó distinto queda marcado. Una palabra faltante marca a sus
   vecinas, para que perder un «not» no pase en silencio.
2. **Confianza y símbolos.** Se marcan las palabras con confianza menor a 60 y
   los símbolos que suelen ser letras griegas mal leídas.
3. **Variantes raras.** Se marca una palabra que aparece una vez y difiere en una
   letra de otra frecuente del documento. Atrapa errores que las dos lecturas
   comparten.

Las columnas se detectan por renglones con un hueco ancho en la misma posición.

Una página es un escaneo si una sola imagen cubre al menos el 80%, aunque el PDF
traiga texto: ese texto es el OCR de otro. Si varias imágenes suman esa
cobertura, sólo cuenta como escaneo cuando casi no hay texto.

### 2. Marca de OCR

El `.md` lleva una marca en la primera línea y al lado se guarda
`<nombre>.ocr.json`, con los hashes del `.md` y del PDF y las palabras dudosas.
Si falta el registro, el texto cambió o se borró la marca, el verificador da
error en vez de confiar.

- `--check` agrega los estados `OCR` y `OCR-PDF` (escaneo con OCR ajeno).
- `verify_citations.py` lista las citas de OCR aparte y no las cuenta como
  verificadas. No son errores ni avisos, así que `--strict` no cambia.

### 3. Páginas

El `.md` conserva el salto de página (`\f`) que entrega `pdftotext`; el OCR
escribe el mismo. La página es opcional en una cita:

```text
[1] autor2009@84 :: texto literal
```

- El número es la página del PDF, no la impresa.
- La cita empieza en esa página y puede terminar en la siguiente.
- Si está en otra página, el error indica la correcta.
- Las citas sin `@` siguen funcionando igual.
- El guion entre palabras se ignora (`computa- tion` equivale a `computation`);
  entre letras sueltas o números puede ser un signo menos y cuenta.

### 4. Libros

`scripts/read_pages.py` imprime un rango de páginas rotuladas y
`workflows/book-note.md` indica cómo trabajar un capítulo. Sólo se afirma sobre
las páginas leídas.

## Medición

Se pasaron por OCR páginas de papers digitales y se compararon con su texto
verdadero. Comparar un OCR con otro no sirve, porque comparten errores.

| Tipo de página | Secuencias de 5 palabras correctas |
|---|---|
| Prosa a dos columnas (4 páginas) | 93-97% |
| Con diagramas y tablas (2 páginas) | 63% y 80% |

La mayoría de las palabras de prosa mal leídas quedaron marcadas, no todas.

## Límites conocidos

- Las dos lecturas pueden coincidir en el mismo error, sobre todo en letras
  griegas, variables en cursiva y subíndices. Toda cita de OCR se compara a mano.
- Ecuaciones, tablas y texto dentro de figuras no son confiables.
- Un `.md` hecho antes con el OCR que traía un PDF no lleva marca: lo detecta
  `--check`, no el verificador.
- Un escaneo guardado en bandas y con OCR propio pasa por digital.
- Sin Tesseract, un documento con hasta 10% de páginas escaneadas se convierte
  igual y esas páginas quedan registradas como no leídas.
- Páginas rotadas y hojas con dos páginas no tienen tratamiento especial.

## Pruebas

`python -m unittest discover -s tests`. Usan datos sintéticos: no necesitan
Tesseract ni PDF.
