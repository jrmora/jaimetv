"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const { withSpa } = require("./spa-stub");

test("AI tab shows coverage, starts with CSRF and refreshes coverage when indexing ends", async () => {
  const elements = {};
  for (const id of ["semantic-coverage", "semantic-progress", "semantic-start", "semantic-cancel", "semantic-status"]) {
    elements[`#${id}`] = {
      handlers: {}, hidden: true, classList: { toggle() {} }, setAttribute() {},
      addEventListener(event, handler) { this.handlers[event] = handler; },
    };
  }
  const panel = {
    dataset: { endpoint: "/api/semantic/index", csrf: "csrf-token" },
    querySelector: selector => elements[selector],
  };
  const requests = [];
  const timers = [];
  let state = { status: "idle", installed: true, reason: "Falta descargar el modelo de IA.", coverage: { total: 8963, indexed: 0 } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../static/semantic-admin.js"), "utf8"), withSpa({
    document: { querySelector: () => panel }, URLSearchParams,
    fetch: async (url, options) => {
      requests.push({ url, body: options.body });
      return { ok: true, json: async () => state };
    },
    clearTimeout() {}, setTimeout(callback) { timers.push(callback); },
  }));
  const flush = () => new Promise(resolve => setImmediate(resolve));
  await flush();
  assert.equal(requests[0].url, "/api/semantic/index?coverage=1");
  assert.equal(elements["#semantic-coverage"].textContent, "0 de 8963 títulos indexados (0 %)");
  assert.equal(elements["#semantic-start"].disabled, false, "a missing download is not a blocker");
  assert.equal(elements["#semantic-status"].textContent, "Falta descargar el modelo de IA.");

  state = { status: "running", phase: "indexing", processed: 3, total: 10 };
  await elements["#semantic-start"].handlers.click();
  await flush();
  assert.equal(requests[1].body.get("action"), "start");
  assert.equal(requests[1].body.get("csrf"), "csrf-token");
  assert.equal(elements["#semantic-start"].disabled, true);
  assert.equal(elements["#semantic-cancel"].hidden, false);
  assert.equal(elements["#semantic-status"].textContent, "Indexando: 3 de 10 títulos (30 %).");

  state = { status: "completed", processed: 10, total: 10, installed: true, coverage: { total: 8963, indexed: 8963 } };
  await timers.shift()();
  await flush();
  assert.equal(requests.at(-1).url, "/api/semantic/index?coverage=1", "coverage is refreshed after the run");
  assert.equal(elements["#semantic-coverage"].textContent, "8963 de 8963 títulos indexados (100 %)");
  assert.match(elements["#semantic-status"].textContent, /^Indexación completada\. 10 de 10/);
});

test("AI tab cannot start when the runtime is missing", async () => {
  const elements = {};
  for (const id of ["semantic-coverage", "semantic-progress", "semantic-start", "semantic-cancel", "semantic-status"]) {
    elements[`#${id}`] = { classList: { toggle() {} }, setAttribute() {}, addEventListener() {} };
  }
  const panel = { dataset: { endpoint: "/api/semantic/index" }, querySelector: selector => elements[selector] };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../static/semantic-admin.js"), "utf8"), withSpa({
    document: { querySelector: () => panel }, URLSearchParams,
    fetch: async () => ({ ok: true, json: async () => ({ status: "idle", installed: false, reason: "La IA no está instalada." }) }),
    clearTimeout() {}, setTimeout() {},
  }));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(elements["#semantic-start"].disabled, true);
  assert.equal(elements["#semantic-status"].textContent, "La IA no está instalada.");
});
