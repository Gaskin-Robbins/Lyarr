// All URLs are relative so the UI also works behind a path-prefixing reverse proxy.
const $ = (id) => document.getElementById(id);
let books = [];
let current = null;
let voices = [];
let timer = null;
const player = new Audio();

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

async function api(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  }
  return response;
}

const json = async (url, body) => (await api(url, body === undefined ? undefined : {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
})).json();

function fail(error) {
  $("error").textContent = error ? error.message : "";
  $("error").hidden = !error;
}

const guard = (action) => async (...args) => {
  fail(null);
  try { await action(...args); } catch (error) { fail(error); }
};

function renderLibrary() {
  const filter = $("search").value.toLowerCase();
  const shown = books.filter((b) => b.path.toLowerCase().includes(filter));
  $("library").replaceChildren(...shown.map((book) => {
    const button = el("button", { type: "button", className: current?.id === book.id ? "active" : "" },
      el("div", { textContent: book.name }),
      el("div", { className: "muted", textContent: [book.folder === "." ? "" : book.folder, book.status]
        .filter(Boolean).join(" · ") }));
    button.onclick = guard(() => open(book));
    return el("li", {}, button);
  }));
  if (!shown.length) $("library").append(el("li", { className: "muted", textContent: "No EPUB files found." }));
}

async function loadLibrary() {
  books = await json("api/library");
  renderLibrary();
}

async function open(book) {
  if (book.status) await show(await json(`api/projects/${book.id}`), true);
  else await analyze(book.path);
}

const useOllama = () => $("use-ollama").checked;

async function analyze(path) {
  await show(await json("api/projects", { path, use_ollama: useOllama() }), true);
  await loadLibrary();
}

const busy = (state) => ["queued", "analyzing", "compiling"].includes(state.status);

async function show(state, fresh) {
  const needsCast = fresh || current?.id !== state.id || !current.cast || current.status === "analyzing"
    || current.status === "queued" && !$("cast").children.length;
  current = state;
  $("empty").hidden = true;
  $("project").hidden = false;
  $("title").textContent = state.book?.title || state.name;
  $("byline").textContent = state.book ? [state.book.author,
    state.book.series && `${state.book.series} ${state.book.series_index}`].filter(Boolean).join(" · ") : "";
  $("method").textContent = state.cast ? `Characters identified: ${state.method}. ${state.notice}` : "";
  $("status").hidden = !busy(state) && state.status !== "cancelled";
  $("message").textContent = state.message || "";
  $("cancel").hidden = !busy(state);
  $("bar").hidden = !busy(state);
  if (state.total) Object.assign($("bar"), { max: state.total, value: state.done });
  else $("bar").removeAttribute("value");
  $("compile").disabled = busy(state);
  $("reanalyze").disabled = busy(state);
  if (state.status === "error") fail(new Error(state.error));
  $("result").hidden = state.status !== "done";
  if (state.status === "done") {
    $("output").textContent = state.output;
    $("files").replaceChildren(...state.files.map((name) => el("li", {},
      el("a", { href: `api/projects/${state.id}/files/${encodeURIComponent(name)}`, textContent: name }))));
  }
  $("review").hidden = !state.cast || state.status === "analyzing";
  if (!state.cast) $("cast").replaceChildren();
  else if (needsCast) await renderReview(state);
  clearTimeout(timer);
  if (busy(state)) timer = setTimeout(guard(poll), 1200);
}

async function poll() {
  const id = current.id;
  const state = await json(`api/projects/${id}`);
  if (current.id !== id) return;
  await show(state, false);
  if (!busy(state)) await loadLibrary();
}

