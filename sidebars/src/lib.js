// Shared helpers for cmux chat sidebars. build.sh prepends this to each view file.
// Data: https://raw.githubusercontent.com/manaflow-ai/cmux/main/docs/custom-sidebars.md

// The left sidebar's two views. Chats is the right panel's list, for when that panel is closed or shows something else.
const LAYOUTS = [
  { name: "chats-projects", label: "Projects" },
  { name: "chats-details", label: "Chats" },
];

const C = {
  waiting: "#E8590C",   // orange: needs you
  unread: "#D97000",
  working: "#1C7ED6",   // blue: running
  background: "#74C0FC", // light blue: the chat is idle, its background work isn't
  onOthers: "#845EF7",   // violet: idle until another chat, a job or somebody else reports back
  done: "#2F9E44",      // green: safe to close
  idle: "#868E96",
  close: "#E03131",     // red: click again to close
  chipBg: "#7f7f7f1f",
  rowHover: "#7f7f7f24",
  selectedBg: "#1C7ED62e",
  selectedBorder: "#1C7ED6",
};

// What each chat's last line says, when a job on your Mac fills in this one line (README, "Closing lines").
// { read: epoch, checked: epoch, chats: { TAB_UUID: { id: session id, name: the chat's own name, kind, why, at: epoch of the reply, later } } }
// Optional: checked = when the job looked again, just before writing, that no chat had begun another turn; later: true = this one had.
// Also optional: asks = how many open questions your Orchestrator chat keeps for you; folders = { path: real path } for workspaces whose folder is a link.
// Kinds: prompt, asks, asked (a question, while its background agents still run), stopped, stalled, running, waiting (on
// another chat, a job or somebody else), done, working, unknown. Null: the lists go by cmux's own states.
const FEED = null;

const feedEntry = (t) => (FEED && (FEED.chats[t.id] || FEED.chats[t.surfaceId])) || null;

// A Codex run started from a chat renames the tab to its whole prompt. The chat's own name is better.
// A state mark that another tool put before the title (a symbol and a no-break space) goes: the list already says it.
const bareTitle = (t) => (t.title || "").replace(/^(?:[🔴🟡🔵🟢⏳]\u00a0)+/u, "");
const tabTitle = (t) => (bareTitle(t).length > 60 && (feedEntry(t) || {}).name) || bareTitle(t) || "untitled";

// One chat = one terminal tab. Its state comes from the agent hosted in it.
// Child agent runs started from a chat, e.g. Codex or Grok runs, register on the same tab and often never
// report stopping. Use the newest live Claude agent when there is one to determine the tab's state.
function hostAgent(w, t) {
  const mine = (w.agents ?? []).filter((a) => a.panelId === t.id || (a.surfaceId && a.surfaceId === t.surfaceId))
    .sort((a, b) => (b.lastActivityAt || 0) - (a.lastActivityAt || 0));
  const live = mine.filter((a) => a.status !== "ended");
  const liveClaude = live.find((a) => a.kind === "claude");
  // The feed looked at the process in the tab, so its session wins, unless another Claude has been active since.
  const v = feedEntry(t);
  const named = v && live.find((a) => a.id === v.id);
  if (named && !(liveClaude && liveClaude !== named && liveClaude.lastActivityAt >= FEED.read)) return named;
  if (liveClaude) return liveClaude;
  // Once the tab's Claude has exited, its leftover child runs don't count either. An agent that was
  // active after that Claude (say, Codex started by hand in the same tab) still does.
  const endedClaude = mine.find((a) => a.kind === "claude");
  if (endedClaude && (!live[0] || (endedClaude.lastActivityAt || 0) >= (live[0].lastActivityAt || 0))) return endedClaude;
  return live[0] || mine[0];
}

// The reading in FEED is up to a few minutes old, so check it against what cmux says now. A new reading reloads this file
// and empties these.
const moved = new Set(); // sessions that worked after the reading: their last line is a new one
const met = new Set();
const minute = computed(() => Math.floor(((data.clock() ?? {}).epoch || 0) / 60));
const HOLD = 300; // cmux also touches idle chats (1, 3 and 55 minutes after a reply), so newer activity alone keeps the line this long

