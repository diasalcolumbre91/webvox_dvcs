"""Confere login, validação e teclado em formulários locais, sem conta externa."""

from argparse import ArgumentParser
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from dados_login import CODE, PASSWORD, PREVIOUS_CODE, USER
from validar_executavel import ROOT, browser_fixture, search_provider
from windows_gui import press, type_text, wait_for


def exercise_form(browser, address):
    browser.navigate(address)
    page = browser.snapshot()
    user, password, email = [i for i in page["items"] if i["kind"] == "edit"]
    send = next(i for i in page["items"] if i["htmlId"] == "enviar")
    browser.edit(user, "anterior@example.invalid")
    browser.edit(user, USER)
    browser.edit(password, PASSWORD)
    updated = browser.snapshot()
    assert PASSWORD not in str(updated)
    assert browser.execute("return dados.email === arguments[0] && dados.senha === arguments[1]", USER, PASSWORD)
    assert [i["htmlId"] for i in updated["items"] if i.get("loginButton")] == ["entrar"]
    assert browser.execute("return eventos.every(e => e[2]) && eventos.some(e => e[1] === 'change')")
    if browser.capabilities["browserName"] == "webview2":
        assert browser.execute("return eventos.map(e => e[1])") == ["input", "change"] * 3
    login = next(i for i in updated["items"] if i["htmlId"] == "entrar")
    assert browser.submit(login) is None
    assert browser.execute("return [envios, resultado.textContent]") == [1, "Acesso confirmado"]
    browser.edit(password, "")
    assert browser.execute("return !dados.senha && mostrar.hidden")
    browser.execute("document.querySelector('#entrar').onclick = () => acesso.requestSubmit()")
    expected = browser.execute("return acesso.elements.senha.validationMessage")
    assert expected and browser.submit(login) == expected
    browser.execute("document.querySelector('#entrar').onclick = () => nativo.reportValidity()")
    assert browser.submit(login) is None
    browser.execute("document.querySelector('#entrar').onclick = e => e.preventDefault()")
    assert browser.submit(login) is None
    assert browser.submit(send)
    assert browser.execute("return fluxo") == ["clique"]
    browser.edit(email, USER)
    assert browser.submit(send) is None
    assert browser.execute("return fluxo") == ["clique", "clique", "enviar"]
    browser.execute("document.querySelector('#enviar').onclick = e => { e.preventDefault(); fluxo.push('cancelado'); }")
    assert browser.submit(send) is None
    assert browser.execute("return fluxo") == ["clique", "clique", "enviar", "cancelado"]


def exercise_destination(browser, address):
    from transporte import BrowserError

    browser.navigate(address)
    for change in ("field.type='text'", "field.readOnly=true", "field.disabled=true",
                   "field.maxLength=1", "field.focus=() => acesso.elements.email.focus()",
                   "field.select=() => acesso.elements.email.focus()", "field.remove()"):
        password = next(i for i in browser.snapshot()["items"] if i.get("inputType") == "password")
        browser.execute("const field=acesso.elements.senha; " + change)
        try:
            browser.edit(password, PASSWORD)
        except BrowserError as error:
            assert PASSWORD not in str(error)
        else:
            raise AssertionError(change)
        assert browser.execute("return !acesso.elements.email.value && !acesso.elements.senha?.value")
        browser.reload()
    browser.execute("""
        const root = document.body.appendChild(document.createElement('div')).attachShadow({mode: 'open'});
        root.innerHTML = '<input type=password aria-label="Privado">';
    """)
    field = next(i for i in browser.snapshot()["items"] if i["text"] == "Privado")
    browser.edit(field, PASSWORD)
    assert PASSWORD not in str(browser.snapshot())
    assert browser.execute("return document.body.lastElementChild.shadowRoot.firstChild.value === arguments[0]", PASSWORD)
    browser.execute("""
        document.body.innerHTML = '<input autocomplete=one-time-code>';
        document.querySelector('input').value = arguments[0];
    """, PREVIOUS_CODE)
    page = browser.snapshot()
    code = next(i for i in page["items"] if i.get("oneTimeCode"))
    assert not code["value"] and PREVIOUS_CODE not in code["text"]
    browser.execute("document.querySelector('input').removeAttribute('autocomplete')")
    try:
        browser.edit(code, CODE)
    except BrowserError:
        assert browser.execute("return document.querySelector('input').value === arguments[0]", PREVIOUS_CODE)
    else:
        raise AssertionError("O campo perdeu a identificação de código temporário.")


