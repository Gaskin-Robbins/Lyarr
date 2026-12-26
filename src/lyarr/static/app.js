// All URLs are relative so the UI also works behind a path-prefixing reverse proxy.
const $ = (id) => document.getElementById(id);
let books = [];
let current = null;
let timer = null;
let activePreview;
let compileFeedback;
const providerLabels = { piper: "Piper", kokoro: "Kokoro", all: "All providers" };
const pendingSaves = new Set();
const statusLabel = { "": "Not analyzed", queued: "Queued", analyzing: "Analyzing",
  ready: "Ready for review", compiling: "Compiling", done: "Done", error: "Error", cancelled: "Cancelled" };

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

async function api(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = Array.isArray(body.detail) ? body.detail.map(({ loc, msg }) => {
      const field = loc?.at(-1);
      return field === "speed" ? speedError() : [field, msg].filter(Boolean).join(": ");
    }).filter(Boolean).join(". ") : body.detail;
    throw new Error(typeof detail === "string" && detail ? detail : `Request failed (${response.status})`);
  }
  return response;
}

const json = async (url, body, method = "POST") => (await api(url, body === undefined ? undefined : {
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
})).json();

function reveal(id) {
  $(id).scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
    block: "nearest" });
}

function fail(error, visible = false) {
  $("error").textContent = error ? error.message : "";
  $("error").hidden = !error;
  if (error && visible) reveal("error");
}

const guard = (action, clear = true) => async (...args) => {
  if (clear) fail(null);
  try { await action(...args); } catch (error) { fail(error, true); }
};

const speedError = () => `Enter a speed between ${$("speed").min} and ${$("speed").max}×.`;
function speed() {
  const input = $("speed");
  if (!input.value || Number(input.value) < Number(input.min) || Number(input.value) > Number(input.max)) {
    throw new Error(speedError());
  }
  return input.valueAsNumber;
}

const count = (amount, unit) => `${amount} ${unit}${amount === 1 ? "" : "s"}`;

function renderLibrary() {
  const filter = $("search").value.trim().toLowerCase();
  const status = $("status-filter").value;
  $("clear-filters").hidden = !filter && status === "all";
  const shown = books.filter((b) => (status === "all" || b.status === status)
    && [b.title, b.author, b.path].some((text) => text?.toLowerCase().includes(filter)));
  $("library").replaceChildren(...shown.map((book) => {
    const button = el("button", { type: "button", className: current?.id === book.id ? "active" : "" },
      el("div", { textContent: book.title || book.name }),
      el("div", { className: "muted", textContent: [book.author, book.folder === "." ? "" : book.folder,
        statusLabel[book.status]]
        .filter(Boolean).join(" · ") }));
    button.onclick = guard(() => open(book));
    const row = el("li", {}, button);
    if (book.uploaded && !busy(book)) {
      const remove = el("button", { type: "button", className: "remove", textContent: "Remove",
        ariaLabel: `Remove ${book.title || book.name}` });
      remove.onclick = guard(() => removeUpload(book));
      row.append(remove);
    }
    return row;
  }));
  if (!shown.length) $("library").append(el("li", { className: "muted",
    textContent: books.length ? "No matching books." : "No EPUB files found." }));
}

async function loadLibrary() {
  books = await json("api/library");
  renderLibrary();
}

async function open(book) {
  await Promise.allSettled(pendingSaves);
  if (book.status) await show(await json(`api/projects/${book.id}`), true);
  else await analyze(book.path);
  renderLibrary();
}

async function removeUpload(book) {
  if (!confirm(`Remove "${book.title || book.name}" and its cast review? Compiled audiobooks are kept.`)) return;
  await api(`api/projects/${book.id}`, { method: "DELETE" });
  if (current?.id === book.id) {
    clearTimeout(timer);
    stopPreview();
    current = null;
    compileFeedback = null;
    $("empty").hidden = false;
    $("project").hidden = true;
  }
  await loadLibrary();
}

const useOllama = () => $("use-ollama").checked;

async function analyze(path) {
  await show(await json("api/projects", { path, use_ollama: useOllama() }), true);
  await loadLibrary();
}

const busy = (state) => ["queued", "analyzing", "compiling"].includes(state.status);

