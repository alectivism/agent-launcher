// node --test sidebars/tests/states.test.js
// Runs lib.js with a stand-in for cmux's runtime and checks which list each chat lands in.
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const LIB = fs.readFileSync(path.join(__dirname, "../src/lib.js"), "utf8");
const READ = 10000;

const signal = (value) => [() => value, (next) => { value = next; }];

// Returns look(tab, agents, now): one chat's state and list. Calls share the sidebar's memory until the next load.
function load(chat, more) {
  const feed = chat === undefined ? "null" : JSON.stringify({ read: READ, ...more, chats: chat ? { TAB: { id: "s1", why: "why", at: 9000, ...chat } } : {} });
  const source = LIB.replace("const FEED = null;", `const FEED = ${feed};`);
  assert.notStrictEqual(chat !== undefined && source === LIB, true, "lib.js lost its FEED line");
  let state = {};
  const data = { workspaces: () => state.workspaces, clock: () => ({ epoch: state.now }) };
  const run = new Function("data", "computed", "signal", "cmux", source + "\nreturn { allChats, buckets, projectList, stops, chatTag };");
  const lib = run(data, (fn) => fn, signal, () => {});
  return (tab = {}, agents = [{}], now = READ + 60) => {
    state = { now, workspaces: [{ id: "w", directory: "/Users/me/app", selected: true, tabs: [{ id: "TAB", surfaceId: "TAB", title: "t", ...tab }],
      agents: agents.map((a) => ({ id: "s1", kind: "claude", panelId: "TAB", status: "idle", lastActivityAt: 9001, ...a })) }] };
    const [c] = lib.allChats();
    const lists = lib.buckets([c]);
    return { ...c, list: Object.keys(lists).find((k) => lists[k].length) || "", ...(({ wait, run, held }) => ({ wait, run, held }))(lib.projectList()[0]), stops: lib.stops(c), tag: lib.chatTag(c) };
  };
}

const list = (chat, ...args) => load(chat)(...args).list;

test("each closing line has its list", () => {
  for (const [kind, want] of Object.entries({ asks: "you", prompt: "you", stopped: "you", stalled: "you", running: "running", waiting: "waits", done: "done", unknown: "none" })) {
    assert.strictEqual(list({ kind }), want, kind);
  }
  const held = load({ kind: "waiting" })({ hasUnread: true });
  assert.deepStrictEqual([held.state, held.wait, held.run, held.held], ["onOthers", 0, 0, 1]);
  const c = load({ kind: "done" })({ hasUnread: true, ports: [3000] });
  assert.deepStrictEqual([c.why, c.since, c.unread, c.stops, c.wait], ["why", 9000, true, "stops localhost:3000", 0]);
});

test("what cmux sees now comes first", () => {
  assert.strictEqual(list({ kind: "done" }, {}, [{ status: "working" }]), "running");
  assert.strictEqual(list({ kind: "asks" }, {}, [{ status: "working" }]), "running");
  assert.strictEqual(list({ kind: "stalled" }, {}, [{ status: "working" }]), "running");
  assert.strictEqual(list({ kind: "waiting" }, {}, [{ status: "working" }]), "running");
  assert.strictEqual(list({ kind: "waiting" }, { latestAt: READ + 5 }), "unchecked", "a prompt was sent");
  const asked = load({ kind: "done" })({}, [{ status: "needs_input", sinceEpoch: 9500 }]);
  assert.deepStrictEqual([asked.list, asked.why], ["you", ""]);
});

test("a prompt read off the screen beats 'working' until the agent moves on", () => {
  assert.strictEqual(list({ kind: "prompt" }, {}, [{ status: "working" }]), "you");
  assert.strictEqual(list({ kind: "prompt" }, {}, [{ status: "working", lastActivityAt: READ + 1 }]), "running");
});

test("a question asked while its agents still run waits for your answer", () => {
  const busy = [{ status: "working", lastActivityAt: READ + 30 }];
  assert.strictEqual(list({ kind: "asked" }, {}, busy), "you");
  assert.strictEqual(list({ kind: "asked" }, { latestAt: READ + 40 }, busy), "running");
});

