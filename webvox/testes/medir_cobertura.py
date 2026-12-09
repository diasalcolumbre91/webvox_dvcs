"""Executa em paralelo as suítes e aplica o mínimo de 90% de cobertura."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import subprocess
import sys


TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
REPORTS = ROOT / "pesquisa"
OMIT = "*/testes/*,*/vendor/*,*/pesquisa/*,*/dist/*"
MINIMUM = 90


def checked_run(parts, env=None, capture=False, timeout=150):
    result = subprocess.run(parts, env=env, cwd=ROOT, text=True, errors="replace",
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.STDOUT if capture else None, timeout=timeout)
    if result.returncode:
        raise RuntimeError((result.stdout or "") + f"\nFalhou com código {result.returncode}: {parts[-1]}")
    return result.stdout or ""


def run_suite(name, commands, env):
    data_file = REPORTS / f".coverage.{name}"
    data_file.unlink(missing_ok=True)
    suite_env = {**env, "COVERAGE_FILE": str(data_file)}
    timeout = 240 if name == "window" else 150
    return "\n".join(checked_run(command, suite_env, capture=True, timeout=timeout) for command in commands)


def main():
    python = [sys.executable, "-X", "utf8"]
    deps = REPORTS / "testdeps"
    if not (deps / "coverage").is_dir() or not (REPORTS / "testdeps-js" / "node_modules").is_dir():
        sys.exit("Execute testes/cobertura.ps1 -Preparar para instalar as ferramentas de teste.")
    env = {**os.environ, "PYTHONPATH": str(deps), "PYTHONUTF8": "1"}
    coverage = python + ["-m", "coverage"]
    run = coverage + ["run", "--branch", f"--source={ROOT}", f"--omit={OMIT}"]
    jobs = {
        "unit": [run + [str(TESTS / "validar_unidade.py")]],
        "webview2": [run + [str(TESTS / "validar_webview2_unidade.py")]],
        "browser": [run + [str(TESTS / "validar_browser.py")]],
        "window": [python + [str(TESTS / "validar_teclado.py"), sys.argv[1], "--cobertura"]],
        "javascript": [python + [str(TESTS / "validar_javascript.py")],
                       ["node", str(TESTS / "resumir_javascript.cjs")]],
    }
    with ThreadPoolExecutor(max_workers=len(jobs)) as executor:
        suites = {executor.submit(run_suite, name, commands, {**env, "COVERAGE_CORE": "pytrace"}
                                  if name == "window" else env): name for name, commands in jobs.items()}
        for complete in as_completed(suites):
            print(f"\n{str(suites[complete]).upper()}\n{complete.result()}", flush=True)

    env["COVERAGE_FILE"] = str(REPORTS / ".coverage.total")
    data = [str(REPORTS / f".coverage.{name}") for name in ("unit", "webview2", "browser", "window")]
    checked_run(coverage + ["combine", "--keep", *data], env)
    checked_run(coverage + ["report", "-m", f"--fail-under={MINIMUM}"], env)
    report = REPORTS / "cobertura-python.json"
    checked_run(coverage + ["json", "-o", str(report)], env)
    data = json.loads(report.read_text(encoding="utf-8"))
    totals = data["totals"]
    covered = totals["covered_lines"]
    statements = totals["num_statements"]
    rate = 100 * covered / statements
    print(f"Python, linhas: {covered}/{statements} ({rate:.2f}%).")
    below = [name for name, entry in data["files"].items()
             if entry["summary"]["covered_lines"] * 100 <= entry["summary"]["num_statements"] * MINIMUM]
    if below:
        print(f"Módulos Python com até {MINIMUM}% de linhas: {', '.join(below)}.")
    if rate <= MINIMUM or below:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
