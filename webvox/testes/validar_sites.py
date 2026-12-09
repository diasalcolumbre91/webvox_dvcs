"""Exercita sites públicos na janela do executável Windows com WebView2 ou ChromeDriver."""

import argparse
from functools import partial
from contextlib import nullcontext
from pathlib import Path
from statistics import mean, quantiles
from tempfile import TemporaryDirectory
from time import sleep, monotonic
from urllib.parse import urlsplit

from desktop_gui import DesktopProcess, direct_children, isolated_desktop
from validar_executavel import install
from validar_teclado import ROOT, Trace
from windows_gui import go_to_page_start, press, press_timed, type_text, wait_for, windows


SITES = {
    "https://noticias.uol.com.br/": "Notícias",
    "https://www.gov.br/pt-br": "GOV.BR",
    "https://www.camara.leg.br/": "Portal da Câmara dos Deputados",
}


def inspect_site(desktop, executable, address, title, directory, exercise=None, webview2=False, installed=False):
    host = urlsplit(address).hostname
    edition = "-instalado" if installed else ""
    if exercise is test_youtube_link:
        engine = "webview2" if webview2 else "chrome"
        log_name = f"youtube-{engine}{edition}.jsonl"
    elif exercise in (test_web_video, test_web_checkbox):
        scenario = "video" if exercise is test_web_video else "checkbox"
        log_name = f"w3schools-{scenario}{edition}.jsonl"
    elif webview2 and host == "www.google.com":
        scenario = "-menu" if exercise is test_google_from_address_prompt else ""
        if exercise is test_web_buttons:
            scenario = "-atalhos"
        log_name = f"google-webview2{scenario}{edition}.jsonl"
    else:
        engine = "-webview2" if webview2 else ""
        log_name = f"site-{host}{engine}{edition}.jsonl"
    log = ROOT / "pesquisa" / log_name
    log.unlink(missing_ok=True)
    command = [executable, "--dados", directory, "--registro", log, "--perfil-sonoro", "normal", "--sem-importar-dosvox"]
    if not webview2:
        command.append("--ocultar-chrome" if exercise is test_youtube_link else "--chrome-padrao")
    command.append(address)
    child = DesktopProcess(desktop, command, directory)
    try:
        def find_window():
            return next((h for pid in direct_children(child.pid) for h, _, name in windows(pid)
                         if name.casefold() == "dvwincrt"), None)

        hwnd = wait_for(find_window, timeout=25)
        trace = Trace(log)

        def result():
            for event in trace.events():
                if event["type"] == "snapshot" and event.get("count", 0) >= 10 and title.casefold() in event["selected"].casefold():
                    return event["selected"], f"{event['selected']} ({event['count']} itens)"
                if event["type"] == "message" and ("erro http" in event["text"].casefold() or
                                                    event["text"].startswith("Navegador:")):
                    return None, event["text"]

        selected, summary = wait_for(result, timeout=25)
        exercised = None
        if selected is not None:
            trace.expect(type="reading", text=selected)
            if exercise:
                exercised = exercise(hwnd, trace, selected)
            else:
                trace.expect(type="reading")
        type_text(hwnd, "q")
        assert child.wait(15) == 0
        print(f"{host or 'Arquivo local'}: {summary}", flush=True)
        return selected is not None and exercised is not False
    finally:
        child.close()


def start_of_page(hwnd, trace, title):
    go_to_page_start(hwnd)
    trace.expect(type="key", key="0084")
    trace.expect(type="reading", text=title)


