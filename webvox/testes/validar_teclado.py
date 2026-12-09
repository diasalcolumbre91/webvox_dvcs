"""Exercita a janela DVCS real por mensagens Windows dirigidas só ao seu HWND."""

import argparse
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
from statistics import mean, quantiles
import tempfile
import time

from windows_gui import go_to_page_start, press, type_text, wait_for, windows
from desktop_gui import DesktopProcess, isolated_desktop
from ftp_fixture import FILE, ftp_server
from smtp_fixture import smtp_server


ROOT = Path(__file__).resolve().parents[1]


class Trace:
    def __init__(self, path):
        self.path = path
        self.cursor = 0

    def events(self):
        if not self.path.is_file():
            return []
        text = self.path.read_text(encoding="utf-8")
        # Ignore uma linha enquanto o processo de teste ainda a escreve.
        return [json.loads(line) for line in text.split("\n")[:-1]]

    def expect(self, *, timeout=18, **fields):
        def matches(actual, expected):
            if isinstance(expected, tuple):
                return actual in expected
            if callable(expected):
                return actual is not None and expected(actual)
            return actual == expected

        def next_match():
            for index, event in enumerate(self.events()[self.cursor:], self.cursor + 1):
                if all(matches(event.get(field), value) for field, value in fields.items()):
                    self.cursor = index
                    return event
            return None
        next_match.__name__ = repr(fields)
        return wait_for(next_match, timeout=timeout)


def check_spoken_repetition(hwnd, trace, item):
    sent = press(hwnd, 0x25)
    trace.expect(type="reading", item=item["item"], text=item["text"])
    spoken = trace.expect(type="message", text=item["text"], speak=True)
    assert not any(event["type"] == "audio_started" and event.get("event") != "liane"
                   and sent <= event["time"] <= spoken["time"] for event in trace.events())


def exercise_field_navigation(hwnd, trace, length):
    trace.expect(type="inspect_open")
    press(hwnd, 0x25)
    trace.expect(type="inspect_feedback", action="boundary", position=0)
    press(hwnd, 0x70)
    trace.expect(type="inspect_feedback", action="word", position=4)
    press(hwnd, 0x25)
    trace.expect(type="inspect_feedback", action="character", position=3)
    press(hwnd, 0x27)
    trace.expect(type="inspect_feedback", action="character", position=4)
    type_text(hwnd, "\x00t")
    trace.expect(type="inspect_feedback", action="word_move", position=5)
    type_text(hwnd, "\x00^")
    trace.expect(type="inspect_feedback", action="line", position=5)
    press(hwnd, 0x23)
    trace.expect(type="inspect_feedback", action="boundary", position=length)
    press(hwnd, 0x27)
    trace.expect(type="inspect_feedback", action="boundary", position=length)
    press(hwnd, 0x25)
    trace.expect(type="inspect_feedback", action="character", position=length - 1)
    press(hwnd, 0x24)
    trace.expect(type="inspect_feedback", action="boundary", position=0)
    type_text(hwnd, "\x1b")
    trace.expect(type="inspect_close", key="1b")


