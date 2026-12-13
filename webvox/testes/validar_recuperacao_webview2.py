"""Falhas reais do portátil em desktop, servidor e perfil exclusivos do ensaio."""

from argparse import ArgumentParser
from ctypes import byref, wintypes as W
import json
from math import ceil
import os
from pathlib import Path
from statistics import mean
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from desktop_gui import KERNEL, bind, close_handle, direct_children, terminate_process, wait_process
from validar_executavel import ROOT, WEBVIEW_ATTACHMENT, browser_fixture, enter_upload_path
from validar_janela_webview2 import assert_hidden, host_window, webview_process
from windows_gui import USER, go_to_page_start, press, send_extended_key, type_text


open_process = bind(KERNEL, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)


def runtime_child(parent, profile, kind):
    # Limite a consulta aos filhos do processo de teste com o perfil temporário.
    command = f"""
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId={parent} AND Name='msedgewebview2.exe'"
    $children | Where-Object {{ $_.CommandLine.Contains($env:WEBVOX_TEST_PROFILE) -and
        $_.CommandLine.Contains('--{kind}') }} | Select-Object -ExpandProperty ProcessId | ConvertTo-Json -AsArray
    """
    output = subprocess.check_output(
        ["pwsh", "-NoProfile", "-Command", command], timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
        env={**os.environ, "WEBVOX_TEST_PROFILE": str(profile.resolve())})
    pids = json.loads(output or b"[]")
    assert len(pids) == 1, (kind, pids)
    return pids[0]


def simulate_exit(reader, data, component):
    python = W.DWORD()
    USER.GetWindowThreadProcessId(reader, byref(python))
    parent, pid = python.value, webview_process(reader)
    host = pid
    if component != "conector":
        profile = data / "perfil-google-webview2"
        parent, pid = host, runtime_child(host, profile, "embedded-browser-webview=1")
        if component == "renderizador":
            parent, pid = pid, runtime_child(pid, profile, "type=renderer")
    handle = open_process(0x100001, False, pid)  # SYNCHRONIZE e PROCESS_TERMINATE
    assert handle
    try:
        assert host_window(host) and host in direct_children(python.value)
        assert pid in direct_children(parent)
        started = monotonic()
        assert terminate_process(handle, 1)
        assert wait_process(handle, 3000) == 0
    finally:
        close_handle(handle)
    return started, host


def report(label, times):
    ordered = sorted(times)
    p95 = ordered[ceil(len(times) * 0.95) - 1]
    print(f"{label}, {len(times)} medidas, média {mean(times):.3f} ms, p95 {p95:.3f} ms, "
          f"máximo {max(times):.3f} ms.", flush=True)
    assert min(times) >= 0 and max(times) <= 4 and mean(times) <= 1, times


def arrows(reader, trace, start, amount=48):
    sent = {}
    for index in range(start, start + amount):
        sent[f"Notícia {index}"] = press(reader, 0x27)
        sleep(0.010)
    trace.expect(type="reading", text=f"Notícia {start + amount - 1}")
    events = [e for e in trace.events() if e["time"] >= min(sent.values())]
    selected = {}
    attempts = {}
    device = {}
    for event in events:
        if event["type"] == "reading":
            label = event["text"]
            assert label in sent and label not in selected, event
            selected[label] = (event["time"] - sent[label]) * 1000
        if event["type"] == "audio_started" and event.get("link_beep"):
            attempts[event["sequence"]] = label
        if event["type"] == "audio_device" and event.get("accepted") and event["sequence"] in attempts:
            text = attempts[event["sequence"]]
            device[text] = (event["time"] - sent[text]) * 1000
    return sent, selected, device


def check_times(sent, selected, device):
    report("Seta até seleção", list(selected.values()))
    assert list(selected) == list(sent)
    report("Seta até aceitação do bipe no WinMM", list(device.values()))
    assert list(device) == list(sent)


def check_restoration(reader, trace, previous, started, reason, expected):
    event = trace.expect(type="browser_recovered", reason=reason, restored=True, timeout=10)
    elapsed = event["time"] - started
    trace.expect(type="snapshot", selected=expected)
    host = webview_process(reader)
    assert host != previous
    assert_hidden(host)
    print(f"Recuperação por {reason} em {elapsed:.3f} s, posição “{expected}”.", flush=True)
    return elapsed