def test_youtube_link(hwnd, trace, title):
    start_of_page(hwnd, trace, title)
    press(hwnd, 0x27)
    trace.expect(type="reading", text="Abrir vídeo no YouTube")
    press(hwnd, 0x0D)
    loaded = trace.expect(type="reading", kind="title", text=lambda value: "youtube" in value.casefold())
    print(f"Enter abriu {loaded['text']}.", flush=True)
    if "me at the zoo" not in loaded["text"].casefold():
        return False
    type_text(hwnd, "k")
    statuses = ("Reproduzindo.", "Reprodução pausada.", "O navegador não conseguiu iniciar a reprodução.",
                "Aguardando o carregamento do áudio ou vídeo.", "Não encontrei um player de áudio ou vídeo nesta página.")
    result = trace.expect(type="message", text=statuses)["text"]
    print(f"K. {result}", flush=True)
    if result == "Reproduzindo.":
        type_text(hwnd, "k")
        trace.expect(type="message", text="Reprodução pausada.")
    if result in ("Reproduzindo.", "Reprodução pausada."):
        type_text(hwnd, ".")
        trace.expect(type="message", text=lambda value: value.startswith("Posição "))
        type_text(hwnd, "j")
        trace.expect(type="message", text=lambda value: value.startswith("Posição "))
        type_text(hwnd, "-")
        trace.expect(type="message", text=lambda value: value.startswith("Volume "))
        type_text(hwnd, "+")
        trace.expect(type="message", text=lambda value: value.startswith("Volume "))
        type_text(hwnd, "u")
        muted = trace.expect(type="message", text=("Som desligado.", "Som ligado."))["text"]
        type_text(hwnd, "u")
        trace.expect(type="message", text="Som ligado." if muted == "Som desligado." else "Som desligado.")
        print("Os saltos, o volume e o mudo responderam no vídeo.", flush=True)
        type_text(hwnd, "z")
        changed = trace.expect(type="message", text=lambda value: value.startswith(("Reprodução automática", "O player não informou")))["text"]
        if changed.endswith("ligada."):
            type_text(hwnd, "z")
            expected = "Reprodução automática ligada." if changed.endswith("desligada.") else "Reprodução automática desligada."
            trace.expect(type="message", text=expected)
        else:
            print(changed, flush=True)
            return False
    type_text(hwnd, "v")
    trace.expect(type="reading", text="Abrir vídeo no YouTube")
    return result in ("Reproduzindo.", "Reprodução pausada.")


def test_web_headings(hwnd, trace, title):
    start_of_page(hwnd, trace, title)
    first = read_at(hwnd, trace, "2")
    next_heading = read_at(hwnd, trace, "2")
    assert first["item"] != next_heading["item"]
    assert read_at(hwnd, trace, "@")["item"] == first["item"]
    assert read_at(hwnd, trace, "h")["item"] != first["item"]
    assert read_at(hwnd, trace, "H")["item"] == first["item"]
    print(f"2 e Shift+2 percorreram {first['text']} e {next_heading['text']}. H e Shift+H preservaram a ordem.", flush=True)


def read_at(hwnd, trace, key):
    type_text(hwnd, key)
    trace.expect(type="key", key=key.encode().hex())
    return trace.expect(type="reading")


def test_web_buttons(hwnd, trace, title):
    start_of_page(hwnd, trace, title)
    first_button = read_at(hwnd, trace, "b")
    next_button = read_at(hwnd, trace, "b")
    assert first_button["kind"] == next_button["kind"] == "button" and next_button["item"] != first_button["item"]
    assert read_at(hwnd, trace, "B")["item"] == first_button["item"]
    trace.expect(type="message", text=f"Botão {first_button['text'].rstrip('.')}.")
    print(f"B e Shift+B percorreram {first_button['text']} e {next_button['text']}.", flush=True)


def test_web_video(hwnd, trace, title):
    start_of_page(hwnd, trace, title)
    player = read_at(hwnd, trace, "o")
    assert player["kind"] == "media"
    for key, first, second in (("z", "Reprodução automática ligada.", "Reprodução automática desligada."),
                               ("k", "Reproduzindo.", "Reprodução pausada.")):
        type_text(hwnd, key)
        status = trace.expect(type="message", text=(first, second))["text"]
        type_text(hwnd, key)
        trace.expect(type="message", text=second if status == first else first)
    for key in ("-", "+"):
        type_text(hwnd, key)
        trace.expect(type="message", text=lambda value: value.startswith("Volume "))
    print("O, Z, K e os dois ajustes de volume responderam no vídeo HTML público.", flush=True)


def test_web_checkbox(hwnd, trace, title):
    start_of_page(hwnd, trace, title)
    checkbox = read_at(hwnd, trace, "x")
    assert checkbox["kind"] == "toggle"
    trace.expect(type="audio", event="checkbox", file="som/Webvox/Wbchkbox.wav")
    for key, event in (("s", "on"), ("n", "off")):
        assert read_at(hwnd, trace, key)["item"] == checkbox["item"]
        trace.expect(type="audio", event=event)
    print(f"X encontrou {checkbox['text']}. S marcou e N desmarcou com os avisos do Dosvox.", flush=True)


