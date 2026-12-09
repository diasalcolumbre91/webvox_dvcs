"""Catálogos de páginas selecionadas e endereço preferido do Webvox."""

from contextlib import closing, contextmanager
from codecs import BOM_UTF8
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import mkdtemp

from controles import page_address
from preferencias import editor_command


def read_bookmark_text(path, *, edited=False):
    data = Path(path).read_bytes()
    if edited:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return data.decode("cp1252")
    return data.decode("utf-8-sig" if data.startswith(BOM_UTF8) else "cp1252")


def legacy_bookmarks(path, *, edited=False):
    result = []
    for line in read_bookmark_text(path, edited=edited).splitlines():
        if not line.strip() or line.lstrip().startswith(";"):
            continue
        if edited and "\t" in line:
            address, separator, label = line.partition("\t")
        else:
            address, separator, label = line.rpartition("=")
        if separator and address.strip():
            result.append((address.strip(), label.strip() or address.strip()))
        elif edited:
            raise ValueError("Cada linha deve conter um endereço seguido de igual e do comentário.")
    return result


class DosvoxBookmarks:
    def __init__(self, directory, read_ini, trace):
        self.directory = Path(directory)
        self.selection = self.path(read_ini("WEBVOX", "ARQWEBSELEC").strip() or "webselec.ini")
        self.index = self.path(read_ini("WEBVOX", "ARQWEBCATAL").strip() or "webcatal.ini")
        self.start_page = read_ini("WEBVOX", "PREFERIDA").strip()
        self.trace = trace

    def path(self, value, directory=None):
        return (directory or self.directory) / Path(os.path.expandvars(value.strip().strip('"'))).expanduser()

    def read(self, path, reader):
        try:
            return reader(path)
        except FileNotFoundError:
            return None
        except (OSError, UnicodeError) as error:
            self.trace("catalog_import_error", error=type(error).__name__)
            return None

    def catalogs(self):
        index = self.read(self.index, read_bookmark_text)
        for line in (index or "").splitlines():
            name, separator, filename = line.partition("=")
            if separator and name.strip() and filename.strip() and not name.lstrip().startswith(";"):
                yield name.strip(), self.path(filename, self.index.parent)

    def preferred(self):
        value = self.start_page
        if value.startswith('"') or "\\" in value or Path(value).is_absolute():
            return self.path(value).absolute().as_uri()
        return value


