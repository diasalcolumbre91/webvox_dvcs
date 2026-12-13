"""Margeador da leitura por setas em memória e no DOM real do Chrome."""

from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from leitura import CONTROLS, ReadingCursor


def snapshot(text, document="original"):
    paragraph = dict(id="text:2", key=text, kind="text", paragraph=True, tags=["P"], text=text, htmlId="teste")
    return dict(document=document, url="https://example.test/", items=[
        dict(id="title:1", key="title", kind="title", text="Teste", htmlId=""), paragraph,
        dict(id="end:3", key="end", kind="end", text="Fim", htmlId=""),
    ])


class MarginTests(unittest.TestCase):
    def test_arrows_do_not_change_page_indices_or_repeat_cues(self):
        cursor = ReadingCursor()
        text = ("casa " * 160).strip() + "."
        self.assertEqual(800, len(text))
        page = snapshot(text)
        cursor.set_margin(200)
        cursor.replace(page)
        lines = [cursor.move(1) for _ in range(4)]
        self.assertEqual([199, 199, 199, 200], [len(line["text"]) for line in lines])
        self.assertEqual([["P"], [], [], []], [line["tags"] for line in lines])
        self.assertEqual(text, " ".join(line["text"] for line in lines))
        self.assertEqual(1, cursor.index)
        self.assertEqual("Fim", cursor.move(1)["text"])
        self.assertEqual(lines[::-1], [cursor.move(-1) for _ in range(4)])
        self.assertEqual("Teste", cursor.move(-1)["text"])
        self.assertEqual(text, page["items"][1]["text"])

    def test_long_word_and_disabled_margin(self):
        cursor = ReadingCursor()
        text = "ab cdefghijklmn fim"
        cursor.replace(snapshot(text))
        self.assertEqual(text, cursor.move(1)["text"])
        cursor.set_margin(5)
        self.assertEqual("ab", cursor.current["text"])
        self.assertEqual(["cdefg", "hijkl", "mn", "fim"], [cursor.move(1)["text"] for _ in range(4)])
        cursor.set_margin(0)
        self.assertEqual(text, cursor.current["text"])
        with self.assertRaises(ValueError):
            cursor.set_margin(-1)

    def test_reload_fragment_reflow_and_search(self):
        cursor = ReadingCursor()
        cursor.set_margin(6)
        text = "ßßß aa bb cc dd ee"
        cursor.replace(snapshot(text))
        cursor.move(1)
        cursor.focus_term("cc")
        self.assertEqual("bb cc", cursor.current["text"])
        self.assertEqual(["bb cc", "dd ee", "Fim"], list(cursor.review_lines()))
        self.assertEqual("bb cc", cursor.current["text"])
        mark = cursor.bookmark()
        cursor.set_margin(3)
        self.assertEqual("bb", cursor.current["text"])
        cursor.move(1)
        cursor.replace(snapshot(text, "nova"), resume=mark)
        self.assertEqual("bb", cursor.current["text"])
        cursor.replace(snapshot(text, "nova") | {"url": "https://example.test/#teste"})
        self.assertEqual("ßßß", cursor.current["text"])

    def test_chrome_semantic_paragraphs_and_dynamic_page(self):
        from driver import Browser
        from sessao import ReadingSession

        with Browser() as browser:
            session = ReadingSession(browser, lambda *args, **kwargs: None)
            cursor = session.cursor
            cursor.set_margin(10)
            session.open((ROOT / "testes/paginas/inicio.html").as_uri())
            browser.execute("""
                document.body.innerHTML = `<p id="leitura"><b>Um</b> dois três quatro cinco
                    <a href="#fim" accesskey="z">Elo muito longo</a> seis sete oito</p>
                    <span role="paragraph">Nove dez onze doze</span>
                    <div id="fim">Bloco sem marcação de parágrafo</div>`;
            """)
            session.refresh()
            self.assertEqual("Um dois", cursor.move(1, quick="paragraph")["text"])
            self.assertEqual("três", cursor.move(1)["text"])
            browser.execute("document.body.prepend(document.createElement('hr'));")
            session.refresh()
            self.assertEqual("três", cursor.current["text"])
            browser.execute("const p=document.querySelector('p'); p.replaceWith(p.cloneNode(true));")
            session.refresh()
            self.assertEqual("três", cursor.current["text"])
            self.assertEqual("Elo muito longo", cursor.move(1, CONTROLS)["text"])
            self.assertEqual("seis sete", cursor.move(1)["text"])
            self.assertEqual("oito", cursor.move(1)["text"])
            self.assertEqual("Nove dez", cursor.move(1, quick="paragraph")["text"])
            self.assertEqual("onze doze", cursor.move(1)["text"])
            self.assertEqual("Bloco sem marcação de parágrafo", cursor.move(1)["text"])
            self.assertEqual("Elo muito longo", cursor.go_to_access_key("z")["text"])
            self.assertEqual("cinco", cursor.move(-1)["text"])
            self.assertEqual("quatro", cursor.move(-1)["text"])


if __name__ == "__main__":
    unittest.main()
