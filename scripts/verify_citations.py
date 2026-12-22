#!/usr/bin/env python3
"""Verifica que cada afirmacion de un deck este respaldada por una cita literal
de la fuente que declara.

Contrato (ver workflows/paper-slides.md):

  - El deck declara sus fuentes en el frontmatter, bajo `sources:`.
  - Cada afirmacion factual en el cuerpo de una diapositiva lleva una marca
    `[N]`.
  - Las notas del presentador de esa misma diapositiva contienen una entrada
    por marca:

        [1] fuente_id :: <cita textual exacta>
        [2] fuente_id :: EQ
        [3] fuente_id :: NOT-REPORTED
        [4] fuente_id@84 :: <cita textual de la pagina 84 del PDF>

  - `@pagina` es opcional. La cita tiene que empezar en esa pagina del PDF y
    puede terminar en la siguiente.
  - Las citas que salen de texto de OCR se listan aparte, con sus palabras
    dudosas: coinciden con el `.md`, pero el OCR pudo leer mal el paper.
  - Las citas textuales se verifican como substring exacto del archivo fuente,
    tras normalizar espacios, enfasis markdown y comillas tipograficas.
  - `EQ` marca una ecuacion transcrita: NO se verifica automaticamente porque
    la conversion PDF->markdown rompe las formulas. Se lista en el reporte
    para chequeo humano contra el PDF.
  - `NOT-REPORTED` marca algo que el paper no reporta. Es una salida valida.

Uso:
    python verify_citations.py <slides.md> [--strict] [--quiet]

Sale con codigo 1 si hay errores (o si hay avisos y se paso --strict).
Sin dependencias externas: solo biblioteca estandar.
"""

import argparse
import difflib
import re
import sys
import unicodedata
from pathlib import Path

import source_pages as sp

# En Windows la consola suele venir en cp1252 y rompe los acentos del reporte.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# --- normalizacion -----------------------------------------------------------

_PUNCT_MAP = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"',
    "–": "-", "—": "-", "−": "-", "‐": "-", "‑": "-",
    " ": " ", " ": " ", " ": " ", " ": " ",
    "​": "", "﻿": "",
}


_LETTERS = r"[^\W\d_]{2}"
HYPHEN_RE = re.compile(r"(?<={0})- ?(?={0})".format(_LETTERS))


def normalize(text):
    """Reduce el texto a una forma comparable.

    Colapsa espacios, quita enfasis markdown, unifica comillas y guiones, e
    ignora el guion entre palabras.
    Es deliberadamente permisivo con el formato y estricto con las palabras:
    el objetivo es detectar invencion, no diferencias tipograficas.
    """
    text = unicodedata.normalize("NFKC", text)
    for src, dst in _PUNCT_MAP.items():
        text = text.replace(src, dst)
    text = re.sub(r"[*_`]", "", text)
    text = re.sub(r"\s+", " ", text)
    # "computa- tion" y "multi- look" son cortes de renglon: el guion entre
    # palabras se ignora en los dos lados. Entre letras sueltas ("L-p") o
    # numeros puede ser un signo menos, y cuenta.
    text = HYPHEN_RE.sub("", text)
    return text.strip().lower()


# --- parseo del deck ---------------------------------------------------------

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|$)", re.DOTALL)
SLIDE_SEP_RE = re.compile(r"^---\s*$", re.MULTILINE)
NOTES_RE = re.compile(r"<!--(.*?)-->", re.DOTALL)
# La marca va entre corchetes simples, no como nota al pie de markdown:
# markdown-it convierte [^1] en un superindice, y "q = 3^4" pasa a leerse
# como una potencia. Se acepta [^N] solo por compatibilidad con decks viejos.
REF_RE = re.compile(r"\[\^?([0-9]+)\]")
ENTRY_RE = re.compile(r"^\s*\[\^?([0-9]+)\]\s+(\S+)\s*::\s*(.+?)\s*$")

EQ_MARKER = "EQ"
NOT_REPORTED_MARKER = "NOT-REPORTED"


def parse_sources(frontmatter, deck_path):
    """Extrae el bloque `sources:` del frontmatter sin depender de PyYAML."""
    sources = {}
    in_block = False
    for line in frontmatter.splitlines():
        if re.match(r"^sources:\s*$", line):
            in_block = True
            continue
        if in_block:
            if not line.strip():
                continue
            if not line.startswith((" ", "\t")):
                break
            m = re.match(r"^\s+([A-Za-z0-9_.-]+)\s*:\s*(.+?)\s*$", line)
            if m:
                key = m.group(1)
                raw = m.group(2).strip().strip('"').strip("'")
                sources[key] = (deck_path.parent / raw).resolve()
    return sources


