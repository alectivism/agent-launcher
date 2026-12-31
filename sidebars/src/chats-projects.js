// Projects: where your chats are. The pinned chat, one row per project with what goes on in it, then the chats of the project in front.
const projects = computed(() => projectList());
const front = computed(() => projects().filter((p) => p.selected));

// What a project's chats are doing, in words. Three at most, or they don't fit: the rest only when there is nothing else to say.
const parts = (p) => {
  const some = [
    { key: "you", text: p.wait + (p.wait === 1 ? " needs you" : " need you"), n: p.wait, color: C.waiting },
    { key: "run", text: p.run + " running", n: p.run, color: C.working },
    { key: "held", text: p.held + " waiting", n: p.held, color: C.onOthers },
  ].filter((x) => x.n);
  if (some.length) return some;
  if (p.unchecked) return [{ key: "unchecked", text: p.unchecked + " not read yet", color: C.unread }];
  if (p.done) return [{ key: "done", text: p.done + " to close", color: C.done }];
  return [{ key: "n", text: plural(p.chats.length, p.n ? "chat" : "tab"), color: "secondary" }];
};

function projectRow(p) {
  return VStack({ spacing: 2 }, [
    Text(() => p().title).font(13).weight(() => (p().selected ? "bold" : "medium")).color("primary").lineLimit(1).truncation("tail").frame({ maxWidth: "infinity" }),
    HStack({ spacing: 8 }, [ // no Spacer: it would take room from the words
      ForEach({ items: () => parts(p()), key: (x) => x.key }, (x) => {
        const text = Text(() => x().text).font(11).weight(() => (x().key === "you" ? "semibold" : "regular")).color(() => x().color).lineLimit(1);
        // The words "2 need you" open the chat that has waited longest.
        return x().key === "you" ? text.fixedSize().layoutPriority(2).cursor("pointer").onTap(() => p().oldestWaiting && jump(p().oldestWaiting)) : text;
      }),
    ]),
  ]).paddingHorizontal(10).paddingVertical(5).cornerRadius(8)
    .background(() => (p().selected ? C.selectedBg : null))
    .hoverBackground(C.rowHover).cursor("pointer")
    .onTap(() => cmux("workspace.select", { workspace_id: p().firstWs }));
}

// A chat of the project in front, in the order of its tabs.
function chatRow(c) {
  const plain = () => c().state === "shell";
  return markOpen(HStack({ spacing: 7, alignment: "top" }, [
    Circle({ size: 7 }).fill(() => (plain() ? "clear" : stateColor(c().state))).stroke(() => (plain() ? C.idle : null)).paddingTop(4),
    Text(() => c().title).font(12).weight(() => (needsYou(c()) || c().unread ? "semibold" : "regular"))
      .color(() => (c().temporary || plain() ? "secondary" : "primary")).lineLimit(2).truncation("tail").frame({ maxWidth: "infinity" }),
    ageAndClose(c, Text(() => (plain() ? "" : ago(c().since))).font(10).monospaced().color("tertiary").lineLimit(1).fixedSize().layoutPriority(2)),
  ]).paddingHorizontal(10).paddingVertical(4).cornerRadius(6)
    .hoverBackground(C.rowHover).cursor("pointer").onTap(() => jump(c())), c);
}

sidebar(() =>
  VStack({ spacing: 8 }, [
    pinnedChats(),
    switcher("chats-projects"),
    VStack({ spacing: 2 }, [ForEach({ items: projects, key: (p) => p.id }, projectRow)]),
    ForEach({ items: () => (projects().length || orchestrators().length ? [] : ["none"]), key: (x) => x }, () =>
      Text("No chats open").font(12).color("secondary").paddingHorizontal(10)),
    ForEach({ items: front, key: () => "front" }, (p) => VStack({ spacing: 1 }, [
      Divider(),
      Text(() => "Chats in " + p().title).font(12).weight("semibold").color("secondary").lineLimit(1).truncation("tail").paddingHorizontal(10).paddingTop(8).paddingBottom(3),
      ForEach({ items: () => p().chats, key: (c) => c.key }, chatRow),
    ])),
    Spacer(),
  ]).padding(8)
)
