// Executado pelo WebDriver no documento atual. A ordem segue o DOM renderizado.
const store = Symbol.for("webvox.reader");
const state = window[store] ??= {
    document: String(performance.timeOrigin),
    ids: new WeakMap(),
    next: 0,
    revision: 0,
    snapshot: 0,
    roots: new WeakSet(),
};
const dirty = () => state.revision++;
const observer = state.observer ??= new MutationObserver(dirty);
function watch(root) {
    if (!state.roots.has(root)) {
        state.roots.add(root);
        observer.observe(root, {attributes: true, childList: true, characterData: true, subtree: true});
        for (const type of ["input", "change", "slotchange", "load"]) root.addEventListener(type, dirty, true);
    }
}
watch(document);
const before = [state.revision, location.href, window.navigation?.currentEntry?.key, document.readyState,
    innerWidth, innerHeight].join("\n");
if (arguments[0] && arguments[0] === state.version && state.before === before &&
    performance.now() - state.built < 5000) return null;
state.before = before;
state.built = performance.now();
state.version = `${state.document}:${++state.snapshot}`;
state.nodes = new Map();

const items = [];
const positions = {};
const quickPositions = {};
const controls = [];
const formAlerts = new Set();
const accessKeys = {};
const readingLines = [];
const actionable = new Set(["link", "button", "edit", "select", "toggle", "frame"]);
let line = 0;
let pieces = [];
let tags = [];
let anchors = [];
const compact = value => String(value ?? "").replace(/\s+/gu, " ").trim();
const hiddenTypes = new Set(["hidden"]);
const blocks = new Set(["ADDRESS", "ARTICLE", "ASIDE", "BLOCKQUOTE", "DD", "DIV",
    "DL", "DT", "FIGCAPTION", "FIGURE", "FOOTER", "HEADER", "LI", "MAIN", "NAV",
    "P", "PRE", "SECTION", "TD", "TH", "TR"]);
const skipped = new Set(["SCRIPT", "STYLE", "TEMPLATE", "NOSCRIPT", "HEAD"]);
const audibleTags = new Set(["CENTER", "P", "B", "I", "HR", "MARQUEE", "CAPTION",
    "IMG", "UL", "OL", "AREA HREF", "FRAMESET", "FORM", "INPUT", "SELECT"]);
const typeLabels = {
    checkbox: "caixa de seleção", radio: "botão de opção", password: "campo de senha",
    submit: "Enviar", reset: "Limpar", button: "botão",
    textarea: "campo de texto multilinha", file: "arquivo",
};
const landmarkRoles = new Set(["banner", "complementary", "contentinfo", "main", "navigation", "search"]);
const loginLabels = new Set(["entrar", "acessar", "fazer login", "iniciar sessão", "login", "log in", "sign in"]);
const confirmationLabels = new Set(["confirmar", "continuar", "verificar", "confirm", "continue", "verify"]);
const codeField = 'input[autocomplete~="one-time-code" i]';

function markQuick(kind, index = items.length) {
    (quickPositions[kind] ??= new Set()).add(index);
}

function stableId(node) {
    if (!state.ids.has(node)) state.ids.set(node, ++state.next);
    return state.ids.get(node);
}

function push(node, kind, text, data = {}) {
    const id = stableId(node);
    state.nodes.set(id, node);
    // A chave baseada no nó sobrevive a inserções em outros trechos. A descrição
    // semântica permite recuperar o item quando o site recria nós equivalentes.
    const host = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    const ownId = host?.id ?? "";
    const named = host?.closest("[id]")?.id;
    const semantic = [
        kind, named ?? "", host?.tagName ?? "", host?.getAttribute("name") ?? "",
        data.href ?? "", ownId && kind !== "text" ? "" : text,
    ];
    (positions[kind] ??= []).push(items.length);
    if (data.inputType === "checkbox") markQuick("checkbox");
    if (host?.closest('[aria-invalid="spelling"]')) markQuick("spelling");
    if (actionable.has(kind)) controls.push(items.length);
    readingLines.push(line);
    items.push({id: kind + ":" + id, node: id, document: state.document, kind, text, tags, anchors, key: JSON.stringify(semantic),
        htmlId: ownId, htmlTag: host?.tagName ?? "", ...data});
    tags = [];
    anchors = [];
}

function textPiece(node) {
    pieces.push({node, value: node.nodeValue});
}

function flush() {
    const content = compact(pieces.map(piece => piece.value).join(""));
    if (content) push(pieces.find(piece => compact(piece.value)).node, "text", content);
    pieces = [];
}

function visibleText(element) {
    return compact(element.innerText ?? element.textContent);
}

