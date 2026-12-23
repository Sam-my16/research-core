"""El control de FROZEN tiene que frenar todo cambio, se llame como se llame."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_frozen.py"


class CheckFrozenTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git("init", "-q")
        for name in ("corrida/datos.txt", "corrida/gráfico.txt",
                     "corrida_é/datos.txt", "libre/gráfico.txt"):
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("contenido original\n", encoding="utf-8")
        (self.root / "corrida" / "FROZEN").touch()
        (self.root / "corrida_é" / "FROZEN").touch()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "inicio")

    def git(self, *args):
        subprocess.run(
            ["git", "-c", "user.name=x", "-c", "user.email=x@example.com",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=", *args],
            cwd=self.root, check=True, capture_output=True)

    def check(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *args],
                              cwd=self.root, capture_output=True).returncode

    def test_blocks_changes_with_any_name(self):
        for name in ("corrida/datos.txt", "corrida/gráfico.txt", "corrida_é/datos.txt"):
            with self.subTest(name):
                (self.root / name).write_text("otro\n", encoding="utf-8")
                self.assertEqual(self.check("--worktree"), 1)
                self.git("add", "-A")
                self.assertEqual(self.check(), 1)
                self.git("reset", "-q", "--hard")

    def test_blocks_moving_or_deleting(self):
        self.git("mv", "corrida/datos.txt", "afuera.txt")
        self.assertEqual(self.check(), 1)
        self.git("reset", "-q", "--hard")
        self.git("rm", "-q", "corrida/gráfico.txt")
        self.assertEqual(self.check(), 1)

    def test_allows_the_rest(self):
        (self.root / "libre" / "gráfico.txt").write_text("otro\n", encoding="utf-8")
        (self.root / "libre" / "FROZEN").touch()
        self.git("add", "libre/FROZEN")
        self.assertEqual(self.check(), 0)      # congelar esta permitido


if __name__ == "__main__":
    unittest.main()