def test_dynamic_uol(hwnd, trace, title):
    document = next(event["document"] for event in trace.events() if event["type"] == "snapshot")
    delays = []
    after_key = []
    delivery = []
    postings = []
    readings = {}
    expected_beeps = 0
    for key, received in ((0x28, ("0050", "0072")), (0x27, ("004d",)),
                          (0x28, ("0050", "0072")), (0x27, ("004d",))):
        start_of_page(hwnd, trace, title)
        pressed = []
        for _ in range(12):
            if pressed:
                target = pressed[-1][0] + 0.010
                while (remaining := target - monotonic()) > 0:
                    if remaining > 0.002:
                        sleep(remaining - 0.001)
            pressed.append(press_timed(hwnd, key))
        for sent, posted in pressed:
            key_event = trace.expect(type="key", key=received)
            event = trace.expect(type="reading")
            delays.append((event["time"] - sent) * 1000)
            after_key.append((event["time"] - key_event["time"]) * 1000)
            delivery.append((key_event["time"] - sent) * 1000)
            postings.append((posted - sent) * 1000)
            readings[event["time"]] = sent
            expected_beeps += event["kind"] == "link"
    events = trace.events()
    counts = [event["count"] for event in events
              if event["type"] == "snapshot" and event["document"] == document]
    deferred = sum(event["type"] == "snapshot_deferred" for event in events)
    p95 = quantiles(delays, n=100, method="inclusive")[94]
    print(f"UOL em atualização: {len(counts)} mapas, {min(counts)} a {max(counts)} itens. "
          f"{len(delays)} setas a cada 10 ms: média {mean(delays):.2f} ms, P95 {p95:.2f} ms, pico {max(delays):.2f} ms. "
          f"Pico até receber a tecla: {max(delivery):.2f} ms. Pico após recebê-la: {max(after_key):.2f} ms.", flush=True)
    slowest = delays.index(max(delays))
    print(f"Na tecla mais lenta, PostMessageW levou {postings[slowest]:.2f} ms. "
          f"Pico da chamada nas 48 teclas: {max(postings):.2f} ms.", flush=True)
    print(f"Atualizações adiadas enquanto as setas estavam em uso: {deferred}.", flush=True)
    beeps = report_uol_sound(events, readings)

    start_of_page(hwnd, trace, title)
    press(hwnd, 0x74)
    trace.expect(type="message", text="Procurar texto na representação da página.")
    type_text(hwnd, "Últimas notícias\r")
    chosen = trace.expect(type="reading", kind="link")
    assert "últimas notícias" in chosen["text"].casefold(), chosen["text"]
    sent = press(hwnd, 0x0D)
    trace.expect(type="key", key="0d")

    def destination():
        return next((event for event in trace.events() if event["time"] > sent and event["type"] == "snapshot"
                     and event["document"] != document), None)

    page = wait_for(destination, timeout=28)
    trace.expect(type="reading", text=page["selected"])
    print(f"Enter abriu {page['selected']} em {page['time'] - sent:.2f} s, com a espera da rede.", flush=True)
    type_text(hwnd, "v")
    trace.expect(type="audio", event="back", file="som/Webvox/Wbvolpag.wav")
    trace.expect(type="reading", text=chosen["text"])
    print("Voltar recuperou o elo na página inicial do UOL.", flush=True)
    assert len(counts) > 1, "O ensaio deve observar a atualização do mapa durante a navegação."
    assert min(delays) >= 0 and max(delays) <= 4 and mean(delays) <= 0.5, delays
    assert len(beeps) == expected_beeps, f"O WinMM aceitou {len(beeps)} de {expected_beeps} bipes de elo."
    assert beeps and min(beeps) >= 0 and max(beeps) <= 4 and mean(beeps) <= 0.6, beeps


def report_uol_sound(events, readings):
    attempts = {}
    beeps = {}
    sent = None
    for event in events:
        if event["type"] == "key":
            sent = None
        elif event["type"] == "reading":
            sent = readings.get(event["time"])
        elif sent is not None and event["type"] == "audio_started":
            if event.get("link_beep") or event["event"].startswith("tag:normal:"):
                sequence = event["sequence"]
                attempts[sequence] = sent
                if event.get("link_beep"):
                    beeps[sequence] = sent
                sent = None
    report_device_times("UOL, avisos de marca", accepted_device_events(events, attempts), attempts)
    return report_device_times("UOL, bipes de elo", accepted_device_events(events, beeps), beeps)


def accepted_device_events(events, attempts):
    return [event for event in events
            if event["type"] == "audio_device" and event["accepted"] and event["sequence"] in attempts]