function name(element) {
    const root = element.getRootNode();
    const fromIds = compact(element.getAttribute("aria-labelledby")).split(" ")
        .map(id => root.getElementById?.(id)?.textContent).filter(Boolean).join(" ");
    const fromLabels = [...(element.labels ?? [])].map(visibleText).join(" ");
    return compact(fromIds) || compact(element.getAttribute("aria-label")) ||
        compact(fromLabels) || (
            element instanceof HTMLInputElement
                ? (["button", "submit", "reset"].includes(element.type) ? element.value : "") ||
                  element.alt || ""
                : (element.tagName === "FORM" || element.getAttribute("role") === "form" ? "" : visibleText(element)) ||
                  compact([...element.querySelectorAll("img[alt]")].map(image => image.alt).join(" "))
        ) || compact(element.getAttribute("alt")) || compact(element.title) || compact(element.getAttribute("placeholder"));
}

function editorHelper(element) {
    if (element.getAttribute("tabindex") !== "-1" || element.hasAttribute("role") ||
        element.hasAttribute("aria-label") || element.hasAttribute("aria-labelledby")) return false;
    const rect = element.getBoundingClientRect();
    if (rect.width > 1 || rect.height > 1 || (rect.right >= 0 && rect.bottom >= 0)) return false;
    return [...element.parentNode.children].some(sibling =>
        sibling !== element && sibling.isContentEditable && sibling.getClientRects().length > 0);
}

function editorText(element) {
    // Um parágrafo vazio com BR ocupa uma linha. innerText no pai duplica a separação dos P.
    const children = [...element.childNodes];
    // Em um bloco inicialmente vazio o navegador pode deixar a primeira linha como texto direto.
    const first = children[0]?.nodeType === Node.TEXT_NODE ? 1 : 0;
    const blocks = children.slice(first);
    if (blocks.length && blocks.every(child => ["P", "DIV"].includes(child.nodeName))) {
        const lines = blocks.map(child => child.innerText === "\n" ? "" : child.innerText);
        if (first) lines.unshift(children[0].data);
        return lines.join("\n");
    }
    return element.innerText === "\n" ? "" : element.innerText;
}

function loginButton(element, label) {
    // O envio visível pode ser um botão ARIA, com o submit nativo oculto.
    // Não transforme outros comandos, como Mostrar senha, em atalhos de envio.
    const action = label.toLowerCase();
    if (!loginLabels.has(action) && !confirmationLabels.has(action)) return false;
    const form = element.form ?? element.closest('form, [role="form"]');
    if (!form) return false;
    if (confirmationLabels.has(action)) return !!form.querySelector(codeField);
    return !!form.querySelector('input[type="password" i], input[autocomplete~="username" i], input[autocomplete~="current-password" i]');
}

function itemForControl(element, tag, role) {
    const disabled = element.matches(":disabled") || element.getAttribute("aria-disabled") === "true";
    const label = name(element);
    if (tag === "A" || tag === "AREA" || role === "link") {
        tags.push(tag === "AREA" ? "AREA HREF" : "A HREF");
        const nativeLink = element.hasAttribute("href");
        const shortcuts = nativeLink && !disabled && element.getAttribute("accesskey");
        if (shortcuts) {
            for (const letter of shortcuts.toLowerCase().split(/[\t\n\f\r ]+/u)) {
                if (/^[a-z]$/u.test(letter)) accessKeys[letter] ??= items.length;
            }
        }
        const href = element.href ?? "";
        push(element, "link", label || href || "Sem descrição", {href, disabled, nativeLink});
        return true;
    }
    if (tag === "SELECT") {
        tags.push("SELECT");
        const choices = [...element.options].map(option => {
            const node = stableId(option);
            state.nodes.set(node, option);
            return {node, document: state.document, text: compact(option.label), disabled: option.matches(":disabled"),
                selected: option.selected};
        });
        push(element, "select", label || element.name || "Lista de seleção",
            {choices, multiple: element.multiple, disabled});
        return true;
    }
    if (tag === "INPUT" || tag === "TEXTAREA") {
        const inputType = tag === "INPUT" ? element.type : "textarea";
        if (tag === "INPUT") tags.push("INPUT");
        const toggles = ["checkbox", "radio"];
        const buttons = ["button", "image", "reset", "submit"];
        const kind = toggles.includes(inputType) ? "toggle" :
            buttons.includes(inputType) ? "button" : "edit";
        const oneTimeCode = kind === "edit" && element.matches(codeField);
        const fallback = oneTimeCode ? "Código de verificação" : element.name || typeLabels[inputType] || "Campo de texto";
        push(element, kind, label || fallback, {
            inputType, disabled, readOnly: element.readOnly,
            ...(kind === "button" && inputType !== "reset" && loginButton(element, label) && {loginButton: true}),
            ...(oneTimeCode && {oneTimeCode: true}),
            maxLength: element.maxLength >= 0 ? element.maxLength : null,
            inlineSearch: element.getAttribute("aria-multiline") !== "true" &&
                (role === "searchbox" || (inputType === "textarea" &&
                    (role === "combobox" || element.closest('[role="search"]') !== null || element.name === "q" &&
                        /^(www\.)?google\.com(\.br)?$/u.test(location.hostname)))),
            checked: toggles.includes(inputType) && element.checked,
            value: kind === "edit" && !oneTimeCode && inputType !== "password" && inputType !== "file" ? element.value : "",
        });
        return true;
    }
    if (tag === "BUTTON" || tag === "SUMMARY" || role === "button" ||
        role === "checkbox" || role === "radio" || role === "switch") {
        const toggle = ["checkbox", "radio", "switch"].includes(role);
        const inputType = (tag === "BUTTON" ? element.type : role) || "button";
        push(element, toggle ? "toggle" : "button", label || "Botão", {
            inputType,
            ...(!toggle && tag !== "SUMMARY" && inputType !== "reset" && loginButton(element, label) && {loginButton: true}),
            checked: element.getAttribute("aria-checked") === "true", disabled,
        });
        return true;
    }
    if (element.isContentEditable && !element.parentElement?.isContentEditable) {
        // O Quill usa um segundo nó editável só para copiar e colar.
        if (editorHelper(element)) return true;
        const title = element.hasAttribute("aria-label") || element.hasAttribute("aria-labelledby") ?
            label : element.title || element.getAttribute("data-placeholder");
        push(element, "edit", title || "Campo de edição", {
            inputType: "contenteditable", multiline: element.getAttribute("aria-multiline") !== "false",
            value: editorText(element), disabled, readOnly: element.getAttribute("aria-readonly") === "true",
        });
        return true;
    }
    return false;
}

