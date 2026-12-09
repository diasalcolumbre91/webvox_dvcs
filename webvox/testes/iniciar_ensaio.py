"""Inicia o DVCS x86 com área de transferência e correio exclusivos do ensaio."""

from contextlib import contextmanager, nullcontext
from functools import partial
from pathlib import Path
import runpy
import sys


ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def measure_coverage():
    sys.path.insert(0, str(ROOT / "pesquisa" / "testdeps"))
    import coverage
    session = coverage.Coverage(source=[str(ROOT)], branch=True, omit=[
        "*/testes/*", "*/vendor/*", "*/pesquisa/*", "*/dist/*",
    ])
    session.start()
    try:
        yield
    finally:
        session.stop()
        session.save()


def main():
    executable = ROOT / "app.py"
    measure = sys.argv[1:2] == ["--cobertura"]
    sys.argv = [str(executable), *sys.argv[2 if measure else 1:]]
    sys.path.insert(0, str(ROOT))
    with measure_coverage() if measure else nullcontext():
        import correio
        import exportacao

        folder = Path.cwd()

        def copy(text):
            (folder / "area-de-transferencia.txt").write_bytes(text.encode("utf-8"))

        mail_actions = correio.MailActions
        smtp = {"SERVIDORSMTP": "127.0.0.1", "PORTASMTP": (folder / "smtp-ensaio.txt").read_text("ascii"),
                "ENDERUSUARIO": "voz@example.test"}

        def local_mail(*args, **kwargs):
            kwargs["exclusions"] = folder / "webitens.ini"
            mail = mail_actions(*args, **kwargs)
            mail._get = lambda key: smtp.get(key, "")
            return mail

        exportacao.PageExports = partial(exportacao.PageExports, clipboard=copy)
        correio.MailActions = local_mail
        runpy.run_path(str(executable), run_name="__main__")


if __name__ == "__main__":
    main()