// Up to when an entry is known to hold. An open prompt can be answered without a trace, so for it that is the reading itself.
const asOf = (v) => (!v || v.later || v.kind === "prompt" ? FEED.read : FEED.checked || FEED.read);

function verdict(t, ag) {
  const v = feedEntry(t);
  const newer = !!(ag && FEED) && ag.lastActivityAt >= asOf(v);
  if (ag && FEED) {
    const stuckWorking = !!(v && v.settled && ag.status === "working" && !newer);
    if ((!stuckWorking && ag.status === "working") || (newer && !met.has(ag.id))) moved.add(ag.id);
    met.add(ag.id);
  }
  if (!v) return null;
  if ((t.latestAt || 0) >= FEED.read) return null; // a prompt was sent since
  if (!ag) return v;
  if (ag.status === "ended") return newer ? null : v;
  if (v.id !== ag.id) return null;
  if (v.kind === "prompt") return newer ? null : v;
  if (v.kind === "asked") return v; // its agents keep cmux's "working" and the activity going; your answer is a newer prompt
  if (v.settled && ag.status === "working") return newer ? null : v;
  if (moved.has(ag.id) || (newer && minute() * 60 - ag.lastActivityAt > HOLD)) return null;
  return v;
}

// Something was said after the reading, so the chat has a last line that nobody has read yet: not the same as having none. A busy Mac can
// take minutes to read it.
const unreadLine = (t, ag) => !!FEED && ((t.latestAt || 0) >= FEED.read || (ag ? ag.status !== "ended" && (moved.has(ag.id) || ag.lastActivityAt >= FEED.read) : false));

const FROM_LINE = { prompt: "waiting", asks: "waiting", asked: "waiting", stopped: "waiting", stalled: "waiting", running: "background", waiting: "onOthers", done: "done",
  working: "working", unknown: "idle" };

function chatState(w, t) {
  const ag = hostAgent(w, t);
  const v = verdict(t, ag);
  const status = ag ? ag.status : "";
  let state = "idle", line = v;
  if (v && (v.kind === "prompt" || v.kind === "asked")) state = "waiting";
  else if (status === "needs_input") { state = "waiting"; line = null; }
  else if (status === "working" && !(v && v.settled)) { state = "working"; line = null; }
  else if (v && FROM_LINE[v.kind] !== "idle") state = FROM_LINE[v.kind];
  else if (!v && unreadLine(t, ag)) state = "unchecked";
  else if (t.hasUnread) state = "unread";
  else if (!v && (status === "ended" || (!ag && !feedEntry(t)))) state = "shell"; // cmux lists 24 agents per workspace, so a chat can lack one
  const since = (line && line.at) || (ag && ag.sinceEpoch) || t.latestAt || (ag && ag.lastActivityAt) || 0;
  return { state, since, why: (line && line.why) || "", agent: ag };
}

