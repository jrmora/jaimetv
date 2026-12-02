"use strict";

// Spanish (default language) version of window.tr from static/i18n.js.
function tr(text, values) {
  return values ? text.replace(/\{(\w+)\}/g, (match, key) => (key in values ? String(values[key]) : match)) : text;
}

// Runs page scripts the way static/spa.js does: each init registered through
// window.jaimetvSpa.register runs immediately against the context's document.
function withSpa(context) {
  context.tr ??= tr;
  context.window = {
    ...(context.window || {}),
    jaimetvSpa: {
      register(init) {
        init({ root: context.document, signal: new AbortController().signal });
      },
      reload() {
        context.location?.reload();
      },
    },
  };
  return context;
}

module.exports = { withSpa, tr };
