# Nota de un capítulo de libro

Trabajar un libro por capítulos y citarlo con página, sin fingir que se leyó
entero. Para un paper, usar `paper-note.md`.

## Parámetros

- `{fuente}` — ruta al `.md` del libro
- `{rango}` — páginas del PDF, o el capítulo a ubicar

## Regla

**Se afirma sólo sobre las páginas leídas.** Un libro no entra en una lectura.
«El libro no lo trata» es falso si se leyeron 40 páginas de 466. Lo correcto es
«no aparece en las páginas 84-127».

## Procedimiento

### 1. Convertir y auditar

```bash
python .agent/scripts/ingest_paper.py "bibliografia/<libro>.pdf" -o Papers/Papers_Markdown
python .agent/scripts/read_pages.py Papers/Papers_Markdown/<libro>.md --info
```

### 2. Ubicar el capítulo

Leé el índice (suele estar en las primeras 20 páginas):

```bash
python .agent/scripts/read_pages.py Papers/Papers_Markdown/<libro>.md 1-20
```

**La página impresa no es la del PDF.** Calculá la diferencia con un capítulo y
comprobala abriendo la página donde debería empezar otro. Todas las citas usan
la página del PDF.

### 3. Leer el rango completo

De a 20 o 30 páginas, hasta terminar el capítulo. Si una página dice `REVISAR`,
abrí el PDF antes de usarla.

### 4. Escribir la nota

En `Papers/notas/<id>-<capitulo>.md`, con el formato de `paper-note.md` y este
dato en el encabezado:

```markdown
**Páginas leídas:** 84-127 del PDF (71-114 impresas)
```

Cada cita guardada lleva su página:

```markdown
> "texto textual" (autor2009, p. 84 del PDF)
```

## Citar un libro en un deck

```markdown
<!--
[1] autor2009@84 :: texto literal de la página 84
-->
```

El verificador comprueba que la cita empiece en esa página. Para citar en el
documento final, convertí el número a la página impresa.

## Ecuaciones y tablas

La conversión las rompe. Se transcriben mirando el PDF y se marcan `EQ`, también
con página: `autor2009@84 :: EQ`.