function visit(node) {
    if (node.nodeType === Node.TEXT_NODE) {
        const parent = node.parentElement;
        if (!parent || getComputedStyle(parent).visibility === "visible") textPiece(node);
        return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    const tag = node.tagName.toUpperCase();
    const role = node.getAttribute("role");
    if (skipped.has(tag) || node.hidden || node.inert ||
        node.getAttribute("aria-hidden") === "true" ||
        (tag === "INPUT" && hiddenTypes.has(node.type))) return;
    const style = getComputedStyle(node);
    if (style.contentVisibility === "hidden") return;
    if (style.display === "none") {
        const map = tag === "AREA" ? node.closest("map[name]") : null;
        if (!map || !Array.from(map.getRootNode().querySelectorAll("img[usemap]")).some(
            image => image.getAttribute("usemap") === "#" + map.name &&
                image.getClientRects().length && getComputedStyle(image).visibility === "visible"
        )) return;
    }
    const heading = /^H[1-6]$/u.test(tag) || role === "heading";
    const paragraph = tag === "P" || role === "paragraph";
    const level = heading ? Number(node.getAttribute("aria-level")) || Number(tag.slice(1)) || 2 : 0;
    const annotation = ["INS", "DEL"].includes(tag) || role === "comment";
    const control = (["INPUT", "TEXTAREA", "SELECT", "BUTTON", "SUMMARY"].includes(tag) ||
        (["A", "AREA"].includes(tag) && node.hasAttribute("href")) ||
        ["link", "button", "checkbox", "radio", "switch"].includes(role) ||
        (node.isContentEditable && !node.parentElement?.isContentEditable));
    const form = tag === "FORM" || role === "form";
    const alert = role === "alert" && node.getAttribute("aria-live") !== "off" ||
        node.getAttribute("aria-live") === "assertive";
    const separates = form || alert || heading || paragraph || annotation || control || blocks.has(tag) ||
        ["block", "flex", "grid", "list-item", "table"].includes(style.display) ||
        ["BR", "FORM", "HR", "IFRAME", "FRAME"].includes(tag);
    const visible = style.visibility === "visible";
    const anchor = visible && (node.id || (tag === "A" && node.getAttribute("name")));
    if (separates || anchor) flush();
    const first = items.length;
    if (anchor) anchors.push(anchor);
    if (visible) {
        if (paragraph) line += 2;
        if (tag === "BR") line++;
        if (control && itemForControl(node, tag, role)) return;
        if (audibleTags.has(tag)) tags.push(tag);
        if (heading) {
            const label = name(node);
            // Um título pode conter um elo ou outro controle que também deve ser alcançável.
            if (!node.querySelector("a[href],button,input,select,textarea,[role=button],[role=link]")) {
                if (label) {
                    markQuick("heading");
                    markQuick("heading" + level);
                    push(node, "heading", label, {headingLevel: level});
                }
                return;
            }
        }
        if (form) push(node, "form", compact(name(node)) || "Formulário");
        if (tag === "IMG") {
            const alt = name(node);
            if (alt) {
                flush();
                push(node, "image", alt);
            }
            return;
        }
        if (tag === "HR") {
            push(node, "separator", "Separador");
            return;
        }
        if (tag === "FRAMESET") push(node, "frameset", "Divisões da página");
        if (tag === "IFRAME" || tag === "FRAME") {
            push(node, "frame", node.title || node.name || "Quadro incorporado", {href: node.src});
            return;
        }
        if (["VIDEO", "AUDIO", "EMBED", "OBJECT"].includes(tag)) {
            flush();
            markQuick("embedded");
            push(node, "media", name(node) || ({VIDEO: "Vídeo", AUDIO: "Áudio"}[tag] ?? "Objeto incorporado"));
            return;
        }
    }
    const detailEnd = visible && (form || ["B", "I", "CENTER", "MARQUEE"].includes(tag));
    if (node.shadowRoot) watch(node.shadowRoot);
    let children = node.shadowRoot?.childNodes ?? node.childNodes;
    if (tag === "SLOT") children = node.assignedNodes({flatten: true}).length
        ? node.assignedNodes({flatten: true}) : children;
    if (tag === "DETAILS" && !node.open) {
        children = [...children].filter(child => child.tagName === "SUMMARY").slice(0, 1);
    }
    for (const child of children) visit(child);
    if (separates) flush();
    if (visible && items.length > first) {
        if (alert) {
            // Use apenas texto já presente na leitura, sem valores de campos ou conteúdo oculto.
            const notice = items.slice(first).filter(item => item.kind === "text" || item.kind === "heading")
                .map(item => item.text).join(" ");
            if (notice) formAlerts.add(notice);
        }
        if (heading) {
            markQuick("heading", first);
            markQuick("heading" + level, first);
        }
        if (paragraph) {
            markQuick("paragraph", first);
            for (let i = first; i < items.length; i++) {
                if (items[i].kind === "text") items[i].paragraph = true;
            }
        }
        if (annotation) markQuick("annotation", first);
        if (["application", "dialog"].includes(role)) markQuick("embedded", first);
        if (landmarkRoles.has(role) || ["ASIDE", "MAIN", "NAV", "SEARCH"].includes(tag) ||
            (["HEADER", "FOOTER"].includes(tag) && !node.parentElement?.closest("article,aside,main,nav,section")) ||
            (["region", "form"].includes(role) && name(node))) markQuick("landmark", first);
    }
    if (detailEnd) {
        tags.push(form ? "/FORM" : "/" + tag);
        if (form) push(node, "form_end", "Fim do formulário");
    }
}

const title = compact(document.title);
tags.push("HTML");
if (title) tags.push("TITLE");
push(document.documentElement, "title", title || "Início da página");
if (title) tags.push("/TITLE");
tags.push("/HEAD");
if (document.body) visit(document.body);
flush();
tags.push("/HTML");
push(document.documentElement, "end", "Fim da página");
const status = performance.getEntriesByType("navigation")[0]?.responseStatus;
const page = {document: state.document, url: location.href, entry: window.navigation?.currentEntry?.key,
    title, items, status, mime: document.contentType, version: state.version, positions, controls, accessKeys, readingLines,
    formAlerts: [...formAlerts],
    quickPositions: Object.fromEntries(Object.entries(quickPositions).map(([key, values]) => [key, [...values].sort((a, b) => a - b)])),
    top: window === window.top};

// Só o cliente que conserva o mapa anterior pede atualizações parciais.
// Os índices sempre descrevem a sequência completa, inclusive após inserções.
if (arguments[1] === true && items.length >= 256) {
    const prior = state.previousItems;
    const compare = prior && prior.version === arguments[0];
    const index = new Map();
    const changes = [];
    let range;
    for (let i = 0; i < items.length; i++) {
        const row = JSON.stringify(items[i]);
        index.set(row, i);
        if (!compare) continue;
        // Cada trecho intacto vira [início, fim exclusivo] no mapa anterior.
        // Um item alterado ou novo é enviado com todos os atributos.
        const position = prior.index.get(row);
        if (position === undefined) {
            range = null;
            changes.push(items[i]);
        } else if (range && range[1] === position) {
            range[1]++;
        } else {
            range = [position, position + 1];
            changes.push(range);
        }
    }
    state.previousItems = {version: state.version, index};
    if (compare) {
        page.baseVersion = prior.version;
        page.items = changes;
    }
} else {
    state.previousItems = null;
}
return page;
