"""Mede a cobertura V8 da extração de página executada por ChromeDriver."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from driver import Browser
from webview2 import PageItems


def script_coverage(browser, source, name):
    result = []
    for match in browser.cdp("Profiler.takePreciseCoverage")["result"]:
        if match["url"] != name:
            continue
        wrapper = browser.cdp("Debugger.getScriptSource", scriptId=match["scriptId"])["scriptSource"]
        start = wrapper.index(source)
        end = start + len(source)
        functions = []
        for function in match["functions"]:
            ranges = [
                {"count": entry["count"], "startOffset": max(entry["startOffset"], start) - start,
                 "endOffset": min(entry["endOffset"], end) - start}
                for entry in function["ranges"] if entry["startOffset"] < end and entry["endOffset"] > start
            ]
            if ranges:
                functions.append({**function, "ranges": ranges})
        result.append(functions)
    return result


def profile(filename):
    fixture = ROOT / "testes" / "paginas" / filename
    with Browser() as browser:
        def cdp(command, **params):
            return browser.command("POST", "/goog/cdp/execute", {"cmd": command, "params": params})
        browser.navigate(fixture.as_uri())
        cdp("Debugger.enable")
        cdp("Profiler.enable")
        cdp("Profiler.startPreciseCoverage", callCount=True, detailed=True)
        source = browser.script
        snapshot = browser.execute(source + "\n//# sourceURL=webvox-reader.js")
        if filename == "semantica.html":
            verify_semantics(snapshot)
        if filename == "login.html":
            assert [i["htmlId"] for i in snapshot["items"] if i.get("loginButton")] == ["entrar"]
            browser.execute("""
                document.body.innerHTML = '<div role="form"><input autocomplete="username webauthn">'
                    + '<input type="button" value="Sign in"><button type="button">Acessar</button>'
                    + '<button type="button">Mostrar senha</button></div><div role="button">Entrar</div>'
                    + '<form><input type="password"><button>Entrar</button><input type="submit" value="Log in">'
                    + '<button type="reset">Entrar</button></form>';
            """)
            changed = browser.execute(source + "\n//# sourceURL=webvox-reader.js")
            assert [i["text"] for i in changed["items"] if i.get("loginButton")] == [
                "Sign in", "Acessar", "Entrar", "Log in"]
        if filename == "confirmacao.html":
            assert snapshot["formAlerts"] == ["Aviso anterior"]
            browser.execute("""
                document.querySelector('#etapa').hidden = false;
                document.querySelector('#aviso').innerHTML =
                    '<span aria-hidden="true">Oculto</span>Confirme o acesso.<input value="fora">';
                document.querySelector('#resultado').textContent = 'Segundo aviso';
                document.body.insertAdjacentHTML('beforeend', '<span role="alert" aria-live="off">Silencioso</span>');
            """)
            changed = browser.execute(source + "\n//# sourceURL=webvox-reader.js")
            assert changed["formAlerts"] == ["Aviso anterior", "Confirme o acesso.", "Segundo aviso"]
            assert "{{anterior}}" not in str(changed)
            assert [i["text"] for i in changed["items"] if i.get("loginButton")] == ["Entrar", "Continuar"]
            assert [i["text"] for i in changed["items"] if i.get("oneTimeCode")] == ["Código de verificação"]
        if filename == "editores.html":
            fields = [i for i in snapshot["items"] if i["kind"] == "edit"]
            assert [i["text"] for i in fields] == ["Mensagem", "Notas", "Rascunho"]
            assert fields[0]["value"] == "" and fields[1]["value"] == "Uma\n\nOutra"
            assert not fields[2]["inlineSearch"] and "Oculto auxiliar" not in str(snapshot)
        if filename == "sem-titulo.html":
            assert snapshot["items"][0]["text"] == "Início da página"
            verify_partial_updates(browser, source + "\n//# sourceURL=webvox-reader.js")
        if filename == "quadros.html":
            assert [item["kind"] for item in snapshot["items"]] == ["title", "frameset", "frame", "frame", "end"]
        scripts = script_coverage(browser, source, "webvox-reader.js")
        assert scripts
        print(f"Chrome V8: {filename} com {len(snapshot['items'])} itens e {len(scripts[0])} funções.", flush=True)
        return scripts


def verify_partial_updates(browser, script):
    browser.execute("""
        document.body.innerHTML = Array.from({length: 300}, (_, i) =>
            '<p><a href="/x' + i + '">Notícia ' + i + '</a></p>').join('');
    """)
    cache = PageItems()
    page = browser.execute(script, None, True)
    assert cache.merge(page, None)
    for change, count in (
        ("document.links[140].textContent = 'Novo título'", 1),
        ("document.links[30].parentNode.before(document.links[40].parentNode.cloneNode(true))", 1),
        ("document.links[20].parentNode.remove()", 0),
        ("document.links[60].accessKey = 'j'", 0),
        ("document.links[1].textContent='A'; document.links[280].textContent='B'", 2),
        ("document.links[280].parentNode.before(document.links[1].parentNode)", 0),
    ):
        before = cache.version
        browser.execute(change)
        delta = browser.execute(script, before, True)
        assert delta["baseVersion"] == before
        assert sum(isinstance(row, dict) for row in delta["items"]) == count
        assert cache.merge(delta, before)
        fresh = browser.execute(script, None, True)
        assert {k: v for k, v in delta.items() if k != "version"} == {k: v for k, v in fresh.items() if k != "version"}
        assert cache.merge(fresh, None)
    assert "baseVersion" not in browser.execute(script, "versão antiga", True)
    assert "baseVersion" not in browser.execute(script)


def verify_semantics(snapshot):
    items = snapshot["items"]
    assert {key: items[index]["text"] for key, index in snapshot["accessKeys"].items()} == {
        "a": "Elo com imagem", "h": "Elo com imagem", "m": "Elo do mapa",
    }
    text = " ".join(entry["text"] for entry in items)
    for expected in ["Elo com imagem", "Exceção visível", "Resumo fechado", "Conteúdo expandido",
                     "Quadro de exemplo", "Código secreto", "Texto de slot", "Texto alternativo do slot"]:
        assert expected in text, expected
    assert "Oculto" not in text
    assert "NUNCA_NA_LEITURA" not in str(snapshot)
    assert any(entry["kind"] == "frame" and entry["text"] == "Quadro de exemplo" for entry in items)
    assert any(entry["kind"] == "link" and entry["text"] == "Elo ARIA no título" for entry in items)
    assert any(entry["kind"] == "link" and entry["text"] == "Elo do mapa" and
               "AREA HREF" in entry["tags"] for entry in items)
    assert any(entry["kind"] == "image" and entry["text"] == "Fotografia" for entry in items)
    assert any(entry["kind"] == "edit" and entry.get("readOnly") for entry in items)
    assert any(entry["kind"] == "toggle" and entry.get("checked") for entry in items)
    assert any(entry["kind"] == "select" and entry.get("multiple") for entry in items)
    quick = {key: [items[index]["text"] for index in positions] for key, positions in snapshot["quickPositions"].items()}
    assert quick["heading1"] == ["Título principal"]
    assert len(quick["heading2"]) == 2
    assert quick["heading4"] == ["Título com papel ARIA"]
    assert quick["heading6"] == ["Título profundo"]
    assert quick["landmark"] == ["Título principal", "Índice do ensaio"]
    assert quick["checkbox"] == ["Aceitar aviso"]
    assert quick["embedded"] == ["Vídeo incorporado"]
    assert quick["annotation"] == ["Anotação incluída"]
    assert quick["spelling"] == ["Erro marcado"]
    assert "Fim do conteúdo" in quick["paragraph"]


def profile_media():
    source = (ROOT / "midia.js").read_text(encoding="utf-8")
    script = source + "\n//# sourceURL=webvox-media.js"
    with Browser() as browser:
        address = (ROOT / "testes" / "paginas" / "inicio.html").as_uri()
        browser.navigate(address)
        browser.cdp("Debugger.enable")
        browser.cdp("Profiler.enable")
        browser.cdp("Profiler.startPreciseCoverage", callCount=True, detailed=True)
        document, address = browser.execute("return [String(performance.timeOrigin), location.href];")
        args = (script, document, address)
        assert browser.execute(script, "", address, "toggle", 0)["status"] == "stale"
        assert browser.execute(*args, "toggle", 0)["status"] == "missing"
        browser.execute("""
            const player = {
                paused: true, ended: false, currentSrc: "fixture", currentTime: 14, volume: .5, muted: false, autoplay: false,
                matches(selector) { return selector === "video"; },
                seekable: {length: 3, start: i => [0, 20, 45][i], end: i => [5, 25, 45][i]},
                play() { this.paused = false; return Promise.resolve(); },
                pause() { this.paused = true; },
            };
            window.mediaFixture = player;
            document.querySelectorAll = () => [player];
        """)
        assert browser.execute(*args, "autoplay", 0)["status"] == "autoplay_enabled"
        assert browser.execute(*args, "autoplay", 0)["status"] == "autoplay_disabled"
        browser.execute("""
            const toggle = document.createElement("button");
            toggle.className = "ytp-autonav-toggle-button";
            toggle.setAttribute("aria-checked", "true");
            toggle.onclick = () => toggle.setAttribute("aria-checked", "false");
            document.body.append(toggle);
        """)
        assert browser.execute(*args, "autoplay", 0)["status"] == "autoplay_disabled"
        assert browser.execute(*args, "autoplay", 0)["status"] == "autoplay_unavailable"
        assert browser.media_action(*args, "toggle", 0)["status"] == "playing"
        assert browser.execute("return document.body.hasAttribute('tabindex');") is False
        assert browser.media_action(*args, "toggle", 0)["status"] == "paused"
        browser.execute("document.body.setAttribute('tabindex', '0');")
        assert browser.media_action(*args, "toggle", 0)["status"] == "playing"
        assert browser.execute("return document.body.getAttribute('tabindex');") == "0"
        assert browser.execute(*args, "toggle", 0)["status"] == "paused"
        assert browser.execute(*args, "seek", 10)["position"] == 24
        assert browser.execute(*args, "seek", -10)["position"] == 20
        browser.execute("window.mediaFixture.seekable.length = 0;")
        assert browser.execute(*args, "seek", -10)["status"] == "seek_unavailable"
        assert browser.execute(*args, "volume", 60)["volume"] == 100
        assert browser.execute(*args, "mute", 0)["muted"] is True
        browser.execute("window.mediaFixture.play = () => Promise.reject(new Error('Teste'));")
        assert browser.execute(*args, "toggle", 0)["status"] == "play_error"
        browser.execute("window.mediaFixture.play = () => new Promise(() => {});")
        assert browser.execute(*args, "toggle", 0)["status"] == "buffering"
        return script_coverage(browser, source, "webvox-media.js")


def main():
    fixtures = ("inicio.html", "dinamica.html", "semantica.html", "editores.html", "sem-titulo.html", "quadros.html",
                "login.html", "confirmacao.html")
    with ThreadPoolExecutor(max_workers=len(fixtures)) as executor:
        functions = [script for scripts in executor.map(profile, fixtures) for script in scripts]
    path = ROOT / "pesquisa" / "cobertura-v8.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(functions), encoding="utf-8")
    path.with_name("cobertura-midia-v8.json").write_text(json.dumps(profile_media()), encoding="utf-8")


if __name__ == "__main__":
    main()