test("an old line never counts after new work", () => {
  assert.strictEqual(list({ kind: "done" }, { latestAt: READ + 5 }), "unchecked", "a prompt was sent");
  assert.strictEqual(list({ kind: "done" }, { latestAt: 8000 }), "done");
  assert.strictEqual(list({ kind: "done" }, {}, [{ id: "s2" }]), "none", "/clear or another session");
  const look = load({ kind: "done" });
  assert.strictEqual(look().list, "done");
  assert.strictEqual(look({}, [{ status: "working", lastActivityAt: READ + 10 }]).list, "running");
  assert.strictEqual(look({}, [{ lastActivityAt: READ + 20 }]).list, "unchecked", "a background task woke it");
  assert.strictEqual(list({ kind: "done" }, {}, [{ lastActivityAt: READ + 20 }]), "unchecked", "it was already newer when the sidebar loaded");
});

test("no status means a reply without a closing line, not one that nobody has read", () => {
  const look = load({ kind: "running" });
  look({}, [{ status: "working", lastActivityAt: READ + 5 }]);
  const c = look({ hasUnread: true }, [{ lastActivityAt: READ + 30 }]); // the turn ended after a reading that came minutes ago
  assert.deepStrictEqual([c.list, c.state, c.wait, c.run], ["unchecked", "unchecked", 0, 0]);
  assert.strictEqual(list(null, {}, [{ lastActivityAt: READ + 30 }]), "unchecked", "a new chat");
  assert.strictEqual(list({ kind: "unknown" }), "none", "read, and it has none");
  assert.strictEqual(list(null), "none", "older than the reading, which left it out");
});

test("cmux touching an idle chat doesn't move it for five minutes", () => {
  const look = load({ kind: "done" });
  look();
  const touched = [{ lastActivityAt: READ + 60 }];
  assert.strictEqual(look({}, touched, READ + 120).list, "done");
  assert.strictEqual(look({}, touched, READ + 480).list, "unchecked");
});

test("a touch between the reading and the last check doesn't move a chat, another turn does", () => {
  const look = (chat, at) => load(chat, { checked: READ + 20 })({}, [{ lastActivityAt: READ + at }]).list;
  assert.strictEqual(look({ kind: "done" }, 10), "done", "say, Claude Code wrote its recap");
  assert.strictEqual(look({ kind: "done" }, 25), "unchecked", "after the check");
  assert.strictEqual(look({ kind: "done", later: true }, 10), "unchecked");
  assert.strictEqual(look({ kind: "prompt" }, 10), "unchecked", "the prompt may have been answered");
  assert.strictEqual(load({ kind: "done" }, { checked: READ + 20 })({ latestAt: READ + 10 }).list, "unchecked", "a prompt was sent");
});

test("shells, closed agents and chats cmux doesn't list", () => {
  assert.strictEqual(load(null)({}, []).state, "shell");
  assert.strictEqual(load({ kind: "done" })({}, [{ status: "ended", lastActivityAt: READ + 1 }]).state, "shell");
  assert.strictEqual(list({ kind: "done" }, {}, []), "done");
  assert.strictEqual(list({ kind: "working", why: "", at: 0 }, {}, []), "running");
  assert.strictEqual(list({ kind: "done" }, { latestAt: READ + 5 }, []), "unchecked");
});

test("child runs in the tab don't decide", () => {
  const codex = { id: "c1", kind: "codex", status: "working", lastActivityAt: READ + 5 };
  assert.strictEqual(list({ kind: "done" }, {}, [{}, codex]), "done");
  assert.strictEqual(list({ kind: "done", id: "c0" }, {}, [{ id: "c0", kind: "codex" }, codex]), "done", "the feed names the tab's own Codex");
  assert.strictEqual(list({ kind: "done" }, {}, [{}, { id: "s2", lastActivityAt: READ + 5 }]), "unchecked", "another Claude took over");
});

