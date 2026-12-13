"""Catálogos de páginas selecionadas e endereço preferido do Webvox."""

from contextlib import closing, contextmanager
from codecs import BOM_UTF8
from hashlib import file_digest, sha256
from io import TextIOWrapper
from itertools import chain
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import mkdtemp
from unicodedata import combining, normalize

from preferencias import editor_command, home_page


DEFAULT_CATALOG = "Páginas selecionadas"


def read_bookmark_text(path):
    data = Path(path).read_bytes()
    return data.decode("utf-8-sig" if data.startswith(BOM_UTF8) else "cp1252")


def legacy_bookmarks(path, *, edited=False):
    return list(iter_bookmarks(path, edited=edited))


def iter_bookmarks(path, *, edited=False):
    with Path(path).open("rb") as data:
        encoding = "utf-8-sig" if data.peek(3).startswith(BOM_UTF8) else "cp1252"
        if edited and encoding == "cp1252":
            # Alguns editores salvam em UTF-8 sem BOM. Decida antes de importar.
            try:
                for line in data:
                    line.decode("utf8")
                encoding = "utf8"
            except UnicodeDecodeError:
                pass
            data.seek(0)
        with TextIOWrapper(data, encoding=encoding) as lines:
            yield from _parse_lines(lines, edited=edited)


def _parse_lines(lines, *, edited=False):
    for line in lines:
        if not line.strip() or line.lstrip().startswith(";"):
            continue
        if edited and "\t" in line:
            address, separator, label = line.partition("\t")
        else:
            address, separator, label = line.rpartition("=")
        if separator and address.strip():
            yield address.strip(), label.strip() or address.strip()
        elif edited:
            raise ValueError("Cada linha deve conter um endereço seguido de igual e do comentário.")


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
        if index is None:
            return None
        files = []
        for line in index.splitlines():
            name, separator, filename = line.partition("=")
            if separator and name.strip() and filename.strip() and not name.lstrip().startswith(";"):
                files.append((name.strip(), self.path(filename, self.index.parent)))
        return files

    def preferred(self):
        value = self.start_page
        if value.startswith('"') or "\\" in value or Path(value).is_absolute():
            return self.path(value).absolute().as_uri()
        return value


def catalog_sort_key(name):
    return "".join(c for c in normalize("NFD", name.upper()) if not combining(c))


