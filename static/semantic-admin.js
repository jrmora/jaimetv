"use strict";

window.jaimetvSpa.register(({ signal }) => {
  const panel = document.querySelector("#semantic-admin");
  if (!panel) return;
  const coverage = panel.querySelector("#semantic-coverage");
  const progress = panel.querySelector("#semantic-progress");
  const start = panel.querySelector("#semantic-start");
  const cancel = panel.querySelector("#semantic-cancel");
  const status = panel.querySelector("#semantic-status");
  let timer;
  let wasRunning = false;

  function message(text, error = false) {
    status.hidden = false;
    status.textContent = text;
    status.classList.toggle("text-danger", error);
  }

  async function request(values, withCoverage = false) {
    const url = withCoverage ? `${panel.dataset.endpoint}?coverage=1` : panel.dataset.endpoint;
    const response = await fetch(url, values ? {
      method: "POST", body: new URLSearchParams({ csrf: panel.dataset.csrf, ...values }),
    } : { cache: "no-store" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    return result;
  }

  function showCoverage(counts) {
    if (!counts) return;
    const percent = counts.total ? Math.floor(1000 * counts.indexed / counts.total) / 10 : 0;
    coverage.textContent = `${counts.indexed} de ${counts.total} títulos indexados (${percent} %)`;
    progress.hidden = false;
    progress.value = percent;
  }

  async function check(withCoverage = false) {
    if (signal.aborted) return;
    clearTimeout(timer);
    try {
      const state = await request(null, withCoverage);
      showCoverage(state.coverage);
      const running = state.status === "running";
      start.disabled = running || !state.installed;
      cancel.hidden = !running;
      status.setAttribute("aria-busy", String(running));
      if (running) {
        wasRunning = true;
        const done = state.processed || 0;
        const total = state.total || 0;
        message(state.phase === "download" ? "Descargando y verificando el modelo de IA…" :
          state.phase === "prepare" ? "Buscando títulos nuevos o cambiados…" :
            `Indexando: ${done} de ${total} títulos${total ? ` (${Math.floor(100 * done / total)} %)` : ""}.`);
        timer = setTimeout(check, 2000);
        return;
      }
      if (state.status === "idle") {
        if (state.reason) message(state.reason, !state.installed);
        else status.hidden = true;
      } else {
        const done = `${state.processed || 0} de ${state.total || 0} títulos indexados en esta ejecución.`;
        message(state.status === "failed" ? `Indexación detenida: ${state.error} ${done}` :
          `${state.status === "cancelled" ? "Indexación cancelada." : "Indexación completada."} ${done}`,
        state.status === "failed");
      }
      if (wasRunning) {
        wasRunning = false;
        check(true);
      }
    } catch (error) {
      message(`No se pudo consultar la indexación. ${error.message}`, true);
    }
  }

  start.addEventListener("click", async () => {
    start.disabled = true;
    try {
      await request({ action: "start" });
    } catch (error) {
      message(`No se pudo iniciar la indexación. ${error.message}`, true);
      start.disabled = false;
      return;
    }
    check();
  }, { signal });
  cancel.addEventListener("click", async () => {
    cancel.disabled = true;
    try {
      await request({ action: "cancel" });
      message("Cancelación solicitada. Se detendrá después del título actual…");
    } catch (error) {
      message(`No se pudo cancelar. ${error.message}`, true);
    } finally {
      cancel.disabled = false;
    }
  }, { signal });
  check(true);
});