test("a tab renamed to a child run's prompt shows the chat's own name", () => {
  const prompt = "Review this build plan once, before it is built. Read-only: change no files.";
  assert.strictEqual(load({ kind: "done", name: "Sidebars" })({ title: prompt }).title, "Sidebars");
  assert.strictEqual(load({ kind: "done", name: "Sidebars" })({ title: "My tab" }).title, "My tab");
  assert.strictEqual(load({ kind: "done", name: "" })({ title: prompt }).title, prompt);
  assert.strictEqual(load({ kind: "done", name: "Sidebars" })({ title: "🟢\u00a0My tab" }).title, "My tab");
  assert.strictEqual(load({ kind: "done", name: "Sidebars" })({ title: "⏳\u00a0" + prompt }).title, "Sidebars");
  assert.strictEqual(load({ kind: "done" })({ title: "🟢 mine" }).title, "🟢 mine");
});

test("without a feed the lists go by cmux's states, as before", () => {
  assert.strictEqual(list(undefined, { hasUnread: true }), "you");
  assert.strictEqual(list(undefined), "none");
  assert.strictEqual(list(undefined, {}, [{ status: "working" }]), "running");
  assert.strictEqual(list(undefined, {}, [{ status: "needs_input" }]), "you");
  assert.strictEqual(load(undefined)({}, []).state, "shell");
  assert.strictEqual(list(null, { hasUnread: true }), "none", "with a feed, unread alone isn't 'needs you'");
});

// Several chats: each is [workspace, folder, title, kind in the feed, more about the tab].
function several(chats, more = {}) {
  const workspaces = [], feed = { read: READ, chats: {}, ...more };
  chats.forEach(([id, directory, title, kind, tab = {}], i) => {
    let w = workspaces.find((x) => x.id === id);
    if (!w) workspaces.push((w = { id, directory, agents: [], selected: false, tabs: [] }));
    w.tabs.push({ id: "T" + i, surfaceId: "S" + i, title, ...tab });
    if (tab.focused) w.selected = true;
    if (kind) feed.chats["T" + i] = { id: "s" + i, kind, why: "why", at: 9000 - i };
  });
  const calls = [];
  const lib = new Function("data", "computed", "signal", "cmux", LIB.replace("const FEED = null;", `const FEED = ${JSON.stringify(feed)};`) +
    "\nreturn { allChats, buckets, projectList, orchestrators, orchestratorPage, pinnedRows, safeToClose, closeAllSafe };")(
    { workspaces: () => workspaces, clock: () => ({ epoch: 20000 }) }, (fn) => fn, signal, (method, params) => calls.push([method, params.surface_id]));
  const titles = (cs) => cs.map((c) => c.title);
  return { ...lib, calls, pinned: () => titles(lib.orchestrators()), in: (list) => titles(lib.buckets(lib.allChats())[list]) };
}
const APP = "/Users/me/app", HOME = "/Users/me/orchestrator";

test("the Orchestrator is known by its folder or its name, and is in no project", () => {
  const s = several([["w", APP, "ORCHESTRATOR 12/27", "running"], ["w", APP, "Weekend", "running", { directory: HOME }], ["w", APP, "Fix the orchestrator's page", "running"], ["v", HOME, "Second", "done"]]);
  assert.deepStrictEqual(s.pinned(), ["ORCHESTRATOR 12/27", "Weekend", "Second"]);
  assert.deepStrictEqual(s.projectList().map((p) => [p.title, p.n]), [["app", 1]], "a folder with nothing else in it is no project");
  assert.deepStrictEqual(s.in("running"), ["Fix the orchestrator's page"]);
});

test("its page is in no list, and is the pinned row while its chat is closed", () => {
  const page = ["p", HOME, "Orchestrator\u2019s page", null];
  const s = several([["w", APP, "Fix tides", "done"], page]);
  assert.deepStrictEqual(s.allChats().map((c) => c.title), ["Fix tides"]);
  assert.deepStrictEqual(s.projectList().map((p) => p.title), ["app"]);
  assert.deepStrictEqual(s.pinnedRows().map((c) => [c.title, c.wsId, c.state]), [["Orchestrator", "p", "page"]]);
  const both = several([page, ["p", HOME, "ORCHESTRATOR 12/27", "done"]]);
  assert.deepStrictEqual(both.pinnedRows().map((c) => c.title), ["ORCHESTRATOR 12/27"]);
  assert.strictEqual(both.orchestratorPage().wsId, "p");
});

