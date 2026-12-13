"""Regressão de Webselec no leitor SQLite e no menu de teclado, sem sintetizador."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import tracemalloc
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from favoritos import BookmarkMenu, BookmarkStore, DEFAULT_CATALOG, DosvoxBookmarks



class LargeCatalogTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.selection = self.root / "webselec.ini"
        fallback = self.root / "initial.ini"
        fallback.write_bytes(b"https://fallback.test=Inicial\n")
        self.store = BookmarkStore(self.root / "teste.sqlite3", fallback)
        self.profile = DosvoxBookmarks(self.root, lambda *_: "", Mock())

    def test_large_catalog(self):
        total = 120001
        with self.selection.open("w", encoding="cp1252") as output:
            for index in range(1, total + 1):
                output.write(f"https://test.test/?x={index}=Página número {index}\n")
        begin = perf_counter()
        self.store.import_dosvox(self.profile)
        imported = perf_counter()
        with patch("favoritos.iter_bookmarks", side_effect=AssertionError("Arquivo relido")):
            self.store.import_dosvox(self.profile)
        reopened = perf_counter()
        self.assertEqual(total, self.store.options(DEFAULT_CATALOG).count)
        tracemalloc.start()
        try:
            options = self.store.options(DEFAULT_CATALOG)
            self.assertEqual(total, len(options))
            self.assertEqual("Página número 1", options[0])
            self.assertEqual("Página número 120001", options[-1])
            for index in (1, 128, 129, 128, 60001, total):
                self.assertEqual(f"Página número {index}", options[index - 1])
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 2 * 1024 * 1024)
        begin_search = perf_counter()
        self.assertEqual(total, options.find("página número 120001", 1))
        print(f"{total} páginas. Importação {(imported - begin)*1000:.1f} ms. "
              f"Reabertura {(reopened - imported)*1000:.1f} ms. Pico Python na navegação {peak} bytes. "
              f"Busca até o fim {(perf_counter() - begin_search)*1000:.1f} ms.")

        ui = Mock()
        keys = ui.dvcs = Mock(BAIXO=b"\x00P", PAGEDOWN=b"\x00Q", PAGEUP=b"\x00I", F7=b"\x00A",
                              F5=b"\x00?", CONTROL_F5=b"\x00b", ENTER=b"\r", ESC=b"\x1b")
        ui.key.side_effect = [b"f", b"g", keys.BAIXO, b"i", keys.PAGEUP, keys.F5, keys.CONTROL_F5,
                              keys.F7, b"s", b"i", keys.PAGEDOWN, keys.ENTER]
        keys.sintReadln.side_effect = ["128", "PÁGINA NÚMERO 12000"]
        navigate = Mock()
        menu = BookmarkMenu(self.store, ui, Mock())
        with patch.object(self.store, "entries", side_effect=AssertionError("Carga integral")):
            menu.open(None, navigate)
        ui.write.assert_any_call("https://test.test/?x=129")
        ui.write.assert_any_call("Página número 120000")
        ui.write.assert_any_call("https://test.test/?x=120001")
        navigate.assert_called_once_with("https://test.test/?x=120001")
        self.assertEqual(total - 1, self.store.options(DEFAULT_CATALOG).count)

    def test_large_editor_does_not_materialize_the_catalog(self):
        catalog = "Grande"
        total = 120001
        self.store.create(catalog, ((f"https://exemplo.test/{i}", f"Página {i}") for i in range(total)))
        def append(arguments):
            with Path(arguments[1]).open("a", encoding="cp1252") as output:
                output.write("https://novo.test=Nova página\n")
        ui = Mock()
        ui.dvcs.sintAmbiente.return_value = ""
        menu = BookmarkMenu(self.store, ui, Mock(), edit_process=append)
        with patch.object(self.store, "entries", side_effect=AssertionError("Leitura integral")), \
                patch.object(Path, "read_bytes", side_effect=AssertionError("Arquivo inteiro em memória")):
            menu.edit_catalog(catalog)
        options = self.store.options(catalog)
        self.assertEqual(total + 1, options.count)
        self.assertEqual("Nova página", options[-1])
        ui.confirm.assert_not_called()

    def test_partial_file_is_rolled_back_and_can_be_retried(self):
        self.selection.write_bytes(b"\xef\xbb\xbf" + b"https://a.test=Parcial\n" * 2000 + b"\xff")
        self.store.import_dosvox(self.profile)
        self.profile.trace.assert_called_once_with("catalog_import_error", error="UnicodeDecodeError")
        self.assertEqual(["Inicial"], list(self.store.options(DEFAULT_CATALOG)))
        self.selection.write_text("https://a.test=São Paulo\n", encoding="utf-8-sig")
        self.store.import_dosvox(self.profile)
        self.assertEqual(["Inicial", "São Paulo"], list(self.store.options(DEFAULT_CATALOG)))
        self.assertEqual(1, self.store.import_file(self.selection))
        self.assertEqual(0, self.store.import_file(self.selection))


if __name__ == "__main__":
    unittest.main(verbosity=2)