def exercise_repeat(hwnd, trace, count=10, limit=0.020, device_limit=None, preferred_mean=None):
    go_to_page_start(hwnd)
    trace.expect(type="key", key="0084")
    trace.expect(type="message", text="Página estática de teste", speak=True)
    press(hwnd, 0x26)
    started = trace.expect(type="audio_started", event="first")
    assert started["backend"] == "WinMM assíncrono"
    baseline = trace.expect(type="audio", event="first")["time"] - started["time"]
    injections = []
    start = time.monotonic()
    for index in range(count):
        target = start + index * 0.010
        while (remaining := target - time.monotonic()) > 0:
            if remaining > 0.002:
                time.sleep(remaining - 0.001)
        injections.append(press(hwnd, 0x26))
    responses = []
    sequences = {}
    for index, injected in enumerate(injections):
        if index:
            trace.expect(type="audio_interrupted", event="first")
        key = trace.expect(type="key", key=("0048", "0071"))
        trace.expect(type="speech_stop")
        started = trace.expect(type="audio_started", event="first")
        responses.append((started["time"] - injected, started["time"] - key["time"]))
        sequences[started["sequence"]] = injected
    completed = trace.expect(type="audio", event="first")
    final_duration = completed["time"] - started["time"]
    assert baseline > 0.3 and abs(final_duration - baseline) < 0.2, "O último aviso deve tocar até o fim."
    timings = [elapsed for elapsed, _ in responses]
    maximum = max(timings)
    dispatch = max(elapsed for _, elapsed in responses)
    spacing = max(b - a for a, b in zip(injections, injections[1:]))
    p95 = quantiles(timings, n=100, method="inclusive")[94]
    accepted = {event["sequence"]: event["time"] for event in trace.events()
                if event["type"] == "audio_device" and event["accepted"] and event["sequence"] in sequences}
    assert len(accepted) == count, f"WinMM aceitou {len(accepted)} de {count} WAVs."
    device_times = [accepted[sequence] - sent for sequence, sent in sequences.items()]
    print(f"{count} setas ~10 ms entre teclas (máximo {spacing * 1000:.1f} ms). "
          f"Tecla até solicitar WAV: média {mean(timings) * 1000:.2f} ms, P95 {p95 * 1000:.2f} ms, "
          f"máximo {maximum * 1000:.2f} ms. Após ler a tecla: máximo {dispatch * 1000:.2f} ms. "
          f"Último aviso: {final_duration:.3f} s (referência {baseline:.3f} s).", flush=True)
    print(f"Tecla até aceitação pelo WinMM: média {mean(device_times) * 1000:.2f} ms, "
          f"máximo {max(device_times) * 1000:.2f} ms.", flush=True)
    if limit is not None:
        assert maximum <= limit, f"Tecla até reiniciar WAV excedeu {limit * 1000:g} ms: {maximum * 1000:.2f} ms."
    if device_limit is not None:
        assert max(device_times) <= device_limit, f"Pico até o WinMM: {max(device_times) * 1000:.2f} ms."
    if preferred_mean is not None:
        assert mean(device_times) <= preferred_mean, f"Média até o WinMM: {mean(device_times) * 1000:.2f} ms."
    return timings


def exercise_mail_conversion(hwnd, trace, deliveries, *, exclusions_available):
    type_text(hwnd, "e")
    trace.expect(type="message", text="1 de 2. Original como anexo")
    type_text(hwnd, "t")
    trace.expect(type="message", text="Para quem você deseja enviar esta página?")
    type_text(hwnd, "destino@example.test\r")
    trace.expect(type="audio", event="mail_yes_no", file="som/Webvox/WBSN.wav")
    trace.expect(type="message", text="1 de 2. Manter o assunto")
    type_text(hwnd, "s")
    trace.expect(type="audio", event="mail_yes_no", file="som/Webvox/WBSN.wav")
    trace.expect(type="message", text="Confirma o remetente voz@example.test?")
    type_text(hwnd, "s")
    trace.expect(type="audio", event="mail_default_conversion", file="som/Webvox/WVCNVPDR.wav")
    trace.expect(type="message", text="1 de 2. Conversão padrão")
    type_text(hwnd, "n")
    if not exclusions_available:
        trace.expect(type="audio", event="mail_keep_default", file="som/Webvox/WBMANTPD.wav")
    trace.expect(type="message", text="Editar a mensagem em um editor de texto?")
    type_text(hwnd, "n")
    trace.expect(type="message", text=lambda text: text.startswith("Enviar para destino@example.test por 127.0.0.1"))
    assert deliveries.empty(), "O envio deve aguardar a confirmação final."
    type_text(hwnd, "s")
    trace.expect(type="message", text="Envio concluído.")
    sender, recipient, message = deliveries.get(timeout=2)
    assert (sender, recipient) == (b"<voz@example.test>", b"<destino@example.test>")
    body = BytesParser(policy=policy.default).parsebytes(message).get_content()
    assert "Primeiro parágrafo com trecho em negrito." in body
    assert "Último parágrafo estático." in body
    assert ("Segundo parágrafo de leitura." not in body) == exclusions_available