function voiceControl(character, chosen) {
  const [model, speaker = "0"] = chosen.split("#");
  const select = el("select", { ariaLabel: `Voice for ${character.name}` });
  const groups = [["Recommended", (v) => v.recommended], ["More voices", (v) => !v.recommended]];
  for (const [label, test] of groups) {
    const list = voices.filter(test);
    if (!list.length) continue;
    select.append(el("optgroup", { label }, ...list.map((v) => el("option", {
      value: v.id, textContent: [v.label, v.gender, v.speakers > 1 && `${v.speakers} speakers`]
        .filter(Boolean).join(" · "),
    }))));
  }
  select.value = model;
  const number = el("input", { type: "number", min: 0, value: speaker, title: "Speaker number",
    ariaLabel: `Speaker number for ${character.name}` });
  const sync = () => {
    const count = voices.find((v) => v.id === select.value)?.speakers || 1;
    number.hidden = count < 2;
    number.max = count - 1;
    if (Number(number.value) >= count) number.value = 0;
  };
  select.onchange = sync;
  sync();
  const value = () => number.hidden ? select.value : `${select.value}#${Number(number.value) || 0}`;
  const listen = el("button", { type: "button", className: "ghost", textContent: "▶ Preview" });
  listen.onclick = guard(async () => {
    listen.disabled = true;
    listen.textContent = "Loading…";
    try {
      const response = await api("api/voices/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voice: value(), speed: Number($("speed").value) || 1, language: current.book.language,
          text: (character.samples[0] || `Hello, I will read the part of ${character.name}.`).slice(0, 200),
        }),
      });
      URL.revokeObjectURL(player.src);
      player.src = URL.createObjectURL(await response.blob());
      await player.play();
    } finally {
      listen.disabled = false;
      listen.textContent = "▶ Preview";
    }
  });
  const node = el("div", { className: "voice" }, select, number, listen);
  node.dataset.character = character.id;
  node.voice = value;
  return node;
}

async function renderReview(state) {
  voices = await json(`api/voices?language=${encodeURIComponent(state.book.language)}`);
  $("cast").replaceChildren(...state.cast.map((c, index) => {
    const meter = el("div", { className: "meter" }, el("span"));
    meter.firstChild.style.width = `${c.share}%`;
    const detail = [c.gender, c.first_person && "first-person narrator",
      c.aliases.length && `also: ${c.aliases.join(", ")}`].filter(Boolean).join(" · ");
    return el("tr", {},
      el("td", { textContent: index + 1 }),
      el("td", { className: "sample" },
        el("div", { className: "name", textContent: c.name }),
        el("div", { className: "muted", textContent: detail }),
        el("div", { textContent: c.samples[0] || "" })),
      el("td", {}, meter, el("div", { className: "muted",
        textContent: `${c.share}% · ${c.words} words · ${c.lines} passages` })),
      el("td", {}, voiceControl(c, state.voices[c.id])));
  }));
  const front = /copyright|contents|also by|license|title page/i;
  $("chapters").replaceChildren(...state.chapters.map((c) => el("li", {}, el("label", {},
    el("input", { type: "checkbox", value: c.idx, checked: !front.test(c.title) }),
    ` ${c.title} `, el("span", { className: "muted", textContent: `(${c.words} words)` })))));
}

$("compile").onclick = guard(async () => {
  const chosen = {};
  for (const node of document.querySelectorAll(".voice")) chosen[node.dataset.character] = node.voice();
  const chapters = [...document.querySelectorAll("#chapters input:checked")].map((i) => Number(i.value));
  if (!chapters.length) throw new Error("Select at least one chapter.");
  await show(await json(`api/projects/${current.id}/compile`, {
    voices: chosen, chapters, speed: Number($("speed").value) || 1, format: $("format").value,
  }), false);
  await loadLibrary();
});
$("cancel").onclick = guard(() => json(`api/projects/${current.id}/cancel`, {}));
$("reanalyze").onclick = guard(async () => {
  const book = books.find((b) => b.id === current.id);
  await analyze(book ? book.path : current.source);
});
$("search").oninput = renderLibrary;
$("rescan").onclick = guard(loadLibrary);
$("upload").onchange = guard(async () => {
  const file = $("upload").files[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  const response = await api(`api/upload?use_ollama=${useOllama()}`, { method: "POST", body: form });
  $("upload").value = "";
  await show(await response.json(), true);
  await loadLibrary();
});

guard(async () => {
  const config = await json("api/config");
  $("library-path").textContent = config.library;
  if (config.ollama.enabled) {
    $("ollama-row").hidden = false;
    $("ollama-row").querySelector("span").textContent = `Use Ollama (${config.ollama.model}) to identify speakers`;
  } else {
    $("use-ollama").checked = false;
  }
  await loadLibrary();
})();
