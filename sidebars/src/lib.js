// Shared helpers for cmux chat sidebars. build.sh prepends this to each view file.
// Data: https://raw.githubusercontent.com/manaflow-ai/cmux/main/docs/custom-sidebars.md

const LAYOUTS = [
  { name: "chats-inbox", label: "Inbox" },
  { name: "chats-projects", label: "Projects" },
  { name: "chats-compact", label: "Compact" },
  { name: "chats-details", label: "This chat" },
];

const C = {
  waiting: "#E8590C",   // orange: needs you
  unread: "#D97000",
  working: "#1C7ED6",   // blue: running
  background: "#74C0FC", // light blue: the chat is idle, its background work isn't
  onOthers: "#7950F2",   // violet: idle until another chat, a job or somebody else reports back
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
// Kinds: prompt, asks, asked (a question, while its background agents still run), stopped, stalled, running, waiting (on
// another chat, a job or somebody else), done, working, unknown. Null: the lists go by cmux's own states.
const FEED = null;

const feedEntry = (t) => (FEED && (FEED.chats[t.id] || FEED.chats[t.surfaceId])) || null;

// A Codex run started from a chat renames the tab to its whole prompt. The chat's own name is better.
const tabTitle = (t) => ((t.title || "").length > 60 && (feedEntry(t) || {}).name) || t.title || "untitled";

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
  return { state, since, why: (line && line.why) || "" };
}

function allChats() {
  const out = [];
  for (const w of data.workspaces() ?? []) {
    for (const t of w.tabs ?? []) {
      const key = w.id + ":" + t.id;
      if (hidden().includes(key)) continue;
      const s = chatState(w, t);
      out.push({
        key,
        wsId: w.id, project: folderName(w.directory) || w.title, folder: w.directory || w.id, projectColor: w.color || null, wsSelected: w.selected,
        surfaceId: t.surfaceId, title: tabTitle(t), focused: !!(t.focused && w.selected),
        state: s.state, since: s.since, why: s.why, failed: key in closed(), unread: !!t.hasUnread, ports: t.ports ?? [], prompt: t.latestPrompt || "",
      });
    }
  }
  return out;
}

// A project is a folder: every workspace whose folder matches is one project,
// named after the folder (the last path segment), not the workspace title.
function folderName(dir) {
  if (!dir) return "";
  const parts = String(dir).replace(/\/+$/, "").split("/");
  const last = parts[parts.length - 1];
  return parts.length === 3 && parts[1] === "Users" ? "~" : last;
}

const RANK = { working: 0, background: 1, waiting: 2, unread: 3, unchecked: 3, onOthers: 4, idle: 5, done: 6, shell: 7 };
// Without the feed, an unread chat may be asking something, so it counts. With it, unread alone doesn't mean "needs you".
const needsYou = (c) => c.state === "waiting" || (!FEED && c.state === "unread");
const isRunning = (c) => c.state === "working" || c.state === "background";
const onOthers = (c) => c.state === "onOthers";

// The lists in chats-inbox and chat-details. Longest waiting first; newest first elsewhere. Unread doesn't count: opening a chat
// clears its mark, so its row would jump away from under the pointer.
function buckets(chats) {
  const newest = (a, b) => b.since - a.since;
  return {
    you: chats.filter(needsYou).sort((a, b) => a.since - b.since),
    running: chats.filter(isRunning).sort((a, b) => b.since - a.since),
    unchecked: chats.filter((c) => c.state === "unchecked").sort(newest),
    waits: chats.filter(onOthers).sort(newest),
    done: chats.filter((c) => c.state === "done").sort(newest),
    none: chats.filter((c) => (c.state === "idle" || c.state === "unread") && !needsYou(c)).sort(newest),
  };
}

// The age, with a dot while the chat is unread.
const ageLabel = (c) => Text(() => (c().unread ? "● " : "") + ago(c().since)).font(10).monospaced()
  .color(() => (c().unread ? stateColor(c().state) : "tertiary")).lineLimit(1).fixedSize().layoutPriority(2);

