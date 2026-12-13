"""Percurso do Webselec no portátil x86 com dados descartáveis e páginas locais."""

import argparse
from pathlib import Path
import sqlite3
import sys

from validar_carga_e_editor import application
from validar_teclado import ROOT
from windows_gui import press, type_text

sys.path.insert(0, str(ROOT))
from favoritos import BookmarkStore, DEFAULT_CATALOG


def test_webselec(folder, engine):
    total = 120001

    def prepare(data):
        nonlocal database, url
        database = data / "favoritos.sqlite3"
        page = data / "teste.html"
        page.write_text('<!doctype html><meta charset=utf-8><title>Leitura local</title><p>Texto local</p>', encoding="utf8")
        url = page.as_uri()
        source = data / "webselec.ini"
        with source.open("w", encoding="cp1252") as out:
            for index in range(1, total + 1):
                out.write(f"{url}?p={index}=Página número {index}\n")
        assert BookmarkStore(database, source).options(DEFAULT_CATALOG).count == total

    database = url = None
    with application(folder, engine, "webselec", prepare=prepare) as (hwnd, trace):
        def audio(event):
            trace.expect(type="audio", event=event)

        def spoken(text):
            trace.expect(type="message", speak=True, text=text)

        def menu():
            trace.expect(type="message", speak=False, text="Menu do Webvox.")

        start = trace.cursor
        type_text(hwnd, "s")
        audio("browse_or_add")
        type_text(hwnd, "f")
        audio("browse_catalog")
        press(hwnd, 0x28)
        spoken("Página número 1")
        press(hwnd, 0x22)
        spoken("Página número 120001")
        press(hwnd, 0x21)
        spoken("Página número 1")
        type_text(hwnd, "g")
        spoken("Digite o número da página selecionada.")
        type_text(hwnd, "128\r")
        spoken("Página número 128")
        press(hwnd, 0x28)
        spoken("Página número 129")
        type_text(hwnd, "i")
        spoken(url + "?p=129")
        press(hwnd, 0x74)
        audio("find_prompt")
        type_text(hwnd, "120000\r")
        spoken("Página número 120000")
        type_text(hwnd, "a")
        audio("delete_confirm")
        spoken("Página número 120000")
        type_text(hwnd, "n")
        audio("ok")
        press(hwnd, 0x76)
        audio("delete_confirm")
        spoken("Página número 120000")
        type_text(hwnd, "s")
        audio("bookmark_removed")
        type_text(hwnd, "i")
        spoken(url + "?p=120001")
        type_text(hwnd, "\x1b")
        menu()
        events = trace.events()[start:trace.cursor]
        assert [e["text"] for e in events if e["type"] == "message" and e["speak"]] == [
            "Página número 1", "Página número 120001", "Página número 1", "Digite o número da página selecionada.",
            "Página número 128", "Página número 129", url + "?p=129", "Página número 120000",
            "Página número 120000", "Página número 120000", url + "?p=120001"]
        assert [e["event"] for e in events if e["type"] == "audio"] == [
            "browse_or_add", "browse_catalog", "find_prompt", "delete_confirm", "ok",
            "delete_confirm", "bookmark_removed", "menu_choice"]
        with sqlite3.connect(database) as db:
            assert db.execute("select count(*) from favorite").fetchone() == (total - 1,)
        db.close()

        type_text(hwnd, "t")
        trace.expect(type="address_edit")
        press(hwnd, 0x28)
        audio("browse_catalog")
        press(hwnd, 0x22)
        spoken("Página número 120001")
        type_text(hwnd, "t")
        trace.expect(type="reading", text="Leitura local")
        type_text(hwnd, "\x1b")
        menu()
        type_text(hwnd, "s")
        audio("browse_or_add")
        type_text(hwnd, "a")
        audio("bookmark_comment")
        type_text(hwnd, "Local salvo\r")
        menu()
        type_text(hwnd, "s")
        audio("browse_or_add")
        type_text(hwnd, "f")
        audio("browse_catalog")
        press(hwnd, 0x22)
        spoken("Local salvo")
        type_text(hwnd, "\x1b")
        menu()
        print(engine, "120.001 páginas, falas exatas, saltos, busca, exclusão, Baixo no endereço e inclusão OK.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--portatil", type=Path, default=ROOT / "dist/Webvox")
    parser.add_argument("--motor", choices=("webview2", "chrome"))
    args = parser.parse_args()
    for engine in ([args.motor] if args.motor else ["webview2", "chrome"]):
        test_webselec(args.portatil.resolve(), engine)