def exercise_frame(browser):
    """O aplicativo e o formulário de acesso usam origens locais distintas."""
    from controles import submit_button

    with search_provider() as outer, search_provider() as login:
        parent = f"http://127.0.0.1:{outer.server_port}/indice-autenticacao"
        source = f"http://127.0.0.1:{login.server_port}/login-controlado"
        browser.navigate(parent)
        browser.execute("""
            const frame = document.createElement('iframe');
            frame.title = 'Acesso';
            frame.src = arguments[0];
            frame.onload = () => window.quadroPronto = true;
            document.body.append(frame);
        """, source)
        wait_for(lambda: browser.execute("return !!window.quadroPronto"))
        frame = next(i for i in browser.snapshot()["items"] if i["kind"] == "frame")
        browser.enter_frame(frame)
        wait_for(lambda: browser.snapshot()["title"] == "Acesso de teste")
        user, password, _ = [i for i in browser.snapshot()["items"] if i["kind"] == "edit"]
        browser.edit(user, USER)
        browser.edit(password, PASSWORD)
        page = browser.snapshot()
        assert page["url"] == source and PASSWORD not in str(page)
        button = next(i for i in page["items"] if i.get("loginButton") and submit_button(i))
        assert browser.submit(button) is None
        wait_for(lambda: browser.snapshot()["title"] == "Sessão confirmada")
        assert login.upload_methods == ["POST"] and not outer.upload_methods
        browser.focus_frames(())
        assert browser.snapshot()["url"] == parent
        print(browser.capabilities["browserName"], "Login em quadro de outra origem e retorno confirmados.", flush=True)


def keyboard(folder, data, engine, key):
    log = ROOT / f"pesquisa/login-{engine}-{key}.jsonl"
    path = "login-controlado?etapas" if key == "s" else "login-controlado"
    with browser_fixture(folder, data, log, path, webview2=engine == "webview2", profile="normal") as (hwnd, trace, server):
        def advance(shortcut):
            if key == "enter":
                type_text(hwnd, shortcut)
            else:
                press(hwnd, 0x28)

        trace.expect(type="reading", text="Acesso de teste")
        if key == "s":
            press(hwnd, 0x28)
            trace.expect(type="reading", kind="form")
        advance("e")
        trace.expect(type="edit_start")
        type_text(hwnd, USER + "\r")
        trace.expect(type="field_updated")
        trace.expect(type="reading", kind="text", text="E-mail")
        advance("e")
        trace.expect(type="reading", kind="edit", text="Senha")
        trace.expect(type="edit_start")
        type_text(hwnd, PASSWORD + "\r")
        trace.expect(type="field_updated")
        trace.expect(type="reading", kind="text", text="Senha")
        advance("b")
        trace.expect(type="reading", kind="button", text="Mostrar senha")
        type_text(hwnd, "s")
        trace.expect(type="reading", kind="button", text="Mostrar senha")
        advance("b")
        trace.expect(type="reading", kind="button", text="Entrar")
        if key == "enter":
            press(hwnd, 0x0D)
        else:
            type_text(hwnd, "s")
            trace.expect(type="reading", kind="title", text="Verificação de segurança")
            trace.expect(type="reading", kind="title", text="Confirmação de teste")
            assert server.upload_methods == ["POST"]
            press(hwnd, 0x27)
            trace.expect(type="reading", kind="edit", text="Código de teste")
            trace.expect(type="edit_start")
            type_text(hwnd, CODE + "\r")
            trace.expect(type="field_updated")
            trace.expect(type="reading", kind="button", text="Confirmar")
            press(hwnd, 0x0D)
        trace.expect(type="reading", kind="title", text="Sessão confirmada")
        assert server.upload_methods == ["POST"] * (2 if key == "s" else 1)
        assert PASSWORD not in log.read_text(encoding="utf-8")
        print(engine, key, "DVCS, um POST por etapa com os valores exatos, redirecionamento e cookie confirmados.", flush=True)


