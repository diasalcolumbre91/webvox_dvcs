"""Ponto de entrada do Webvox."""

import argparse
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from functools import partial
import json
import os
from pathlib import Path
from queue import SimpleQueue
from subprocess import CalledProcessError
import sys
from tempfile import TemporaryDirectory
from time import monotonic

# A distribuição embutida do Python restringe sys.path ao próprio runtime.
ROOT = Path(getattr(__loader__, "archive", __file__)).resolve().parent
sys.path.insert(0, str(ROOT))

from apresentacao import Presentation
from arquivos_web import ChromeDownloads, WebFileActions, WebViewDownloads
from audio_windows import WaveQueue
from buscador import BatchPages
from comandos import NavigationCommands
from controles import DEFAULT_SEARCH, ControlActions, page_address
from correio import MailActions, SmtpTransport, mail_exclusions_file
from driver import Browser, BrowserError, chrome_binary, prepare_chrome_profile
from exportacao import PageExports
from favoritos import BookmarkMenu, BookmarkStore, DosvoxBookmarks
from interface import DvcsUI, navigation_keyboard
from preferencias import expand_path, home_page, proxy_capability, request_language
from recursos import ResourceActions
from sessao import ReadingSession
from sons import SoundLibrary, SoundPlayer
from janela import ReadingWindow, SoundCatalog
from liane import LianePageSpeech
from midia import MediaCommands
from transferencias import FtpClient, FtpDownloads