// The Orchestrator can also have a page: a browser tab with this title. It is no chat, so no list has it; the pinned row opens it.
const isPage = (t) => /^Orchestrator['’]s page$/.test(bareTitle(t));
const orchestratorPage = computed(() => {
  for (const w of data.workspaces() ?? []) for (const t of w.tabs ?? []) {
    if (isPage(t) && !hostAgent(w, t)) return { key: w.id + ":" + t.id, wsId: w.id, surfaceId: t.surfaceId, title: "Orchestrator", focused: !!(t.focused && w.selected), pinned: true, state: "page" };
  }
  return null;
});

function allChats() {
  const out = [];
  const page = orchestratorPage();
  for (const w of data.workspaces() ?? []) {
    for (const t of w.tabs ?? []) {
      if (page && page.key === w.id + ":" + t.id) continue;
      const key = w.id + ":" + t.id;
      if (hidden().includes(key)) continue;
      const s = chatState(w, t);
      out.push({
        key,
        wsId: w.id, project: folderName(w.directory) || w.title,
        surfaceId: t.surfaceId, title: tabTitle(t), focused: !!(t.focused && w.selected), pinned: isOrchestrator(w, t), temporary: isTemporary(w, t) && s.state !== "waiting",
        state: s.state, since: s.since, why: s.why, failed: key in closed(), unread: !!t.hasUnread, ports: t.ports ?? [], prompt: t.latestPrompt || "", agent: s.agent,
      });
    }
  }
  return out;
}

// The chat that runs your other chats is pinned at the top of the left sidebar. It is known by its folder, "orchestrator", or by its name.
const chatFolder = (w, t) => t.directory || (hostAgent(w, t) || {}).directory || w.directory || "";
const isOrchestrator = (w, t) => folderName(chatFolder(w, t)).toLowerCase() === "orchestrator" || /^\W*orchestrator\b/i.test(tabTitle(t));

// Throwaway chats, by a temporary folder or a name that starts with TEST: listed last and not counted, unless one needs you.
const isTemporary = (w, t) => /^(?:\/private)?\/(?:tmp|var\/folders)\//.test(chatFolder(w, t) + "/") || /^TESTS?\b/.test(tabTitle(t));

// A project is a folder: every workspace whose folder matches is one project,
// named after the folder (the last path segment), not the workspace title.
const realFolder = (dir) => (dir && FEED && (FEED.folders || {})[dir]) || dir || "";
function folderName(dir) {
  if (!dir) return "";
  const parts = realFolder(String(dir)).replace(/\/+$/, "").split("/");
  const last = parts[parts.length - 1];
  return parts.length === 3 && parts[1] === "Users" ? "~" : last;
}

// Without the feed, an unread chat may be asking something, so it counts. With it, unread alone doesn't mean "needs you".
const needsYou = (c) => c.state === "waiting" || (!FEED && c.state === "unread");
const isRunning = (c) => c.state === "working" || c.state === "background";
const canClose = (c) => c.state === "done" && !c.pinned;
const onOthers = (c) => c.state === "onOthers";

// The lists in chat-details. Longest waiting first; newest first elsewhere. Unread doesn't count: opening a chat clears its mark, so
// its row would jump away from under the pointer. The pinned chat is only listed while it needs you, and never as safe to close.
function buckets(all) {
  const newest = (a, b) => b.since - a.since;
  const chats = all.filter((c) => !c.temporary && (!c.pinned || needsYou(c)));
  return {
    you: chats.filter(needsYou).sort((a, b) => a.since - b.since),
    unchecked: chats.filter((c) => c.state === "unchecked").sort(newest),
    running: chats.filter(isRunning).sort(newest),
    waits: chats.filter(onOthers).sort(newest),
    done: all.filter(canClose).sort(newest),
    none: chats.filter((c) => (c.state === "idle" || c.state === "unread") && !needsYou(c)).sort(newest),
    temporary: all.filter((c) => c.temporary && !c.pinned && c.state !== "done" && c.state !== "shell").sort(newest),
    shells: all.filter((c) => c.state === "shell" && !c.pinned),
  };
}

// The age, with a dot while the chat is unread.
const ageLabel = (c) => Text(() => (c().unread ? "● " : "") + ago(c().since)).font(10).monospaced()
  .color(() => (c().unread ? stateColor(c().state) : "tertiary")).lineLimit(1).fixedSize().layoutPriority(2);

// What to know about a row before closing it: closing a tab stops its servers, and a tab that cmux kept says so.
const stops = (c) => [c.failed ? "didn't close" : "", c.ports.length ? "stops localhost:" + c.ports.join(", ") : ""].filter(Boolean).join(" · ");

// Every project by name (cmux can move a workspace up when one of its chats finishes), its chats in the order of their tabs, so nothing here
// moves by itself.
function projectList() {
  const chats = allChats().filter((c) => !c.pinned);
  const byFolder = new Map();
  for (const w of data.workspaces() ?? []) {
    const key = realFolder(w.directory) || w.id;
    if (!byFolder.has(key)) byFolder.set(key, { id: key, title: folderName(w.directory) || w.title, wsIds: [], firstWs: w.id, selected: false });
    const p = byFolder.get(key);
    p.wsIds.push(w.id);
    if (w.selected) { p.selected = true; p.firstWs = w.id; }
  }
  return [...byFolder.values()].map((p) => {
    const cs = chats.filter((c) => p.wsIds.includes(c.wsId)), real = cs.filter((c) => !c.temporary && c.state !== "shell");
    const n = (is) => real.filter(is).length;
    return { ...p, chats: cs, n: real.length, wait: n(needsYou), run: n(isRunning), held: n(onOthers), unchecked: n((c) => c.state === "unchecked"), done: n(canClose),
      oldestWaiting: real.filter(needsYou).sort((a, b) => a.since - b.since)[0] || null };
  }).filter((p) => p.chats.length).sort((a, b) => a.title.toLowerCase().localeCompare(b.title.toLowerCase()));
}

// The time for everything that shows an age or a date. cmux's own clock changes every second, and each text that reads it is sent to cmux
// again, changed or not: with 40 chats that was 43 updates a second for nothing.
const now10 = computed(() => Math.floor(((data.clock() ?? {}).epoch || 0) / 10) * 10);

function ago(epoch) {
  if (!epoch) return "";
  const now = now10() || Date.now() / 1000;
  const s = Math.max(0, now - epoch);
  if (s < 60) return "now";
  if (s < 3600) return Math.floor(s / 60) + "m";
  if (s < 86400) return Math.floor(s / 3600) + "h";
  return Math.floor(s / 86400) + "d";
}

function clockTime(ep) {
  if (!ep) return "";
  const d = new Date(ep * 1000);
  const now = new Date((now10() || Date.now() / 1000) * 1000);
  const h24 = d.getHours(), m = String(d.getMinutes()).padStart(2, "0");
  const t = (h24 % 12 || 12) + ":" + m + " " + (h24 >= 12 ? "PM" : "AM");
  if (d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate()) return t;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return months[d.getMonth()] + " " + d.getDate() + ", " + t;
}

function when(ep) {
  if (!ep) return "";
  const a = ago(ep);
  return clockTime(ep) + (a ? " (" + a + ")" : "");
}

// Closing chats. One that is safe to close goes at the first click. Any other asks first, and so does the X that closes a whole list:
// it turns into "Close?" or "Close 12?" for 5 seconds.
const epoch = () => (data.clock() ?? {}).epoch || 0;
const [asking, setAsking] = signal({ key: "", at: 0 });
const [closed, setClosed] = signal({}); // key: until when its row stays hidden. cmux needs a moment; a tab it still has then is back, marked.
const askingKey = computed(() => (epoch() - asking().at < 5 ? asking().key : ""));
const hidden = computed(() => Object.keys(closed()).filter((k) => epoch() < closed()[k]).join(" "));
const closesAtOnce = (c) => c.state === "done" && !c.ports.length;
let lastClick = 0;

// Is this click the one that closes? If not, it was the question, or the second half of a double-click: that must not answer "Close?",
// or close the chat that moved up under the pointer.
function confirmed(key, atOnce) {
  const at = Date.now() / 1000;
  const twice = at - lastClick < 0.5;
  lastClick = at;
  if (twice) return false;
  const yes = atOnce || askingKey() === key;
  setAsking(yes ? { key: "", at: 0 } : { key, at });
  return yes;
}

function closeTabs(chats) {
  const until = Date.now() / 1000 + 10 + chats.length;
  const gone = { ...closed() };
  // The open chat goes last, or cmux would open the next one each time, only to close it too.
  for (const c of [...chats].sort((a, b) => a.focused - b.focused)) {
    const w = (data.workspaces() ?? []).find((x) => x.id === c.wsId);
    const left = ((w && w.tabs) || []).filter((t) => !(epoch() < gone[c.wsId + ":" + t.id])).length;
    gone[c.key] = until;
    // force: cmux refuses to close a tab with a program in it otherwise. It also refuses to close a workspace's last tab.
    if (left > 1) cmux("surface.close", { surface_id: c.surfaceId, workspace_id: c.wsId, force: true });
    else cmux("workspace.close", { workspace_id: c.wsId, force: true });
  }
  setClosed(gone);
}

function closeChat(c) {
  if (confirmed(c.key, closesAtOnce(c))) closeTabs([c]);
}

// The X of the "Safe to close" heading. The list is read again at the second click: a chat that went back to work since is not in it.
const ALL = "all";
const safeToClose = () => allChats().filter(canClose);
function closeAllSafe() {
  const chats = safeToClose();
  if (chats.length && confirmed(ALL, false)) closeTabs(chats);
}

// The X at the end of a row: always there on a chat that is safe to close, on any other while the pointer is on the row.
const asksToClose = (c) => askingKey() === c.key;
const closeX = (asks, question) => Text(() => (asks() ? question() : "✕")).font(10).weight("bold").lineLimit(1).fixedSize().layoutPriority(2)
  .color(() => (asks() ? "#FFFFFF" : "secondary")).paddingHorizontal(5).paddingVertical(1).cornerRadius(6)
  .background(() => (asks() ? C.close : null)).hoverBackground(() => (asks() ? C.close : "#7f7f7f4a")).cursor("pointer");
function closeButton(c) {
  const asks = () => asksToClose(c());
  return closeX(asks, () => "Close?").showOnHover(() => !asks() && !closesAtOnce(c())).onTap(() => closeChat(c()));
}

// "Close 12?", or with a running server among them "Close 12, stop 1 server?"
function closeAllQuestion() {
  const chats = safeToClose();
  const servers = chats.reduce((n, c) => n + c.ports.length, 0);
  return "Close " + chats.length + (servers ? ", stop " + servers + (servers === 1 ? " server?" : " servers?") : "?");
}
const closeAllButton = () => closeX(() => askingKey() === ALL, closeAllQuestion).onTap(closeAllSafe);

// Which chat a row is and where it begins and ends, for a helper outside cmux that shows a preview beside the row under the pointer: a sidebar
// has no hover event of its own. Two texts nobody sees, behind the row at its top and bottom edge, that accessibility reads.
function chatTag(c) {
  const a = c.agent || {};
  return "chat:" + JSON.stringify({ surface: c.surfaceId, workspace: c.wsId, session: a.id, agent: a.kind, path: a.transcriptPath, title: c.title, project: c.project,
    state: c.state, word: stateWord(c.state), color: stateColor(c.state), since: c.since, why: c.why, ports: c.ports, pinned: c.pinned, atOnce: closesAtOnce(c) });
}
// Not "clear": in the left sidebar cmux then gives the text no place (0.65.2).
const unseen = (text) => Text(text).font(1).color("#7f7f7f03").lineLimit(1).layoutPriority(0);
const tagged = (row, c) => ZStack({ alignment: "bottomLeading" }, [unseen(() => "/chat:" + c().surfaceId),
  ZStack({ alignment: "topLeading" }, [unseen(() => chatTag(c())), row])]);

// The open chat's row, in its place in the list.
const markOpen = (row, c) => tagged(row.background(() => (c().focused ? C.selectedBg : null))
  .borderColor(() => (c().focused ? C.selectedBorder : null)).borderWidth(1), c);

// The age with the X beside it, or in its place where the X only comes with the pointer.
const ageAndClose = (c, age) => ZStack({ alignment: "trailing" }, [
  age.paddingTrailing(() => (closesAtOnce(c()) ? 20 : 0)).opacity(() => (asksToClose(c()) ? 0 : 1)).hideOnHover(() => !closesAtOnce(c())),
  closeButton(c),
]).layoutPriority(2);

function jump(c) {
  cmux("workspace.select", { workspace_id: c.wsId });
  if (c.surfaceId) cmux("surface.focus", { surface_id: c.surfaceId, workspace_id: c.wsId });
}

const stateColor = (s) => ({ waiting: C.waiting, unread: C.unread, unchecked: C.unread, working: C.working, background: C.background, onOthers: C.onOthers, done: C.done }[s] || C.idle);
const stateWord = (s) => ({ waiting: "needs you", unread: "finished", working: "working", background: "running", onOthers: "waiting",
  done: "safe to close", unchecked: "not read yet", idle: FEED ? "no status" : "idle", shell: "shell", page: "chat closed" }[s] || s);

const plural = (n, one, many) => n + " " + (n === 1 ? one : many || one + "s");

// The pinned chat, above everything else in both left views. No X: it is the one chat you don't want to close by accident.
// With a page, the row opens that, and a button at its end the chat.
const orchestrators = computed(() => allChats().filter((c) => c.pinned));
const pinnedRows = computed(() => (orchestrators().length || !orchestratorPage() ? orchestrators() : [orchestratorPage()]));
function orchestratorRow(c) {
  const page = () => ((orchestrators()[0] || c()).key === c().key ? orchestratorPage() : null);
  const inFront = () => c().focused || !!(page() && page().focused);
  const first = () => (orchestrators()[0] || c()).key === c().key; // the questions are kept once, however many of these chats are open
  const asks = () => (first() && FEED && FEED.asks) || 0;
  return tagged(HStack({ spacing: 8 }, [
    Image("pin.fill").font(11).color("secondary"),
    VStack({ spacing: 2 }, [
      Text(() => c().title).font(13).weight("semibold").color("primary").lineLimit(1).truncation("tail").frame({ maxWidth: "infinity" }),
      HStack({ spacing: 5 }, [
        Circle({ size: 7 }).fill(() => stateColor(c().state)),
        Text(() => stateWord(c().state) + (asks() ? " ·" : "")).font(11).color("secondary").lineLimit(1).fixedSize(),
        Text(() => (asks() ? plural(asks(), "question") : "")).font(11).weight("semibold").color(C.waiting).lineLimit(1),
      ]),
    ]),
    ForEach({ items: () => (page() && page().key !== c().key ? ["chat"] : []), key: (x) => x }, () =>
      Image("bubble.left").font(12).color("secondary").padding(5).cornerRadius(6).hoverBackground(C.rowHover).cursor("pointer").onTap(() => jump(c()))),
  ]).paddingHorizontal(10).paddingVertical(7).cornerRadius(8)
    .background(() => (inFront() ? C.selectedBg : C.chipBg)).borderColor(() => (inFront() ? C.selectedBorder : null)).borderWidth(1)
    .hoverBackground(C.rowHover).cursor("pointer").onTap(() => jump(page() || c())), c);
}
const pinnedChats = () => ForEach({ items: pinnedRows, key: (c) => c.key }, orchestratorRow);

// Switches between the two left views.
function switcher(current) {
  return HStack({ spacing: 2 }, LAYOUTS.map((l) =>
    HStack({ spacing: 0 }, [Spacer(), Text(l.label).font(12).weight(l.name === current ? "semibold" : "regular").color(l.name === current ? "primary" : "secondary")
      .lineLimit(1).fixedSize(), Spacer()])
      .paddingVertical(4).background(l.name === current ? "#7f7f7f33" : null).cornerRadius(6).hoverBackground("#7f7f7f26").cursor("pointer")
      .onTap(() => cmux("sidebar.custom.select", { name: l.name }))
  )).padding(2).background(C.chipBg).cornerRadius(8);
}

// With `button`, a button at its end, over the X buttons of the rows.
function sectionHeader(label, color, count, button) {
  return HStack({ spacing: 6 }, [
    Circle({ size: 7 }).fill(color),
    Text(label).font(12).weight("semibold").color("secondary").lineLimit(1), // two lines would push the rows down while the X asks
    Text(() => String(count())).font(12).color("tertiary").lineLimit(1).fixedSize().layoutPriority(2),
    Spacer(),
    ...(button ? [button] : []),
  ]).paddingHorizontal(6).paddingVertical(4);
}