async function show(state, fresh) {
  const needsCast = fresh || current?.id !== state.id || !current.cast || current.status === "analyzing"
    || !$("cast").children.length;
  if (fresh) {
    stopPreview();
    if (compileFeedback !== state.id) compileFeedback = null;
  }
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
  const finishedCompile = compileFeedback === state.id && !busy(state);
  if (state.status === "error") fail(new Error(state.error), finishedCompile || !fresh);
  $("result").hidden = state.status !== "done";
  if (state.status === "done") {
    $("result").querySelector("h3").textContent = state.missing_files
      ? "Output files missing" : "Ready for Audiobookshelf";
    $("output").textContent = state.output;
    $("missing-files").hidden = !state.missing_files;
    $("files").replaceChildren(...state.files.map((name) => el("li", {}, outputLink(state.id, name))));
  }
  $("review").hidden = needsCast || !state.cast || state.status === "analyzing";
  if (needsCast || !state.cast) {
    $("cast").replaceChildren();
    $("chapters").replaceChildren();
    if (state.cast) {
      try {
        await renderReview(state);
      } catch (error) {
        if (current === state) throw error;
      }
    }
  }
  if (current !== state) return;
  $("review").hidden = !state.cast || state.status === "analyzing";
  updateReviewControls();
  if (finishedCompile) {
    compileFeedback = null;
    if (state.status === "done") reveal("result");
    if (state.status === "cancelled") reveal("status");
  }
  clearTimeout(timer);
  if (busy(state)) timer = setTimeout(guard(poll, false), 1200);
}

async function poll() {
  const previous = current;
  const state = await json(`api/projects/${previous.id}`);
  if (current !== previous) return;
  await show(state, false);
  if (previous.status !== state.status) await loadLibrary();
}

function outputLink(id, name) {
  const href = `api/projects/${id}/files/${encodeURIComponent(name)}`;
  const link = el("a", { href, textContent: name, download: name });
  link.onclick = guard(async (event) => {
    event.preventDefault();
    if (link.ariaBusy === "true") return;
    link.ariaBusy = "true";
    try {
      const response = await api(href);
      const url = URL.createObjectURL(await response.blob());
      el("a", { href: url, download: name }).click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } finally {
      link.ariaBusy = "false";
    }
  });
  return link;
}

function stopPreview() {
  const preview = activePreview;
  if (!preview) return;
  activePreview = null;
  preview.controller.abort();
  preview.audio?.pause();
  if (preview.url) URL.revokeObjectURL(preview.url);
  preview.button.textContent = "▶ Preview";
}

async function playPreview(button, character, voice, language) {
  if (activePreview?.button === button) {
    stopPreview();
    return;
  }
  const previewSpeed = speed();
  stopPreview();
  const preview = { button, controller: new AbortController() };
  activePreview = preview;
  button.textContent = "Cancel preview";
  try {
    const response = await api("api/voices/preview", {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: preview.controller.signal,
      body: JSON.stringify({
        voice, speed: previewSpeed, language,
        text: (character.samples[0] || `Hello, I will read the part of ${character.name}.`).slice(0, 200),
      }),
    });
    const audio = await response.blob();
    if (activePreview !== preview) return;
    preview.url = URL.createObjectURL(audio);
    preview.audio = new Audio(preview.url);
    for (const event of ["ended", "pause", "error"]) {
      preview.audio.addEventListener(event, () => {
        if (activePreview !== preview) return;
        stopPreview();
        if (event === "error") fail(new Error("Could not play this voice preview. Try again."), true);
      });
    }
    await preview.audio.play();
    if (activePreview === preview) button.textContent = "■ Stop";
  } catch (error) {
    if (activePreview !== preview) return;
    stopPreview();
    throw error;
  }
}

function updateReviewControls() {
  const locked = !current || busy(current);
  $("compile").disabled = $("reanalyze").disabled = locked || !!pendingSaves.size;
  $("voice-provider").disabled = locked || !!pendingSaves.size;
  for (const control of $("cast").querySelectorAll(".voice select, .voice input")) {
    control.disabled = locked || control.closest(".voice").saving;
  }
}