test("the lists have the Orchestrator only while it needs you, and Close all leaves it open", () => {
  assert.deepStrictEqual(several([["w", APP, "Orchestrator", "asks"]]).in("you"), ["Orchestrator"]);
  const s = several([["w", APP, "Orchestrator", "done"], ["w", APP, "A", "done"]]);
  assert.deepStrictEqual([s.in("done"), s.safeToClose().map((c) => c.title)], [["A"], ["A"]]);
});

test("temporary chats come last and don't count, unless one needs you", () => {
  const tmp = { directory: "/private/tmp/x" };
  const s = several([["w", APP, "TEST wait", "waiting"], ["w", APP, "In a temporary folder", "running", tmp], ["w", APP, "Asks from there", "asks", tmp], ["w", APP, "Finished there", "done", tmp],
    ["w", APP, "Testing the login", "running"], ["w", "/Users/me/tmp", "Not temporary", "running", { directory: "/Users/me/tmp" }]]);
  assert.deepStrictEqual([s.in("temporary"), s.in("you"), s.in("done")], [["TEST wait", "In a temporary folder"], ["Asks from there"], ["Finished there"]]);
  assert.deepStrictEqual(s.in("running"), ["Testing the login", "Not temporary"]);
  const [p] = s.projectList();
  assert.deepStrictEqual([p.n, p.wait, p.run, p.held], [3, 1, 2, 0]);
});

test("projects are listed by name and their chats in the order of the tabs", () => {
  const s = several([["x", "/Users/me/Zoo", "Asks", "asks", { focused: true }], ["w", APP, "Old", "unknown"], ["y", APP, "Busy", "running"], ["w", APP, "Asks first", "asks"], ["w", APP, "Asks later", "asks"]]);
  assert.deepStrictEqual(s.projectList().map((p) => [p.title, p.selected, p.chats.map((c) => c.title)]),
    [["app", false, ["Old", "Asks first", "Asks later", "Busy"]], ["Zoo", true, ["Asks"]]]);
  assert.strictEqual(s.projectList()[0].oldestWaiting.title, "Asks later", "since is the time of the reply");
});

test("a folder that is a link goes by its real name", () => {
  const s = several([["w", "/Users/me/old-name", "A", "running"], ["x", APP, "B", "running"]], { folders: { "/Users/me/old-name": APP } });
  assert.deepStrictEqual(s.projectList().map((p) => [p.title, p.n]), [["app", 2]]);
  assert.strictEqual(s.allChats()[0].project, "app");
});

test("plain terminals have their own list", () => {
  const s = several([["w", APP, "zsh", null], ["w", APP, "A", "running"]]);
  assert.deepStrictEqual([s.in("shells"), s.projectList()[0].n, s.projectList()[0].chats.length], [["zsh"], 1, 2]);
});

