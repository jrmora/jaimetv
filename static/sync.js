"use strict";

window.jaimetvSpa.register(({ signal }) => {
  const button = document.querySelector("#catalog-sync");
  const status = document.querySelector("#sync-status");
  if (!button || !status) return;
  let reloadOnCompletion = false;

  function message(text, error = false) {
    status.hidden = false;
    status.className = `container mt-3 text-${error ? "danger" : "body"}`;
    status.textContent = text;
  }

  function render(result) {
    const running = result.status === "running";
    button.disabled = running;
    button.textContent = running ? tr("Sincronizando…") : tr("Sincronizar catálogo");
    status.setAttribute("aria-busy", String(running));
    if (running) {
      reloadOnCompletion = true;
      message(tr("Descargando y actualizando el catálogo. Puedes seguir navegando; puede tardar varios minutos."));
      setTimeout(check, 2000);
    } else if (result.status === "completed") {
      const counts = { new: 0, updated: 0, unchanged: 0, excluded: 0, removed_excluded: 0, unavailable: 0, restored: 0, excluded_orphaned: 0, removed_orphaned: 0 };
      for (const changes of Object.values(result.changes)) {
        for (const key of Object.keys(counts)) counts[key] += changes[key] || 0;
      }
      const duplicates = Object.values(result.duplicates).reduce((sum, count) => sum + count, 0);
      const sentences = [
        tr("Sincronización completada: {new} nuevos, {updated} actualizados, {unchanged} sin cambios, {excluded} excluidos y {removed} retirados por exclusión.", {
          new: counts.new, updated: counts.updated, unchanged: counts.unchanged, excluded: counts.excluded, removed: counts.removed_excluded,
        }),
        counts.unavailable && tr("{count} ya no los ofrece el proveedor (marcados en rojo).", { count: counts.unavailable }),
        counts.restored && tr("{count} volvieron a estar disponibles.", { count: counts.restored }),
        counts.excluded_orphaned && tr("{count} omitidos por falta de información identificativa.", { count: counts.excluded_orphaned }),
        counts.removed_orphaned && tr("{count} registros huérfanos eliminados.", { count: counts.removed_orphaned }),
        tr("El detalle aparece en «Cambios de la última sincronización»."),
        duplicates && tr("Aviso: {count} IDs repetidos; se conservó la última versión.", { count: duplicates }),
      ].filter(Boolean);
      message(`${sentences.join(" ")} ${reloadOnCompletion ? tr("Actualizando esta página…") : ""}`);
      if (reloadOnCompletion) {
        button.disabled = true;
        setTimeout(() => {
          if (!signal.aborted) window.jaimetvSpa.reload();
        }, 2000);
      }
    } else if (result.status === "failed") {
      message(tr("No se pudo sincronizar. {error}", { error: result.error }), true);
    }
  }

  async function check() {
    if (signal.aborted) return;
    try {
      const response = await fetch(button.dataset.endpoint, { cache: "no-store" });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
      render(result);
    } catch (error) {
      button.disabled = false;
      button.textContent = tr("Sincronizar catálogo");
      status.setAttribute("aria-busy", "false");
      message(tr("No se pudo comprobar la sincronización. {error} Recarga la página para consultar su estado; esto no cancela el trabajo.", { error: error.message }), true);
    }
  }

  button.hidden = false;
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const response = await fetch(button.dataset.endpoint, {
        method: "POST", body: new URLSearchParams({ csrf: button.dataset.csrf }),
      });
      const result = await response.json();
      if (response.status === 409) {
        render({ status: "running" });
      } else {
        if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
        render(result);
      }
    } catch (error) {
      button.disabled = false;
      message(tr("No se pudo iniciar la sincronización. {error}", { error: error.message }), true);
    }
  });
  check();
});