class BookmarkStore:
    def __init__(self, database, initial_bookmarks):
        self.database = Path(database)
        self.initial_bookmarks = initial_bookmarks

    @contextmanager
    def transaction(self, *, profile=None):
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
                CREATE INDEX IF NOT EXISTS favorite_order ON favorite(catalog, id);
            """)
            with db:
                added = db.execute("INSERT OR IGNORE INTO setting VALUES ('initialized', '1')")
                imported = profile and self._import_source(db, profile, DEFAULT_CATALOG, profile.selection)
                if added.rowcount and not imported:
                    self._import(db, DEFAULT_CATALOG, iter_bookmarks(self.initial_bookmarks))
                yield db

    @staticmethod
    def _import(db, catalog, entries):
        db.execute("INSERT OR IGNORE INTO catalog VALUES (?)", (catalog,))
        inserted = db.executemany("INSERT OR IGNORE INTO favorite(catalog, address, label) VALUES (?, ?, ?)",
                                  ((catalog, address, label) for address, label in entries))
        return inserted.rowcount

    def _import_source(self, db, profile, name, path):
        marker = "dosvox:" + repr((name, os.path.normcase(os.path.abspath(path))))
        if db.execute("SELECT 1 FROM setting WHERE name = ?", (marker,)).fetchone():
            return True

        def load(source):
            self._import(db, name, iter_bookmarks(source))
            return True

        # Uma falha de leitura no fim do arquivo deve desfazer só esta importação.
        db.execute("SAVEPOINT source")
        loaded = profile.read(path, load)
        if loaded:
            db.execute("INSERT INTO setting VALUES (?, '1')", (marker,))
        else:
            db.execute("ROLLBACK TO source")
        db.execute("RELEASE source")
        return loaded

    def import_dosvox(self, profile):
        with self.transaction(profile=profile) as db:
            files = profile.catalogs()
            if files is not None:
                # Um índice vazio difere do índice ausente. O webselec avulso
                # continua disponível por Baixo no endereço, fora do índice.
                order = [name for name, _ in files]
                db.execute("INSERT OR IGNORE INTO setting VALUES ('catalog-index', ?)", (json.dumps(order),))
                for name, path in files:
                    if not self._import_source(db, profile, name, path):
                        # O Pascal permite abrir um catálogo ainda sem arquivo.
                        db.execute("INSERT OR IGNORE INTO catalog VALUES (?)", (name,))
            if address := profile.preferred():
                db.execute("INSERT OR IGNORE INTO setting VALUES ('preferred', ?)", (address,))

    def catalogs(self):
        with self.transaction() as db:
            return [row[0] for row in db.execute("SELECT name FROM catalog ORDER BY name COLLATE NOCASE")]

    def index(self, *, manage=False):
        with self.transaction() as db:
            names = [name for name, in db.execute("SELECT name FROM catalog")]
            order = db.execute("SELECT value FROM setting WHERE name = 'catalog-index'").fetchone()
            if order is None:
                if not manage and names == [DEFAULT_CATALOG]:
                    return None
            else:
                original = json.loads(order[0])
                if DEFAULT_CATALOG not in original and DEFAULT_CATALOG in names:
                    names.remove(DEFAULT_CATALOG)
                if original:
                    positions = {name: i for i, name in enumerate(original)}
                    return sorted(names, key=lambda name: positions.get(name, len(original)))
            return sorted(names, key=catalog_sort_key)

    @staticmethod
    def _sort_index(db):
        # WEBCATAL só reclassifica o índice depois de criar um catálogo.
        order = db.execute("SELECT value FROM setting WHERE name = 'catalog-index'").fetchone()
        if order:
            names = set(json.loads(order[0]))
            index = [name for name, in db.execute("SELECT name FROM catalog")
                     if name != DEFAULT_CATALOG or name in names]
            db.execute("UPDATE setting SET value = ? WHERE name = 'catalog-index'",
                       (json.dumps(sorted(index, key=catalog_sort_key)),))

    def create(self, name, entries=()):
        with self.transaction() as db:
            self._import(db, name, entries)
            self._sort_index(db)

    def import_file(self, path):
        with closing(iter_bookmarks(path)) as entries:
            first = next(entries, None)
            if not first:
                return None
            with self.transaction() as db:
                count = self._import(db, path.stem, chain((first,), entries))
                self._sort_index(db)
                return count

    def rename(self, old, new):
        with self.transaction() as db:
            changed = db.execute("UPDATE OR IGNORE catalog SET name = ? WHERE name = ?", (new, old))
            self._sort_index(db)
            return bool(changed.rowcount)

    def delete(self, name):
        with self.transaction() as db:
            db.execute("DELETE FROM catalog WHERE name = ?", (name,))

    def entries(self, catalog):
        with self.transaction() as db:
            return list(self._entries(db, catalog))

    def options(self, catalog):
        with self.transaction() as db:
            count, = db.execute("SELECT count(*) FROM favorite WHERE catalog = ?", (catalog,)).fetchone()
        return BookmarkOptions(self.database, catalog, count)

    @staticmethod
    def _entries(db, catalog):
        return db.execute("SELECT id, address, label FROM favorite WHERE catalog = ? ORDER BY id", (catalog,))

    @classmethod
    def _snapshot(cls, db, catalog, output=None):
        # Compare também os IDs. Um catálogo regravado enquanto o editor estava
        # aberto não pode ser sobrescrito nem mesmo se os textos coincidirem.
        signature = sha256()
        count = 0
        for entry, address, label in cls._entries(db, catalog):
            signature.update(repr((entry, address, label)).encode("utf8"))
            count += 1
            if output is not None:
                output.write(address + ("\t" if "=" in label else "=") + label + "\n")
        return count, signature.digest()

    def export_catalog(self, catalog, path):
        with self.transaction() as db:
            try:
                with path.open("w", encoding="cp1252", newline="\r\n") as output:
                    return self._snapshot(db, catalog, output)
            except UnicodeEncodeError:
                with path.open("w", encoding="utf-8-sig", newline="\r\n") as output:
                    return self._snapshot(db, catalog, output)

    def replace_entries(self, catalog, previous, entries):
        with self.transaction() as db:
            if not db.execute("SELECT name FROM catalog WHERE name = ?", (catalog,)).fetchone():
                return False
            if self._snapshot(db, catalog) != previous:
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


class BookmarkOptions:
    """Janela de páginas. Os números usados por G e pela busca começam em um."""

    PAGE_SIZE = 128

    def __init__(self, database, catalog, count):
        self.database = database
        self.catalog = catalog
        self.count = count
        self.offset = 0
        self.rows = []

    def __len__(self):
        return self.count

    def __getitem__(self, index):
        if index < 0:
            index += len(self)
        return self.entry(index + 1)[2]

    def entry(self, index):
        if not 1 <= index <= self.count:
            raise IndexError(index)
        position = index - 1
        offset = position - position % self.PAGE_SIZE
        if offset != self.offset or not self.rows:
            self.rows = self._block(offset)
            self.offset = offset
        if position - offset >= len(self.rows):
            raise sqlite3.OperationalError("O catálogo mudou. Abra-o novamente.")
        return self.rows[position - offset]

    def _block(self, offset):
        # Percursos seguidos retomam o índice pelo ID. G e Page Down usam a
        # extremidade mais perto do destino, mesmo após exclusões no meio.
        query = "SELECT id, address, label FROM favorite WHERE catalog = ?"
        length = min(self.PAGE_SIZE, self.count - offset)
        with closing(sqlite3.connect(self.database)) as db:
            if self.rows and offset == self.offset + self.PAGE_SIZE:
                return db.execute(query + " AND id > ? ORDER BY id LIMIT ?",
                                  (self.catalog, self.rows[-1][0], length)).fetchall()
            if self.rows and offset == self.offset - self.PAGE_SIZE:
                return db.execute(query + " AND id < ? ORDER BY id DESC LIMIT ?",
                                  (self.catalog, self.rows[0][0], length)).fetchall()[::-1]
            remaining = self.count - offset - length
            if remaining < offset:
                return db.execute(query + " ORDER BY id DESC LIMIT ? OFFSET ?",
                                  (self.catalog, length, remaining)).fetchall()[::-1]
            return db.execute(query + " ORDER BY id LIMIT ? OFFSET ?",
                              (self.catalog, length, offset)).fetchall()

    def find(self, query, start):
        # Preserve a busca Unicode do Webvox. O NOCASE do SQLite só cobre ASCII.
        with closing(sqlite3.connect(self.database)) as db:
            labels = db.execute("SELECT label FROM favorite WHERE catalog = ? ORDER BY id LIMIT -1 OFFSET ?",
                                (self.catalog, start - 1))
            return next((i for i, (label,) in enumerate(labels, start) if query in label.casefold()), None)


class CatalogDialog:
    """Interações de uma letra do dvForm e mensagens do Webvox."""

    def __init__(self, ui, presentation):
        self.ui = ui
        self.notice = presentation.notice

    def key(self):
        key = self.ui.key()
        self.ui.stop_speech()
        return key if len(key) > 1 else key.lower()

    def letter(self, letters):
        while True:
            key = self.key()
            if key == self.ui.dvcs.F8:
                self.ui.dvcs.falaHora()
            elif key == self.ui.dvcs.CONTROL_F8:
                self.ui.dvcs.falaDia()
            elif key.startswith(b"\0"):
                options = [(chr(code).upper() if code != 27 else "Escape", None) for code in letters]
                index = self.ui.popup("Seleção", options)
                return letters[index:index + 1] if index is not None else b"\x1b"
            elif key not in (b"\xde", b"\xdf"):
                if key.isalpha():
                    self.ui.echo_option(key)
                return key

    def confirm_delete(self, title):
        self.notice("delete_confirm", "Confirma a exclusão de")
        self.ui.write(title)
        return self.letter(b"sn")

    def beeps(self):
        for _ in range(3):
            self.ui.dvcs.sintBip()


class BookmarkBrowser:
    """Folheia a seleção ativa sem carregar todos os comentários."""

    def __init__(self, store, dialog, external):
        self.store = store
        self.dialog = dialog
        self.ui = dialog.ui
        self.external = external
        self.catalog = DEFAULT_CATALOG
        self.search = ""

    def select(self, catalog, page):
        self.catalog = catalog
        self.dialog.notice("browse_or_add", "Folhear ou adicionar?")
        choice = self.dialog.letter(b"fa\x1b")
        if choice == b"a":
            self.add(page)
        elif choice == b"f":
            return self.browse()

    def add(self, page):
        if page and page.get("url"):
            address = page["url"]
        else:
            self.dialog.notice("no_page", "Não existe página carregada.")
            self.dialog.notice("bookmark_address", "Qual o nome da página desejada?")
            address = self.ui.dvcs.sintReadln().strip()
        if address:
            self.dialog.notice("bookmark_comment", "Digite um comentário para esta seleção.")
            label = self.ui.dvcs.sintReadln().strip()
            if label:
                self.store.add(self.catalog, address, label)
                return
        self.dialog.notice("cancel", "Desistiu.")

    def browse(self):
        options = self.store.options(self.catalog)
        keys = self.ui.dvcs
        index = 0
        if options.count:
            self.dialog.notice("browse_catalog", "Use setas, G para ir a uma página, T para trazer, "
                               "I para informar ou A para apagar.")
        while options.count:
            key = self.dialog.key()
            if key == keys.ESC:
                return
            if key in (keys.CIMA, keys.BAIXO, keys.PAGEUP, keys.PAGEDOWN):
                index = self.move(options, index, key)
            elif key in (keys.F5, keys.CONTROL_F5):
                index = self.find(options, index, key == keys.F5)
            elif key == b"g":
                index = self.go_to(options, index)
            elif not 1 <= index <= options.count:
                if key in (keys.DIREITA, keys.ESQUERDA, b"\x00s", b"\x00t"):
                    keys.sintClek()
                elif key == b"i":
                    keys.sintBip()
            else:
                entry, address, label = options.entry(index)
                if key in (keys.ENTER, b"t"):
                    return bookmark_address(address)
                if key in (b"r", b"a", keys.F7):
                    choice = self.dialog.confirm_delete(label)
                    if choice == b"s":
                        self.store.remove(entry)
                        options = self.store.options(self.catalog)
                        if options.count:
                            self.dialog.notice("bookmark_removed", "Removido.")
                    else:
                        self.dialog.notice("ok", "OK.")
                        if choice == keys.ESC:
                            return
                elif key == b"\n" and self.external:
                    self.external(bookmark_address(address))
                    self.ui.write(label)
                elif key == b"i":
                    self.ui.write(address)
                elif key in (keys.ESQUERDA, keys.DIREITA):
                    self.ui.speak_native(label if key == keys.ESQUERDA else address)
                elif key in (b"\x00s", b"\x00t"):
                    self.ui.spell(label if key == b"\x00s" else address)
        self.dialog.notice("empty_catalog", "Não foram registradas páginas seletas.")

    def move(self, options, index, key):
        keys = self.ui.dvcs
        if key in (keys.PAGEUP, keys.PAGEDOWN):
            index = 1 if key == keys.PAGEUP else options.count
        else:
            index += 1 if key == keys.BAIXO else -1
            if not 1 <= index <= options.count:
                keys.sintBip()
                return 0 if index < 1 else options.count + 1
        self.ui.write(options.entry(index)[2])
        return index

    def find(self, options, index, prompt):
        if prompt:
            self.dialog.notice("find_prompt", "Qual o texto a buscar?")
            term = self.ui.dvcs.sintReadln()
            if not term:
                self.search = self.ui.dvcs.sintAmbiente("WEBVOX", "TEXTOBUSCADO").casefold()
                return index
            self.search = term.casefold()
        found = options.find(self.search, max(1, index if prompt else index + 1))
        if found is None:
            self.dialog.notice("find_missing", "Texto não encontrado após esta posição.")
            return index
        self.ui.write(options.entry(found)[2])
        return found

    def go_to(self, options, index):
        self.ui.write("Digite o número da página selecionada.")
        value = self.ui.dvcs.sintReadln().strip()
        if not value:
            self.dialog.notice("cancel", "Desistiu.")
            return index
        if not value.isdecimal() or not 1 <= int(value) <= options.count:
            self.ui.write("Página inexistente")
            return index
        number = int(value)
        self.ui.write(options.entry(number)[2])
        return number


def bookmark_address(value):
    address = value.strip().replace("\\", "/")
    if len(address) > 2 and address[1] == ":" and address[0].isalpha():
        return Path(address).as_uri()
    return address if ":" in address else "http://" + address


class BookmarkMenu:
    def __init__(self, store, ui, presentation, *, external=None, drafts=None, edit_process=None):
        self.store = store
        self.ui = ui
        self.presentation = presentation
        self.dialog = CatalogDialog(ui, presentation)
        self.browser = BookmarkBrowser(store, self.dialog, external)
        self.resume_index = 0
        self.drafts = drafts or store.database.parent / "edicoes"
        self.edit_process = edit_process or self._run_editor

    @property
    def search_term(self):
        return self.browser.search

    @search_term.setter
    def search_term(self, value):
        self.browser.search = value

    @property
    def resume_pending(self):
        return self.resume_index > 0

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
        initial = page["url"] if page else home_page(self.ui.dvcs.sintAmbiente) or self.preferred()
        value = self.ui.edit("Edite a página inicial. Deixe vazio para iniciar pelo menu.", initial)
        if value is None:
            return False
        address = value.strip()
        if not self.ui.save_home_page(address):
            return False
        try:
            self.store.set_preferred(address)
        except (OSError, sqlite3.Error, UnicodeError):
            self.ui.write("Página inicial salva. Não consegui atualizar a sugestão de endereço.")
        else:
            self.presentation.notice("ok", "Página inicial gravada." if address else "Página inicial removida.")
        return True

    def open(self, page, navigate, *, manage=False):
        try:
            position, self.resume_index = self.resume_index, 0
            names = self.store.index(manage=manage or position > 0)
            if names is None:
                address = self.browser.select(DEFAULT_CATALOG, page)
            else:
                address = self._catalogs(names, page, position)
        except (OSError, sqlite3.Error, UnicodeError) as error:
            self._error(error)
            return
        if address:
            return navigate(address)

    def browse(self):
        try:
            return self.browser.browse()
        except (OSError, sqlite3.Error, UnicodeError) as error:
            self._error(error)

    def _error(self, error):
        self.presentation.notice("write_error", "Problema no catálogo de páginas selecionadas.")
        self.ui.write(str(error))

    def _catalogs(self, names, page, position):
        keys = self.ui.dvcs
        if position:
            self._continue()
        elif names:
            self.presentation.notice("choose_catalog", "Escolha o catálogo de sua preferência com as setas, F1 ajuda.")
        else:
            self.presentation.notice("catalogs_empty", "Seu catálogo está vazio, F1 ajuda.")
        while True:
            key = self.dialog.key()
            if key == keys.ESC:
                return
            current = names[position - 1] if 1 <= position <= len(names) else None
            if key in (keys.BAIXO, keys.CIMA):
                position += 1 if key == keys.BAIXO else -1
                keys.sintBip()
                if position < 1:
                    position = 0
                    self.presentation.notice("catalog_first", "Primeiro.")
                elif position > len(names):
                    position = len(names) + 1
                    self.presentation.notice("catalog_last", "Último.")
                else:
                    self.ui.write(names[position - 1])
                continue
            if key.startswith(b"\0"):
                if key == keys.F1:
                    self._catalog_help()
                elif key == keys.INSERT:
                    self._import()
                    names = self.store.index(manage=True)
                elif key == keys.F2 and current:
                    self._rename(current)
                    names = self.store.index(manage=True)
                continue
            if key in (b"\xde", b"\xdf"):
                continue
            if key.isalpha():
                self.ui.echo_option(key)
            if key == keys.ENTER:
                if current:
                    address = self.browser.select(current, page)
                    if address:
                        # A leitura acontece fora deste laço e pode carregar a página em segundo plano.
                        self.resume_index = position
                        return address
                else:
                    self.presentation.notice("catalog_no_selection", "Não existe nenhum catálogo selecionado.")
            elif key == b"t":
                self.dialog.beeps()
                self.presentation.notice("catalog_count_begin", "Existem")
                self.ui.write(str(len(names)))
                self.presentation.notice("catalog_count_end", "catálogos a serem listados.")
            elif key == b"c":
                self._create()
                names = self.store.index(manage=True)
            elif key in (b"a", b"r"):
                if current:
                    self._delete(current)
                    names = self.store.index(manage=True)
                else:
                    self.presentation.notice("no_catalog", "Não existe nenhum catálogo selecionado.")
            elif key == b"e":
                if current:
                    self.edit_catalog(current)
            else:
                self.presentation.notice("catalog_invalid", "Opção inválida, use as setas, F1 ajuda.")
            self._continue()

    def _continue(self):
        self.presentation.notice("catalog_continue", "Continue selecionando ou tecle Escape para sair.")

    def _create(self):
        self.presentation.notice("catalog_name", "Qual será o nome deste novo catálogo?")
        name = self.ui.dvcs.sintReadln().strip()
        if name:
            if name in self.store.catalogs():
                self.ui.write("Já existe um catálogo com esse nome.")
                return
            self.store.create(name)
            self.dialog.beeps()
            self.ui.write(name)
            self.presentation.notice("catalog_created", "foi criado.")

    def _delete(self, name):
        if self.dialog.confirm_delete(name) == b"s":
            self.store.delete(name)
            if self.browser.catalog == name:
                self.browser.catalog = DEFAULT_CATALOG
            self.dialog.beeps()
            self.ui.write(name)
            self.presentation.notice("catalog_deleted", "foi excluído.")

    def _rename(self, name):
        title = self.ui.edit("Novo nome do catálogo.", name)
        if title and title.strip():
            title = title.strip()
            if not self.store.rename(name, title):
                self.ui.write("Já existe um catálogo com esse nome.")
            elif self.browser.catalog == name:
                self.browser.catalog = title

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

    def edit_catalog(self, catalog):
        self.drafts.mkdir(parents=True, exist_ok=True)
        draft = Path(mkdtemp(prefix="catalogo-", dir=self.drafts)) / "webselec.ini"
        previous = self.store.export_catalog(catalog, draft)
        with draft.open("rb") as source:
            original = file_digest(source, "sha256").digest()
        reader = editor_command(self.ui.dvcs.sintAmbiente)
        try:
            self.edit_process([reader, str(draft)])
        except OSError:
            self.presentation.notice("editor_error", f"Editor indisponível. Cópia em {draft}.")
            return
        with draft.open("rb") as source:
            if file_digest(source, "sha256").digest() == original:
                return
        try:
            with closing(iter_bookmarks(draft, edited=True)) as entries:
                first = next(entries, None)
                if first is None and previous[0] and not self.ui.confirm(
                        "O arquivo está vazio. Remover todas as páginas deste catálogo?"):
                    return
                rows = chain((first,), entries) if first else ()
                if not self.store.replace_entries(catalog, previous, rows):
                    self.presentation.notice("write_error", f"O catálogo mudou durante a edição. Cópia em {draft}.")
        except ValueError as error:
            self._error(error)

    def _run_editor(self, arguments):
        with subprocess.Popen(arguments) as process:
            while process.poll() is None:
                # keyPressed mantém a janela do DVCS respondendo enquanto o editor está aberto.
                self.ui.waiting()
                try:
                    process.wait(timeout=0.05)
                except subprocess.TimeoutExpired:
                    continue

    def _import(self):
        path = self.ui.edit("Caminho do arquivo de páginas selecionadas, como webselec.ini.")
        if not path:
            return
        path = Path(path.strip()).expanduser()
        count = self.store.import_file(path)
        if count is not None:
            self.ui.write(f"{count} páginas importadas para {path.stem}.")
        else:
            self.presentation.notice("empty_catalog", "O arquivo não contém páginas selecionadas.")
