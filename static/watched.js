"use strict";

document.addEventListener("submit", async (event) => {
  const form = event.target;
  const isBanned = form.matches(".banned-form");
  const isWatchlist = form.matches(".watchlist-form");
  if (!isBanned && !isWatchlist && !form.matches(".watched-form")) return;
  event.preventDefault();
  const button = form.querySelector("button");
  if (button.disabled) return;
  const errorBox = form.querySelector(".watched-error");
  button.disabled = true;
  errorBox.hidden = true;
  try {
    const response = await fetch(form.action, {
      method: "POST",
      headers: { Accept: "application/json" },
      body: new FormData(form),
    });
    if (!response.ok) {
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      throw new Error(page.querySelector('[role="alert"]')?.textContent.trim() || tr("Error HTTP {status}. Recarga la página y vuelve a intentarlo.", { status: response.status }));
    }
    const data = await response.json();
    const state = isWatchlist ? "watchlist" : isBanned ? "banned" : "watched";
    const enabled = data[state];
    form.elements[state].value = enabled ? "0" : "1";
    const label = isWatchlist ? (enabled ? tr("Quitar de Mi lista") : tr("Quiero ver")) : isBanned ? (enabled ? tr("Desbloquear") : tr("No me interesa")) : (enabled ? tr("Vista") : tr("Ya la vi"));
    if (button.dataset?.iconOnly !== "true") button.textContent = label;
    const visibleLabel = button.querySelector?.(".detail-action-label");
    if (visibleLabel) visibleLabel.textContent = label;
    button.setAttribute("aria-label", label);
    button.title = isWatchlist ? label : isBanned ? (enabled ? tr("Volver a mostrar este título") : tr("Ocultar este título del catálogo")) : (enabled ? tr("Marcar como no vista") : tr("Marcar como vista"));
    button.setAttribute("aria-pressed", String(enabled));
    button.classList.toggle(isWatchlist ? "btn-primary" : isBanned ? "btn-danger" : "btn-success", enabled);
    if (isWatchlist) button.querySelector("svg").setAttribute("fill", enabled ? "currentColor" : "none");
    button.classList.toggle("btn-outline-secondary", !enabled);
    document.dispatchEvent(new CustomEvent("movie-state-changed"));
    if (isBanned && !document.querySelector("#filters") && document.querySelector(".catalog-grid")) {
      location.reload();
    }
  } catch (error) {
    errorBox.textContent = tr("No se pudo guardar el estado. {error}", { error: error.message });
    errorBox.hidden = false;
  } finally {
    button.disabled = false;
  }
});