FRONTMATTER_LINE_RE = re.compile(r"^\s*(?:[\w-]+\s*:|-\s)")


def looks_like_slide_frontmatter(chunk):
    """Reconoce el bloque `layout: center` que va entre dos separadores.

    Slidev permite frontmatter por diapositiva; al partir por `---` queda como
    un trozo suelto. Contarlo como diapositiva desplazaria la numeracion de
    todos los mensajes de error posteriores.
    """
    lines = [ln for ln in chunk.splitlines() if ln.strip()]
    if not lines or re.search(r"\[\^?[0-9]+\]", chunk):
        return False
    return all(FRONTMATTER_LINE_RE.match(ln) for ln in lines)


def split_slides(body):
    """Divide el cuerpo del deck en diapositivas por el separador de Slidev."""
    out = []
    number = 0
    for part in SLIDE_SEP_RE.split(body):
        if looks_like_slide_frontmatter(part):
            continue
        number += 1
        out.append((number, part))
    return out


def parse_entries(notes_text):
    """Lee las entradas `[^N] fuente :: contenido` de las notas."""
    entries = {}
    duplicates = []
    for line in notes_text.splitlines():
        m = ENTRY_RE.match(line)
        if not m:
            continue
        num = m.group(1)
        source_id = m.group(2)
        payload = m.group(3)
        if num in entries:
            duplicates.append(num)
        entries[num] = (source_id, payload)
    return entries, duplicates


# --- heuristica de afirmaciones sin respaldo ---------------------------------

BULLET_RE = re.compile(r"^\s*[-*+]\s+(.*\S)\s*$")
STRUCTURAL_RE = re.compile(
    r"^(agenda|indice|contenido|fuente|source|referencias?|references?)\b", re.I
)


def unsupported_bullets(body):
    """Vinetas que parecen afirmar algo pero no citan nada.

    Solo genera avisos: la heuristica no puede distinguir con certeza una
    afirmacion factual de una transicion narrativa.
    """
    out = []
    for line in body.splitlines():
        m = BULLET_RE.match(line)
        if not m:
            continue
        text = m.group(1)
        if re.search(r"\[\^?[0-9]+\]", text) or STRUCTURAL_RE.match(text.strip()):
            continue
        if len(normalize(text)) < 25:
            continue
        out.append(text)
    return out


# --- verificacion ------------------------------------------------------------

class Report:
    def __init__(self):
        self.errors = []
        self.warnings = []
        self.verified = 0
        self.transcribed = []
        self.not_reported = []
        self.ocr = []       # (diapositiva, marca, fuente, pagina, detalle)

    def error(self, slide, msg):
        self.errors.append((slide, msg))

    def warn(self, slide, msg):
        self.warnings.append((slide, msg))


