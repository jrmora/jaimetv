"use strict";

// Interface translations: messages are written in Spanish and /i18n/<lang>.js
// fills window.pickfilmMessages for the selected language. See i18n.py.
(() => {
  window.tr = (text, values) => {
    const messages = window.pickfilmMessages || {};
    const message = Object.prototype.hasOwnProperty.call(messages, text) ? messages[text] : text;
    if (!values) return message;
    return message.replace(/\{(\w+)\}/g, (match, key) => (Object.prototype.hasOwnProperty.call(values, key) ? String(values[key]) : match));
  };

  document.addEventListener("change", (event) => {
    const select = event.target.closest?.("#language-select");
    if (!select) return;
    select.form.elements.next.value = location.pathname + location.search;
    select.form.submit();
  });
})();