def stalled_script(reader, trace, server):
    trace.expect(type="snapshot", count=82, selected="Índice dinâmico")
    assert server.loading.is_set()
    press(reader, 0x27)
    trace.expect(type="reading", text="Notícia 1")
    host = webview_process(reader)
    assert_hidden(host)
    server.release.set()
    assert server.link_loading.wait(3)
    started = monotonic()
    trace.expect(type="snapshot_delayed", timeout=4)
    sent, selected, device = arrows(reader, trace, 2)
    position = len(sent) + 1
    delay = check_restoration(reader, trace, host, started, "timeout", f"Notícia {position}")
    assert delay < 9 and server.visits == 2
    press(reader, 0x27)
    trace.expect(type="reading", text=f"Notícia {position + 1}")
    press(reader, 0x0D)
    trace.expect(type="reading", text="Resultado de busca do ensaio")
    assert server.query == [str(position + 1)]
    check_times(sent, selected, device)


def transient_script(reader, trace, server):
    trace.expect(type="snapshot", count=82)
    press(reader, 0x27)
    trace.expect(type="reading", text="Notícia 1")
    host = webview_process(reader)
    server.release.set()
    assert server.link_loading.wait(3)
    trace.expect(type="snapshot_delayed", timeout=4)
    press(reader, 0x27)
    trace.expect(type="reading", text="Notícia 2")
    trace.expect(type="snapshot", count=83, selected="Notícia 2", timeout=4)
    assert server.visits == 1 and webview_process(reader) == host
    assert not any(e["type"] == "browser_recovered" for e in trace.events())
    press(reader, 0x0D)
    trace.expect(type="reading", text="Resultado de busca do ensaio")
    assert server.query == ["2"]
    print("O script de 2,35 s terminou sem recarregar a página nem trocar o processo.", flush=True)


def cancel_click(reader, trace, server):
    trace.expect(type="reading", text="Elo com script lento")
    host = webview_process(reader)
    press(reader, 0x27)
    trace.expect(type="reading", text="Elo inicial")
    press(reader, 0x0D)
    assert server.link_loading.wait(4)
    type_text(reader, "\x1b")
    trace.expect(type="message", text="Cancelar o carregamento? S confirma e N continua.")
    start = monotonic()
    type_text(reader, "s")
    restored = trace.expect(type="snapshot", selected="Elo inicial", timeout=5)
    elapsed = restored["time"] - start
    assert elapsed < 3 and server.visits == 2 and server.query is None
    assert webview_process(reader) != host
    trace.expect(type="audio", event="ftp_interrupted")
    trace.expect(type="reading", text="Elo inicial")
    type_text(reader, "v")
    trace.expect(type="message", text="Já está na primeira página.")
    press(reader, 0x27)
    trace.expect(type="reading", text="Elo seguinte")
    press(reader, 0x0D)
    trace.expect(type="reading", text="Resultado de busca do ensaio")
    assert server.query == ["seguinte"]
    print(f"Elo ocupado por 12 s cancelado e posição restaurada em {elapsed:.3f} s, sem repetir o clique.", flush=True)


def large_page(reader, trace):
    trace.expect(type="reading", text="Índice grande")
    press(reader, 0x27)
    trace.expect(type="reading", text="Notícia 1")
    times = arrows(reader, trace, 2, 220)
    updates = [event for event in trace.events() if event["type"] == "snapshot" and event["index"] > 1]
    assert updates and all(e["selected"] == f"Notícia {e['index']}" for e in updates)
    print(f"{len(updates)} atualizações do mapa com 4.000 elos durante a rajada.", flush=True)
    check_times(*times)


