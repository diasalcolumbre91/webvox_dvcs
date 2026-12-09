// Executado no documento que recebeu o comando de teclado do Webvox.
const [documentId, address, action, step, needsKeyboardGesture] = arguments;
if (String(performance.timeOrigin) !== documentId || location.href !== address) {
    return {status: "stale"};
}

const elements = [...document.querySelectorAll(action === "autoplay" ? "video" : "video, audio")];
const key = Symbol.for("webvox.media");
const previous = window[key];
const player = elements.find(node => !node.paused && !node.ended) ??
    (elements.includes(previous) ? previous : elements.find(node => node.currentSrc)) ?? elements[0];
if (!player) return {status: "missing"};
window[key] = player;

if (action === "autoplay") {
    const toggle = document.querySelector(".ytp-autonav-toggle-button[aria-checked]");
    if (toggle) {
        const checked = toggle.getAttribute("aria-checked");
        (toggle.closest("button") ?? toggle).click();
        return new Promise(resolve => {
            const deadline = performance.now() + 600;
            function inspect() {
                const current = document.querySelector(".ytp-autonav-toggle-button[aria-checked]")?.getAttribute("aria-checked");
                if (current && current !== checked) {
                    resolve({status: current === "true" ? "autoplay_enabled" : "autoplay_disabled"});
                } else if (performance.now() >= deadline) {
                    resolve({status: "autoplay_unavailable"});
                } else {
                    setTimeout(inspect, 25);
                }
            }
            inspect();
        });
    }
    if (player.matches("video") && !/(^|\.)youtube\.com$/u.test(location.hostname)) {
        player.autoplay = !player.autoplay;
        return {status: player.autoplay ? "autoplay_enabled" : "autoplay_disabled"};
    }
    return {status: "autoplay_unavailable"};
}

function state(status) {
    return {
        status,
        position: Math.max(0, Math.floor(player.currentTime)),
        volume: Math.round(player.volume * 100),
        muted: player.muted,
    };
}

function play() {
    let timer;
    const started = player.play().then(() => state("playing"), () => state("play_error"));
    const waiting = new Promise(resolve => { timer = setTimeout(() => resolve(state("buffering")), 1500); });
    return Promise.race([started, waiting]).finally(() => clearTimeout(timer));
}

if (action === "toggle") {
    if (!player.paused && !player.ended) {
        player.pause();
        return state("paused");
    }
    if (!needsKeyboardGesture) return play();

    const requestKey = Symbol.for("webvox.media.key");
    const body = document.body;
    const focus = document.activeElement;
    const tabindex = body.getAttribute("tabindex");
    const controller = new AbortController();
    const request = {
        result: null,
        restore() {
            controller.abort();
            if (tabindex === null) body.removeAttribute("tabindex");
            else body.setAttribute("tabindex", tabindex);
            focus?.focus({preventScroll: true});
        },
    };
    window[requestKey] = request;
    body.tabIndex = -1;
    body.focus({preventScroll: true});
    window.addEventListener("keydown", event => {
        if (!event.isTrusted || event.key !== " ") return;
        event.preventDefault();
        event.stopImmediatePropagation();
        controller.abort();
        request.result = play();
    }, {capture: true, signal: controller.signal});
    return {status: "awaiting_key"};
}
if (action === "seek") {
    const ranges = player.seekable;
    const target = player.currentTime + step;
    // Em transmissões ao vivo ou com lacunas, use o ponto acessível mais próximo.
    let closest = null;
    for (let index = 0; index < ranges.length; index++) {
        const first = ranges.start(index);
        const last = ranges.end(index);
        if (first === last) continue;
        const candidate = Math.max(first, Math.min(target, last));
        if (closest === null || Math.abs(candidate - target) < Math.abs(closest - target)) closest = candidate;
    }
    if (closest === null) return state("seek_unavailable");
    player.currentTime = closest;
    return state("position");
}
if (action === "volume") {
    player.volume = Math.max(0, Math.min(100, Math.round(player.volume * 100) + step)) / 100;
    return state("volume");
}
player.muted = !player.muted;
return state("mute");