def keyboard_in_place(folder, data, engine):
    log = ROOT / f"pesquisa/login-{engine}-dinamico.jsonl"
    with browser_fixture(folder, data, log, "confirmacao-dinamica", webview2=engine == "webview2",
                         profile="normal") as (hwnd, trace, server):
        trace.expect(type="reading", text="Acesso sem recarregar")
        type_text(hwnd, "b")
        trace.expect(type="reading", kind="button", text="Entrar")
        press(hwnd, 0x0D)
        trace.expect(type="message", text=lambda text: text.startswith("O navegador pediu uma correção. "), speak=True)
        press(hwnd, 0x08)
        trace.expect(type="reading", kind="edit", text="Senha")
        trace.expect(type="edit_start")
        type_text(hwnd, PASSWORD + "\r")
        trace.expect(type="field_updated")
        trace.expect(type="reading", kind="button", text="Entrar")
        press(hwnd, 0x0D)
        trace.expect(type="message", text="Botão acionado. Aguarde a resposta da página.")
        feedback = "Aviso da página. Confira sua caixa de entrada."
        trace.expect(type="message", text=feedback, speak=True, timeout=6)
        press(hwnd, 0x25)
        trace.expect(type="reading", kind="button", text="Entrar")
        press(hwnd, 0x27)
        trace.expect(type="reading", kind="edit", text="Código de verificação")
        trace.expect(type="edit_start")
        type_text(hwnd, CODE + "\r")
        trace.expect(type="field_updated")
        trace.expect(type="reading", kind="button", text="Continuar")
        press(hwnd, 0x08)
        trace.expect(type="edit_start")
        type_text(hwnd, "\r")
        trace.expect(type="reading", kind="button", text="Continuar")
        type_text(hwnd, "s")
        trace.expect(type="message", text="Aviso da página. Código aceito.", speak=True)
        events = trace.events()
        assert sum(e.get("text") == feedback for e in events) == 1
        assert not any(e.get("text") == "Aviso da página. Aviso anterior" for e in events)
        assert not server.upload_methods
        # Os dígitos do código aleatório podem coincidir com frações de segundo do relógio.
        recorded = [value for event in events for value in event.values() if isinstance(value, str)]
        assert not any(secret in value for secret in (PASSWORD, PREVIOUS_CODE, CODE) for value in recorded)
        print(engine, "Avisos imediato e atrasado, posição de leitura e sigilo do código confirmados.", flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--portatil", type=Path, default=ROOT / "dist/Webvox")
    options = parser.parse_args()
    folder = options.portatil.resolve()
    sys.path.insert(0, str(folder / "webvox.pyz"))
    from driver import Browser
    from webview2 import WebViewBrowser

    with TemporaryDirectory(dir=ROOT / "pesquisa", ignore_cleanup_errors=True) as directory:
        data = Path(directory)
        url = (ROOT / "testes/paginas/login.html").as_uri()
        with WebViewBrowser(folder / "navegador/google/GoogleWebView.exe", data / "perfil") as browser:
            exercise_form(browser, url)
            exercise_destination(browser, url)
            exercise_frame(browser)
        print("WebView2 do portátil. Edição, limpeza, validação, cancelamento e destino da senha conferidos.", flush=True)
        with Browser() as browser:
            exercise_form(browser, url)
            exercise_frame(browser)
        for engine in ("webview2", "chrome"):
            for key in ("enter", "s"):
                case = data / f"{engine}-{key}"
                case.mkdir()
                keyboard(folder, case, engine, key)
            case = data / f"{engine}-dinamico"
            case.mkdir()
            keyboard_in_place(folder, case, engine)


if __name__ == "__main__":
    main()
