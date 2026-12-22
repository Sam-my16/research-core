#!/usr/bin/env python3
"""Convierte un PDF a texto utilizable como fuente citable, y audita el resultado.

Por que dos extractores
-----------------------
Ninguno gana siempre. Medido sobre 11 papers de PolSAR:

    markitdown  recupera 86-104% del texto en PDFs digitales modernos
    pdftotext   recupera mucho mas en scans viejos con capa de texto OCR
                (Lee 1994: markitdown 2182 palabras, pdftotext 5486)

Por eso este script corre los dos y se queda con el mas largo. La conversion
mas corta no es "mas limpia": es una que perdio secciones enteras.

El modo de falla que importa
----------------------------
Un `.md` truncado NO da error. El agente lo lee, no encuentra la seccion de
limitaciones —porque el conversor se la comio— y concluye que el paper no
reporta fallas. La conclusion es falsa y las citas que la acompanan verifican
limpias, porque salieron de ese archivo. El verificador de citas no puede
detectarlo: comprueba las citas contra la fuente, no la fuente contra el PDF.

Ese hueco lo tapa `--check`, comparando cada `.md` contra su PDF.

Uso:
    python ingest_paper.py <archivo.pdf> [-o <dir>] [--force]
    python ingest_paper.py --check <dir-md> [--pdf-dir <dir>]

Escaneos
--------
Una pagina que es una imagen se lee con OCR (ver ocr_pages.py), aunque el PDF
traiga una capa de texto: esa capa es el OCR de otro, sin control. El `.md`
queda marcado y al lado se guarda `<nombre>.ocr.json` con lo dudoso.

`pdftotext` viene con poppler (incluido en Git for Windows).
`pdfinfo`, `pdfimages` y `pdftoppm` vienen con poppler o MiKTeX.
`tesseract` solo hace falta para escaneos.
`markitdown` es opcional:  pip install markitdown[pdf]
"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

import ocr_pages
import source_pages as sp

# En Windows la consola suele venir en cp1252 y rompe los acentos del reporte.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# Por debajo de esto, una conversion de paper esta rota o truncada.
MIN_BYTES = 2000

# Un paper de una columna ronda 500-800 palabras/pagina; uno de dos columnas,
# 700-1000. Por debajo de este piso el conversor perdio la mayor parte.
MIN_WORDS_PER_PAGE = 250

# Un PDF con menos de esto por pagina no tiene capa de texto real: lo que sale
# es el sello de la biblioteca o el numero de pagina. Hace falta OCR.
SCAN_WORDS_PER_PAGE = 20

# Cuanto del texto del PDF tiene que sobrevivir a la conversion.
MIN_RECOVERY = 0.75


# Fraccion minima de n-gramas de un candidato que deben existir en la
# referencia de orden de lectura. Medido sobre este corpus: las conversiones
# sanas dan ~100%, las que intercalan columnas caen a 64-77%.
READING_ORDER_MIN = 0.90
NGRAM = 6

# Una pagina cubierta por imagenes en esta fraccion es un escaneo. Una figura
# grande dentro de un paper digital queda por debajo.
SCAN_COVERAGE = 0.80

# Sin Tesseract se acepta el resto del documento si las paginas que quedan sin
# leer no pasan de esta fraccion. Quedan registradas.
MAX_UNREAD = 0.10

# markitdown no siempre conserva las paginas. Solo se lo prefiere a pdftotext
# si pdftotext perdio mas que esto.
MIN_PAGED_SHARE = 0.75

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl",
             "ﬃ": "ffi", "ﬄ": "ffl"}


def _tokens(text):
    """Normaliza para comparar: ligaduras, marcado, particion silabica."""
    for lig, plain in LIGATURES.items():
        text = text.replace(lig, plain)
    text = re.sub(r"[*_#`|]", " ", text)
    text = re.sub(r"-\s+", "", text)        # "la- beled" -> "labeled"
    return re.findall(r"\w+", text.lower())


def reading_order_score(candidate, reference):
    """Fraccion de n-gramas del candidato que existen en la referencia.

    Un PDF a dos columnas mal convertido intercala las lineas de ambas, lo que
    produce secuencias de palabras que no existen en el paper. Esas secuencias
    pasan verify_citations.py, porque el verificador compara contra el .md y
    nadie compara el .md contra el PDF. Esta funcion es ese control faltante.

    Devuelve None si no hay con que comparar.
    """
    if not reference:
        return None
    ref, cand = _tokens(reference), _tokens(candidate)
    if len(cand) < NGRAM or len(ref) < NGRAM:
        return None
    ref_grams = {tuple(ref[i:i + NGRAM]) for i in range(len(ref) - NGRAM + 1)}
    cand_grams = {tuple(cand[i:i + NGRAM]) for i in range(len(cand) - NGRAM + 1)}
    return len(cand_grams & ref_grams) / len(cand_grams)


def words(text):
    return len(text.split())


# --- extractores -------------------------------------------------------------

def pdftotext_extract(pdf_path):
    """Texto plano via poppler.

    Sin `-layout` a proposito. Con `-layout` poppler preserva la posicion
    horizontal, y en un paper a dos columnas lee las dos a la vez, linea por
    linea, intercalandolas:

        Commonly used deep learning algorithms include deep belief
        image (usually converted to dB scale), while neglecting phase

    Una cita copiada de ahi es una frase que no existe en el paper — y pasa
    el verificador, porque si esta en el archivo fuente. Sin `-layout`,
    poppler aplica su heuristica de orden de lectura y las columnas salen
    en el orden correcto.
    """
    if shutil.which("pdftotext") is None:
        return None
    try:
        result = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", str(pdf_path), "-"],
            capture_output=True, timeout=180,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.decode("utf-8", errors="replace")


def markitdown_extract(pdf_path):
    """Markdown via markitdown. Conserva enfasis y encabezados."""
    if shutil.which("markitdown") is None:
        return None
    try:
        result = subprocess.run(
            ["markitdown", str(pdf_path)], capture_output=True, timeout=300,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.decode("utf-8", errors="replace")


def page_count(pdf_path):
    if shutil.which("pdfinfo") is None:
        return None
    try:
        result = subprocess.run(
            ["pdfinfo", str(pdf_path)], capture_output=True, timeout=60,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    m = re.search(r"^Pages:\s+(\d+)", result.stdout.decode("utf-8", "replace"), re.M)
    return int(m.group(1)) if m else None


def full_image_pages(images, info):
    """(cubiertas por una sola imagen, cubiertas por varias sumadas).

    Sale de `pdfimages -list` y `pdfinfo`. La primera es un escaneo. La segunda
    es ambigua: un escaneo guardado en bandas o una pagina con muchas figuras.
    """
    size = {int(n): float(w) * float(h) / 72 ** 2 for n, w, h in re.findall(
        r"^Page\s+(\d+) size:\s+([\d.]+) x ([\d.]+)", info, re.M)}
    total, single = {}, {}
    for line in images.splitlines():
        cols = line.split()
        if len(cols) < 14 or not cols[0].isdigit() or cols[2] not in ("image", "stencil"):
            continue
        try:
            area = int(cols[3]) / float(cols[-4]) * int(cols[4]) / float(cols[-3])
        except (ValueError, ZeroDivisionError):
            continue
        n = int(cols[0])
        if not size.get(n):
            continue
        share = area / size[n]
        total[n] = total.get(n, 0) + share
        # Mucho mas grande que la hoja es una imagen recortada, no un escaneo.
        if share <= 1.5:
            single[n] = max(single.get(n, 0), share)
    full = {n for n, a in single.items() if a >= SCAN_COVERAGE}
    return full, {n for n, a in total.items() if a >= SCAN_COVERAGE} - full


def scanned_pages(pdf_path):
    """Numeros de las paginas que son un escaneo, o None si no se puede saber."""
    pages = page_count(pdf_path)
    if not pages or shutil.which("pdfimages") is None:
        return None
    try:
        images = subprocess.run(["pdfimages", "-list", str(pdf_path)],
                                capture_output=True, timeout=180)
        info = subprocess.run(["pdfinfo", "-f", "1", "-l", str(pages), str(pdf_path)],
                              capture_output=True, timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if images.returncode or info.returncode:
        return None
    full, several = full_image_pages(images.stdout.decode("utf-8", "replace"),
                                     info.stdout.decode("utf-8", "replace"))
    if several:
        texts = sp.split_pages(pdftotext_extract(pdf_path) or "") or []
        full |= {n for n in several
                 if n > len(texts) or words(texts[n - 1]) < SCAN_WORDS_PER_PAGE}
    return full


# --- auditoria ---------------------------------------------------------------

def find_pdf(md_path, pdf_dir):
    """Ubica el PDF de un `.md`, tolerando el doble `.pdf.md`."""
    stem = md_path.name
    for suffix in (".pdf.md", ".md"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    candidate = Path(pdf_dir) / (stem + ".pdf")
    return candidate if candidate.exists() else None


def audit(md_path, pdf_dir):
    """Devuelve (estado, mensaje) comparando el `.md` contra su PDF.

    Estados: OK, OCR, OCR-PDF, ROTO, SCAN, PARCIAL, SIN-PDF.
    """
    if not md_path.exists():
        return "ROTO", "no existe"
    text = sp.read_source(md_path)
    size = md_path.stat().st_size

    record, problem = sp.load_record(md_path, text)
    if problem:
        return "ROTO", problem + " — reconvertilo"
    if record:
        source = find_pdf(md_path, pdf_dir) if pdf_dir else None
        if source and sp.file_sha256(source) != record.get("pdf_sha256"):
            return "ROTO", "el PDF cambio despues del OCR — reconvertilo"
        info = record["pages"]
        review = [int(n) for n, p in info.items() if p["reasons"]]
        msg = "{} pags de OCR, {} palabras dudosas".format(
            len(info), sum(len(p["doubtful"]) for p in info.values()))
        if review:
            msg += " | revisar pags " + sp.page_ranges(review)
        return "OCR", msg

    md_words = words(text)

    if size == 0 or not text.strip():
        base = "0 bytes — la conversion fallo por completo"
    elif size < MIN_BYTES:
        base = "solo {} bytes — probablemente truncado".format(size)
    else:
        base = None

    pdf = find_pdf(md_path, pdf_dir) if pdf_dir else None
    if pdf is None:
        if base:
            return "ROTO", base
        return "SIN-PDF", "{} palabras (sin PDF para comparar)".format(md_words)

    pages = page_count(pdf)
    raw = pdftotext_extract(pdf)
    pdf_words = words(raw) if raw else 0

    # Un PDF sin capa de texto no se arregla cambiando de conversor.
    if pages and pdf_words / pages < SCAN_WORDS_PER_PAGE:
        return "SCAN", (
            "el PDF es una imagen escaneada ({} palabras en {} pags) — "
            "hace falta OCR".format(pdf_words, pages)
        )

    if base:
        return "ROTO", base

    recovery = md_words / pdf_words if pdf_words else 0
    wpp = md_words / pages if pages else None

    detail = "{} palabras".format(md_words)
    if pages:
        detail += " / {} pags = {:.0f} p/pag".format(pages, wpp)
    detail += " | recupera {:.0f}% del PDF".format(recovery * 100)

    if recovery < MIN_RECOVERY or (wpp is not None and wpp < MIN_WORDS_PER_PAGE):
        return "PARCIAL", detail + "  <-- faltan secciones"
    if sp.split_pages(text) is None:
        detail += " | sin marcas de pagina"
    scanned = scanned_pages(pdf)
    if scanned is None:
        detail += " | no se pudo comprobar si es un escaneo"
    if scanned:
        return "OCR-PDF", detail + " | pags escaneadas: " + sp.page_ranges(scanned)
    return "OK", detail


def cmd_check(directory, pdf_dir):
    files = sorted(Path(directory).glob("*.md"))
    if not files:
        print("no hay .md en {}".format(directory))
        return 1

    if pdf_dir is None:
        guess = Path(directory).parent
        if list(guess.glob("*.pdf")):
            pdf_dir = guess
            print("comparando contra los PDF de {}\n".format(pdf_dir))
        else:
            print("aviso: no se encontraron PDF para comparar; solo se revisa "
                  "el tamano de los .md\n")

    counts = {}
    for f in files:
        state, msg = audit(f, pdf_dir)
        counts[state] = counts.get(state, 0) + 1
        print("{:<8}{:<62.62} {}".format(state, f.name, msg))

    print()
    print(", ".join("{} {}".format(v, k) for k, v in sorted(counts.items())))

    if counts.get("SCAN"):
        print()
        print("SCAN    — PDF sin capa de texto. Reconvertilo con este script: usa")
        print("          Tesseract para leer las paginas escaneadas.")
    if counts.get("OCR"):
        print()
        print("OCR     — texto leido de una imagen. Es citable, pero cada cita se")
        print("          compara a mano con el PDF.")
    if counts.get("OCR-PDF"):
        print()
        print("OCR-PDF — el PDF es un escaneo y el texto es el OCR que traia adentro,")
        print("          que nadie controlo. Compara las citas con el PDF. Reconvertir")
        print("          con --force lo relee con control, pero cambia el texto y las")
        print("          citas ya hechas pueden dejar de coincidir.")
    if counts.get("PARCIAL"):
        print()
        print("PARCIAL — el .md perdio parte del PDF. Reconvertilo con este")
        print("          script: prueba los dos extractores y se queda con el")
        print("          mas completo. Un deck hecho sobre un .md parcial")
        print("          concluye que el paper 'no reporta' lo que el conversor")
        print("          se comio, y sus citas verifican limpias igual.")

    bad = sum(v for k, v in counts.items() if k in ("ROTO", "SCAN", "PARCIAL"))
    return 1 if bad else 0


# --- conversion --------------------------------------------------------------

def cmd_convert(pdf, out_dir, force, languages="eng"):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / (pdf.stem + ".md")

    if dest.exists() and not force:
        print("ya existe {} (usa --force para sobrescribir)".format(dest.name))
        return 0

    candidates, extracted = [], {}
    for name, fn in (("pdftotext", pdftotext_extract),
                     ("markitdown", markitdown_extract)):
        text = extracted[name] = fn(pdf)
        if text and text.strip():
            candidates.append((words(text), name, text))
            print("  {:<12} {} palabras".format(name, words(text)))
        else:
            print("  {:<12} no disponible o sin salida".format(name))

    paged = extracted["pdftotext"]
    # pdftotext entrega los \f aunque el PDF no tenga texto: sirve igual para
    # contar paginas. Si no salio nada, la cuenta viene de pdfinfo.
    digital = sp.split_pages(paged) if paged else None
    if digital is None:
        digital = [""] * (page_count(pdf) or 0)
    scanned = scanned_pages(pdf)
    if scanned is None:
        print("  aviso: sin pdfinfo/pdfimages no se puede saber si es un escaneo")
        scanned = set()
    # Una pagina sin nada de texto tambien se lee: puede ser texto en curvas.
    to_read = sorted(scanned | {i for i, t in enumerate(digital, 1) if not t.strip()})
    if to_read:
        return convert_with_ocr(pdf, dest, digital, scanned, to_read, languages)

    if not candidates:
        print("\nERROR: ningun extractor produjo texto.", file=sys.stderr)
        print("Instala poppler (pdftotext) o markitdown.", file=sys.stderr)
        return 2

    # ELECCION DEL CANDIDATO
    #
    # El conteo de palabras no mide calidad. markitdown suele producir MAS
    # palabras que pdftotext y a la vez intercala las columnas, generando
    # frases que NO EXISTEN en el paper y que pasan el verificador de citas.
    #
    # pdftotext (sin -layout) resuelve bien el orden de lectura y conserva las
    # paginas: es la referencia. Se descarta todo candidato cuyo solapamiento
    # de n-gramas contra ella caiga por debajo del umbral, y solo se elige otro
    # si pdftotext perdio una parte importante del texto.
    usable = []
    for wc, name, text in candidates:
        score = reading_order_score(text, paged) if paged else None
        if score is not None:
            print("  {:<12} orden de lectura {:.0%}".format(name, score))
            if score < READING_ORDER_MIN:
                print("  {:<12} DESCARTADO: intercala columnas".format(name))
                continue
        usable.append((wc, name, text))
    usable.sort(reverse=True)
    best_words, best_name, best_text = usable[0]
    for wc, name, text in usable:
        if name == "pdftotext" and wc >= MIN_PAGED_SHARE * best_words:
            best_words, best_name, best_text = wc, name, text

    save(dest, best_text)
    print("\nOK -> {}  ({}, {} palabras, {} paginas)".format(
        dest.name, best_name, best_words, len(digital) or "?"))
    if sp.split_pages(best_text) is None:
        print("nota: esta conversion no conserva las paginas; no se podra citar con @pagina")
    return 0


def save(dest, text, record=None):
    """Escribe el `.md` y su registro de OCR, o borra un registro que sobra."""
    dest.write_text(text, encoding="utf-8", newline="\n")
    text = sp.read_source(dest)
    if record:
        sp.write_record(dest, text, record)
    elif sp.record_path(dest).exists():
        sp.record_path(dest).unlink()


def convert_with_ocr(pdf, dest, digital, scanned, to_read, languages):
    """Lee con OCR las paginas que lo necesitan y deja el resto como estaba."""
    print("  OCR          paginas {}".format(sp.page_ranges(to_read)))
    pages, info, version = list(digital), {}, None
    try:
        version, results = ocr_pages.read_pdf(
            pdf, to_read, languages,
            lambda p: print("  pagina {:<5} {} palabras, {} dudosas{}".format(
                p.number, words(p.text), len(p.doubtful),
                "  <-- " + "; ".join(p.reasons) if p.reasons else ""), flush=True))
    except ocr_pages.OcrError as error:
        with_text = sum(words(digital[n - 1]) >= SCAN_WORDS_PER_PAGE for n in scanned)
        without = [n for n in scanned if words(digital[n - 1]) < SCAN_WORDS_PER_PAGE]
        print("\n{}: {}".format("aviso" if with_text else "ERROR", error), file=sys.stderr)
        # Una tapa sin leer no impide usar un libro; un paper escaneado, si.
        if len(without) > MAX_UNREAD * len(digital) or not any(t.strip() for t in digital):
            print("Sin OCR no se pueden leer las paginas {}. No se escribio nada."
                  .format(sp.page_ranges(without or to_read)), file=sys.stderr)
            return 1
        if without:
            print("ATENCION: quedaron sin leer las paginas {}.".format(
                sp.page_ranges(without)), file=sys.stderr)
        for n in scanned:
            info[str(n)] = {
                "source": "capa-previa", "confidence": None, "columns": None,
                "order": None, "doubtful": [],
                "reasons": ["escaneada y no se pudo leer" if n in without
                            else "OCR que traia el PDF, sin controlar"]}
        results = []
    for page in results:
        # Una pagina en blanco de un PDF digital no convierte al paper en OCR.
        if not page.text.strip() and page.number not in scanned:
            continue
        pages[page.number - 1] = page.text
        info[str(page.number)] = {
            "source": "tesseract", "confidence": page.confidence,
            "columns": page.columns, "order": page.order,
            "doubtful": page.doubtful, "reasons": page.reasons}

    text = sp.join_pages(pages)
    if not info:
        save(dest, text)
        print("\nOK -> {}  ({} palabras, {} paginas)".format(
            dest.name, words(text), len(pages)))
        return 0
    save(dest, sp.OCR_MARK + "\n" + text, {
        "pdf": pdf.name, "pdf_sha256": sp.file_sha256(pdf), "tesseract": version,
        "languages": languages, "pages": info})
    review = [int(n) for n, p in info.items() if p["reasons"]]
    print("\nOCR -> {}  ({} palabras, {} paginas)".format(
        dest.name, words(text), len(pages)))
    print("Las citas de las paginas {} se comparan a mano con el PDF.".format(
        sp.page_ranges(map(int, info))))
    if review:
        print("REVISAR primero las paginas {}.".format(sp.page_ranges(review)))
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="Convertir y auditar papers como fuente citable.")
    ap.add_argument("pdf", nargs="?", type=Path, help="PDF a convertir")
    ap.add_argument("-o", "--out-dir", default=".", help="directorio de salida")
    ap.add_argument("--force", action="store_true", help="sobrescribir si existe")
    ap.add_argument("--check", metavar="DIR", help="auditar los .md de DIR")
    ap.add_argument("--pdf-dir", metavar="DIR",
                    help="donde estan los PDF (por defecto, el padre de --check)")
    ap.add_argument("--languages", default="eng",
                    help="idiomas del OCR, por ejemplo spa+eng (por defecto eng)")
    args = ap.parse_args()

    if args.check:
        return cmd_check(args.check, args.pdf_dir)
    if not args.pdf:
        ap.error("hace falta un PDF, o --check DIR")
    if not args.pdf.exists():
        print("ERROR: no existe {}".format(args.pdf), file=sys.stderr)
        return 2
    return cmd_convert(args.pdf, args.out_dir, args.force, args.languages)


if __name__ == "__main__":
    sys.exit(main())