def alternating_audio(reader, trace):
    trace.expect(type="reading", text="Formatos de áudio")
    expected = []
    sent = []
    for i in range(1, 33):
        for label, sound in ((f"Destaque {i}", "link_beep"), (f"Notícia {i}", "tag:normal:A HREF"),
                             ("Separador", "tag:normal:HR")):
            expected.append((label, sound))
            sent.append(press(reader, 0x28))
            sleep(0.010)
    trace.expect(type="reading", text="Notícia 32")
    trace.expect(type="reading", text="Separador")
    final = trace.expect(type="audio_started", event="tag:normal:HR")
    trace.expect(type="audio_device", sequence=final["sequence"], accepted=True)
    events = [e for e in trace.events() if e["time"] >= sent[0]]
    selections = [e for e in events if e["type"] == "reading"]
    cues = [e for e in events if e["type"] == "audio_started"]
    devices = {e["sequence"]: e for e in events if e["type"] == "audio_device" and e["accepted"]}
    assert [(s["text"], c["event"]) for s, c in zip(selections, cues, strict=True)] == expected
    report("Seleção no ciclo de três formatos", [(e["time"] - t) * 1000 for e, t in zip(selections, sent)])
    report("WinMM no ciclo de três formatos", [(devices[e["sequence"]]["time"] - t) * 1000 for e, t in zip(cues, sent)])


def delayed_field(reader, trace):
    trace.expect(type="reading", text="Campos em sequência")
    type_text(reader, "e")
    trace.expect(type="edit_start")
    type_text(reader, "A")
    press(reader, 0x7A)
    send_extended_key(reader, 0x68)  # Ctrl+F11 no editor.
    trace.expect(type="message", text=lambda text: "bateria" in text.casefold() or text == "Carga desconhecida.")
    type_text(reader, "na\r9xy4z\r")
    trace.expect(type="field_updated")
    trace.expect(type="reading", text="Senha")
    trace.expect(type="edit_start")
    trace.expect(type="field_updated")
    trace.expect(type="reading", text="Dois campos corretos")
    assert not any(e["type"] == "key" and e["key"] in {"39", "78", "79", "34", "7a"} for e in trace.events())
    assert "9xy4z" not in trace.path.read_text(encoding="utf-8")
    go_to_page_start(reader)
    trace.expect(type="reading", text="Campos em sequência")
    type_text(reader, "e")
    trace.expect(type="edit_start")
    type_text(reader, "b\r")
    trace.expect(type="edit_end")
    sent = press(reader, 0x26)
    selected = trace.expect(type="reading", text="Campos em sequência")
    confirmed = trace.expect(type="field_updated")
    assert confirmed["time"] - sent > .5
    report("Seta durante o evento de edição de um segundo", [(selected["time"] - sent) * 1000])
    print("F11 não alterou o campo. Ctrl+F11 consultou a bateria. "
          "Digitação antecipada preservada sem registro da senha.", flush=True)


def removed_field(reader, trace):
    trace.expect(type="reading", text="Campos em sequência")
    type_text(reader, "e")
    trace.expect(type="edit_start")
    type_text(reader, "Ana\r94258\r")
    trace.expect(type="field_updated")
    trace.expect(type="message", text="O próximo campo mudou. Confira a página antes de digitar novamente.", timeout=3)
    assert not any(e["type"] == "key" and e["key"] in {"39", "34", "32", "35", "38"} for e in trace.events())
    assert not any("94258" in e.get("text", "") for e in trace.events())
    press(reader, 0x28)
    trace.expect(type="reading", text="O site removeu o campo de senha.")
    print("O site removeu o campo. As teclas reservadas não viraram comandos nem apareceram no registro.", flush=True)


def process_failure(reader, trace, server, data, component):
    trace.expect(type="reading", text="Índice de notícias de teste")
    for index in range(1, 4):
        press(reader, 0x27)
        trace.expect(type="reading", text=f"Notícia {index}")
    press(reader, 0x0D)
    trace.expect(type="reading", text="Resultado de busca do ensaio")
    assert server.query == ["3"]
    press(reader, 0x28)
    trace.expect(type="reading", text="Termo recebido no servidor local.")
    if component == "navegador":
        press(reader, 0x7A)
        press(reader, 0x25)
        trace.expect(type="reading", text="Termo recebido no servidor local.")
        assert_hidden(webview_process(reader))
    started, previous = simulate_exit(reader, data, component)
    reasons = {"conector": "transport closed", "navegador": "browser process failed", "renderizador": "renderer exited"}
    elapsed = check_restoration(reader, trace, previous, started, reasons[component], "Termo recebido no servidor local.")
    assert elapsed < 5
    type_text(reader, "v")
    trace.expect(type="reading", text="Notícia 3")
    press(reader, 0x27)
    trace.expect(type="reading", text="Notícia 4")


