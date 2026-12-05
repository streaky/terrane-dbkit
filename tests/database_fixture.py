"""Build and run the native fixture shared by the dbkit black-box suites."""
from pathlib import Path
import os
import subprocess
import sys
import unittest


PACKAGE = Path(__file__).resolve().parents[1]
ROOT = PACKAGE.parents[1]
APP = PACKAGE / "tests" / "fixtures" / "database"


def compiler_argument():
    if "--terrane" in sys.argv:
        index = sys.argv.index("--terrane")
        if index + 1 >= len(sys.argv):
            raise RuntimeError("--terrane requires a compiler path")
        path = Path(sys.argv[index + 1]).resolve()
        del sys.argv[index:index + 2]
        return path
    return Path(os.environ.get("TERRANE", ROOT / "target/release/terrane")).resolve()


COMPILER = compiler_argument()


def diagnostics(result):
    return f"exit={result.returncode}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"


class DatabaseFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not COMPILER.is_file():
            raise RuntimeError(f"Terrane compiler not found: {COMPILER}")
        built = subprocess.run([str(COMPILER), "build", str(APP)], cwd=ROOT,
                               capture_output=True, text=True, timeout=600)
        if built.returncode:
            raise RuntimeError("Terrane integration build failed\n" + diagnostics(built))
        candidates = [(ROOT / line.strip()).resolve()
                      for line in built.stdout.splitlines() if line.strip()]
        artifacts = [path for path in candidates if path.is_file()]
        if not artifacts:
            raise RuntimeError("Build did not print an existing native artifact path\n" + diagnostics(built))
        cls.executable = artifacts[-1]

    def run_app(self, *args, timeout=30):
        result = subprocess.run([str(self.executable), *map(str, args)], capture_output=True,
                                text=True, timeout=timeout)
        self.assertEqual(result.returncode, 0, diagnostics(result))
        return result.stdout.splitlines()


class ServerFixture(DatabaseFixture):
    @classmethod
    def setUpClass(cls):
        cls.dsn = os.environ.get(cls.dsn_variable)
        if not cls.dsn:
            raise RuntimeError(f"{cls.dsn_variable} is required for a dedicated disposable test database")
        super().setUpClass()

    def run_app(self, mode):
        return super().run_app(mode, self.dsn, timeout=60)
