// node --test sidebars/tests/ops.test.js
// Runs the sidebars on cmux's own runtime and counts what they send to cmux while nothing changes. Skipped where cmux is not installed.
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const RUNTIME = "/Applications/cmux.app/Contents/Resources/CmuxSwiftRenderUI_CmuxSwiftRenderUI.bundle/Contents/Resources/SidebarRuntime.js";
const SRC = path.join(__dirname, "../src");
const START = 1800000000;
const read = (name) => fs.readFileSync(path.join(SRC, name), "utf8");

function load(view, chats) {
  let ops = [];
  const context = vm.createContext({ __host_applyOps: (json) => ops.push(...JSON.parse(json)), __host_action() {}, __host_log() {}, __host_clipboardWrite: () => true });
  vm.runInContext(fs.readFileSync(RUNTIME, "utf8"), context);
  vm.runInContext(`(() => {\n${read("lib.js")}\n${read(view)}\n})()`, context);
  const send = (key, value) => { ops = []; context.__setData(key, JSON.stringify(value)); return ops; };
  const workspace = { id: "w", title: "app", directory: "/Users/me/app", selected: true, tabs: [], agents: [] };
  for (let i = 0; i < chats; i++) {
    workspace.tabs.push({ id: "T" + i, surfaceId: "T" + i, title: "Chat " + i, focused: i === 0, latestPrompt: "do it", latestAt: START - 130 - 600 * i });
    workspace.agents.push({ id: "s" + i, kind: "claude", panelId: "T" + i, surfaceId: "T" + i, status: "idle", lastActivityAt: START - 130 - 600 * i });
  }
  const clock = (epoch) => send("clock", { epoch });
  clock(START);
  send("workspaces", [workspace]);
  return clock;
}

for (const view of ["chats-projects.js", "chat-details.js"]) {
  test(view + " sends next to nothing while only the clock moves", { skip: !fs.existsSync(RUNTIME) }, () => {
    const clock = load(view, 40);
    let quiet = 0;
    for (let s = 1; s < 10; s++) quiet += clock(START + s).length;
    assert.strictEqual(quiet, 0);
    const texts = clock(START + 60).filter((op) => op.key === "text").map((op) => op.value);
    assert.ok(texts.some((t) => t.endsWith("3m")), "the ages still move: " + texts.slice(0, 5));
  });
}
