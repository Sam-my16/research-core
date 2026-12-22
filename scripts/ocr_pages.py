#!/usr/bin/env python3
"""OCR de paginas escaneadas con dos lecturas que se controlan entre si.

Por que dos lecturas
--------------------
Un OCR equivocado no da error: devuelve otra palabra, o intercala las columnas
y arma frases que no existen en el paper. Aca cada pagina se lee dos veces, con
segmentaciones y resoluciones distintas:

    A  la pagina entera; Tesseract decide que es una columna
    B  cada columna recortada del PDF por separado; el orden lo fija el recorte

El texto sale de B. Donde A leyo otra cosa, o la confianza es baja, la palabra
queda marcada como dudosa. No se corrige nada: se conserva lo leido y se avisa.

Lo que esto NO garantiza: que dos lecturas coincidan no prueba que acierten.
Las dos pueden leer la misma letra griega como "a". Por eso toda cita que sale
de OCR se contrasta con el PDF, este marcada o no.

Uso (prueba de una pagina; la ingesta normal es ingest_paper.py):
    python ocr_pages.py <archivo.pdf> [--page N] [--languages eng]

Necesita dos programas externos: `pdftoppm` (poppler) y `tesseract`.
"""

import argparse
import csv
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

DPI_PAGE = 300      # lectura A
DPI_CROP = 400      # lectura B
LOW_CONFIDENCE = 60
# Por encima de esta fraccion de palabras dudosas, la pagina entera se revisa.
MAX_DOUBTFUL = 0.10
# Por debajo de esto, las dos lecturas recorren la pagina en distinto orden.
MIN_ORDER = 0.80
TIMEOUT = 180

Word = namedtuple("Word", "text left top width height conf line")
Word.__new__.__defaults__ = ((0, 0, 0),)
Page = namedtuple("Page", "number text confidence columns order doubtful reasons")


class OcrError(RuntimeError):
    pass


# --- programas externos ------------------------------------------------------

def find_tool(name):
    """Variable de entorno, PATH y, en Windows, la carpeta del instalador."""
    override = os.environ.get("RESEARCH_CORE_" + name.upper())
    if override:
        return override if Path(override).is_file() else None
    found = shutil.which(name)
    if found or name != "tesseract":
        return found
    for base in ("ProgramFiles", "LOCALAPPDATA"):
        root = os.environ.get(base)
        if not root:
            continue
        for sub in ("Tesseract-OCR", "Programs/Tesseract-OCR"):
            exe = Path(root) / sub / "tesseract.exe"
            if exe.is_file():
                return str(exe)
    return None


def run(cmd):
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    try:
        result = subprocess.run([str(c) for c in cmd], capture_output=True,
                                timeout=TIMEOUT, env=env)
    except (subprocess.TimeoutExpired, OSError) as error:
        raise OcrError("{}: {}".format(Path(str(cmd[0])).name, error))
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()[-300:]
        raise OcrError("{} fallo: {}".format(Path(str(cmd[0])).name, detail))
    return result.stdout.decode("utf-8", "replace")


def require_tools(languages):
    """Devuelve (pdftoppm, tesseract, version) o explica que falta."""
    tesseract, pdftoppm = find_tool("tesseract"), find_tool("pdftoppm")
    if not tesseract:
        raise OcrError("falta Tesseract. En Windows: "
                       "winget install --id UB-Mannheim.TesseractOCR")
    if not pdftoppm:
        raise OcrError("falta pdftoppm (viene con poppler o MiKTeX)")
    available = run([tesseract, "--list-langs"]).split()
    missing = [x for x in languages.split("+") if x not in available]
    if missing:
        raise OcrError("a Tesseract le falta el idioma: " + ", ".join(missing))
    version = run([tesseract, "--version"]).splitlines()[0].strip()
    return pdftoppm, tesseract, version


# --- lectura -----------------------------------------------------------------