def failure_after_upload(reader, trace, server, data):
    document = data / "envio de teste.bin"
    document.write_bytes(WEBVIEW_ATTACHMENT)
    enter_upload_path(reader, trace, document)
    assert server.received_file == (document.name, WEBVIEW_ATTACHMENT, b"nativo")
    assert server.upload_methods == ["GET", "POST"]
    # Fixe a seleção no texto exclusivo do recibo antes de simular a queda.
    # A leitura contínua poderia alcançar o fim, comum aos dois documentos.
    press(reader, 0x28)
    trace.expect(type="reading", kind="text", text="Formulario recebido.")
    # A resposta do POST contém um recibo. A mesma URL, reaberta por GET,
    # mostra o formulário vazio e não permite restaurar a seleção do recibo.
    started, previous = simulate_exit(reader, data, "conector")
    recovery = trace.expect(type="browser_recovered", reason="transport closed", restored=False, timeout=10)
    trace.expect(type="snapshot", selected="Envio de arquivo no WebView2")
    type_text(reader, "b")
    trace.expect(type="reading", kind="button", text="Enviar documento")
    assert webview_process(reader) != previous
    assert server.upload_methods == ["GET", "POST", "GET"], server.upload_methods
    print(f"Após o envio, formulário reaberto por GET em {recovery['time'] - started:.3f} s. "
          "Apenas um POST com o arquivo original.", flush=True)


def ignored_key_during_recovery(reader, trace, server, data):
    trace.expect(type="reading", text="Índice de notícias de teste")
    press(reader, 0x27)
    trace.expect(type="reading", text="Notícia 1")
    _, previous = simulate_exit(reader, data, "conector")
    assert server.loading.wait(5)
    press(reader, 0x7A)
    sent = press(reader, 0x27)
    selected = trace.expect(type="reading", text="Notícia 2")
    report("Seta durante recuperação com F11", [(selected["time"] - sent) * 1000])
    server.release.set()
    trace.expect(type="browser_recovered", reason="transport closed", restored=True, timeout=5)
    pid = webview_process(reader)
    assert pid != previous
    assert_hidden(pid)
    restored = trace.expect(type="snapshot", timeout=4)
    assert restored["selected"] == "Notícia 2", restored
    type_text(reader, "v")
    trace.expect(type="message", text="Já está na primeira página.")
    press(reader, 0x0D)
    trace.expect(type="reading", text="Resultado de busca do ensaio")
    assert server.query == ["2"] and server.visits == 2
    assert not any(e["type"] == "browser_visible" for e in trace.events())
    print("F11 ignorada durante a recuperação, com seleção e histórico preservados.", flush=True)


def dialog_during_recovery(reader, trace, server, data):
    trace.expect(type="reading", text="Índice de notícias de teste")
    press(reader, 0x27)
    trace.expect(type="reading", text="Notícia 1")
    _, previous = simulate_exit(reader, data, "conector")
    trace.expect(type="message", text="Diálogo da página. Retomar a leitura? S confirma e N cancela.")
    type_text(reader, "s")
    trace.expect(type="browser_recovered", restored=True, timeout=5)
    trace.expect(type="snapshot", selected="Notícia 1")
    assert webview_process(reader) != previous
    type_text(reader, "v")
    trace.expect(type="message", text="Já está na primeira página.")
    press(reader, 0x0D)
    trace.expect(type="reading", text="Resultado de busca do ensaio")
    assert server.query == ["1"] and server.visits == 2
    print("Diálogo na reabertura respondido uma vez, com posição e histórico preservados.", flush=True)


def repeated_failure(reader, trace, data):
    trace.expect(type="reading", text="Índice de notícias de teste")
    for index in (1, 2):
        press(reader, 0x27)
        trace.expect(type="reading", text=f"Notícia {index}")
        if index == 2:
            # Uma consulta normal entre as falhas deve rearmar a recuperação.
            sleep(1.5)
        start, previous = simulate_exit(reader, data, "conector")
        elapsed = check_restoration(reader, trace, previous, start, "transport closed", f"Notícia {index}")
        assert elapsed < 3
    press(reader, 0x0D)
    trace.expect(type="reading", text="Resultado de busca do ensaio")