def report_device_times(label, events, attempts):
    delays = [(event["time"] - attempts[event["sequence"]]) * 1000 for event in events]
    if not delays:
        return delays
    print(f"{label}: {len(delays)}/{len(attempts)} aceitos pelo WinMM. Média {mean(delays):.2f} ms, "
          f"pico {max(delays):.2f} ms desde o envio da tecla.", flush=True)
    for phase, field in (("Espera na fila de áudio", "queue_ms"), ("Chamada WinMM e retorno ao Python", "winmm_ms")):
        stages = [event[field] for event in events if field in event]
        if stages:
            print(f"{phase}: média {mean(stages):.2f} ms, pico {max(stages):.2f} ms.", flush=True)
    return delays


def test_google_search(hwnd, trace, title, *, webview2=False, strict_latency=False):
    start_of_page(hwnd, trace, title)
    for _ in range(18):
        press(hwnd, 0x27)
        trace.expect(type="key", key="004d")
        control = trace.expect(type="reading")
        if control["kind"] == "edit" and control["text"] == "Pesquisar":
            break
    else:
        raise AssertionError("Campo Pesquisar não apareceu na página do Google.")
    trace.expect(type="message", text="Pesquisar. Enter confirma e Escape cancela.")
    type_text(hwnd, "Dosvox UFRJ\r")
    trace.expect(type="message", text="Campo atualizado.")
    for _ in range(18):
        press(hwnd, 0x27)
        trace.expect(type="key", key="004d")
        control = trace.expect(type="reading")
        if control["kind"] == "button" and control["text"] == "Pesquisa Google":
            break
    else:
        raise AssertionError("O botão Pesquisa Google não apareceu ao percorrer o formulário.")
    sent = monotonic()
    type_text(hwnd, "s")

    def search_outcome():
        for event in trace.events():
            if event["time"] <= sent:
                continue
            if event["type"] == "message" and "O Google recebeu a pesquisa" in event["text"]:
                return "verificacao", event["text"]
            if event["type"] == "snapshot" and "dosvox ufrj" in event["selected"].casefold():
                return "resultado", event["selected"]

    outcome, message = wait_for(search_outcome, timeout=25)
    print(f"Google: {message}", flush=True)
    if outcome == "verificacao":
        if webview2:
            return False
        go_to_page_start(hwnd)
        trace.expect(type="reading", kind="title")
        press(hwnd, 0x0D)
        label = trace.expect(type="reading", kind="toggle", text=("Não sou um robô", "I'm not a robot"))["text"]
        trace.expect(type="message", text=lambda text: text.startswith("Pressione Enter para ativar a caixa de verificação."))
        type_text(hwnd, "s")
        trace.expect(type="reading", kind="toggle", text=label)
        print("O Webvox parou na caixa de verificação. A busca ficou bloqueada antes dos resultados.", flush=True)
        return False
    trace.expect(type="reading", text=message)
    if webview2:
        delays, accepted, expected = test_live_google_navigation(hwnd, trace)
        open_ufrj_result(hwnd, trace, message)
        if strict_latency:
            if len(accepted) != expected:
                print(f"O WinMM aceitou {len(accepted)} de {expected} avisos.", flush=True)
                return False
            for label, measurements in (("leitura", delays), ("WinMM", accepted)):
                if not measurements or min(measurements) < 0 or max(measurements) > 4 or mean(measurements) > 0.60:
                    print(f"Limite de latência excedido na etapa {label}.", flush=True)
                    return False
    else:
        test_search_result(hwnd, trace, message, "Projeto DOSVOX")
    return True


def test_google_from_address_prompt(hwnd, trace, _title):
    type_text(hwnd, "\x1bt")
    trace.expect(type="message", text="Endereço HTTP ou HTTPS, ou caminho absoluto de um arquivo HTML.")
    sleep(0.2)
    type_text(hwnd, "Dosvox UFRJ\r")
    result = trace.expect(type=("reading", "message"),
                          text=lambda text: "Dosvox UFRJ" in text or text.startswith("O Google recebeu a pesquisa"))
    if result["type"] == "message":
        print(result["text"], flush=True)
        return False
    open_ufrj_result(hwnd, trace, result["text"])
    return True