def parse_tsv(tsv):
    words = []
    for row in csv.DictReader(tsv.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        if row["level"] != "5" or not text:
            continue
        words.append(Word(text, int(row["left"]), int(row["top"]), int(row["width"]),
                          int(row["height"]), float(row["conf"]),
                          (int(row["block_num"]), int(row["par_num"]), int(row["line_num"]))))
    return words


def page_size(tsv):
    for row in csv.DictReader(tsv.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] == "1":
            return int(row["width"]), int(row["height"])
    raise OcrError("Tesseract no devolvio el tamano de la pagina")


def read(tools, pdf, number, languages, dpi, psm, folder, crop=None):
    pdftoppm, tesseract, _ = tools
    base = Path(folder) / "p{}_{}".format(number, "_".join(map(str, crop or ("full",))))
    cmd = [pdftoppm, "-f", number, "-l", number, "-r", dpi, "-gray", "-singlefile"]
    if crop:
        x, y, w, h = crop
        cmd += ["-x", x, "-y", y, "-W", w, "-H", h]
    run(cmd + [pdf, base])
    image = base.with_name(base.name + ".pgm")
    try:
        return run([tesseract, image, "stdout", "-l", languages, "--dpi", dpi,
                    "--psm", psm, "tsv"])
    finally:
        if image.exists():
            image.unlink()


# --- columnas ----------------------------------------------------------------

def find_gutter(words, width):
    """La x central que separa dos columnas, o None si no hay evidencia.

    Se cuentan los renglones con texto a ambos lados y un hueco mas ancho que
    un espacio en esa x. No alcanza con que pocas palabras la crucen: en una
    sola columna los espacios se alinean por azar.
    """
    if len(words) < 20:
        return None
    size = statistics.median(w.height for w in words)
    rows = _rows(words, size)
    step = max(1, width // 250)
    xs = list(range(int(width * .35), int(width * .65), step))
    clear, both = [], []
    for x in xs:
        c = n = 0
        for row in rows:
            left = [w.left + w.width for w in row if w.left + w.width / 2 <= x]
            right = [w.left for w in row if w.left + w.width / 2 > x]
            if left and right:
                n += 1
                c += max(left) <= x <= min(right) and min(right) - max(left) >= .8 * size
        clear.append(c)
        both.append(n)
    best = max(clear)
    runs, start = [], None
    for i, c in enumerate(clear + [None]):
        if c == best:
            start = i if start is None else start
        elif start is not None:
            runs.append((i - start, start))
            start = None
    length, start = max(runs)
    middle = start + length // 2
    if best < 5 or best < .4 * both[middle]:
        return None
    gutter = xs[middle]
    left = sum(w.left + w.width <= gutter for w in words)
    right = sum(w.left >= gutter for w in words)
    return gutter if min(left, right) >= .2 * len(words) else None


def _rows(words, height):
    rows = []
    for w in sorted(words, key=lambda w: w.top + w.height / 2):
        c = w.top + w.height / 2
        if rows and c - rows[-1][0] < .5 * height:
            rows[-1][1].append(w)
        else:
            rows.append((c, [w]))
    return [sorted(r, key=lambda w: w.left) for _, r in rows]


def _is_wide(row, gutter, height):
    """Un renglon que atraviesa la canaleta: titulo, epigrafe ancho."""
    # Tres letras alcanzan aunque la confianza sea baja: cortar una palabra al
    # medio es peor que leer un renglon de ruido a lo ancho.
    if any(w.left < gutter < w.left + w.width
           and sum(c.isalnum() for c in w.text) >= (2 if w.conf >= 50 else 3)
           for w in row):
        return True
    left = [w.left + w.width for w in row if w.left + w.width <= gutter]
    right = [w.left for w in row if w.left >= gutter]
    return bool(left and right) and min(right) - max(left) < .8 * height


def regions(words, width, height, gutter):
    """Recortes (x, y, ancho, alto) en orden de lectura. Cubren la pagina."""
    if gutter is None:
        return [(0, 0, width, height)]
    size = statistics.median(w.height for w in words)
    runs = []       # [ancho?, renglones]
    for row in _rows(words, size):
        wide = _is_wide(row, gutter, size)
        if runs and runs[-1][0] == wide:
            runs[-1][1].append(row)
        else:
            runs.append([wide, [row]])

    def two_sided(rows):
        return (any(w.left + w.width <= gutter for r in rows for w in r)
                and any(w.left >= gutter for r in rows for w in r))

    merged = []
    for wide, rows in runs:
        # Un renglon suelto de un solo lado, entre titulos, no es una columna.
        if not wide and len(rows) < 3 and not two_sided(rows):
            wide = merged[-1][0] if merged else None
        if merged and (merged[-1][0] == wide or merged[-1][0] is None):
            merged[-1][0] = wide if merged[-1][0] is None else merged[-1][0]
            merged[-1][1] += rows
        else:
            merged.append([wide, list(rows)])

    cuts = [0]
    for (_, above), (_, below) in zip(merged, merged[1:]):
        bottom = max(w.top + w.height for w in above[-1])
        top = min(w.top for w in below[0])
        cuts.append(max(cuts[-1], (bottom + top) // 2))
    cuts.append(height)
    out = []
    for (wide, _), y0, y1 in zip(merged, cuts, cuts[1:]):
        if y1 <= y0:
            continue
        if wide:
            out.append((0, y0, width, y1 - y0))
        else:
            out.append((0, y0, gutter, y1 - y0))
            out.append((gutter, y0, width - gutter, y1 - y0))
    return out


def region_of(word, regs):
    cx, cy = word.left + word.width / 2, word.top + word.height / 2
    for i, (x, y, w, h) in enumerate(regs):
        if x <= cx < x + w and y <= cy < y + h:
            return i
    return 0


# --- comparacion -------------------------------------------------------------

_TYPO = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                       "–": "-", "—": "-", "−": "-"})
# Simbolos que en un paper casi siempre son una letra griega mal leida.
_SUSPECT = re.compile(r"[@®¢£¥§¶\\|~]")
_EMAIL = re.compile(r"\S+@\S+\.\w+")


def _key(text):
    """Ignora comillas y puntuacion final. Signos y decimales cuentan."""
    return text.translate(_TYPO).strip("'\"").rstrip(".,;:'\"")


def doubtful(chosen, other):
    """[(indice, lo que leyo la otra)] de las palabras dudosas de `chosen`."""
    a, b = [_key(w.text) for w in other], [_key(w.text) for w in chosen]
    found = {}
    for tag, a0, a1, b0, b1 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        seen = " ".join(w.text for w in other[a0:a1])
        if tag == "delete":
            # Falta una palabra: se marcan las vecinas, para que se note en
            # cualquier cita que pase por ese hueco.
            if any(c.isalnum() for c in seen):
                for i in (b0 - 1, b0):
                    if 0 <= i < len(chosen):
                        found.setdefault(i, "falta: " + seen)
        else:
            for i in range(b0, b1):
                found[i] = seen
    for i, w in enumerate(chosen):
        if w.conf < LOW_CONFIDENCE:
            found.setdefault(i, "confianza {:.0f}".format(w.conf))
        elif _SUSPECT.search(w.text) and not _EMAIL.fullmatch(w.text.strip("()<>,;")):
            found.setdefault(i, "simbolo sospechoso")
    return sorted(found.items())


def _one_edit(a, b):
    """Difieren en una sola letra (cambiada, agregada o faltante)."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:]


def rare_variants(texts, frequent=5):
    """{pagina: {indice: palabra frecuente}} de las palabras casi repetidas.

    Las dos lecturas pueden equivocarse igual ("gradiant"). El propio documento
    lo delata: una palabra que aparece una vez y difiere en una letra de otra
    que aparece muchas. Solo avisa; puede ser una palabra legitima.
    """
    places = {}
    for n, text in enumerate(texts):
        for i, token in enumerate(text.split()):
            word = _key(token).strip("()[]")
            if word.isalpha() and len(word) >= 5:
                places.setdefault(word, []).append((n, i))
    lowered = {}
    for word, where in places.items():
        lowered[word.lower()] = lowered.get(word.lower(), 0) + len(where)
    common = [w for w in places if len(places[w]) >= frequent]
    out = {}
    for word, where in places.items():
        if lowered[word.lower()] > 1:
            continue
        for other in common:
            # Un final distinto suele ser plural o conjugacion.
            if _one_edit(word, other) and word[:-1] != other[:-1] \
                    and word[:-1] != other and other[:-1] != word:
                n, i = where[0]
                out.setdefault(n, {})[i] = other
                break
    return out


def order_agreement(chosen, other, n=4):
    """Fraccion de secuencias compartidas que aparecen en las dos lecturas."""
    a, b = [_key(w.text) for w in other], [_key(w.text) for w in chosen]
    common = set(a) & set(b)
    a, b = [x for x in a if x in common], [x for x in b if x in common]
    grams = {tuple(b[i:i + n]) for i in range(len(b) - n + 1)}
    if not grams:
        return 1.0
    return len(grams & {tuple(a[i:i + n]) for i in range(len(a) - n + 1)}) / len(grams)


def to_text(words):
    out, previous = "", None
    for w in words:
        if previous is None:
            out = w.text
        elif w.line == previous:
            out += " " + w.text
        else:
            out += ("\n" if w.line[:2] == previous[:2] else "\n\n") + w.text
        previous = w.line
    return out


# --- pagina y documento ------------------------------------------------------

def read_page(tools, pdf, number, languages, folder):
    tsv = read(tools, pdf, number, languages, DPI_PAGE, 3, folder)
    whole = parse_tsv(tsv)
    width, height = page_size(tsv)
    gutter = find_gutter(whole, width)
    regs = regions(whole, width, height, gutter)
    scale = DPI_CROP / DPI_PAGE

    texts, chosen, marks = [], [], []
    for i, reg in enumerate(regs):
        crop = [round(v * scale) for v in reg]
        words = parse_tsv(read(tools, pdf, number, languages, DPI_CROP,
                               3 if gutter is None else 4, folder, crop))
        same = [w for w in whole if region_of(w, regs) == i]
        if not words:
            words = same        # el recorte no leyo nada: queda A, todo dudoso
            marks += [(len(chosen) + k, "leido una sola vez") for k in range(len(words))]
        else:
            marks += [(len(chosen) + k, alt) for k, alt in doubtful(words, same)]
        if words:
            texts.append(to_text(words))
            chosen += words

    order = order_agreement(chosen, whole)
    confidence = statistics.mean(w.conf for w in chosen) if chosen else 0.0
    reasons = []
    if not chosen:
        reasons.append("sin texto")
    elif len(marks) > MAX_DOUBTFUL * len(chosen):
        reasons.append("{:.0%} de palabras dudosas".format(len(marks) / len(chosen)))
    if order < MIN_ORDER:
        reasons.append("orden de lectura en duda")
    return Page(number, "\n\n".join(texts), round(confidence, 1),
                1 if gutter is None else 2, round(order, 3),
                [[i, chosen[i].text, alt] for i, alt in marks], reasons)


def read_pdf(pdf, pages, languages="eng", progress=None):
    """Lee las paginas pedidas. Devuelve (version de Tesseract, [Page])."""
    tools = require_tools(languages)
    workers = max(1, min(4, (os.cpu_count() or 2) // 2))
    out = []
    with tempfile.TemporaryDirectory() as folder:
        with ThreadPoolExecutor(workers) as pool:
            for page in pool.map(
                    lambda n: read_page(tools, pdf, n, languages, folder), pages):
                out.append(page)
                if progress:
                    progress(page)
    for n, found in rare_variants([p.text for p in out]).items():
        known = {i for i, _, _ in out[n].doubtful}
        tokens = out[n].text.split()
        out[n].doubtful.extend([i, tokens[i], "quiza " + other]
                               for i, other in found.items() if i not in known)
        out[n].doubtful.sort()
    return tools[2], out


def main():
    ap = argparse.ArgumentParser(description="Probar el OCR sobre una pagina.")
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--page", type=int, default=1)
    ap.add_argument("--languages", default="eng")
    args = ap.parse_args()
    try:
        _, (page,) = read_pdf(args.pdf, [args.page], args.languages)
    except OcrError as error:
        print("ERROR: {}".format(error), file=sys.stderr)
        return 2
    print(page.text)
    print("\n--- confianza {} | columnas {} | orden {:.0%} | dudosas {} | {}".format(
        page.confidence, page.columns, page.order, len(page.doubtful),
        "; ".join(page.reasons) or "sin avisos"), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
