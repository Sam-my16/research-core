#!/usr/bin/env python3
"""Imprime un rango de paginas de una fuente, cada una rotulada.

Sirve para leer un libro por capitulos y citar con pagina. El numero es el de
la pagina del PDF, no el impreso en la hoja.

Uso:
    python read_pages.py <fuente.md> 84-127
    python read_pages.py <fuente.md> --info
"""

import argparse
import sys
from pathlib import Path

import source_pages as sp

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description="Leer paginas de una fuente.")
    ap.add_argument("source", type=Path)
    ap.add_argument("range", nargs="?", help="pagina o rango: 84 o 84-127")
    ap.add_argument("--info", action="store_true", help="solo contar paginas")
    args = ap.parse_args(argv)

    def fail(message):
        print("ERROR: {}".format(message), file=sys.stderr)
        return 2

    if not args.source.is_file():
        return fail("no existe {}".format(args.source))
    text = sp.read_source(args.source)
    pages = sp.split_pages(text)
    if pages is None:
        return fail("la fuente no conserva las paginas; reconvertila con ingest_paper.py")
    record, problem = sp.load_record(args.source, text)
    if problem:
        return fail(problem)
    ocr = record["pages"] if record else {}

    if args.info:
        print("{} paginas, {} palabras".format(len(pages), sum(len(p.split()) for p in pages)))
        if ocr:
            print("texto de OCR: " + sp.page_ranges(map(int, ocr)))
        return 0
    if not args.range:
        return fail("falta el rango, por ejemplo 84-127")
    try:
        first, last = sp.parse_range(args.range)
    except ValueError as error:
        return fail(error)
    if last > len(pages):
        return fail("la fuente tiene {} paginas".format(len(pages)))

    for n in range(first, last + 1):
        info, note = ocr.get(str(n)), ""
        if info:
            note = " | OCR, {} palabras dudosas".format(len(info["doubtful"]))
            if info["reasons"]:
                note += " | REVISAR: " + "; ".join(info["reasons"])
        print("===== pagina {} del PDF{} =====".format(n, note))
        print(pages[n - 1].strip() or "(sin texto)")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
