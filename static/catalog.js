window.jaimetvSpa.register(({ root, signal }) => {
const form = root.querySelector("#filters");
if (!form) return;
const errorBox = root.querySelector("#error");
const cardResults = root.querySelector("#card-results");
const searchSpinner = root.querySelector("#search-spinner");
const searchStatus = root.querySelector("#search-status");
const genreControls = root.querySelector("#catalog-genres");
let controller;
let timer;
let version = 0;
signal.addEventListener("abort", () => {
  clearTimeout(timer);
  controller?.abort();
});

function updateChildrenCategories() {
  const toggle = form.querySelector("#children-toggle");
  if (!toggle) return;
  for (const input of form.querySelectorAll("[data-children-category]")) {
    input.disabled = !toggle.checked;
    if (input.disabled) input.checked = false;
    input.labels.forEach(label => { label.hidden = input.disabled; });
  }
}

function setBusy(busy, message = "") {
  cardResults.setAttribute("aria-busy", String(busy));
  if (searchSpinner) searchSpinner.hidden = !busy;
  if (searchStatus) searchStatus.textContent = busy ? tr("Buscando…") : message;
}

function parameters() {
  updateChildrenCategories();
  const params = new URLSearchParams(new FormData(form));
  const children = params.getAll("children");
  if (children.length) params.set("children", children.at(-1));
  return params;
}

async function load(page = 1, scrollToTop = false) {
  clearTimeout(timer);
  controller?.abort();
  controller = new AbortController();
  const current = ++version;
  form.elements.page.value = page;
  const params = parameters();
  setBusy(true);
  errorBox.hidden = true;
  let message = "";
  try {
    const response = await fetch(`${form.dataset.endpoint}?${params}`, { signal: controller.signal });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || tr("Error HTTP {status}", { status: response.status }));
    if (current !== version) return;
    const content = new DOMParser().parseFromString(data.html, "text/html");
    cardResults.replaceChildren(...content.body.childNodes);
    if (genreControls && typeof data.genres_html === "string") {
      const genres = new DOMParser().parseFromString(data.genres_html, "text/html");
      genreControls.replaceChildren(...genres.body.childNodes);
      params.delete("genre");
      for (const genre of data.selected_genres) params.append("genre", genre);
    }
    form.elements.page.value = data.page;
    params.set("page", data.page);
    const clear = document.querySelector("#clear-filters");
    const clearUrl = new URL(clear.href);
    clearUrl.searchParams.set("children", params.get("children"));
    clear.href = clearUrl;
    for (const link of document.querySelectorAll("#kids-tabs a")) {
      const url = new URL(link.href);
      url.searchParams.delete("kids_category");
      for (const category of params.getAll("kids_category")) url.searchParams.append("kids_category", category);
      link.href = url;
    }
    history.replaceState(null, "", `${location.pathname}?${params}`);
    message = data.total === 1 ? tr("1 resultado") : tr("{count} resultados", { count: data.total });
    if (scrollToTop) window.scrollTo({ top: 0, behavior: "instant" });
  } catch (error) {
    if (error.name !== "AbortError" && current === version) {
      errorBox.textContent = tr("No se pudo actualizar el catálogo. {error}. Vuelve a intentarlo.", { error: error.message });
      errorBox.hidden = false;
    }
  } finally {
    if (current === version) setBusy(false, message);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  load();
});
for (const input of document.querySelectorAll('input[type="search"][name][form="filters"], #filters input[type="search"][name]')) {
  input.addEventListener("input", () => {
    clearTimeout(timer);
    controller?.abort();
    ++version;
    setBusy(true);
    timer = setTimeout(() => load(), 250);
  });
}
const orderingInput = form.querySelector("#ordering");
function syncOrdering(value) {
  orderingInput.value = value;
  for (const button of form.querySelectorAll("[data-ordering]")) {
    const active = button.dataset.ordering === value;
    button.classList.toggle("btn-primary", active);
    button.classList.toggle("btn-outline-primary", !active);
    button.setAttribute("aria-pressed", String(active));
  }
  const select = form.querySelector("#sort-by");
  if (select) {
    const quick = value === "rating:desc" || value === "votes:desc";
    select.value = quick ? "" : value;
  }
}
for (const button of form.querySelectorAll("[data-ordering]")) {
  button.addEventListener("click", () => {
    syncOrdering(button.dataset.ordering);
    load();
  }, { signal });
}
form.querySelector("#sort-by")?.addEventListener("change", (event) => {
  syncOrdering(event.target.value);
  load();
});
form.querySelector("#children-toggle")?.addEventListener("change", () => load());
for (const input of form.querySelectorAll('.filter-chips input, input[name="provider"], input[name="watched"]')) {
  input.addEventListener("change", () => load());
}
genreControls?.addEventListener("change", (event) => {
  if (event.target.matches('input[name="genre"]')) return load();
});
document.querySelector("#kids-categories")?.addEventListener("change", (event) => {
  if (!event.target.matches('input[name="kids_category"]')) return;
  if (!document.querySelectorAll('#kids-categories input[name="kids_category"]:checked').length) {
    event.target.checked = true;
    if (searchStatus) searchStatus.textContent = tr("Debe quedar al menos una categoría activa.");
    return;
  }
  return load();
});
cardResults.addEventListener("click", (event) => {
  const link = event.target.closest(".card-pagination a");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  return load(Number(new URL(link.href).searchParams.get("page")), true);
});
document.addEventListener("movie-state-changed", () => load(Number(form.elements.page.value)), { signal });
updateChildrenCategories();
if (cardResults.hasAttribute("data-autoload")) load(Number(form.elements.page.value));
});
