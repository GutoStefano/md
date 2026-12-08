import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import marca  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
V = "SFA1-ABCDEF123456-A1B2C3-2610210930"


class MarcaTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_pptx_do_template(self):
        from pptx import Presentation
        p = self.d / "a.pptx"
        shutil.copy(ROOT / "assets" / "PIM_Template.pptx", p)
        n, names = len(Presentation(str(p)).slides), zipfile.ZipFile(p).namelist()
        self.assertEqual(marca.stamp(p, V), V)
        prs = Presentation(str(p))
        self.assertEqual(prs.core_properties.identifier, V)
        self.assertEqual(len(prs.slides), n)
        self.assertEqual(zipfile.ZipFile(p).namelist(), names)
        self.assertEqual(marca.read(p), V)

    def test_xlsx_openpyxl_e_regravar(self):
        from openpyxl import Workbook, load_workbook
        x = self.d / "a.xlsx"
        wb = Workbook(); wb.active["B2"] = "valor"; wb.save(x)
        marca.stamp(x, V)
        marca.stamp(x, V.replace("2610210930", "2610211000"))
        w = load_workbook(x)
        self.assertEqual(w.active["B2"].value, "valor")
        self.assertEqual(w.properties.identifier, V.replace("2610210930", "2610211000"))
        self.assertEqual(zipfile.ZipFile(x).read("docProps/core.xml").decode().count("<dc:identifier"), 1)

    def test_pdf_incremental(self):
        from pypdf import PdfReader, PdfWriter
        f = self.d / "a.pdf"
        w = PdfWriter(); w.add_blank_page(300, 300); w.add_blank_page(300, 300)
        with open(f, "wb") as fh:
            w.write(fh)
        before = f.read_bytes()
        self.assertEqual(marca.stamp(f, V), V)
        after = f.read_bytes()
        self.assertTrue(after.startswith(before), "conteúdo original intacto (só acrescenta no fim)")
        self.assertEqual(len(PdfReader(str(f)).pages), 2)
        self.assertEqual(marca.read(f), V)

    def test_html(self):
        h = self.d / "a.html"
        h.write_text("<html><head><title>t</title></head><body>x</body></html>", encoding="utf-8")
        marca.stamp(h, V)
        self.assertIn('<meta name="sfa-ref" content="%s">' % V, h.read_text(encoding="utf-8"))
        self.assertIn("<body>x</body>", h.read_text(encoding="utf-8"))

    def test_nunca_quebra(self):
        self.assertIsNone(marca.stamp(self.d / "nao_existe.pptx", V))
        ruim = self.d / "ruim.xlsx"; ruim.write_bytes(b"isto nao e zip")
        self.assertIsNone(marca.stamp(ruim, V))
        self.assertEqual(ruim.read_bytes(), b"isto nao e zip")

    def test_formato_do_identificador(self):
        r = marca.ref()
        self.assertRegex(r, r"^SFA1-[0-9A-F]{12}-[0-9A-F]{6}-\d{10}$")
        self.assertEqual(marca.key_tag("sfa-abcd-efgh-jklm-npqr"), marca.key_tag("SFA-ABCD-EFGH-JKLM-NPQR"))


if __name__ == "__main__":
    unittest.main()