def test_live_google_navigation(hwnd, trace):
    press(hwnd, 0x23)
    trace.expect(type="reading", kind="end")
    start = monotonic()
    presses = []
    for index in range(24):
        target = start + 0.010 * index
        while (remaining := target - monotonic()) > 0:
            if remaining > 0.002:
                sleep(remaining - 0.001)
        presses.append(press(hwnd, 0x08))
    delays = []
    after_key = []
    link_sounds = {}
    for sent in presses:
        key = trace.expect(type="key", key="08")
        selected = trace.expect(type="reading")
        delays.append((selected["time"] - sent) * 1000)
        after_key.append((selected["time"] - key["time"]) * 1000)
        if selected["kind"] == "link":
            sound = trace.expect(type="audio_started", link_beep=True)
            link_sounds[sound["sequence"]] = sent
    accepted = accepted_device_events(trace.events(), link_sounds)
    if len(accepted) < len(link_sounds):
        sleep(0.05)
        accepted = accepted_device_events(trace.events(), link_sounds)
    print(f"Google real, {len(delays)} Backspaces: média {mean(delays):.2f} ms, pico {max(delays):.2f} ms "
          f"até ler o item. Após receber a tecla: média {mean(after_key):.2f} ms, "
          f"pico {max(after_key):.2f} ms.", flush=True)
    times = report_device_times("Google real, avisos de elo", accepted, link_sounds)
    return delays, times, len(link_sounds)


def open_ufrj_result(hwnd, trace, title):
    missing = "Texto não encontrado a partir desta posição."
    for label in ("Projeto DOSVOX", "Encontro Dosvox", "Programas acessórios ao Dosvox", "Todos os Programas - Dosvox"):
        start_of_page(hwnd, trace, title)
        press(hwnd, 0x74)
        trace.expect(type="message", text="Procurar texto na representação da página.")
        type_text(hwnd, label + "\r")
        chosen = trace.expect(type=("reading", "message"),
                              text=lambda text: label.casefold() in text.casefold() or text == missing)
        if chosen.get("kind") == "link":
            break
    else:
        press(hwnd, 0x23)
        trace.expect(type="reading", kind="end")
        for _ in range(110):
            press(hwnd, 0x08)
            trace.expect(type="key", key="08")
            chosen = trace.expect(type="reading")
            label = chosen["text"].casefold()
            if chosen["kind"] == "link" and "dosvox" in label and ("ufrj" in label or "intervox" in label):
                break
        else:
            raise AssertionError("Nenhum dos resultados Dosvox da UFRJ apareceu como elo.")
    press(hwnd, 0x25)
    trace.expect(type="key", key="004b")
    trace.expect(type="reading", item=chosen["item"], text=chosen["text"])
    trace.expect(type="message", text=chosen["text"], speak=True)
    print("Esquerda repetiu o resultado escolhido do Google na mesma posição.", flush=True)
    origin = next(event["document"] for event in reversed(trace.events()) if event["type"] == "snapshot")
    press(hwnd, 0x0D)
    trace.expect(type="key", key="0d")
    arrived = trace.expect(type="snapshot", document=lambda value: value != origin,
                           selected=lambda text: "dosvox" in text.casefold() and text != title)
    trace.expect(type="reading", text=arrived["selected"])
    press(hwnd, 0x72)
    trace.expect(type="message", text=lambda text: text.startswith(("https://intervox.nce.ufrj.br/",
                                                                  "http://intervox.nce.ufrj.br/")))
    trace.expect(type="inspect_open")
    type_text(hwnd, "\x1b")
    trace.expect(type="inspect_close", key="1b")
    type_text(hwnd, "v")
    trace.expect(type="reading", text=chosen["text"])
    print(f"O teclado abriu {arrived['selected']} na UFRJ e V voltou ao mesmo elo do Google.", flush=True)


