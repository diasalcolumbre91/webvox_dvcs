"""Compara as atualizações de leitura com o DOM e o mapa completo no portátil x86."""

from contextlib import redirect_stdout
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import traceback


ROOT = Path(__file__).resolve().parents[1]
PORTABLE = ROOT / "dist/Webvox"
FIXTURE = """<!doctype html><meta charset="utf-8"><title>Mapa</title><div id="lista"></div>
<script>
const box = document.getElementById('lista');
function rebuild(size, step) {
    if (step % 7 === 0) box.replaceChildren();
    for (let i = 0; i < size; i++) {
        if (!document.getElementById('p' + i)) {
            box.insertAdjacentHTML('beforeend', `<p id="p${i}"><a href="#n${i}" id="n${i}">Notícia ${i}</a></p>`);
        }
    }
    for (const child of Array.from(box.children)) {
        if (Number(child.id.substring(1)) >= size) child.remove();
    }
    const selected = document.getElementById('p40');
    if (step % 3 === 0) selected.replaceWith(selected.cloneNode(true));
    box.insertBefore(document.getElementById('p40'), box.children[1 + (step * 37) % (size - 1)]);
    document.getElementById('n0').textContent = 'Primeiro ' + step;
    document.getElementById('n' + (size - 1)).textContent = 'Último ' + step;
    document.getElementById('n159').accessKey = step % 2 ? 'x' : 'p';
}
rebuild(400, 0);
</script>"""


def compare(browser, session, *, complete):
    session.refresh()
    cursor = session.cursor
    cursor.index = next(i for i, row in enumerate(cursor.page["items"]) if row.get("htmlId") == "n40")
    # O título e o fim somam dois itens. Cruze o limite de 256 nos dois sentidos.
    sizes = (250, 253, 254, 255, 256, 300, 500, 1050)
    for step in range(1, 129):
        size = sizes[(step // 4) % len(sizes)]
        version = cursor.page["version"]
        browser.execute("rebuild(...arguments)", size, step)
        if step % 13 == 0:
            # A sessão descartou a resposta, mas o navegador já mudou de versão.
            assert browser.snapshot(since=version, timeout=2)
            browser.execute("document.getElementById('n1').textContent = 'Mudou ' + arguments[0]", step)
        updated = browser.snapshot(since=version, timeout=2)
        assert updated and len(updated["items"]) == size + 2, step
        session.apply(updated, observe_navigation=True)
        assert cursor.current.get("htmlId") == "n40" and not session.history, step
        if complete:
            fresh = browser.snapshot()
            assert {**fresh, "version": updated["version"]} == updated, step
            session.apply(fresh, observe_navigation=True)
            assert cursor.current.get("htmlId") == "n40" and not session.history, step
        else:
            # A leitura do DOM não reinicializa a sequência de atualizações.
            links = browser.execute("return Array.from(document.links, a => [a.id, a.textContent])")
            assert [[item["htmlId"], item["text"]] for item in updated["items"][1:-1]] == links, step
    source = "mapa completo" if complete else "DOM sem reiniciar a sequência"
    print(f"128 atualizações coincidiram com o {source}. Nove respostas descartadas. Posição e histórico preservados.")


def exercise():
    assert sys.maxsize < 2**32
    sys.path.insert(0, str(PORTABLE / "webvox.pyz"))
    from sessao import ReadingSession
    from webview2 import WebViewBrowser

    page = Path.cwd() / "mapa.html"
    page.write_text(FIXTURE, encoding="utf-8")
    with WebViewBrowser(PORTABLE / "navegador/google/GoogleWebView.exe", Path.cwd() / "perfil") as browser:
        for complete in (True, False):
            browser.navigate(page.as_uri())
            compare(browser, ReadingSession(browser, lambda *args, **kwargs: None), complete=complete)


def run_isolated():
    from desktop_gui import DesktopProcess, isolated_desktop

    with TemporaryDirectory(dir=ROOT / "pesquisa", ignore_cleanup_errors=True) as directory, isolated_desktop() as desktop:
        log = Path(directory) / "resultado.log"
        child = DesktopProcess(desktop, [PORTABLE / "runtime/pythonw.exe", Path(__file__).resolve(), "--x86"], directory)
        try:
            code = child.wait(90)
        finally:
            child.close()
        if log.exists():
            print(log.read_text(encoding="utf-8"), end="")
        return code


if __name__ == "__main__":
    if sys.argv[1:] != ["--x86"]:
        sys.exit(run_isolated())
    with open("resultado.log", "x", encoding="utf-8") as output, redirect_stdout(output):
        try:
            exercise()
        except Exception:
            traceback.print_exc(file=output)
            sys.exit(1)
