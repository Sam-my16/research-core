"""Actualizar no puede borrar lo que se cambio en el proyecto."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.core = Path(temporary.name) / "core"
        self.agent = Path(temporary.name) / "proyecto" / ".agent"
        self.write(self.core, "rules/A.md", "a1\n")
        self.write(self.core, "rules/B.md", "b1\n")
        self.write(self.core, "scripts/__pycache__/x.pyc", "basura")
        patcher = patch.object(install, "CORE", self.core)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertTrue(self.copy(update=False))

    def write(self, base, name, text):
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def read(self, name):
        return (self.agent / name).read_bytes().decode("utf-8")

    def copy(self, update=True, mode="stop"):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return install.copy_content(self.agent, update, mode)

    def test_updates_untouched_files(self):
        self.assertFalse((self.agent / "scripts" / "__pycache__").exists())
        self.write(self.agent, "rules/A.md", "a1\r\n")     # solo cambio el fin de linea
        self.write(self.core, "rules/A.md", "a2\n")
        (self.core / "rules" / "B.md").unlink()
        self.assertTrue(self.copy())
        self.assertEqual(self.read("rules/A.md"), "a2\n")
        self.assertFalse((self.agent / "rules" / "B.md").exists())

    def test_keeps_project_changes(self):
        self.write(self.agent, "rules/A.md", "mia\n")
        self.write(self.agent, "scripts/propio.py", "x = 1\n")
        self.write(self.core, "rules/B.md", "b2\n")
        for _ in range(2):      # tampoco se pierden en la segunda actualizacion
            self.assertTrue(self.copy())
            self.assertEqual(self.read("rules/A.md"), "mia\n")
            self.assertEqual(self.read("scripts/propio.py"), "x = 1\n")
            self.assertEqual(self.read("rules/B.md"), "b2\n")

    def test_conflict_stops_without_touching_anything(self):
        self.write(self.agent, "rules/A.md", "mia\n")
        self.write(self.core, "rules/A.md", "a2\n")
        self.write(self.core, "rules/B.md", "b2\n")
        self.assertFalse(self.copy())
        self.assertEqual(self.read("rules/A.md"), "mia\n")
        self.assertEqual(self.read("rules/B.md"), "b1\n")

        self.assertTrue(self.copy(mode="keep"))
        self.assertEqual(self.read("rules/A.md"), "mia\n")
        self.assertEqual(self.read("rules/B.md"), "b2\n")

        self.write(self.core, "rules/A.md", "a3\n")
        self.assertTrue(self.copy(mode="replace"))
        self.assertEqual(self.read("rules/A.md"), "a3\n")

    def test_old_install_without_manifest_stops(self):
        (self.agent / install.MANIFEST).unlink()
        self.write(self.agent, "rules/A.md", "mia\n")
        self.assertFalse(self.copy())
        self.assertEqual(self.read("rules/A.md"), "mia\n")


if __name__ == "__main__":
    unittest.main()