def test_search_result(hwnd, trace, title, label):
    origin = next(event["document"] for event in reversed(trace.events()) if event["type"] == "snapshot")
    start_of_page(hwnd, trace, title)
    press(hwnd, 0x74)
    trace.expect(type="message", text="Procurar texto na representação da página.")
    type_text(hwnd, label + "\r")
    trace.expect(type="reading", kind="link", text=lambda text: label.casefold() in text.casefold())
    sent = press(hwnd, 0x0D)

    def destination():
        return next((event for event in trace.events() if event["time"] > sent and event["type"] == "snapshot"
                     and event["document"] != origin and "dosvox" in event["selected"].casefold()), None)

    result = wait_for(destination, timeout=26)
    trace.expect(type="reading", text=result["selected"])
    print(f"O teclado abriu o resultado {result['selected']}.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portatil", type=Path, default=ROOT / "dist/Webvox")
    parser.add_argument("--instalador", type=Path, help="usar uma instalação temporária deste pacote")
    parser.add_argument("--exigir-latencia-google", action="store_true",
                        help="falhar se a leitura ou o WinMM excederem 0,60 ms de média ou 4 ms de pico")
    sites = parser.add_mutually_exclusive_group()
    sites.add_argument("--uol-dinamico", action="store_true", help="medir setas e abrir um elo no UOL Notícias")
    sites.add_argument("--uol-webview2", action="store_true", help="medir setas e abrir um elo no UOL com o motor padrão")
    sites.add_argument("--google", action="store_true", help="pesquisar no formulário público do Google")
    sites.add_argument("--google-webview2", action="store_true", help="pesquisar no Google incorporado ao Webvox")
    sites.add_argument("--google-pelo-menu", action="store_true", help="pesquisar com T no modo Google")
    sites.add_argument("--buscadores", action="store_true", help="abrir resultados reais no DuckDuckGo e no Startpage")
    sites.add_argument("--youtube-webview2", action="store_true", help="abrir um elo de vídeo e testar K no WebView2")
    sites.add_argument("--youtube-chrome", action="store_true", help="abrir um elo de vídeo e testar a mídia no Chrome")
    sites.add_argument("--atalhos-web", action="store_true", help="testar H e os níveis de título na Wikipédia")
    sites.add_argument("--controles-web", action="store_true", help="testar vídeo HTML e caixa de seleção em páginas públicas")
    options = parser.parse_args()
    if options.exigir_latencia_google and not options.google_webview2:
        parser.error("--exigir-latencia-google requer --google-webview2.")
    results = []
    scenarios = [(address, title, None) for address, title in SITES.items()]
    if options.atalhos_web:
        scenarios = [("https://pt.wikipedia.org/wiki/Acessibilidade", "Acessibilidade", test_web_headings),
                     ("https://www.google.com/", "Google", test_web_buttons)]
    elif options.controles_web:
        scenarios = [("https://www.w3schools.com/html/html5_video.asp", "HTML Video", test_web_video),
                     ("https://www.w3schools.com/html/html_form_input_types.asp", "HTML Input Types", test_web_checkbox)]
    elif options.uol_dinamico or options.uol_webview2:
        scenarios = [("https://noticias.uol.com.br/", "Notícias", test_dynamic_uol)]
    elif options.google_webview2:
        scenarios = [("https://www.google.com/", "Google",
                      partial(test_google_search, webview2=True, strict_latency=options.exigir_latencia_google))]
    elif options.google_pelo_menu:
        scenarios = [("https://www.google.com/", "Google", test_google_from_address_prompt)]
    elif options.google:
        scenarios = [("https://www.google.com.br/", "Google", test_google_search)]
    elif options.buscadores:
        scenarios = [
            ("https://html.duckduckgo.com/html/?kl=br-pt&q=Dosvox+UFRJ", "DuckDuckGo",
             partial(test_search_result, label="Projeto DOSVOX - UFRJ")),
            ("https://www.startpage.com/sp/search?query=Dosvox+UFRJ", "Startpage",
             partial(test_search_result, label="Projeto DOSVOX - NCE/UFRJ")),
        ]
    with TemporaryDirectory(dir=ROOT / "pesquisa", ignore_cleanup_errors=True) as folder:
        directory = Path(folder)
        if options.youtube_webview2 or options.youtube_chrome:
            fixture = directory / "elo-de-video.html"
            fixture.write_text(
                '<title>Índice de vídeos</title><a href="https://www.youtube.com/watch?v=jNQXAC9IVRw">Abrir vídeo no YouTube</a>'
                + "".join(f"<p>Parágrafo do ensaio {i}</p>" for i in range(10)), encoding="utf-8")
            scenarios = [(fixture.as_uri(), "Índice de vídeos", test_youtube_link)]
        distribution = install(options.instalador.resolve(), directory / "instalacao") if options.instalador else (
            nullcontext(options.portatil.resolve()))
        with distribution as package:
            for address, title, exercise in scenarios:
                with isolated_desktop() as desktop:
                    webview2 = (options.uol_webview2 or options.google_webview2 or options.google_pelo_menu or options.controles_web
                                or options.youtube_webview2 or exercise is test_web_buttons)
                    results.append(inspect_site(desktop, package / "Webvox.exe", address, title, directory, exercise,
                                                webview2=webview2, installed=bool(options.instalador)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
