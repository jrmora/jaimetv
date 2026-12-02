"use strict";

// The form submits as a normal page load; the first AI answer after a restart can take a few seconds.
window.jaimetvSpa.register(({ root, signal }) => {
  const form = root.querySelector("#pick-form");
  if (!form) return;
  const submit = form.querySelector("#pick-submit");
  const spinner = form.querySelector("#pick-spinner");
  const status = form.querySelector("#pick-status");
  function busy(value) {
    submit.disabled = value;
    spinner.hidden = !value;
    status.textContent = value ? tr("Buscando…") : "";
  }
  form.addEventListener("submit", () => {
    const prompt = form.querySelector("#pick-prompt");
    prompt.value = prompt.value.trim();
    busy(true);
  }, { signal });
  // Coming back from the results with the browser's back button restores the page as it was left.
  window.addEventListener("pageshow", () => busy(false), { signal });
});
