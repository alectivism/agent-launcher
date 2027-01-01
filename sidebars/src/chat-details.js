// Chats: what every chat is doing. Built twice: chat-details (right panel) and chats-details (left sidebar, with the pinned chat and the switcher).
// Top: the chat you're in. Then every chat, sorted by what its last line says, the ones that need you first. Then the rest about the chat you're in.
const chats = computed(() => allChats());
const lists = computed(() => buckets(chats()));

// Automated script, agent-relay, and task-notification messages are not things you typed.
const AUTO_PROMPT = /^\s*(?:<task-notification>|<SYSTEM_MESSAGE>|A message from [^\n]+ is waiting \(this line was sent by a script|Another Claude session sent a message:)/i;
const words = (s) => (AUTO_PROMPT.test(s || "") ? "" : s || "");

// The focused chat, its workspace and its agent.
const cur = computed(() => {
  const ws = (data.workspaces() ?? []).find((w) => w.selected);
  if (!ws) return null;
  const tab = (ws.tabs ?? []).find((t) => t.focused) || (ws.tabs ?? [])[0];
  if (!tab) return null;
  const ag = hostAgent(ws, tab) || null;
  const s = chatState(ws, tab);
  const isLatest = !!(ag && ws.agents && ws.agents[0] && ws.agents[0].id === ag.id);
  const fe = feedEntry(tab);
  const sameFeed = !!(fe && (!ag || fe.id === ag.id));
  const rawPrompt = words(tab.latestPrompt);
  const prompt = (sameFeed && fe.you) || rawPrompt;
  const promptAt = (sameFeed && fe.youAt) || (rawPrompt ? tab.latestAt || 0 : 0);
  const reply = ((isLatest && words(ws.latestMessage)) || (sameFeed && fe.replyText) || "").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/\*\*|`/g, "");
  const replyAt = (sameFeed && fe.replyAt) || (sameFeed && fe.at) || 0;
  return {
    title: tabTitle(tab), project: folderName(ws.directory) || ws.title,
    branch: ws.branch && !/^(main|master)$/.test(ws.branch) ? ws.branch : "",
    state: isPage(tab) ? "" : s.state, since: s.since, prompt, promptAt, reply, replyAt,
    subagents: ag && ag.children ? ag.children.map((k) => ({ key: k.id, label: k.label || "subagent", running: k.running, started: k.startedEpoch })) : [],
    prs: (ws.prs ?? (ws.pr ? [ws.pr] : [])).map((p) => ({ key: String(p.number), label: "#" + p.number + " " + (p.label || ""), url: p.url, status: p.status })),
    ports: (tab.ports ?? []).map((n) => ({ key: String(n) })),
  };
});

const HEADER = 124; // fixed height: the title, state and folder, then your last message and the reply in what is left
const now = () => cur() || {};
const said = (who, key, color, lines) => ForEach({ items: () => (now()[key] ? [key] : []), key: (k) => k }, () =>
  Text(() => who + (now()[key + "At"] ? ", " + when(now()[key + "At"]) : "") + ": " + (now()[key] || "")).font(12).color(color).lineLimit(lines).truncation("tail"));

const LISTS = [
  { key: "you", name: "Needs you", color: C.waiting, lines: 5 },
  { key: "unchecked", name: "Not read yet", color: C.unread, lines: 1 },
  { key: "running", name: "Running", color: C.working, lines: 1 },
  { key: "waits", name: "Waiting", color: C.onOthers, lines: 1 },
  { key: "done", name: "Safe to close", color: C.done, lines: 1 },
  { key: "none", name: FEED ? "No status" : "Idle", color: C.idle, lines: 1 },
  { key: "temporary", name: "Temporary", color: C.idle, lines: 1 },
  { key: "shells", name: "Terminals", color: C.idle, lines: 1 },
];
const filled = computed(() => LISTS.filter((l) => l.key === "you" || lists()[l.key].length));

// One chat: title and age, then its last line. A chat that needs you also names its project, and a plain terminal has it in place of the age.
function listRow(key, lines) {
  return (c) => {
    const under = () => [key === "you" ? c().project : "", stops(c()), c().why].filter(Boolean).join(" · ");
    return markOpen(VStack({ spacing: 1 }, [
      HStack({ spacing: 6, alignment: "top" }, [
        Text(() => c().title).font(12).weight(() => (c().unread ? "bold" : "medium")).color("primary").lineLimit(2).truncation("tail")
          .frame({ maxWidth: "infinity" }),
        ageAndClose(c, key === "shells" ? Text(() => c().project).font(11).color("secondary").lineLimit(1).fixedSize().layoutPriority(2) : ageLabel(c)),
      ]),
      ForEach({ items: () => (under() ? [c()] : []), key: () => "under" }, () => Text(under).font(11).color("secondary").lineLimit(lines).truncation("tail")),
    ]).paddingHorizontal(6).paddingVertical(3).cornerRadius(6)
      .hoverBackground(C.rowHover).cursor("pointer").onTap(() => jump(c())), c);
  };
}

function list(l) {
  const { key, name, color, lines } = l();
  return VStack({ spacing: 1 }, [
    sectionHeader(name, color, () => lists()[key].length || "", key === "done" ? closeAllButton() : null),
    ForEach({ items: () => lists()[key], key: (c) => c.key }, listRow(key, lines)),
    ...(key === "you" ? [ForEach({ items: () => (lists().you.length ? [] : ["none"]), key: (x) => x }, () =>
      Text("Nothing needs you").font(12).color("tertiary").paddingHorizontal(6).paddingVertical(3))] : []),
  ]);
}

// The rest about the open chat: only the parts it has.
const about = computed(() => [
  { key: "subagents", name: "Subagents" },
  { key: "prs", name: "Pull requests" },
  { key: "ports", name: "Running servers" },
].filter((a) => (now()[a.key] || []).length));

const link = (text, url) => Text(text).font(12).color("accent").lineLimit(1).truncation("tail").cursor("pointer").onTap(() => openURL(url()));
const ABOUT = {
  subagents: (k) => HStack({ spacing: 6 }, [
    Circle({ size: 6 }).fill(() => (k().running ? C.working : C.idle)),
    Text(() => k().label).font(11).lineLimit(1).truncation("tail").frame({ maxWidth: "infinity" }),
    Text(() => (k().running ? ago(k().started) : "done")).font(10).monospaced().color("tertiary").fixedSize().layoutPriority(2),
  ]),
  prs: (p) => link(() => p().label + " (" + p().status + ")", () => p().url),
  ports: (p) => link(() => "localhost:" + p().key, () => "http://localhost:" + p().key),
};

function aboutPart(a) {
  const { key, name } = a();
  return VStack({ spacing: 2 }, [
    Divider(),
    Text(name).font(12).weight("semibold").color("secondary").paddingTop(6),
    ForEach({ items: () => now()[key] || [], key: (x) => x.key }, ABOUT[key]),
  ]).paddingHorizontal(6);
}

sidebar(() =>
  VStack({ spacing: 6 }, [
    ...(typeof IN_LEFT !== "undefined" ? [pinnedChats(), switcher("chats-details")] : []),
    // Always the same height: a click on a chat changes this text, and the lists below must not move under the pointer.
    VStack({ spacing: 3 }, [
      Text(() => now().title || "No chat open").font(15).weight("bold").color("primary").lineLimit(2).layoutPriority(3),
      HStack({ spacing: 6 }, [
        Circle({ size: 8 }).fill(() => stateColor(now().state)),
        Text(() => stateWord(now().state) + (now().since && now().state !== "shell" ? " " + ago(now().since) : ""))
          .font(12).weight("semibold").color(() => stateColor(now().state)).lineLimit(1).fixedSize().layoutPriority(2),
        Text(() => [now().project, now().branch].filter(Boolean).join(" · ")).font(12).color("secondary").lineLimit(1).truncation("tail"),
      ]).opacity(() => (cur() ? 1 : 0)).layoutPriority(3),
      said("You", "prompt", "primary", () => (now().reply ? 3 : 5)).layoutPriority(2),
      said("Reply", "reply", "secondary", 5).layoutPriority(1),
      Spacer({ minLength: 0 }),
    ]).paddingHorizontal(6).frame({ height: HEADER }),

    Divider(),
    ForEach({ items: filled, key: (l) => l.key }, list),

    // Never lower than this: scrolled to the end, a panel that shrinks with the next chat would pull the lists down on a click.
    VStack({ spacing: 6 }, [ForEach({ items: about, key: (a) => a.key }, aboutPart), Spacer({ minLength: 0 })]).frame({ minHeight: 160 }),
    Spacer(),
  ]).padding(8)
)