class BookmarkStore:
    def __init__(self, database, initial_bookmarks):
        self.database = Path(database)
        self.initial_bookmarks = initial_bookmarks

    @contextmanager
    def transaction(self, *, initial_entries=None):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS catalog(name TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS favorite(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    catalog TEXT NOT NULL REFERENCES catalog(name) ON UPDATE CASCADE ON DELETE CASCADE,
                    address TEXT NOT NULL, label TEXT NOT NULL, UNIQUE(catalog, address, label)
                );
                CREATE TABLE IF NOT EXISTS setting(name TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            with db:
                added = db.execute("INSERT OR IGNORE INTO setting VALUES ('initialized', '1')")
                if added.rowcount:
                    entries = legacy_bookmarks(self.initial_bookmarks) if initial_entries is None else initial_entries
                    self._import(db, "Páginas selecionadas", entries)
                yield db

    @staticmethod
    def _import(db, catalog, entries):
        db.execute("INSERT OR IGNORE INTO catalog VALUES (?)", (catalog,))
        db.executemany("INSERT OR IGNORE INTO favorite(catalog, address, label) VALUES (?, ?, ?)",
                       ((catalog, address, label) for address, label in entries))

    def import_dosvox(self, profile):
        selection = profile.read(profile.selection, legacy_bookmarks)
        with self.transaction(initial_entries=selection) as db:
            sources = [("Páginas selecionadas", profile.selection), *profile.catalogs()]
            for name, path in sources:
                marker = "dosvox:" + repr((name, os.path.normcase(os.path.abspath(path))))
                if db.execute("SELECT 1 FROM setting WHERE name = ?", (marker,)).fetchone():
                    continue
                entries = selection if path == profile.selection else profile.read(path, legacy_bookmarks)
                if entries is not None:
                    self._import(db, name, entries)
                    db.execute("INSERT INTO setting VALUES (?, '1')", (marker,))
            if address := profile.preferred():
                db.execute("INSERT OR IGNORE INTO setting VALUES ('preferred', ?)", (address,))

    def catalogs(self):
        with self.transaction() as db:
            return [row[0] for row in db.execute("SELECT name FROM catalog ORDER BY name COLLATE NOCASE")]

    def create(self, name, entries=()):
        with self.transaction() as db:
            self._import(db, name, entries)

    def rename(self, old, new):
        with self.transaction() as db:
            changed = db.execute("UPDATE OR IGNORE catalog SET name = ? WHERE name = ?", (new, old))
            return bool(changed.rowcount)

    def delete(self, name):
        with self.transaction() as db:
            db.execute("DELETE FROM catalog WHERE name = ?", (name,))

    def entries(self, catalog):
        with self.transaction() as db:
            return self._entries(db, catalog)

    @staticmethod
    def _entries(db, catalog):
        return list(db.execute("SELECT id, address, label FROM favorite WHERE catalog = ? ORDER BY id",
                               (catalog,)))

    def replace_entries(self, catalog, previous, entries):
        with self.transaction() as db:
            if not db.execute("SELECT name FROM catalog WHERE name = ?", (catalog,)).fetchone():
                return False
            if self._entries(db, catalog) != previous:
                return False
            db.execute("DELETE FROM favorite WHERE catalog = ?", (catalog,))
            self._import(db, catalog, entries)
            return True

    def add(self, catalog, address, label):
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO favorite(catalog, address, label) VALUES (?, ?, ?)",
                       (catalog, address, label))

    def remove(self, entry):
        with self.transaction() as db:
            db.execute("DELETE FROM favorite WHERE id = ?", (entry,))

    def preferred(self):
        with self.transaction() as db:
            row = db.execute("SELECT value FROM setting WHERE name = 'preferred'").fetchone()
            return row[0] if row else ""

    def set_preferred(self, address):
        with self.transaction() as db:
            db.execute("INSERT OR REPLACE INTO setting VALUES ('preferred', ?)", (address,))


class BookmarkMenu:
    def __init__(self, store, ui, presentation, *, external=None, drafts=None, edit_process=subprocess.Popen):
        self.store = store
        self.ui = ui
        self.presentation = presentation
        self.external = external
        self.drafts = drafts or store.database.parent / "edicoes"
        self.edit_process = edit_process

    def import_dosvox(self, profile):
        try:
            self.store.import_dosvox(profile)
        except (OSError, sqlite3.Error, UnicodeError) as error:
            self._error(error)

    def preferred(self):
        try:
            return self.store.preferred()
        except (OSError, sqlite3.Error, UnicodeError) as error:
            self._error(error)
            return ""

    def set_preferred(self, page):
        self.presentation.player.notice("preferred_address")
        value = self.ui.edit("Edite o endereço preferido. Deixe vazio para limpar.",
                             page["url"] if page else self.preferred())
        if value is not None:
            try:
                self.store.set_preferred(value.strip())
                self.presentation.notice("ok", "Endereço preferido gravado.")
            except (OSError, sqlite3.Error, UnicodeError) as error:
                self._error(error)

    def open(self, page, navigate):
        try:
            self._catalogs(page, navigate)
        except (OSError, sqlite3.Error, UnicodeError) as error:
            self._error(error)

    def _error(self, error):
        self.presentation.notice("write_error", "Problema no catálogo de páginas selecionadas.")
        self.ui.write(str(error))

    def _catalogs(self, page, navigate):
        start = 0
        while True:
            names = self.store.catalogs()
            choices = ["Criar catálogo", "Importar páginas de um arquivo do Webvox 6.4", *names]
            if names:
                self.presentation.player.notice("choose_catalog")
            else:
                self.presentation.notice("catalogs_empty", "Nenhum catálogo cadastrado. F1 abre a ajuda.",
                                         interruptible=True)
            choice = self.ui.choose("Catálogos de páginas selecionadas", choices, start,
                                    shortcuts={b"c": "create", b"e": "edit", b"a": "delete", b"r": "delete",
                                               b"t": "count", self.ui.dvcs.F1: "help", self.ui.dvcs.F2: "rename"},
                                    feedback=self._catalog_feedback)
            if choice is None:
                return
            action, index = choice if isinstance(choice, tuple) else ("open", choice)
            start = index
            if action == "create" or (action == "open" and index == 0):
                self.presentation.player.notice("catalog_name")
                name = self.ui.edit("Nome do novo catálogo.")
                if name and name.strip():
                    self.store.create(name.strip())
                    self.presentation.notice("catalog_created", "Catálogo criado.")
            elif action == "open" and index == 1:
                self._import()
            elif action == "count":
                self.presentation.player.notice("catalog_count_begin")
                self.ui.write(f"Catálogos disponíveis. {len(names)}.")
                self.presentation.player.notice("catalog_count_end")
            elif action == "help":
                self._catalog_help()
            elif index >= 2:
                if self._catalog_action(action, names[index - 2], page, navigate):
                    return
            elif action == "delete":
                self.presentation.notice("no_catalog", "Escolha um catálogo para esta ação.")
            else:
                self.presentation.notice("catalog_no_selection", "Nenhum catálogo selecionado.")
            self.presentation.notice("catalog_continue", "Continue selecionando ou tecle Escape para sair.",
                                     interruptible=True)

    def _catalog_feedback(self, reason):
        message = {"first": "Primeiro.", "last": "Último.", "invalid": "Opção inválida. F1 abre a ajuda."}
        self.presentation.notice(f"catalog_{reason}", message[reason], interruptible=True)

    def _catalog_help(self):
        for event, text in (
            ("catalog_help", "Opções nas teclas."),
            ("catalog_help_delete", "A apaga o catálogo."),
            ("catalog_help_create", "C cria um catálogo."),
            ("catalog_help_edit", "E edita o catálogo."),
            ("catalog_help_count", "T informa o total de catálogos."),
            ("catalog_help_open", "Enter abre o catálogo selecionado."),
            ("catalog_help_arrows", "Use as setas para percorrer os catálogos."),
        ):
            self.presentation.notice(event, text)
        self.ui.write("F2 renomeia o catálogo. R também apaga.")

    def _catalog_action(self, action, name, page, navigate):
        if action == "rename":
            title = self.ui.edit("Novo nome do catálogo.", name)
            if title and title.strip() and not self.store.rename(name, title.strip()):
                self.ui.write("Já existe um catálogo com esse nome.")
        elif action == "delete":
            self.presentation.player.notice("delete_confirm")
            if self.ui.confirm(f"Excluir o catálogo {name} e suas páginas?"):
                self.store.delete(name)
                self.presentation.notice("catalog_deleted", "Catálogo excluído.")
        elif action == "edit":
            self.edit_catalog(name)
        else:
            return self._entries(name, page, navigate)
        return False

    def edit_catalog(self, catalog):
        previous = self.store.entries(catalog)
        lines = "; Uma página por linha. Use igual ou Tab entre o endereço e o comentário.\r\n" + "".join(
            address + ("\t" if "=" in label else "=") + label + "\r\n" for _, address, label in previous)
        self.drafts.mkdir(parents=True, exist_ok=True)
        draft = Path(mkdtemp(prefix="catalogo-", dir=self.drafts)) / "webselec.ini"
        try:
            data = lines.encode("cp1252")
        except UnicodeEncodeError:
            data = lines.encode("utf-8-sig")
        draft.write_bytes(data)
        self.presentation.player.notice("opening_editor")
        reader = editor_command(self.ui.dvcs.sintAmbiente)
        try:
            self.edit_process([reader, str(draft)])
        except OSError:
            self.presentation.notice("editor_error", f"Editor indisponível. Cópia em {draft}.")
            return
        if not self.ui.confirm("Salve e feche o editor. Depois confirme para usar as alterações no catálogo."):
            return
        if draft.read_bytes() == data:
            return
        try:
            entries = legacy_bookmarks(draft, edited=True)
        except ValueError as error:
            self._error(error)
            return
        if not entries and previous and not self.ui.confirm("O arquivo está vazio. Remover todas as páginas deste catálogo?"):
            return
        if self.store.replace_entries(catalog, previous, entries):
            self.presentation.notice("ok", "Catálogo atualizado.")
        else:
            self.presentation.notice("write_error", f"O catálogo mudou durante a edição. Cópia em {draft}.")

    def _import(self):
        path = self.ui.edit("Caminho do arquivo de páginas selecionadas, como webselec.ini.")
        if not path:
            return
        path = Path(path.strip()).expanduser()
        entries = legacy_bookmarks(path)
        if entries:
            self.store.create(path.stem, entries)
            self.ui.write(f"{len(entries)} páginas importadas para {path.stem}.")
        else:
            self.presentation.notice("empty_catalog", "O arquivo não contém páginas selecionadas.")

    def _entries(self, catalog, page, navigate):
        start = 0
        search = ""
        keys = self.ui.dvcs
        self.presentation.player.notice("browse_or_add")
        while True:
            entries = self.store.entries(catalog)
            self.presentation.player.notice("browse_catalog" if entries else "empty_catalog")
            choice = self.ui.choose(catalog, ["Adicionar página", *[label for _, _, label in entries]], start,
                                    number=lambda current: self._page_number(current, len(entries)),
                                    shortcuts={b"i": "info", b"t": "open", b"r": "remove", b"a": "add",
                                               keys.F7: "remove", keys.DIREITA: "info", b"\x00\x73": "spell_label",
                                               b"\x00\x74": "spell_url", keys.F5: "find", keys.CONTROL_F5: "next",
                                               b"\n": "external"})
            if choice is None:
                return False
            action, index = choice if isinstance(choice, tuple) else ("open", choice)
            start = index
            if action == "add" or (action == "open" and index == 0):
                self._add(catalog, page)
            elif action in {"find", "next"}:
                if action == "find":
                    self.presentation.player.notice("find_prompt")
                    query = self.ui.edit("Texto para procurar nos comentários das páginas.", search)
                    if not query:
                        continue
                    search = query.casefold()
                if search:
                    start = self._find_page(entries, search, index, repeat=action == "next")
                else:
                    self.ui.write("Use F5 para informar o texto a procurar.")
            elif index:
                entry, address, label = entries[index - 1]
                if action == "remove":
                    self.presentation.player.notice("delete_confirm")
                    if self.ui.confirm(f"Remover {label} das páginas selecionadas?"):
                        self.store.remove(entry)
                        self.presentation.notice("bookmark_removed", "Página removida.")
                elif action == "info":
                    self.ui.write(address)
                elif action in {"spell_label", "spell_url"}:
                    self.ui.spell(label if action == "spell_label" else address)
                elif action == "external":
                    if self.external:
                        self.external(address)
                else:
                    navigate(address)
                    return True

    def _find_page(self, entries, query, current, repeat):
        for index in range(max(1, current + repeat), len(entries) + 1):
            if query in entries[index - 1][2].casefold():
                return index
        self.presentation.notice("find_missing", "Texto não encontrado a partir desta posição.")
        return current

    def _page_number(self, current, count):
        value = self.ui.edit(f"Número da página selecionada de 1 a {count}.")
        if not value:
            return current
        try:
            number = int(value)
        except ValueError:
            number = 0
        if 1 <= number <= count:
            return number
        self.ui.write("Página inexistente.")
        return current

    def _add(self, catalog, page):
        if page:
            address = page["url"]
            title = page["items"][0]["text"]
        else:
            self.presentation.player.notice("bookmark_address")
            address = self.ui.edit("Digite o endereço da página selecionada.")
            title = ""
        if not address:
            return
        self.presentation.player.notice("bookmark_comment")
        label = self.ui.edit("Digite um comentário para a página.", title)
        if label and label.strip():
            self.store.add(catalog, page_address(address), label.strip())
            self.presentation.notice("ok", "Página adicionada.")