def exercise(hwnd, trace, static_page, data, ftp_address, deliveries):
    speech = trace.expect(type="speech")
    if speech["configured"] and speech["api"] == 3:
        assert speech["active"], "A voz Liane está configurada no Dosvox e precisa iniciar no DVCS."
    trace.expect(type="audio", event="menu_choice", file="som/Webvox/Wbqualop.wav")
    trace.expect(type="message", text="Menu do Webvox. T abre página, L retoma leitura, F1 ajuda, Q sai.")
    type_text(hwnd, "r")
    trace.expect(type="audio", event="no_reload_page", file="som/Webvox/Wbsempag.wav")
    trace.expect(type="message", text="Use T para abrir uma página.", speak=True)
    type_text(hwnd, "c")
    trace.expect(type="audio", event="settings_open", file="som/Webvox/WBSETCNF.wav")
    trace.expect(type="message", text="Configuração do Webvox. Use as setas. Escape conclui a edição.")
    # O DVCS monta os campos do formulário depois do aviso de abertura.
    time.sleep(0.15)
    type_text(hwnd, "\x1b")
    press(hwnd, 0x28)
    trace.expect(type="menu_open", label="Menu do Webvox")
    press(hwnd, 0x28)
    press(hwnd, 0x25)
    press(hwnd, 0x27)
    press(hwnd, 0x26)
    press(hwnd, 0x0D)
    trace.expect(type="menu_close", label="Menu do Webvox", index=0)
    trace.expect(type="message", text="Endereço HTTP ou HTTPS, ou caminho absoluto de um arquivo HTML.")
    time.sleep(0.2)
    type_text(hwnd, static_page.as_uri())
    type_text(hwnd, "\r")
    trace.expect(type="reading", text="Página estática de teste")
    trace.expect(type="reading", text="Primeiro cabeçalho")
    trace.expect(type="reading", text="Primeiro parágrafo com trecho em negrito.")
    trace.expect(type="audio_started", event="tag:normal:B", file="som/Somtags/Plon.wav")
    paragraph = "Primeiro parágrafo com trecho em negrito."
    trace.expect(type="message", text=paragraph, speak=True)
    press(hwnd, 0x25)
    trace.expect(type="reading_interrupted", text=paragraph, index=2)
    trace.expect(type="reading", text=paragraph)
    trace.expect(type="message", text=paragraph, speak=True)
    press(hwnd, 0x26)
    trace.expect(type="reading", text="Primeiro cabeçalho")
    press(hwnd, 0x27)
    link = trace.expect(type="reading", text="Abrir formulário dinâmico")
    cue = trace.expect(type="audio_started", event="tag:normal:A HREF", file="som/Somtags/Tchi.wav", link_beep=True)
    label = trace.expect(type="message", text="Abrir formulário dinâmico", speak=True)
    assert 0.046 <= label["time"] - cue["time"] < 0.18
    check_spoken_repetition(hwnd, trace, link)
    press(hwnd, 0x28)
    trace.expect(type="reading", text="Último parágrafo estático.")
    type_text(hwnd, "\x03")
    trace.expect(type="key", key="03")
    sound = trace.expect(type="audio_started", event="copy_link")
    trace.expect(type="message", text="Endereço do elo copiado.", speak=False)
    wait_for(lambda: any(event["type"] == "audio_device" and event["sequence"] == sound["sequence"]
                         and event["accepted"] for event in trace.events()))
    copied = (data / "area-de-transferencia.txt").read_text(encoding="utf-8")
    assert copied == static_page.with_name("dinamica.html").as_uri()
    press(hwnd, 0x26)
    trace.expect(type="reading", text="Abrir formulário dinâmico")
    type_text(hwnd, "\r")
    trace.expect(type="reading", text="Formulário dinâmico de teste")
    type_text(hwnd, "f")
    trace.expect(type="reading", kind="form", text="Cadastro")
    trace.expect(type="message", text="Cadastro")
    type_text(hwnd, "e")
    trace.expect(type="reading", kind="edit", text="Nome")
    trace.expect(type="audio_started", event="tag:normal:INPUT", file="som/Somtags/Digitar.wav")
    trace.expect(type="message", text="Nome. Enter confirma e Escape cancela.")
    type_text(hwnd, "Maria\r")
    trace.expect(type="message", text="Campo atualizado.")
    type_text(hwnd, "b")
    trace.expect(type="reading", text="Enviar cadastro")
    trace.expect(type="audio", event="tag:normal:FORM", file="som/Somtags/Blimblom.wav")
    trace.expect(type="message", text="Botão Enviar cadastro.", speak=True)
    type_text(hwnd, "\r")
    trace.expect(type="audio", event="form_submitting", file="som/Webvox/Wmsubmet.wav")
    trace.expect(type="reading", text="Enviar cadastro")
    go_to_page_start(hwnd)
    trace.expect(type="reading", text="Formulário dinâmico de teste")
    press(hwnd, 0x74)
    trace.expect(type="audio", event="find_prompt", file="som/Webvox/Wbqualtx.wav")
    trace.expect(type="message", text="Procurar texto na representação da página.")
    type_text(hwnd, "confirmado\r")
    trace.expect(type="reading", text="Cadastro de Maria confirmado pelo JavaScript.")
    type_text(hwnd, "b")
    trace.expect(type="reading", kind="button", text="Enviar cadastro")
    trace.expect(type="message", text="Botão Enviar cadastro.")
    type_text(hwnd, "b")
    trace.expect(type="reading", kind="button", text="Limpar")
    trace.expect(type="audio_started", event="button_beep", button_beep=True)
    trace.expect(type="message", text="Botão Limpar.")
    type_text(hwnd, "s")
    trace.expect(type="audio", event="form_reset", file="som/Webvox/Wbrestad.wav")
    trace.expect(type="reading", kind="form", text="Cadastro")
    type_text(hwnd, "b")
    trace.expect(type="reading", kind="button", text="Enviar cadastro")
    type_text(hwnd, "b")
    trace.expect(type="reading", kind="button", text="Limpar")
    type_text(hwnd, "b")
    trace.expect(type="reading", kind="button", text="Inserir texto antes do cadastro")
    trace.expect(type="audio_started", event="button_beep", button_beep=True)
    trace.expect(type="message", text="Botão Inserir texto antes do cadastro.")
    press(hwnd, 0x0D)
    trace.expect(type="reading", kind="button", text="Inserir texto antes do cadastro")
    go_to_page_start(hwnd)
    trace.expect(type="reading", kind="title")
    press(hwnd, 0x74)
    trace.expect(type="message", text="Procurar texto na representação da página.")
    type_text(hwnd, "Novo parágrafo antes do cadastro.\r")
    trace.expect(type="reading", text="Novo parágrafo antes do cadastro.")
    type_text(hwnd, "v")
    trace.expect(type="reading", text="Abrir formulário dinâmico")
    trace.expect(type="message", text="Abrir formulário dinâmico")
    press(hwnd, 0x24)
    trace.expect(type="audio", event="inspect_spell", file="som/Webvox/Wbsolet.wav")
    trace.expect(type="audio", event="inspect_type", file="som/Webvox/Wbtipo.wav")
    trace.expect(type="message", text="A, A HREF")
    trace.expect(type="inspect_open")
    for vk, position in ((0x27, 1), (0x25, 0)):
        press(hwnd, vk)
        trace.expect(type="inspect_feedback", action="character", position=position)
    press(hwnd, 0x28)
    trace.expect(type="inspect_close", key=("0050", "0072"))
    trace.expect(type="inspect_open")
    press(hwnd, 0x26)
    trace.expect(type="inspect_close", key=("0048", "0071"))
    trace.expect(type="message", text="A, A HREF")
    trace.expect(type="inspect_open")
    type_text(hwnd, "\x1b")
    trace.expect(type="inspect_close", key="1b")
    press(hwnd, 0x72)
    trace.expect(type="message", text=static_page.as_uri())
    exercise_field_navigation(hwnd, trace, len(static_page.as_uri()))
    press(hwnd, 0x78)
    trace.expect(type="screen_review_open", lines=lambda value: value >= 2)
    press(hwnd, 0x28)
    press(hwnd, 0x27)
    press(hwnd, 0x25)
    type_text(hwnd, "\x1b")
    trace.expect(type="screen_review_close")
    trace.expect(type="reading", text="Último parágrafo estático.")
    press(hwnd, 0x26)
    trace.expect(type="reading", text="Abrir formulário dinâmico")
    type_text(hwnd, "m")
    trace.expect(type="message", text="Perfil sonoro detalhado.")
    type_text(hwnd, "s")
    trace.expect(type="audio", event="tag:detalhado:A HREF", file="som/Somtags/Tchi.wav")
    trace.expect(type="message", text="Abrir formulário dinâmico")
    press(hwnd, 0x7B)
    trace.expect(type="message", text="Catálogo de sons originais. G vai direto ao número do som.")
    trace.expect(type="message", text="1 de 243. Somtags/Blimblom.wav")
    type_text(hwnd, "\r")
    trace.expect(type="audio", event="catalog", file="som/Somtags/Blimblom.wav")
    trace.expect(type="message", text="1 de 243. Somtags/Blimblom.wav")
    type_text(hwnd, "\x1b")
    press(hwnd, 0x27)
    trace.expect(type="message", text="Quadro. Quadro da página estática")
    type_text(hwnd, "\r")
    trace.expect(type="reading", text="Título do quadro")
    trace.expect(type="message", text="Texto dentro do quadro.", speak=True)
    type_text(hwnd, "t")
    trace.expect(type="reading_interrupted", text="Texto dentro do quadro.", index=1)
    trace.expect(type="message", text="Título do quadro")
    type_text(hwnd, "v")
    trace.expect(type="message", text="Quadro. Quadro da página estática")
    type_text(hwnd, "\x1b")
    trace.expect(type="message", text="Menu do Webvox. T abre página, L retoma leitura, F1 ajuda, Q sai.")
    exercise_mail_conversion(hwnd, trace, deliveries, exclusions_available=True)
    (data / "webitens.ini").rename(data / "webitens.ini.ensaio")
    exercise_mail_conversion(hwnd, trace, deliveries, exclusions_available=False)
    type_text(hwnd, "s")
    trace.expect(type="message", text="1 de 3. Criar catálogo")
    type_text(hwnd, "e")
    trace.expect(type="audio", event="catalog_no_selection", file="som/Webvox/WBSEMCAT.wav")
    trace.expect(type="message", text="1 de 3. Criar catálogo")
    press(hwnd, 0x26)
    trace.expect(type="audio", event="catalog_first", file="som/Webvox/WBCATPRM.wav")
    trace.expect(type="message", text="1 de 3. Criar catálogo")
    press(hwnd, 0x70)
    trace.expect(type="audio", event="catalog_help", file="som/Webvox/WBOPCAT0.wav")
    trace.expect(type="audio", event="catalog_help_arrows", file="som/Webvox/WBOPCAT9.wav")
    trace.expect(type="message", text="1 de 3. Criar catálogo")
    type_text(hwnd, "\r")
    trace.expect(type="message", text="Nome do novo catálogo.")
    type_text(hwnd, "Ensaios\r")
    trace.expect(type="audio", event="catalog_created", file="som/Webvox/WBCATCRI.wav")
    trace.expect(type="message", text="1 de 4. Criar catálogo")
    press(hwnd, 0x28)
    trace.expect(type="message", text="2 de 4. Importar páginas de um arquivo do Webvox 6.4")
    press(hwnd, 0x28)
    trace.expect(type="message", text="3 de 4. Ensaios")
    type_text(hwnd, "\r")
    trace.expect(type="message", text="1 de 1. Adicionar página")
    type_text(hwnd, "\r")
    trace.expect(type="audio", event="bookmark_comment", file="som/Webvox/Wbcombmk.wav")
    trace.expect(type="message", text="Digite um comentário para a página.")
    type_text(hwnd, "\r")
    trace.expect(type="message", text="Página adicionada.")
    trace.expect(type="message", text="1 de 2. Adicionar página")
    press(hwnd, 0x28)
    trace.expect(type="message", text="2 de 2. Página estática de teste")
    type_text(hwnd, "\r")
    trace.expect(type="reading", text="Página estática de teste")
    type_text(hwnd, "\x1b")
    trace.expect(type="message", text="Menu do Webvox. T abre página, L retoma leitura, F1 ajuda, Q sai.")
    blocked = data / "inicio.txt"
    blocked.mkdir()
    type_text(hwnd, "g")
    trace.expect(type="message", text="Informe o nome do arquivo a gravar.")
    type_text(hwnd, "\r")
    trace.expect(type="message", text="3 de 3. Desistir")
    type_text(hwnd, "l")
    trace.expect(type="message", text="Incluir os endereços dos elos?")
    type_text(hwnd, "n")
    trace.expect(type="audio", event="text_disk_error", file="som/Webvox/Wberrdsk.wav")
    trace.expect(type="message", text="Não foi possível gravar a página.")
    assert blocked.is_dir() and not list(blocked.iterdir())
    blocked.rmdir()
    type_text(hwnd, "g")
    trace.expect(type="message", text="Informe o nome do arquivo a gravar.")
    type_text(hwnd, "\r")
    trace.expect(type="message", text="Incluir os endereços dos elos?")
    type_text(hwnd, "s")
    trace.expect(type="message", text="Página gravada em inicio.txt.")
    saved = (data / "inicio.txt").read_text(encoding="utf-8")
    assert "Abrir formulário dinâmico [1]" in saved and "dinamica.html" in saved
    type_text(hwnd, "e")
    trace.expect(type="message", text="Formato da página. Use as setas. Enter confirma e Escape cancela.")
    trace.expect(type="message", text="1 de 2. Original como anexo")
    type_text(hwnd, "\x1b")
    type_text(hwnd, "t")
    trace.expect(type="message", text="Endereço HTTP ou HTTPS, ou caminho absoluto de um arquivo HTML.")
    time.sleep(0.2)
    type_text(hwnd, ftp_address + "/teste.bin\r")
    trace.expect(type="audio", event="ftp_start", file="som/Webvox/Wbminftp.wav")
    trace.expect(type="message", text="Informe o destino da transferência.")
    type_text(hwnd, "\r")
    trace.expect(type="message", text="Transferência concluída.")
    assert (data / "teste.bin").read_bytes() == FILE
    type_text(hwnd, "l")
    trace.expect(type="reading", text="Página estática de teste")
    press(hwnd, 0x22)
    trace.expect(type="reading", kind="end")
    press(hwnd, 0x21)
    trace.expect(type="reading", text="Página estática de teste")
    exercise_repeat(hwnd, trace)
    press(hwnd, 0x7A)
    trace.expect(type="browser_visible")
    type_text(hwnd, "q")
    trace.expect(type="audio", event="exit", file="som/Webvox/wbfim.wav")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("python_x86")
    parser.add_argument("--saida", type=Path, default=ROOT / "pesquisa" / "teclado.jsonl")
    parser.add_argument("--cobertura", action="store_true")
    args = parser.parse_args()
    args.saida = args.saida.resolve()
    args.saida.parent.mkdir(parents=True, exist_ok=True)
    args.saida.write_text("", encoding="utf-8")
    executable = ROOT / "testes/iniciar_ensaio.py"
    command = [args.python_x86, "-X", "faulthandler", str(executable)]
    if args.cobertura:
        command.append("--cobertura")
    command.extend(["--registro", str(args.saida)])
    with (ftp_server() as ftp_address, smtp_server() as (smtp_port, deliveries), isolated_desktop() as desktop,
          tempfile.TemporaryDirectory(dir=args.saida.parent, prefix="dados-teclado-",
                                      ignore_cleanup_errors=True) as data):
        folder = Path(data)
        (folder / "smtp-ensaio.txt").write_text(str(smtp_port), encoding="ascii")
        (folder / "webitens.ini").write_bytes("SEGUNDO  PARÁGRAFO DE LEITURA.\r\n".encode("cp1252"))
        command.extend(["--dados", data, "--downloads", data, "--perfil-sonoro", "normal", "--sem-importar-dosvox"])
        child = DesktopProcess(desktop, command, data)
        try:
            hwnd = wait_for(lambda: next((hwnd for hwnd, _, name in windows(child.pid)
                                          if name.casefold() == "dvwincrt"), None))
            exercise(hwnd, Trace(args.saida), ROOT / "testes" / "paginas" / "inicio.html", folder, ftp_address, deliveries)
            if child.wait(timeout=12):
                raise RuntimeError("A aplicação retornou um código de erro.")
        finally:
            child.close()
    print("Janela DVCS: Home, F3, F9, navegação, formulários, quadros, favoritos, gravação, FTP, Cartavox e sons validados.")


if __name__ == "__main__":
    main()
