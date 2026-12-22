"""Ingesta, paginas y verificador, con los programas externos simulados."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ingest_paper as ingest  # noqa: E402
import ocr_pages as ocr  # noqa: E402
import read_pages  # noqa: E402
import source_pages as sp  # noqa: E402
import verify_citations as verify  # noqa: E402

P1 = "The coherency matrix is hermitian and positive semidefinite in every case."
P2 = "This approach is not feasible for large images. The sentence continues"
P3 = "on the next page without any visible interruption at all."


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def source(self, pages=(P1, P2, P3), ocr_pages=None):
        md = self.dir / "paper.md"
        text = sp.join_pages(pages)
        if ocr_pages is not None:
            text = sp.OCR_MARK + "\n" + text
        md.write_text(text, encoding="utf-8", newline="\n")
        if ocr_pages is not None:
            sp.write_record(md, text, {"pages": ocr_pages})
        return md

    def check(self, *entries):
        marks = " ".join("[%d]" % i for i in range(1, len(entries) + 1))
        notes = "\n".join("[%d] %s" % (i, e) for i, e in enumerate(entries, 1))
        deck = self.dir / "slides.md"
        deck.write_text("---\nsources:\n  p: paper.md\n---\n\n# T\n\nAlgo %s\n\n<!--\n%s\n-->\n"
                        % (marks, notes), encoding="utf-8")
        return verify.verify(deck)


def info(doubtful=(), reasons=()):
    return {"source": "tesseract", "confidence": 90, "columns": 2, "order": 1.0,
            "doubtful": list(doubtful), "reasons": list(reasons)}


class Citas(Base):
    def test_formato_actual_sigue_igual(self):
        self.source()
        r = self.check("p :: coherency matrix is hermitian")
        self.assertEqual((r.verified, r.errors), (1, []))

    def test_pagina_correcta(self):
        self.source()
        r = self.check("p@2 :: This approach is not feasible")
        self.assertEqual((r.verified, r.errors), (1, []))

    def test_pagina_equivocada_dice_la_correcta(self):
        self.source()
        r = self.check("p@1 :: This approach is not feasible")
        self.assertEqual(r.verified, 0)
        self.assertIn("pagina 2", r.errors[0][1])

    def test_cita_que_cruza_de_pagina(self):
        self.source()
        r = self.check("p@2 :: The sentence continues on the next page")
        self.assertEqual((r.verified, r.errors), (1, []))
        r = self.check("p@3 :: The sentence continues on the next page")
        self.assertEqual(len(r.errors), 1)

    def test_pagina_inexistente_o_mal_escrita(self):
        self.source()
        for ref in ("p@9", "p@0", "p@iv", "p@"):
            r = self.check(ref + " :: coherency matrix is hermitian")
            self.assertEqual(len(r.errors), 1, ref)

    def test_pagina_en_eq_y_no_reportado(self):
        self.source()
        r = self.check("p@2 :: EQ", "p@9 :: EQ")
        self.assertEqual((len(r.transcribed), len(r.errors)), (1, 1))

    def test_fuente_sin_paginas(self):
        (self.dir / "paper.md").write_text(P1, encoding="utf-8")
        r = self.check("p@1 :: coherency matrix is hermitian")
        self.assertIn("reconvert", r.errors[0][1])

    def test_palabra_cortada_a_fin_de_renglon(self):
        self.source(pages=("it prevents efficient computa-\ntion of the multi-\nlook covariance",))
        r = self.check("p :: prevents efficient computation of the multi-look covariance",
                       "p :: efficient computa- tion of the multi- look")
        self.assertEqual((r.verified, r.errors), (2, []))

    def test_el_guion_de_un_numero_no_se_ignora(self):
        self.source(pages=("the measured value was -3.5 dB in the range 10-20 metres",))
        r = self.check("p :: the measured value was 3.5 dB in the", "p :: in the range 1020 metres")
        self.assertEqual(len(r.errors), 2)

    def test_el_menos_entre_variables_cuenta(self):
        self.source(pages=("the exponent is L-p and the term A-B is small",))
        r = self.check("p :: the exponent is Lp and the", "p :: the term AB is small",
                       "p :: the exponent is L-p and the term A-B")
        self.assertEqual((r.verified, len(r.errors)), (1, 2))

    def test_palabra_cortada_entre_paginas(self):
        self.source(pages=("it prevents efficient computa-", "tion of the large matrix"))
        r = self.check("p@1 :: efficient computation of the large", "p@2 :: of the large matrix",
                       "p@1 :: efficient computa- tion of the")
        self.assertEqual((r.verified, r.errors), (3, []))

    def test_cita_inventada_sigue_fallando(self):
        self.source()
        self.assertEqual(len(self.check("p :: this approach is highly feasible").errors), 1)


class CitasOcr(Base):
    def test_ocr_no_cuenta_como_verificada(self):
        self.source(ocr_pages={"2": info()})
        r = self.check("p :: This approach is not feasible", "p :: coherency matrix is hermitian")
        self.assertEqual((r.verified, len(r.ocr), r.errors), (1, 1, []))

    def test_senala_la_palabra_dudosa_de_la_cita(self):
        self.source(ocr_pages={"2": info([[3, "not", "now"], [6, "large", "larger"]])})
        r = self.check("p :: This approach is not feasible")
        self.assertIn("not", r.ocr[0][4])
        self.assertNotIn("large", r.ocr[0][4])

    def test_dudosa_de_una_letra_en_los_bordes_de_la_cita(self):
        self.source(pages=("the entropy A is close to the value H today",),
                    ocr_pages={"1": info([[2, "A", "4"], [8, "H", "1"]])})
        r = self.check("p :: A is close to the value H")
        self.assertIn('"A"', r.ocr[0][4])
        self.assertIn('"H"', r.ocr[0][4])
        r = self.check("p :: is close to the value")
        self.assertEqual(r.ocr[0][4], "")

    def test_dudosa_despues_de_una_palabra_cortada(self):
        self.source(pages=("prevents efficient computa-\ntion of the large matrix here",),
                    ocr_pages={"1": info([[6, "large", "larger"], [7, "matrix", "matrlx"]])})
        r = self.check("p :: efficient computation of the large")
        self.assertIn("large", r.ocr[0][4])
        self.assertNotIn("matrix", r.ocr[0][4])

    def test_cita_que_empieza_en_pagina_digital_y_sigue_en_ocr(self):
        self.source(ocr_pages={"3": info([[0, "on", "an"]])})
        r = self.check("p :: The sentence continues on the next page")
        self.assertEqual((r.verified, len(r.ocr)), (0, 1))
        self.assertIn("on", r.ocr[0][4])

    def test_frase_repetida_en_digital_y_ocr_es_ocr(self):
        self.source(pages=(P1, P1), ocr_pages={"2": info()})
        r = self.check("p :: coherency matrix is hermitian")
        self.assertEqual((r.verified, len(r.ocr)), (0, 1))

    def test_falta_el_registro(self):
        md = self.source(ocr_pages={"2": info()})
        sp.record_path(md).unlink()
        r = self.check("p :: coherency matrix is hermitian")
        self.assertEqual((r.verified, len(r.errors)), (0, 1))

    def test_texto_editado_despues_del_ocr(self):
        md = self.source(ocr_pages={"2": info()})
        md.write_text(md.read_text(encoding="utf-8").replace(" not ", " "), encoding="utf-8")
        r = self.check("p :: This approach is feasible")
        self.assertEqual((r.verified, len(r.errors)), (0, 1))

    def test_marca_borrada(self):
        md = self.source(ocr_pages={"2": info()})
        md.write_text(sp.strip_mark(md.read_text(encoding="utf-8")), encoding="utf-8")
        self.assertEqual(len(self.check("p :: coherency matrix is hermitian").errors), 1)

    def test_saltos_de_linea_de_windows(self):
        md = self.source(ocr_pages={"2": info()})
        md.write_bytes(md.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.check("p :: This approach is not feasible").errors, [])


class Ingesta(Base):
    """Paginas: texto digital, escaneo sin texto, escaneo con OCR ajeno."""

    def convert(self, texts, scanned, ocr_error=None, markitdown=None, force=False):
        pdf = self.dir / "paper.pdf"
        pdf.write_bytes(b"%PDF-falso")
        self.asked = []

        def fake_ocr(path, pages, languages="eng", progress=None):
            self.asked = list(pages)
            if ocr_error:
                raise ocr.OcrError(ocr_error)
            return "tesseract 5", [ocr.Page(n, "texto ocr de la pagina %d" % n, 91.0, 2, 1.0,
                                            [[1, "ocr", "ocn"]], []) for n in pages]

        with mock.patch.object(ingest, "pdftotext_extract", return_value=sp.join_pages(texts)), \
                mock.patch.object(ingest, "markitdown_extract", return_value=markitdown), \
                mock.patch.object(ingest, "scanned_pages", return_value=set(scanned)), \
                mock.patch.object(ingest.ocr_pages, "read_pdf", fake_ocr), \
                contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(out):
            code = ingest.cmd_convert(pdf, self.dir, force)
        self.out = out.getvalue()
        return code, self.dir / "paper.md"

    def test_digital_no_usa_ocr(self):
        code, md = self.convert([P1, P2], [])
        self.assertEqual((code, self.asked), (0, []))
        self.assertFalse(sp.has_mark(sp.read_source(md)))
        self.assertEqual(len(sp.split_pages(sp.read_source(md))), 2)

    def test_escaneo_completo(self):
        code, md = self.convert(["sello", ""], [1, 2])
        text = sp.read_source(md)
        record, problem = sp.load_record(md, text)
        self.assertEqual((code, problem, sorted(record["pages"])), (0, None, ["1", "2"]))
        self.assertIn("texto ocr de la pagina 1", text)

    def test_mixto_solo_lee_las_escaneadas(self):
        _, md = self.convert([P1, "capa vieja mal leida"], [2])
        pages = sp.split_pages(sp.read_source(md))
        self.assertEqual(self.asked, [2])
        self.assertEqual(pages[0].strip(), P1)
        self.assertIn("texto ocr", pages[1])

    def test_escaneo_sin_tesseract_no_deja_archivo(self):
        code, md = self.convert(["", ""], [1, 2], ocr_error="falta Tesseract")
        self.assertNotEqual(code, 0)
        self.assertFalse(md.exists())
        self.assertIn("Tesseract", self.out)

    def test_libro_digital_con_tapa_escaneada_se_convierte_sin_tesseract(self):
        code, md = self.convert([""] + [P1 * 3] * 9, [1], ocr_error="falta Tesseract")
        record, problem = sp.load_record(md, sp.read_source(md))
        self.assertEqual((code, problem, list(record["pages"])), (0, None, ["1"]))
        self.assertIn("no se pudo leer", record["pages"]["1"]["reasons"][0])
        self.assertIn("ATENCION", self.out)

    def test_capa_previa_sin_tesseract_queda_marcada(self):
        code, md = self.convert([P1 * 3, P2 * 3], [1, 2], ocr_error="falta Tesseract")
        record, _ = sp.load_record(md, sp.read_source(md))
        self.assertEqual(code, 0)
        self.assertEqual(record["pages"]["1"]["source"], "capa-previa")
        self.assertTrue(record["pages"]["1"]["reasons"])

    def test_prefiere_el_texto_con_paginas(self):
        _, md = self.convert([P1, P2], [], markitdown=P1 + "\n" + P2 + "\nextra")
        self.assertIsNotNone(sp.split_pages(sp.read_source(md)))

    def test_no_pisa_sin_force(self):
        self.convert([P1], [])
        before = (self.dir / "paper.md").read_bytes()
        self.convert([P2], [])
        self.assertEqual(before, (self.dir / "paper.md").read_bytes())

    def test_reconvertir_a_digital_borra_el_registro_viejo(self):
        self.convert(["", ""], [1, 2])
        _, md = self.convert([P1, P2], [], force=True)
        self.assertEqual(sp.load_record(md, sp.read_source(md)), (None, None))

    def audit(self, scanned):
        with mock.patch.object(ingest, "pdftotext_extract", return_value=sp.join_pages(["x " * 400] * 2)), \
                mock.patch.object(ingest, "page_count", return_value=2), \
                mock.patch.object(ingest, "scanned_pages", return_value=set(scanned)):
            return ingest.audit(self.dir / "paper.md", self.dir)

    def test_auditoria(self):
        _, md = self.convert(["", ""], [1, 2])
        self.assertEqual(self.audit([1, 2])[0], "OCR")
        sp.record_path(md).unlink()
        self.assertEqual(self.audit([1, 2])[0], "ROTO")

    def test_auditoria_avisa_si_no_puede_buscar_escaneos(self):
        (self.dir / "paper.pdf").write_bytes(b"x")
        (self.dir / "paper.md").write_text(sp.join_pages(["x " * 1500] * 2), encoding="utf-8")
        with mock.patch.object(ingest, "pdftotext_extract", return_value=sp.join_pages(["x " * 400] * 2)), \
                mock.patch.object(ingest, "page_count", return_value=2), \
                mock.patch.object(ingest, "scanned_pages", return_value=None):
            self.assertIn("no se pudo comprobar", ingest.audit(self.dir / "paper.md", self.dir)[1])

    def test_auditoria_pdf_cambiado(self):
        self.convert(["", ""], [1, 2])
        (self.dir / "paper.pdf").write_bytes(b"otro")
        self.assertEqual(self.audit([1, 2])[0], "ROTO")

    def test_auditoria_detecta_ocr_ajeno(self):
        (self.dir / "paper.pdf").write_bytes(b"x")
        (self.dir / "paper.md").write_text(sp.join_pages(["x " * 1500] * 2), encoding="utf-8")
        self.assertEqual(self.audit([1, 2])[0], "OCR-PDF")
        self.assertEqual(self.audit([])[0], "OK")


class ImagenesDePagina(unittest.TestCase):
    INFO = "Pages:          3\nPage    1 size: 612 x 792 pts (letter)\nPage    2 size: 612 x 792 pts\nPage    3 size: 612 x 792 pts\n"
    HEAD = "page   num  type   width height color comp bpc  enc interp  object ID x-ppi y-ppi size ratio\n----\n"

    def test_cobertura(self):
        rows = ("   1     0 image    2550  3300  gray    1   1  ccitt  no        10  0   300   300 90K 1%\n"
                "   2     1 image    1000  1000  rgb     3   8  jpeg   no        11  0   300   300 90K 1%\n"
                "   3     2 image    2550  1650  gray    1   1  ccitt  no        12  0   300   300 90K 1%\n"
                "   3     3 image    2550  1650  gray    1   1  ccitt  no        13  0   300   300 90K 1%\n"
                "   2     4 smask    2550  3300  gray    1   1  ccitt  no        10  0   300   300 90K 1%\n")
        # 1: una imagen de pagina entera. 3: dos bandas que la cubren juntas.
        self.assertEqual(ingest.full_image_pages(self.HEAD + rows, self.INFO), ({1}, {3}))

    def test_resolucion_absurda_no_es_un_escaneo(self):
        rows = "   1     0 image    2550  3300  gray    1   1  ccitt  no        10  0     5     5 90K 1%\n"
        self.assertEqual(ingest.full_image_pages(self.HEAD + rows, self.INFO), (set(), {1}))

    def test_muchas_figuras_con_texto_digital_no_son_un_escaneo(self):
        done = mock.Mock(returncode=0, stdout=b"")
        with mock.patch.object(ingest, "page_count", return_value=2), \
                mock.patch.object(ingest.shutil, "which", return_value="x"), \
                mock.patch.object(ingest.subprocess, "run", return_value=done), \
                mock.patch.object(ingest, "full_image_pages", return_value=(set(), {1, 2})), \
                mock.patch.object(ingest, "pdftotext_extract",
                                  return_value=sp.join_pages(["palabra " * 150, "sello"])):
            self.assertEqual(ingest.scanned_pages("x.pdf"), {2})


class Lector(Base):
    def run_it(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            return read_pages.main([str(a) for a in args]), out.getvalue()

    def test_rango_y_aviso(self):
        md = self.source(ocr_pages={"2": info(reasons=["orden de lectura en duda"])})
        code, out = self.run_it(md, "2-3")
        self.assertEqual(code, 0)
        self.assertNotIn(P1, out)
        self.assertIn("pagina 2 del PDF | OCR", out)
        self.assertIn(P3, out)

    def test_rangos_invalidos(self):
        md = self.source()
        for value in ("0-1", "3-2", "x", "2-9"):
            self.assertEqual(self.run_it(md, value)[0], 2, value)


if __name__ == "__main__":
    unittest.main()
