"use strict";

window.jaimetvSpa.register(({ signal }) => {
  const panel = document.querySelector("#tmdb-admin");
  if (!panel) return;
  const status = panel.querySelector("#tmdb-batch-status");
  const form = panel.querySelector("#tmdb-batch-controls");
  const start = panel.querySelector("#tmdb-batch-start");
  const cancel = panel.querySelector("#tmdb-batch-cancel");
  const kind = panel.querySelector("#tmdb-kind");
  const limit = panel.querySelector("#tmdb-batch-limit");
  let timer;
  let wasRunning = false;

  function message(text, error = false) {
    status.hidden = false;
    status.textContent = text;
    status.classList.toggle("text-danger", error);
  }

  async function request(values) {
    const response = await fetch(panel.dataset.batchEndpoint, values ? {
      method: "POST", body: new URLSearchParams({ csrf: panel.dataset.csrf, ...values }),
    } : { cache: "no-store" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
    return result;
  }

  async function check() {
    if (signal.aborted) return;
    clearTimeout(timer);
    try {
      const state = await request();
      const running = state.status === "running";
      for (const control of [start, kind, limit]) control.disabled = running;
      cancel.hidden = !running;
      status.setAttribute("aria-busy", String(running));
      if (state.status === "idle") return;
      const progress = tr("{processed} de {total} títulos; {matched} asociados, {candidates} por elegir, {missing} sin coincidencia.", {
        processed: state.processed || 0, total: state.total || 0, matched: state.matched || 0,
        candidates: state.candidates || 0, missing: state.missing || 0,
      });
      if (running) {
        wasRunning = true;
        message(state.phase === "platforms" ? tr("Cargando plataformas de Canadá…") :
          state.kind === "movies" ? tr("Consultando películas: {progress}", { progress }) :
            tr("Consultando series: {progress}", { progress }));
        timer = setTimeout(check, 2000);
      } else {
        const outcome = state.status === "failed" ? tr("Proceso detenido: {error}", { error: state.error }) :
          state.status === "cancelled" ? tr("Proceso cancelado.") : tr("Proceso completado.");
        message(`${outcome} ${progress} ${tr("Los avances se conservan.")}`, state.status === "failed");
        if (wasRunning) {
          wasRunning = false;
          setTimeout(() => {
            if (!signal.aborted) window.jaimetvSpa.reload();
          }, 2000);
        }
      }
    } catch (error) {
      message(tr("No se pudo consultar el estado. {error} Recarga para comprobarlo; el proceso no se cancela.", { error: error.message }), true);
    }
  }

  async function begin() {
    if (!form.reportValidity()) return;
    clearTimeout(timer);
    start.disabled = true;
    try {
      await request({ action: "start", kind: kind.querySelector('input:checked').value, limit: limit.value });
    } catch (error) {
      message(tr("No se pudo iniciar el proceso. {error}", { error: error.message }), true);
      start.disabled = false;
      return;
    }
    check();
  }

  form.addEventListener("submit", event => {
    event.preventDefault();
    begin();
  });
  cancel.addEventListener("click", async () => {
    cancel.disabled = true;
    try {
      await request({ action: "cancel" });
      message(tr("Cancelación solicitada. Esperando a que termine la consulta actual…"));
    } catch (error) {
      message(tr("No se pudo cancelar. {error}", { error: error.message }), true);
    } finally {
      cancel.disabled = false;
    }
  });
  check();
});