@contextmanager
def event_log(path):
    if path is None:
        yield lambda *_args, **_fields: None
        return

    events = SimpleQueue()

    def trace(event_type, **fields):
        event = {"time": monotonic(), "type": event_type, **fields}
        # O DVCS pode manter o GIL enquanto aguarda uma tecla ou reproduz um aviso nativo.
        publish = (event_type in {"message", "menu_open", "inspect_open", "inspect_feedback", "screen_review_open"}
                   or fields.get("backend") == "DVCS")
        written = Future() if publish else None
        events.put((event, written))
        if written is not None:
            written.result()

    def write_events(output):
        failure = None
        while (entry := events.get()) is not None:
            event, written = entry
            if failure is None:
                try:
                    print(json.dumps(event, ensure_ascii=False), file=output, flush=True)
                except (OSError, ValueError, TypeError) as error:
                    failure = error
            if written is not None:
                if failure is None:
                    written.set_result(None)
                else:
                    written.set_exception(failure)
        if failure is not None:
            raise failure

    with path.open("w", encoding="utf-8") as output, ThreadPoolExecutor(max_workers=1, thread_name_prefix="webvox-log") as writer:
        task = writer.submit(write_events, output)
        try:
            yield trace
        finally:
            events.put(None)
            task.result()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pagina", nargs="?", help="endereço ou arquivo local para abrir")
    parser.add_argument("--driver", help="caminho do executável ChromeDriver")
    parser.add_argument("--chrome", help="caminho do executável Chrome")
    chrome_window = parser.add_mutually_exclusive_group()
    chrome_window.add_argument("--mostrar-chrome", action="store_true", help="abrir a janela secundária do navegador")
    chrome_window.add_argument("--ocultar-chrome", action="store_true", help="executar o Chrome no modo sem janela")
    parser.add_argument("--ouvir-sons", action="store_true", help="abrir o catálogo navegável de WAV")
    parser.add_argument("--perfil-sonoro", choices=["normal", "detalhado", "resumido", "texto"],
                        help="selecionar o perfil de leitura nesta execução")
    parser.add_argument("--registro", type=Path, help="gravar eventos de diagnóstico em JSONL")
    local_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    parser.add_argument("--dados", type=Path, default=local_data / "WebvoxModerno",
                        help="pasta de dados do Webvox")
    chrome_profile = parser.add_mutually_exclusive_group()
    chrome_profile.add_argument("--perfil-chrome", action="store_true",
                               help="manter a sessão web no perfil dedicado do Webvox")
    chrome_profile.add_argument("--preparar-perfil-chrome", action="store_true",
                               help="abrir o Chrome no perfil dedicado para login manual")
    chrome_profile.add_argument("--google-webview2", action="store_true",
                               help="abrir uma sessão Google com o navegador incorporado do Windows")
    chrome_profile.add_argument("--chrome-padrao", action="store_true",
                               help="usar o ChromeDriver no lugar do navegador incorporado")
    parser.add_argument("--sem-importar-dosvox", action="store_true",
                        help="usar os catálogos da pasta de dados sem importar os do Dosvox")
    parser.add_argument("--downloads", type=Path, help="pasta sugerida para receber arquivos")
    parser.add_argument("--buscador", help="endereço de busca que recebe o parâmetro q")
    parser.add_argument("--lista-buscador", type=Path, help="arquivo de endereços do menu B")
    parser.add_argument("--saida-buscador", type=Path, help="pasta de gravação do menu B")
    args = parser.parse_args()
    packaged = hasattr(__loader__, "archive")
    use_chrome = (args.chrome_padrao or args.perfil_chrome or args.preparar_perfil_chrome
                  or args.chrome or args.driver or args.mostrar_chrome or args.ocultar_chrome)
    google_mode = args.google_webview2 or (packaged and not use_chrome)
    if sys.maxsize > 2**32:
        parser.exit(2, "O DVCS v0.3 requer Python x86. Execute iniciar.ps1.\n")
    profile = args.dados / "perfil-chrome"
    chrome = chrome_binary(ROOT, args.chrome, prefer_installed=args.perfil_chrome or args.preparar_perfil_chrome)
    if args.preparar_perfil_chrome:
        if not chrome:
            parser.error("Use Webvox.exe, iniciar.ps1 ou indique o executável com --chrome.")
        address = page_address(args.pagina) if args.pagina else "https://accounts.google.com/"
        try:
            prepare_chrome_profile(chrome, profile, address)
        except (OSError, CalledProcessError):
            parser.exit(1, "Não foi possível abrir o Chrome para preparar o perfil do Webvox.\n")
        return 0

    with ExitStack() as stack:
        trace = stack.enter_context(event_log(args.registro))
        ui = stack.enter_context(DvcsUI(ROOT, trace, sound_profile=args.perfil_sonoro))
        library = SoundLibrary(ROOT, ui.audio)
        cache = Path(stack.enter_context(TemporaryDirectory(prefix="webvox-audio-")))
        waves = WaveQueue(trace if args.registro is not None else None)
        stack.callback(waves.close)
        player = SoundPlayer(library, trace, key_waiting=ui.waiting, native=ui.play_recording,
                             settings=ui.audio, cache_dir=cache, queue=waves, wait_input=ui.wait_input)
        ui.play_review_beep = player.review_beep
        ui.play_field_beep = player.field_beep
        ui.play_notice = player.notice
        presentation = Presentation(ui, player, trace, ui.audio)
        catalog = SoundCatalog(ui, player)
        if args.ouvir_sons:
            catalog()
            return 0
        player.prepare_navigation_sounds()
        presentation.start()
        read_ini = ui.dvcs.sintAmbiente
        dosvox = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "Dosvox"
        bundled_driver = ROOT / "navegador/chromedriver-win32/chromedriver.exe"
        driver = args.driver or (str(bundled_driver) if bundled_driver.is_file() else None)
        proxy = proxy_capability(read_ini, dosvox, ui.write)
        language = request_language(read_ini, ui.write)
        make_chrome = partial(Browser, driver, chrome, visible=not args.ocultar_chrome,
                              minimized=not args.mostrar_chrome, proxy=proxy, accept_language=language)
        inbox_path = stack.enter_context(TemporaryDirectory(prefix="webvox-arquivos-", ignore_cleanup_errors=True))
        make_batch_browser = make_chrome
        try:
            if google_mode:
                from webview2 import WebViewBrowser

                host = ROOT / "navegador/google/GoogleWebView.exe"
                inbox = WebViewDownloads(inbox_path)
                browser = stack.enter_context(WebViewBrowser(host, args.dados / "perfil-google-webview2",
                                                             downloads=inbox, interactive_authentication=True,
                                                             accept_language=language))
                if proxy is None:
                    batch_profile = stack.enter_context(TemporaryDirectory(prefix="webvox-buscador-", ignore_cleanup_errors=True))
                    make_batch_browser = partial(WebViewBrowser, host, Path(batch_profile), accept_language=language)
            else:
                inbox = ChromeDownloads(inbox_path)
                browser = stack.enter_context(make_chrome(downloads=inbox, profile=profile if args.perfil_chrome else None,
                                                          interactive_authentication=True))
        except (BrowserError, OSError) as error:
            ui.write(str(error))
            ui.write("Pressione uma tecla para fechar.")
            ui.key()
            return 1
        trace("browser", version=browser.capabilities["browserVersion"],
              driver=browser.capabilities.get("chrome", {}).get("chromedriverVersion"))
        worker = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="webvox-chrome"))
        interrupts = None
        if google_mode:
            interrupts = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="webvox-cancelar"))
            # Desbloqueie o pipe antes de aguardar o worker ao sair com Q.
            stack.callback(browser.close)
        else:
            stack.callback(browser.close_authentication)
        session = ReadingSession(browser, trace, worker, wake=ui.wake, interrupts=interrupts)
        ui.page_voice = LianePageSpeech.from_dosvox(ui.speech, read_ini, cache / "liane.wav", waves,
                                                  alternative=ui.alternative, wake=ui.wake,
                                                  following_lines=session.cursor.following_lines)
        if ui.page_voice is not None:
            stack.callback(ui.page_voice.close)
        media = MediaCommands(ui, session)
        bookmarks = BookmarkStore(args.dados / "favoritos.sqlite3", ROOT / "config/webselec.ini")
        folder = expand_path(read_ini("WEBVOX", "DIRDOWNLOAD"))
        default_downloads = Path(folder).expanduser() if folder and folder.upper() != "*DOWNLOADS" else Path.home() / "Downloads"
        downloads = args.downloads or default_downloads
        files = WebFileActions(ui, presentation, inbox, downloads, args.dados / "leitores")
        exclusions = mail_exclusions_file(dosvox, Path(os.environ.get("SystemRoot", "C:/Windows")))
        mail = MailActions(browser, ui, presentation, SmtpTransport(), args.dados / "edicoes", exclusions=exclusions)
        resources = ResourceActions(ui, presentation, FtpDownloads(ui, presentation, FtpClient(), downloads),
                                    mail=mail)
        ui.open_external = resources.open_field_target
        list_name = expand_path(read_ini("WEBVOX", "ARQBUSCADOR")) or expand_path(read_ini("WINVOX", "ARQBUSCADOR"))
        destination = expand_path(read_ini("WEBVOX", "DIRBUSCADOR"))
        bookmark_menu = BookmarkMenu(bookmarks, ui, presentation, external=resources.open_external)
        if not args.sem_importar_dosvox:
            bookmark_menu.import_dosvox(DosvoxBookmarks(dosvox, read_ini, trace))
        source = args.lista_buscador or (Path(list_name) if list_name else dosvox / "Buscador.ini")
        output = args.saida_buscador or (Path(destination) if destination else downloads / "Webvox")
        batch_worker = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="webvox-buscador"))
        batch = BatchPages(ui, presentation, batch_worker, make_batch_browser, source, output)
        search_url = "https://www.google.com/search" if google_mode else DEFAULT_SEARCH
        provider = args.buscador if args.buscador is not None else search_url
        commands = NavigationCommands(ui, session, ControlActions(browser, ui, presentation, resources), presentation,
                                      catalog, bookmark_menu,
                                      PageExports(browser, ui, presentation, drafts=args.dados / "edicoes"), resources,
                                      mail, search_provider=provider, batch=batch, files=files, media=media)
        stack.enter_context(navigation_keyboard(lambda: ui.navigation_keys))
        ReadingWindow(ui, commands, presentation, session, batch=batch, files=files,
                      media=media).run(args.pagina or home_page(read_ini))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
