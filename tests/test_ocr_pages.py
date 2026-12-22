"""Reglas de OCR con palabras sinteticas: no necesitan Tesseract ni PDFs."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ocr_pages as ocr  # noqa: E402

W, H = 1000, 1400


def line(text, x, y, conf=95, step=60, width=50):
    return [ocr.Word(t, x + i * step, y, width, 20, conf)
            for i, t in enumerate(text.split())]


def two_columns(rows=12, y0=200):
    out = []
    for i in range(rows):
        out += line("izq{0}a izq{0}b izq{0}c izq{0}d izq{0}e izq{0}f".format(i), 100, y0 + i * 30)
        out += line("der{0}a der{0}b der{0}c der{0}d der{0}e der{0}f".format(i), 540, y0 + i * 30)
    return out


class Columnas(unittest.TestCase):
    def test_dos_columnas(self):
        g = ocr.find_gutter(two_columns(), W)
        self.assertTrue(450 <= g <= 540, g)

    def test_una_columna(self):
        words = []
        for i in range(20):
            words += line(" ".join("w%d_%d" % (i, j) for j in range(13)), 100 + (i % 4) * 7, 200 + i * 30)
        self.assertIsNone(ocr.find_gutter(words, W))

    def test_pagina_vacia(self):
        self.assertIsNone(ocr.find_gutter([], W))
        self.assertEqual(ocr.regions([], W, H, None), [(0, 0, W, H)])

    def test_titulo_ancho_queda_antes_que_las_columnas(self):
        title = line("un titulo que cruza las dos columnas entero", 250, 100)
        words = title + two_columns()
        regs = ocr.regions(words, W, H, ocr.find_gutter(words, W))
        self.assertEqual(len(regs), 3)
        self.assertEqual((regs[0][0], regs[0][2]), (0, W))
        self.assertLess(regs[1][0], regs[2][0])
        self.assertTrue(all(ocr.region_of(w, regs) == 0 for w in title))

    def test_bloque_ancho_en_el_medio_parte_las_bandas(self):
        words = (two_columns(8, 100)
                 + line("figura 1 epigrafe ancho que cruza la pagina entera", 250, 500)
                 + two_columns(8, 600))
        regs = ocr.regions(words, W, H, ocr.find_gutter(words, W))
        self.assertEqual(len(regs), 5)

    def test_no_corta_una_palabra_que_cruza_aunque_se_lea_mal(self):
        cross = [ocr.Word("lee@ccf.nrl.navy.mil", 400, 150, 200, 20, 31)]
        words = cross + two_columns()
        regs = ocr.regions(words, W, H, ocr.find_gutter(words, W))
        self.assertEqual(regs[ocr.region_of(cross[0], regs)][2], W)

    def test_las_regiones_cubren_toda_la_pagina(self):
        words = line("un titulo que cruza las dos columnas entero", 250, 100) + two_columns()
        regs = ocr.regions(words, W, H, ocr.find_gutter(words, W))
        self.assertEqual(sum(w * h for _, _, w, h in regs), W * H)


class Acuerdo(unittest.TestCase):
    def test_lecturas_iguales(self):
        a = line("the coherency matrix is hermitian", 100, 100)
        self.assertEqual(ocr.doubtful(a, a), [])

    def test_palabra_distinta(self):
        b = line("the coherency matrix is hermitian", 100, 100)
        a = line("the coherence matrix is hermitian", 100, 100)
        self.assertEqual([i for i, _ in ocr.doubtful(b, a)], [1])

    def test_confianza_baja_aunque_coincidan(self):
        b = line("uno dos tres", 100, 100)
        b[2] = b[2]._replace(conf=20)
        self.assertEqual([i for i, _ in ocr.doubtful(b, b)], [2])

    def test_palabra_omitida_marca_a_las_vecinas(self):
        # Perder un "not" invierte el sentido: no puede pasar en silencio.
        a = line("this is not feasible at all", 100, 100)
        b = line("this is feasible at all", 100, 100)
        self.assertEqual([i for i, _ in ocr.doubtful(b, a)], [1, 2])

    def test_numero_distinto(self):
        a, b = line("accuracy of 95.8 percent", 1, 1), line("accuracy of 96.8 percent", 1, 1)
        self.assertEqual([i for i, _ in ocr.doubtful(b, a)], [2])

    def test_signo_y_decimal_no_se_ignoran(self):
        a, b = line("valor -3.5 dB", 1, 1), line("valor 3.5 dB", 1, 1)
        self.assertEqual([i for i, _ in ocr.doubtful(b, a)], [1])

    def test_letra_griega_leida_como_latina(self):
        # Las dos lecturas coinciden en "a@": coincidir no es acertar.
        b = line("the H a@ plane", 1, 1)
        self.assertEqual([i for i, _ in ocr.doubtful(b, b)], [2])


class VariantesRaras(unittest.TestCase):
    def test_detecta_lectura_equivocada_dos_veces(self):
        pages = ["gradient data and gradient images", "gradient uses gradient", "the gradient and gradiant set"]
        self.assertEqual(ocr.rare_variants(pages), {2: {3: "gradient"}})

    def test_no_marca_plurales_ni_palabras_frecuentes(self):
        pages = ["matrix " * 6 + "matrixs", "images " * 6 + "image " * 6]
        self.assertEqual(ocr.rare_variants(pages), {})

    def test_no_marca_palabras_cortas_ni_numeros(self):
        self.assertEqual(ocr.rare_variants(["that " * 8 + "than", "1024 " * 8 + "1025"]), {})


class Tsv(unittest.TestCase):
    def test_lee_palabras_y_descarta_vacias(self):
        head = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
        rows = [head, "1\t1\t0\t0\t0\t0\t0\t0\t10\t10\t-1\t",
                "5\t1\t1\t1\t1\t1\t5\t6\t30\t12\t91.5\tHola",
                "5\t1\t1\t1\t1\t2\t40\t6\t30\t12\t88\t\"cita",
                "5\t1\t1\t1\t2\t1\t5\t30\t30\t12\t0\t "]
        words = ocr.parse_tsv("\n".join(rows))
        self.assertEqual([w.text for w in words], ["Hola", '"cita'])
        self.assertEqual(words[0].conf, 91.5)

    def test_renglones(self):
        words = [ocr.Word("a", 0, 0, 5, 5, 90, (1, 1, 1)), ocr.Word("b", 9, 0, 5, 5, 90, (1, 1, 1)),
                 ocr.Word("c", 0, 9, 5, 5, 90, (1, 1, 2))]
        self.assertEqual(ocr.to_text(words), "a b\nc")


class Herramientas(unittest.TestCase):
    def test_sin_tesseract_explica_que_instalar(self):
        with mock.patch.object(ocr, "find_tool", return_value=None):
            with self.assertRaisesRegex(ocr.OcrError, "Tesseract"):
                ocr.require_tools("eng")


if __name__ == "__main__":
    unittest.main()