def frame_failure(reader, trace, data):
    trace.expect(type="reading", text="Página local de quadros")
    for key, label in ((0x27, "Quadro de comparação"), (0x27, "Quadro de outra origem"),
                       (0x0D, "Conteúdo do quadro 2"), (0x27, "Quadro interno"),
                       (0x0D, "Documento do quadro interno"), (0x27, "Abrir seção interna")):
        press(reader, key)
        trace.expect(type="reading", text=label)
    start, previous = simulate_exit(reader, data, "conector")
    check_restoration(reader, trace, previous, start, "transport closed", "Abrir seção interna")
    press(reader, 0x0D)
    trace.expect(type="reading", text="Seção aberta no quadro")
    for previous in ("Abrir seção interna", "Quadro interno", "Quadro de outra origem"):
        type_text(reader, "v")
        trace.expect(type="reading", text=previous)
    print("Dois níveis de quadros recuperados, elo interno aberto e três retornos pelo histórico.", flush=True)


def shutdown_during_script(data, log):
    handle = None
    try:
        with browser_fixture(ROOT / "dist/Webvox", data, log, "renderizacao") as (reader, trace, server):
            trace.expect(type="snapshot", count=82)
            press(reader, 0x27)
            trace.expect(type="reading", text="Notícia 1")
            handle = open_process(0x100000, False, webview_process(reader))
            assert handle
            server.release.set()
            assert server.link_loading.wait(3)
            trace.expect(type="snapshot_delayed", timeout=4)
            # Entre na segunda consulta enquanto o JavaScript ainda está ocupado.
            sleep(.85)
            start = monotonic()
            # A saída do contexto envia Q e espera o processo Webvox.exe.
        elapsed = monotonic() - start
        assert wait_process(handle, 0) == 0
        assert elapsed < 4
        print(f"Q encerrou o portátil e o conector ocupado em {elapsed:.3f} s, incluindo a gravação de saída.", flush=True)
    finally:
        if handle:
            close_handle(handle)


def exercise(component):
    with TemporaryDirectory(dir=ROOT / "pesquisa", ignore_cleanup_errors=True) as directory:
        data = Path(directory)
        log = ROOT / f"pesquisa/recuperacao-{component}.jsonl"
        if component == "saida":
            return shutdown_during_script(data, log)
        pages = {"script": "renderizacao", "campos": "campos-ocupados", "mapa": "mapa-grande",
                 "cancelamento": "elo-ocupado", "quadros": "quadros", "recriacao": "mapa-grande?recriar",
                 "janela": "elos?retomada", "breve": "renderizacao?breve", "dialogo": "elos?dialogo",
                 "remocao": "campos-ocupados?remover", "formatos": "formatos-de-som", "envio": "enviar-webview2"}
        page = pages.get(component, "elos")
        with browser_fixture(ROOT / "dist/Webvox", data, log, page, profile="normal") as (reader, trace, server):
            if component == "script":
                stalled_script(reader, trace, server)
            elif component == "breve":
                transient_script(reader, trace, server)
            elif component == "dialogo":
                dialog_during_recovery(reader, trace, server, data)
            elif component == "campos":
                delayed_field(reader, trace)
            elif component == "remocao":
                removed_field(reader, trace)
            elif component == "envio":
                failure_after_upload(reader, trace, server, data)
            elif component == "formatos":
                alternating_audio(reader, trace)
            elif component in {"mapa", "recriacao"}:
                large_page(reader, trace)
            elif component == "cancelamento":
                cancel_click(reader, trace, server)
            elif component == "repeticao":
                repeated_failure(reader, trace, data)
            elif component == "janela":
                ignored_key_during_recovery(reader, trace, server, data)
            elif component == "quadros":
                frame_failure(reader, trace, data)
            else:
                process_failure(reader, trace, server, data, component)


if __name__ == "__main__":
    cases = ("script", "conector", "navegador", "renderizador", "campos", "mapa", "cancelamento", "repeticao", "saida",
             "quadros", "recriacao", "janela", "breve", "dialogo", "remocao", "formatos", "envio")
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--caso", choices=cases)
    case = parser.parse_args().caso
    for component in (case,) if case else cases:
        exercise(component)