def closest_span(needle, haystack, width=140):
    """Devuelve el fragmento de la fuente mas parecido a la cita fallida.

    Sirve para distinguir 'lo invento' de 'lo copio con una palabra cambiada'.
    """
    if not needle:
        return None
    matcher = difflib.SequenceMatcher(None, needle, haystack, autojunk=False)
    match = matcher.find_longest_match(0, len(needle), 0, len(haystack))
    if match.size < max(12, len(needle) // 4):
        return None
    start = max(0, match.b - 20)
    return haystack[start:start + width]


class Source:
    """Una fuente normalizada, con sus paginas y su registro de OCR."""

    def __init__(self, text, record):
        self.pages = sp.split_pages(text)
        self.ocr = {int(n): p for n, p in record["pages"].items()} if record else {}
        # Texto completo + donde empieza cada pagina, para ubicar cada cita.
        parts = [normalize(p) for p in (self.pages or [sp.strip_mark(text)])]
        self.text, self.starts = "", []
        for part in parts:
            if part and self.text:
                joined = HYPHEN_RE.sub("", self.text[-3:] + " " + part[:2])
                if len(joined) < len(self.text[-3:]) + 1 + len(part[:2]):
                    self.text = self.text[:-1]      # palabra cortada entre paginas
                else:
                    self.text += " "
            self.starts.append(len(self.text))
            self.text += part

    def page_at(self, offset):
        page = 1
        for n, start in enumerate(self.starts, 1):
            if start <= offset:
                page = n
        return page

    def find(self, needle):
        """[(inicio, pagina inicial, pagina final)] de cada aparicion."""
        out, at = [], self.text.find(needle) if needle else -1
        while at >= 0:
            out.append((at, self.page_at(at), self.page_at(at + len(needle) - 1)))
            at = self.text.find(needle, at + 1)
        return out

    def ocr_detail(self, needle, at, first, last):
        """None si el pasaje es digital; si no, que hay que mirar."""
        touched = [n for n in range(first, last + 1) if n in self.ocr]
        if not touched:
            return None
        notes, end = [], at + len(needle)
        for n in touched:
            marks = {}
            for i, word, alt in self.ocr[n]["doubtful"]:
                marks[i] = '"{}" ({})'.format(word, alt or "sin leer")
            tokens = self.pages[n - 1].split()
            for i in sorted(marks):
                # Normalizar el prefijo da la posicion exacta aunque el paso
                # junte palabras cortadas o elimine simbolos.
                before = self.starts[n - 1] + len(normalize(" ".join(tokens[:i])))
                after = self.starts[n - 1] + len(normalize(" ".join(tokens[:i + 1])))
                # Un guion final todavia no se junto con lo que sigue.
                after -= tokens[i].endswith("-")
                # `before` no incluye el espacio que separa del prefijo.
                before += self.text[before:before + 1] == " "
                if before < end and after > max(at, before):
                    notes.append(marks[i])
        out = "dudosas: " + ", ".join(notes) if notes else ""
        reasons = sorted({r for n in touched for r in self.ocr[n]["reasons"]})
        if reasons:
            out += (" | " if out else "") + "pagina a revisar: " + "; ".join(reasons)
        return out


def verify(deck_path):
    report = Report()
    raw = deck_path.read_text(encoding="utf-8")

    fm_match = FRONTMATTER_RE.match(raw)
    if not fm_match:
        report.error(0, "el deck no tiene frontmatter YAML al inicio")
        return report
    sources = parse_sources(fm_match.group(1), deck_path)
    if not sources:
        report.error(0, "el frontmatter no declara ninguna fuente bajo `sources:`")
        return report

    # Carga y normaliza cada fuente una sola vez.
    loaded = {}
    for sid, path in sources.items():
        if not path.exists():
            report.error(0, "fuente '{}': no existe {}".format(sid, path))
            continue
        text = sp.read_source(path)
        if not sp.strip_mark(text).strip():
            report.error(0, "fuente '{}': el archivo esta vacio ({})".format(sid, path.name))
            continue
        record, problem = sp.load_record(path, text)
        if problem:
            report.error(0, "fuente '{}': {}. Reconvertila con ingest_paper.py".format(sid, problem))
            continue
        loaded[sid] = Source(text, record)

    body = raw[fm_match.end():]
    for slide_no, slide in split_slides(body):
        notes_blocks = NOTES_RE.findall(slide)
        notes_text = "\n".join(notes_blocks)
        visible = NOTES_RE.sub("", slide)

        refs = set(REF_RE.findall(visible))
        entries, duplicates = parse_entries(notes_text)

        for num in sorted(duplicates):
            report.error(slide_no, "[{}] esta definida mas de una vez".format(num))

        for num in sorted(refs, key=int):
            if num not in entries:
                report.error(
                    slide_no,
                    "[{}] se usa en la diapositiva pero no tiene entrada en las notas".format(num),
                )

        for num in sorted(set(entries) - refs, key=int):
            report.warn(
                slide_no, "[{}] esta definida en las notas pero no se usa".format(num)
            )

        for num in sorted(refs & set(entries), key=int):
            source_id, payload = entries[num]
            source_id, at_sign, page_text = source_id.partition("@")
            if source_id not in sources:
                report.error(
                    slide_no,
                    "[{}] cita la fuente '{}', no declarada en el frontmatter".format(num, source_id),
                )
                continue
            if source_id not in loaded:
                continue  # el error de carga ya se reporto
            source, page = loaded[source_id], None
            if at_sign:
                if source.pages is None:
                    report.error(slide_no, (
                        "[{}] cita una pagina, pero '{}' no conserva las paginas: "
                        "reconvertila con ingest_paper.py".format(num, source_id)))
                    continue
                if not re.fullmatch(r"[0-9]+", page_text) or not (
                        1 <= int(page_text) <= len(source.pages)):
                    report.error(slide_no, "[{}] pagina invalida '{}': '{}' tiene {} paginas".format(
                        num, page_text, source_id, len(source.pages)))
                    continue
                page = int(page_text)

            if payload.strip() == EQ_MARKER:
                report.transcribed.append((slide_no, num, source_id))
                continue
            if payload.strip() == NOT_REPORTED_MARKER:
                report.not_reported.append((slide_no, num, source_id))
                continue

            needle = normalize(payload)
            if len(needle) < 15:
                report.warn(
                    slide_no,
                    '[{}] la cita es muy corta para ser evidencia: "{}"'.format(num, payload),
                )
            found = source.find(needle)
            here = [f for f in found if page is None or f[1] == page]
            if here:
                # Si la frase aparece varias veces y alguna es de OCR, no se
                # sabe cual se cito: se informa como OCR.
                details = [(f[1], source.ocr_detail(needle, *f)) for f in here]
                from_ocr = [d for d in details if d[1] is not None]
                if from_ocr:
                    worst = max(from_ocr, key=lambda d: len(d[1]))
                    report.ocr.append((slide_no, num, source_id) + worst)
                else:
                    report.verified += 1
            elif found:
                report.error(slide_no, "[{}] la cita no esta en la pagina {} de '{}': esta en la pagina {}".format(
                    num, page, source_id, sp.page_ranges({f[1] for f in found})))
            else:
                hint = closest_span(needle, source.text)
                msg = (
                    "[{}] cita NO encontrada literalmente en '{}':\n"
                    '        buscado: "{}"'.format(num, source_id, payload.strip()[:160])
                )
                if hint:
                    msg += '\n        lo mas parecido en la fuente: "...{}..."'.format(hint)
                else:
                    msg += "\n        no hay nada parecido en la fuente"
                report.error(slide_no, msg)

        for text in unsupported_bullets(visible):
            report.warn(slide_no, 'vineta sin cita: "{}"'.format(text[:110]))

    return report


def main():
    ap = argparse.ArgumentParser(
        description="Verifica las citas literales de un deck contra sus fuentes."
    )
    ap.add_argument("deck", type=Path, help="ruta a slides.md")
    ap.add_argument("--strict", action="store_true",
                    help="tratar los avisos como errores")
    ap.add_argument("--quiet", action="store_true",
                    help="solo imprimir el resumen final")
    args = ap.parse_args()

    if not args.deck.exists():
        print("ERROR: no existe {}".format(args.deck), file=sys.stderr)
        return 2

    report = verify(args.deck.resolve())

    if not args.quiet:
        for slide, msg in report.errors:
            print("[ERROR] diapositiva {}: {}".format(slide, msg))
        for slide, msg in report.warnings:
            print("[aviso] diapositiva {}: {}".format(slide, msg))
        if report.transcribed:
            print()
            print("ECUACIONES TRANSCRITAS - requieren chequeo humano contra el PDF:")
            for slide, num, sid in report.transcribed:
                print("  diapositiva {}, [{}] ({})".format(slide, num, sid))
        if report.ocr:
            print()
            print("CITAS DE TEXTO OCR - comparar con el PDF:")
            for slide, num, sid, page, detail in report.ocr:
                print("  diapositiva {}, [{}] ({}, pagina {}){}".format(
                    slide, num, sid, page, " " + detail if detail else ""))
        if report.not_reported:
            print()
            print("MARCADO COMO NO REPORTADO POR EL PAPER:")
            for slide, num, sid in report.not_reported:
                print("  diapositiva {}, [{}] ({})".format(slide, num, sid))

    print()
    print("citas verificadas literalmente : {}".format(report.verified))
    if report.ocr:
        print("citas de texto OCR             : {}  (chequeo humano)".format(len(report.ocr)))
    print("ecuaciones transcritas         : {}  (chequeo humano)".format(len(report.transcribed)))
    print("marcado como no reportado      : {}".format(len(report.not_reported)))
    print("errores                        : {}".format(len(report.errors)))
    print("avisos                         : {}".format(len(report.warnings)))

    failed = bool(report.errors) or (args.strict and bool(report.warnings))
    print()
    print("RESULTADO: " + ("FALLA" if failed else "OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