function voiceControl(character, state, voices) {
  const chosen = state.voices[character.id];
  const [model, speaker = "0"] = chosen.split("#");
  const select = el("select", { ariaLabel: `Voice for ${character.name}` });
  const filter = (selected) => {
    const provider = $("voice-provider").value;
    const matches = (v) => provider === "all" || v.provider === provider;
    const groups = [
      ["Current assignment", (v) => v.id === selected && !matches(v)],
      ["Recommended", (v) => matches(v) && v.recommended],
      ["More voices", (v) => matches(v) && !v.recommended],
    ];
    select.replaceChildren();
    for (const [label, test] of groups) {
      const list = voices.filter(test);
      if (!list.length) continue;
      select.append(el("optgroup", { label }, ...list.map((v) => el("option", {
        value: v.id, textContent: [v.label, v.gender, v.speakers > 1 && `${v.speakers} speakers`]
          .filter(Boolean).join(" · "),
      }))));
    }
    select.value = selected;
  };
  filter(model);
  const number = el("input", { type: "number", min: 0, value: speaker, title: "Speaker number",
    ariaLabel: `Speaker number for ${character.name}` });
  const sync = () => {
    const count = voices.find((v) => v.id === select.value)?.speakers || 1;
    number.hidden = count < 2;
    number.max = count - 1;
    if (Number(number.value) >= count) number.value = 0;
  };
  sync();
  const value = () => number.hidden ? select.value : `${select.value}#${Number(number.value) || 0}`;
  const listen = el("button", { type: "button", className: "ghost", textContent: "▶ Preview" });
  listen.onclick = guard(() => playPreview(listen, character, value(), state.book.language));
  const node = el("div", { className: "voice" }, select, number, listen);
  let saved = [select.value, number.value];
  const save = guard(async () => {
    if (current?.id !== state.id || !node.isConnected) return;
    sync();
    if (select.value === saved[0] && number.value === saved[1]) return;
    node.saving = true;
    const request = json(`api/projects/${state.id}/voices`, { voices: { [character.id]: value() } }, "PATCH");
    pendingSaves.add(request);
    updateReviewControls();
    try {
      await request;
      saved = [select.value, number.value];
      filter(select.value);
    } catch (error) {
      [select.value, number.value] = saved;
      sync();
      throw error;
    } finally {
      pendingSaves.delete(request);
      node.saving = false;
      updateReviewControls();
    }
  });
  select.onchange = number.onchange = save;
  node.dataset.character = character.id;
  node.filterVoices = () => filter(select.value);
  node.voice = value;
  return node;
}

$("voice-provider").onchange = () => {
  for (const node of $("cast").querySelectorAll(".voice")) node.filterVoices();
};

async function renderReview(state) {
  const voices = await json(`api/voices?language=${encodeURIComponent(state.book.language)}`);
  if (current !== state) return;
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
        textContent: `${c.share}% · ${count(c.words, "word")} · ${count(c.lines, "passage")}` })),
      el("td", {}, voiceControl(c, state, voices)));
  }));
  const front = /copyright|contents|also by|license|title page/i;
  $("chapters").replaceChildren(...state.chapters.map((c) => el("li", {}, el("label", {},
    el("input", { type: "checkbox", value: c.idx, checked: !front.test(c.title) }),
    ` ${c.title} `, el("span", { className: "muted", textContent: `(${count(c.words, "word")})` })))));
}

$("compile").onclick = guard(async () => {
  const chosen = {};
  for (const node of document.querySelectorAll(".voice")) chosen[node.dataset.character] = node.voice();
  const chapters = [...document.querySelectorAll("#chapters input:checked")].map((i) => Number(i.value));
  if (!chapters.length) throw new Error("Select at least one chapter.");
  const project = current;
  $("compile").disabled = true;
  try {
    const state = await json(`api/projects/${project.id}/compile`, {
      voices: chosen, chapters, speed: speed(), format: $("format").value,
    });
    if (current === project) {
      stopPreview();
      compileFeedback = project.id;
      await show(state, false);
      if (current === state) reveal("status");
    }
    await loadLibrary();
  } finally {
    updateReviewControls();
  }
});
$("cancel").onclick = guard(() => json(`api/projects/${current.id}/cancel`, {}));
$("reanalyze").onclick = guard(async () => {
  const book = books.find((b) => b.id === current.id);
  await analyze(book ? book.path : current.source);
});
$("search").oninput = renderLibrary;
$("status-filter").onchange = renderLibrary;
$("clear-filters").onclick = () => {
  $("search").value = "";
  $("status-filter").value = "all";
  renderLibrary();
  $("search").focus();
};
$("rescan").onclick = guard(async () => {
  await loadLibrary();
  if (current) await poll();
});
$("upload").onchange = guard(async () => {
  const file = $("upload").files[0];
  if (!file) return;
  $("upload").value = "";
  const form = new FormData();
  form.append("file", file);
  const response = await api(`api/upload?use_ollama=${useOllama()}`, { method: "POST", body: form });
  await show(await response.json(), true);
  await loadLibrary();
});

guard(async () => {
  const config = await json("api/config");
  $("library-path").textContent = config.library;
  const provider = $("voice-provider");
  provider.replaceChildren(...[...config.tts.providers, "all"].map((value) => el("option", {
    value, textContent: providerLabels[value],
  })));
  provider.value = config.tts.default_provider;
  if (config.ollama.enabled) {
    $("ollama-row").hidden = false;
    $("ollama-row").querySelector("span").textContent = `Use Ollama (${config.ollama.model}) to identify speakers`;
  } else {
    $("use-ollama").checked = false;
  }
  await loadLibrary();
})();
