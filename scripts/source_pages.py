"""Paginas y registro de OCR de una fuente citable (`.md`).

Lo comparten ingest_paper.py, verify_citations.py y read_pages.py.

Las paginas se separan con un salto de pagina (`\\f`), como las entrega
pdftotext. Una fuente con texto de OCR lleva ademas:

  - una marca en la primera linea del `.md`, y
  - un registro al lado, `<nombre>.ocr.json`, con las paginas y las palabras
    dudosas.

La marca esta en el `.md` a proposito: si el registro se pierde o el texto
cambia, se nota, en vez de pasar por texto digital confiable.
"""

import hashlib
import json
import re

OCR_MARK = "<!-- research-core:ocr -->"
SCHEMA = 1


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def text_sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_source(path):
    # Los saltos de linea se unifican al leer: git puede cambiarlos en Windows.
    return path.read_text(encoding="utf-8-sig", errors="replace")


def has_mark(text):
    return text.startswith(OCR_MARK)


def strip_mark(text):
    return text[len(OCR_MARK):].lstrip("\n") if has_mark(text) else text


def split_pages(text):
    """Lista de paginas, o None si la fuente no conserva los saltos."""
    text = strip_mark(text)
    if "\f" not in text:
        return None
    pages = text.split("\f")
    # pdftotext cierra cada pagina con \f: lo que sigue al ultimo no es pagina.
    return pages[:-1] if not pages[-1].strip() else pages


def join_pages(pages):
    return "".join(page.strip("\n\f") + "\n\f" for page in pages)


def record_path(md_path):
    return md_path.with_name(md_path.stem + ".ocr.json")


def write_record(md_path, text, data):
    data = dict(data, schema=SCHEMA, md_sha256=text_sha256(text))
    record_path(md_path).write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8", newline="\n")


def load_record(md_path, text):
    """(registro, problema). Sin marca de OCR devuelve (None, None)."""
    path = record_path(md_path)
    if not has_mark(text):
        if path.exists():
            return None, "tiene registro de OCR pero el .md perdio la marca"
        return None, None
    if not path.exists():
        return None, "es texto de OCR y falta su registro {}".format(path.name)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["schema"] == SCHEMA and isinstance(data["pages"], dict)
        digest = data["md_sha256"]
    except (OSError, ValueError, KeyError, TypeError, AssertionError):
        return None, "el registro {} no se puede leer".format(path.name)
    if digest != text_sha256(text):
        return None, "el .md cambio despues del OCR y el registro ya no vale"
    return data, None


def page_ranges(numbers):
    """[1, 2, 3, 7] -> '1-3, 7'"""
    out = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else "{}-{}".format(a, b) for a, b in out)


def parse_range(text):
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", text.strip())
    if not m:
        raise ValueError("rango invalido: {} (ejemplo: 84-127)".format(text))
    first, last = int(m.group(1)), int(m.group(2) or m.group(1))
    if not 1 <= first <= last:
        raise ValueError("rango invalido: {}".format(text))
    return first, last