// Two workspaces: "w" has tabs A and B, "x" has C. at(seconds) sets the time; click(tab) presses its X.
function closing(tabs = {}) {
  const calls = [];
  const kinds = { A: "done", B: "done", C: "asks" };
  let now = 20000;
  const feed = { read: READ, chats: Object.fromEntries(Object.entries(kinds).map(([t, kind]) => [t, { id: "s" + t, kind, why: "why", at: 9000 }])) };
  const open = { w: ["A", "B"], x: ["C"] };
  const data = { clock: () => ({ epoch: now }), workspaces: () => Object.entries(open).filter(([, ids]) => ids.length).map(([id, ids]) => ({ id, directory: "/Users/me/" + id, agents: [],
    selected: ids.some((t) => (tabs[t] || {}).focused), tabs: ids.map((t) => ({ id: t, surfaceId: "surface-" + t, title: t, ...tabs[t] })) })) };
  const source = LIB.replace("const FEED = null;", `const FEED = ${JSON.stringify(feed)};`);
  const lib = new Function("data", "computed", "signal", "cmux", "Date", source + "\nreturn { allChats, buckets, closeChat, closeAllSafe, closeAllQuestion, askingKey };")(
    data, (fn) => fn, signal, (method, params) => calls.push([method, params.surface_id || params.workspace_id, params.force]), { now: () => now * 1000 });
  const titles = () => lib.allChats().map((c) => c.title).join("");
  return { calls, open, titles, tabs, at: (t) => { now = t; }, asks: () => lib.askingKey(), click: (t) => lib.closeChat(lib.allChats().find((c) => c.title === t)),
    clickAll: () => lib.closeAllSafe(), question: () => lib.closeAllQuestion(), failed: () => lib.allChats().filter((c) => c.failed).map((c) => c.title).join(""),
    done: () => lib.buckets(lib.allChats()).done.map((c) => c.title).join("") };
}

test("the X closes a chat that is safe to close at once, and the workspace with its last chat", () => {
  const s = closing();
  s.click("A");
  assert.deepStrictEqual([s.calls, s.titles()], [[["surface.close", "surface-A", true]], "BC"]);
  s.at(20001); // cmux still lists A, but it no longer counts as a tab
  s.click("B");
  assert.deepStrictEqual([s.calls[1], s.titles()], [["workspace.close", "w", true], "C"]);
});

test("the X on any other chat asks first, for five seconds", () => {
  const s = closing();
  s.click("C");
  assert.deepStrictEqual([s.calls, s.asks()], [[], "x:C"]);
  s.at(20006);
  assert.strictEqual(s.asks(), "");
  s.click("C");
  assert.deepStrictEqual(s.calls, []);
  s.at(20008);
  s.click("C");
  assert.deepStrictEqual([s.calls, s.titles(), s.asks()], [[["workspace.close", "x", true]], "AB", ""]);
});

test("a chat that is safe to close but runs a server asks first", () => {
  const s = closing({ A: { ports: [3000] } });
  s.click("A");
  assert.deepStrictEqual([s.calls, s.asks()], [[], "w:A"]);
});

test("a double-click neither confirms nor closes the next chat", () => {
  const s = closing();
  s.click("C");
  s.at(20000.2);
  s.click("C");
  assert.deepStrictEqual(s.calls, []);
  s.at(20010);
  s.click("A");
  s.at(20010.2);
  s.click("B");
  assert.strictEqual(s.calls.length, 1);
});

test("a chat cmux did not close comes back after ten seconds", () => {
  const s = closing();
  s.click("A");
  s.at(20009);
  assert.strictEqual(s.titles(), "BC");
  s.at(20011);
  assert.strictEqual(s.titles(), "ABC");
});

test("opening a chat, which clears its unread mark, leaves it and its neighbours where they are", () => {
  const tabs = { A: { hasUnread: true }, B: { focused: true } };
  const s = closing(tabs);
  const before = s.done();
  tabs.A = { focused: true };
  tabs.B = {};
  assert.strictEqual(s.done(), before);
  assert.strictEqual(before.length, 2);
});

test("the X of the heading asks with the number, then closes every chat that is safe to close and no other", () => {
  const s = closing();
  s.clickAll();
  assert.deepStrictEqual([s.calls, s.asks(), s.question()], [[], "all", "Close 2?"]);
  s.at(20002);
  s.clickAll();
  assert.deepStrictEqual([s.calls, s.titles(), s.asks()], [[["surface.close", "surface-A", true], ["workspace.close", "w", true]], "C", ""]);
});

test("a double-click on it only asks, and the question goes away after five seconds", () => {
  const s = closing();
  s.clickAll();
  s.at(20000.2);
  s.clickAll();
  s.at(20006);
  s.clickAll();
  assert.deepStrictEqual([s.calls, s.titles()], [[], "ABC"]);
});

