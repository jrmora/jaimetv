"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const { withSpa } = require("./spa-stub");

test("pick form trims the prompt, shows it is searching and recovers on back navigation", () => {
  const elements = {
    "#pick-prompt": { value: "  series de terror  " },
    "#pick-submit": { disabled: false },
    "#pick-spinner": { hidden: true },
    "#pick-status": { textContent: "" },
  };
  const handlers = {};
  const form = {
    querySelector: selector => elements[selector],
    addEventListener(event, handler) { handlers[event] = handler; },
  };
  const windowHandlers = {};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../static/pick.js"), "utf8"), withSpa({
    document: { querySelector: selector => (selector === "#pick-form" ? form : null) },
    window: { addEventListener(event, handler) { windowHandlers[event] = handler; } },
  }));
  handlers.submit();
  assert.equal(elements["#pick-prompt"].value, "series de terror");
  assert.equal(elements["#pick-submit"].disabled, true);
  assert.equal(elements["#pick-spinner"].hidden, false);
  assert.equal(elements["#pick-status"].textContent, "Buscando…");
  windowHandlers.pageshow();
  assert.equal(elements["#pick-submit"].disabled, false);
  assert.equal(elements["#pick-spinner"].hidden, true);
});