// What to know about a row before closing it: closing a tab stops its servers, and a tab that cmux kept says so.
const stops = (c) => [c.failed ? "didn't close" : "", c.ports.length ? "stops localhost:" + c.ports.join(", ") : ""].filter(Boolean).join(" · ");

function projectList() {
  const chats = allChats();
  const byFolder = new Map();
  for (const w of data.workspaces() ?? []) {
    const key = w.directory || w.id;
    if (!byFolder.has(key)) byFolder.set(key, { id: key, title: folderName(w.directory) || w.title,
      wsIds: [], firstWs: w.id, selected: false, color: w.color || "#868E96" });
    const p = byFolder.get(key);
    p.wsIds.push(w.id);
    if (w.selected) { p.selected = true; p.firstWs = w.id; }
  }
  return [...byFolder.values()].map((p) => {
    const cs = chats.filter((c) => p.wsIds.includes(c.wsId)).sort((a, b) => RANK[a.state] - RANK[b.state] || b.since - a.since);
    return { ...p, chats: cs, n: cs.length, wait: cs.filter(needsYou).length, run: cs.filter(isRunning).length, held: cs.filter(onOthers).length,
      oldestWaiting: cs.filter(needsYou).sort((a, b) => a.since - b.since)[0] || null };
  });
}

function ago(epoch) {
  if (!epoch) return "";
  const now = (data.clock() ?? {}).epoch || Date.now() / 1000;
  const s = Math.max(0, now - epoch);
  if (s < 60) return "now";
  if (s < 3600) return Math.floor(s / 60) + "m";
  if (s < 86400) return Math.floor(s / 3600) + "h";
  return Math.floor(s / 86400) + "d";
}

function clockTime(ep) {
  if (!ep) return "";
  const d = new Date(ep * 1000);
  const now = new Date(((data.clock() ?? {}).epoch || Date.now() / 1000) * 1000);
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
const safeToClose = () => allChats().filter((c) => c.state === "done");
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

// The open chat's row, in its place in the list.
const markOpen = (row, c) => row.background(() => (c().focused ? C.selectedBg : null))
  .borderColor(() => (c().focused ? C.selectedBorder : null)).borderWidth(1);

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
const stateWord = (s) => ({ waiting: "needs you", unread: "finished", working: "working", background: "background", onOthers: "waiting",
  done: "safe to close", unchecked: "not read yet", idle: FEED ? "no status" : "idle", shell: "shell" }[s] || s);

// There is no conditional view in the runtime: hide by height.
const show = (cond) => (v) => v.opacity(() => (cond() ? 1 : 0)).frame(() => ({ maxHeight: cond() ? 100000 : 0 }));

// Layout switcher shown at the top of every left sidebar.
function switcher(current) {
  return HStack({ spacing: 2 }, [
    ...LAYOUTS.map((l) =>
      Text(l.label)
        .font(11).weight(l.name === current ? "semibold" : "regular")
        .color(l.name === current ? "primary" : "secondary")
        .lineLimit(1).fixedSize()
        .paddingHorizontal(4).paddingVertical(4)
        .frame({ maxWidth: "infinity" })
        .background(l.name === current ? "#7f7f7f33" : null)
        .cornerRadius(6)
        .hoverBackground("#7f7f7f26")
        .cursor("pointer")
        .onTap(() => cmux("sidebar.custom.select", { name: l.name }))
    ),
  ]).padding(2).background(C.chipBg).cornerRadius(8);
}

// With `button`, a button at its end, over the X buttons of the rows.
function sectionHeader(label, color, count, button) {
  return HStack({ spacing: 6 }, [
    Circle({ size: 7 }).fill(color),
    Text(label).font(11).weight("bold").color("secondary").lineLimit(1), // two lines would push the rows down while the X asks
    Text(() => String(count())).font(11).monospaced().color("tertiary").lineLimit(1).fixedSize().layoutPriority(2),
    Spacer(),
    ...(button ? [button] : []),
  ]).paddingHorizontal(6).paddingVertical(4);
}