test("a chat that got a new prompt after the first click stays open", () => {
  const tabs = {};
  const s = closing(tabs);
  s.clickAll();
  tabs.A = { latestAt: 20001 };
  s.at(20002);
  assert.strictEqual(s.question(), "Close 1?");
  s.clickAll();
  assert.deepStrictEqual(s.calls, [["surface.close", "surface-B", true]]);
});

test("the open chat closes last, and servers are named first", () => {
  const s = closing({ A: { focused: true, ports: [3000] } });
  s.clickAll();
  assert.strictEqual(s.question(), "Close 2, stop 1 server?");
  s.at(20001);
  s.clickAll();
  assert.deepStrictEqual(s.calls.map((c) => c.slice(0, 2)), [["surface.close", "surface-B"], ["workspace.close", "w"]]);
});

test("chats that cmux did not close come back and say so", () => {
  const s = closing();
  s.clickAll();
  s.at(20001);
  s.clickAll();
  s.open.w = ["B"]; // A closed, B did not
  s.at(20010);
  assert.deepStrictEqual([s.titles(), s.failed()], ["C", ""]);
  s.at(20014);
  assert.deepStrictEqual([s.titles(), s.failed()], ["BC", "B"]);
});

test("nothing to close: the X does nothing", () => {
  const s = closing({ A: { latestAt: 19000 }, B: { latestAt: 19000 } });
  s.clickAll();
  assert.deepStrictEqual([s.calls, s.asks()], [[], ""]);
});

test("settled agy reply overrides stuck working state until new activity", () => {
  const working = [{ status: "working", kind: "agy", lastActivityAt: 9001 }];
  assert.strictEqual(list({ kind: "asks", settled: true }, {}, working), "you");
  assert.strictEqual(list({ kind: "done", settled: true }, {}, working), "done");
  assert.strictEqual(list({ kind: "waiting", settled: true }, {}, working), "waits");
  assert.strictEqual(list({ kind: "unknown", settled: true }, {}, working), "none");
  assert.strictEqual(list({ kind: "asks", settled: true }, {}, [{ status: "working", kind: "agy", lastActivityAt: READ + 5 }]), "running");
  assert.strictEqual(list({ kind: "asks", settled: true }, { latestAt: READ + 5 }, working), "running");
});

test("clockTime and when format same-day and prior-day timestamps", () => {
  const now = Math.floor(new Date(2026, 11, 30, 16, 30, 0).getTime() / 1000);
  const sameDay = Math.floor(new Date(2026, 11, 30, 16, 5, 0).getTime() / 1000);
  const prevDay = Math.floor(new Date(2026, 11, 29, 9, 7, 0).getTime() / 1000);
  const data = { workspaces: () => [], clock: () => ({ epoch: now }) };
  const run = new Function("data", "computed", "signal", "cmux", LIB + "\nreturn { clockTime, when };");
  const { clockTime, when } = run(data, (fn) => fn, signal, () => {});
  assert.strictEqual(clockTime(sameDay), "4:05 PM");
  assert.strictEqual(when(sameDay), "4:05 PM (25m)");
  assert.strictEqual(clockTime(prevDay), "Dec 29, 9:07 AM");
  assert.strictEqual(when(0), "");
});

test("each row says which chat it is, for a helper that shows a preview beside it", () => {
  const read = (c) => JSON.parse(c.tag.slice("chat:".length));
  const t = read(load({ kind: "done" })({ title: 'A "quoted" name' }, [{ transcriptPath: "/t/s1.jsonl" }]));
  assert.deepStrictEqual([t.surface, t.workspace, t.session, t.agent, t.path, t.title, t.word, t.atOnce], ["TAB", "w", "s1", "claude", "/t/s1.jsonl", 'A "quoted" name', "safe to close", true]);
  assert.strictEqual(read(load({ kind: "done" })({ ports: [3000] })).atOnce, false, "a running server asks first");
  assert.strictEqual(read(load({ kind: "done" })({ surfaceId: undefined })).surface, undefined, "a tab without an id can't be closed by one");
});
