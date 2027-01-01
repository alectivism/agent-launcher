# Agent Launcher

Agent Launcher is an Alfred workflow for people who run coding agents (Claude Code, Codex, Gemini through Antigravity `agy`, and Grok) in a terminal. This repo also holds custom sidebars for [cmux](https://cmux.com), a macOS terminal for coding agents, and five small cmux tools. Each piece works alone, so take one, several, or all of them. Two need the sidebars: `closing-lines` and `peek`.

| Piece | What it does |
|---|---|
| [Alfred workflow](#alfred-workflow) | Type a note in [Alfred](https://www.alfredapp.com) and a chat starts on it in a project folder, in Terminal, iTerm2, Ghostty, Warp, kitty, WezTerm, or cmux. Find, resume, and message past chats from the same place. |
| [Sidebars](#sidebars) | Your projects on the left of cmux, and on the right every chat sorted by what needs you. Plain JavaScript files that cmux loads. |
| [`closing-lines`](#closing-lines) | Reads the last line of each chat's last reply, so the sidebars can sort chats into Needs you, Running, Waiting, and Safe to close. |
| [`child-chats`](#child-chats) | Closes finished chats and keeps a list to reopen them from. It starts switched off. |
| [`recovery`](#recovery) | Reopens the chats that a cmux crash took with it. |
| [`peek`](#hover-preview) | Rest the pointer on a chat in a sidebar and read its whole last message beside it. |
| [`jump`](#jump-to-bottom) | A Jump to bottom button on chat panes that are scrolled up. |

## Before you install

- `child-chats`, the X in the sidebars, and the Close chat button of `peek` close tabs. Closing a tab ends the agent in it. The conversation stays on disk, and your agent's resume command brings it back.
- `closing-lines`, `child-chats`, `recovery`, and `peek` read your agents' transcripts on your Mac.
- `peek` and `jump` need macOS's Accessibility permission, which lets a program read and control other apps. So they are built on your Mac from source you can read, not downloaded.
- None of the cmux tools or sidebars makes a network request.

## Sidebars

The left sidebar says where your chats are, the right panel what they are doing.

| Sidebar | Where | What it shows |
|---|---|---|
| `chats-projects` | left | Your Orchestrator chat, pinned. Then one row per project, by name, with what goes on in it ("1 needs you, 4 running, 1 waiting"), then the chats of the project in front, in the order of their tabs |
| `chat-details` | right panel | The chat in front of you: its state, project, your last message, and the reply. Then every chat by status: Needs you, Not read yet, Running, Waiting, Safe to close, No status. Then its subagents, pull requests and running servers |
| `chats-details` | left | The same as the right panel, under the pinned chat, for when that panel is closed or shows something else |

The Projects / Chats bar switches between the two left views. A click on a project brings it to the front; a click on its "1 needs you" opens the chat that has waited longest. A project is a folder: every cmux workspace in the same folder counts as one project, named after the folder. Orange means a chat needs you, blue an agent at work, violet that it waits on something else, green that it is safe to close, grey idle. The open chat keeps its place in its list, outlined in blue; opening one doesn't move the others.

**The Orchestrator** is a chat that runs your other chats, for instance with the `chat-orchestrator` plugin named below. The sidebars know it by its folder, `orchestrator`, or by a name that starts with "Orchestrator". It stays at the top of the left sidebar, has no X there, is never part of Close all, and is listed on the right only while it needs you. Without one, nothing is pinned. If it also has a page, a browser tab in cmux titled "Orchestrator's page", the pinned row opens that page, a button at its end opens the chat, and no list counts the page as a chat.

**Temporary chats**, the ones in a temporary folder or with a name that starts with `TEST`, are listed last and not counted, unless one needs you.

### Closing chats

Every chat in a list has an X. A chat that is [safe to close](#closing-lines) always shows it, and one click closes the tab. On any other chat, and on one whose tab runs a server, the X appears while the pointer is on the row; the first click turns it into a red `Close?` and a second click within five seconds closes the tab. Closing a tab ends the agent in it, as closing it in cmux does, and a project's last chat takes its workspace with it. The conversation itself stays on disk: resume it with your agent's resume command or the [Alfred workflow](#alfred-workflow).

The X on the Safe to close heading closes every chat in that list. The first click turns it into a red `Close 12?` (`Close 12, stop 1 server?` when one of them runs a server); a second click within five seconds closes them, the open chat last. The list is read again at that second click, so a chat that went back to work in between stays open. A chat that cmux did not close is back in the list after 10 to 40 seconds, marked `didn't close`. To undo, press cmux's Reopen Last Closed (Command-Shift-T) once per tab. A sidebar can't see text you typed and didn't send; closing a chat loses it.

### Install

Requires cmux 0.65 or newer (tested on 0.65.2) and a POSIX shell. The sidebars read only what cmux reports about its own tabs and call five cmux methods when you click: `workspace.select`, `surface.focus` and `sidebar.custom.select` on a row or the switcher, `surface.close` and `workspace.close` on an X. They need no socket setting and no other software; tapping a pull request or server link opens it in your browser.

Run these in a cmux tab: there the `cmux` command is on your `PATH` and allowed to control cmux. From another terminal, the files still install, and you reload them later from a cmux tab.

```sh
git clone https://github.com/alectivism/agent-launcher.git
cd agent-launcher
sidebars/build.sh            # writes ~/.config/cmux/sidebars/*.js and runs `cmux sidebar reload`
```

Then run `cmux sidebar select chats-projects`, or right-click the sidebar button beside the window's traffic lights and pick `chats-projects`. `cmux right-sidebar set custom chat-details` puts the chats in the right panel; Chats in the left switcher shows the same view. An earlier version's `chats-inbox` and `chats-compact` are removed: the right panel and the project rows took over what they showed. To go back to cmux's own sidebar, right-click the sidebar button and pick Default Workspaces.

| Option | Effect |
|---|---|
| `--dry-run` | Prints what it would write and changes nothing |
| `--force` | Overwrites a same-named sidebar file that this script did not build (otherwise it refuses) |
| `--uninstall` | Removes only the files this script built, then reloads |
| `--no-reload` | Skips `cmux sidebar reload` |
| `CMUX_SIDEBARS_DIR=<dir>` | Writes the files to another folder, for staging or inspection. cmux itself loads only `~/.config/cmux/sidebars`, so pair it with `--no-reload` |

To change a sidebar, edit `sidebars/src/*.js` (`lib.js` holds the shared colours, state logic, and switcher) and run `sidebars/build.sh` again; cmux reloads open sidebars. cmux's guide to custom sidebars: https://github.com/manaflow-ai/cmux/blob/main/docs/custom-sidebars.md

### Known limits (cmux 0.65.2)

- cmux wraps every custom sidebar in one scroll view, so the switcher scrolls away with the list.
- After you click Files, Find, Vault or Feed in the right panel, cmux shows no Custom tab to get back to `chat-details`. Use This chat in the left switcher instead.
- A sidebar has no hover event, so it can't show a preview by itself. Behind each chat's row stand two texts too small and faint to see: `chat:{...}` (tab, session, transcript, state) at its top edge and `/chat:<tab>` at its bottom edge. The [hover preview](#hover-preview) reads them through Accessibility and draws the preview beside the row under the pointer. VoiceOver reads them too.
- A sidebar can't open cmux's Option-Command-F search, so search stays on that shortcut.
- cmux learns a chat's state from the agent's hooks. An interrupted Claude Code turn (Esc) sends no Stop hook, so cmux keeps calling that chat working until its next turn ends. [`closing-lines`](#closing-lines) checks Claude Code's own session file (for Codex, its transcript) and tells the sidebars, which then stop showing the chat as working within about 15 seconds.

## cmux tools

Tested on cmux 0.65.2 and macOS 27.3, with Claude Code and Codex. Not tested: the first permission prompt on a Mac other than mine, and Antigravity and Grok beyond reading their transcripts.

### Install the cmux tools

The installer needs cmux 0.65 or newer and Apple's Command Line Tools (`xcode-select --install`), which bring `/usr/bin/python3` and the Swift compiler. It checks each piece's needs and names the fix. No sudo, no downloads.

```sh
git clone https://github.com/alectivism/agent-launcher.git
cd agent-launcher
sidebars/build.sh                             # the sidebars, which closing-lines and peek need
./install.py add closing-lines child-chats    # any of: closing-lines, child-chats, recovery, peek, jump
./install.py status                           # what is installed, and whether it runs
```

Each piece is copied to `~/.local/share/agent-launcher/<piece>` and runs as the LaunchAgent `io.github.alectivism.agent-launcher.<piece>`. You can delete the clone afterwards. To update, run `add` again from a newer clone.

| Command | Effect |
|---|---|
| `./install.py add <piece>...` | Installs and starts pieces |
| `./install.py status` | Whether each piece is installed and running |
| `./install.py remove <piece>...` | Stops a piece and takes it off this Mac. Its settings and lists stay in `~/.local/state/agent-launcher/<piece>` |
| `--purge` | With `remove`: also deletes those and the log, and with the last piece `~/.local/state/agent-launcher/shared` (chats closed on purpose) |
| `--dry-run` | Says what would happen and changes nothing |
| `--no-start` | With `add`: copies or builds the piece without starting it |

Without the clone, run `~/.local/share/agent-launcher/install.py remove <piece>`. The commands `child-chats` and `chats-recover` go in `~/.local/bin`; the installer says when that isn't on your `PATH`. Logs go to `~/Library/Logs/agent-launcher/<piece>.log`.

### Socket Control Mode

`child-chats`, `recovery`, and `peek` (for its buttons) ask cmux from outside its tabs to list, open, or close tabs, which cmux refuses by default. In cmux's Settings, under Automation, set Socket Control Mode to Automation. That mode lets any program that runs as you control cmux. The installer checks it, with cmux open, before it installs these three. `closing-lines` and `jump` don't need it.

### Opening and messaging chats from a chat

The `agent-chats` skill of the `chat-orchestrator` plugin from [cross-model-agent-delegation](https://github.com/alectivism/cross-model-agent-delegation) does that: `claude plugin install chat-orchestrator --marketplace alectivism/cross-model-agent-delegation`. `child-chats` reads the list of chats that skill opens. Neither depends on the other.

### Closing lines

cmux knows whether an agent is working, not what it said last, so a chat that asked you something looks like a finished one. If your agents end every reply with a fixed line, `closing-lines` reads it and the sidebars sort by it:

| Last line | List |
|---|---|
| `🔴 You: <what you must do>` | Needs you, longest waiting first |
| `🔴 Running: <what>` | Running |
| `⏳ Waiting: <what it waits on>` | Waiting: the chat is idle until another chat, a job, or somebody else reports back |
| `🟢 Safe to close: <why>` | Safe to close, newest first |
| not read yet: the chat has moved on since the last reading | Not read yet |
| none | No status |

**What it does:** every 15 seconds it reads the last reply of each open chat (Claude Code, Codex, Antigravity, and Grok) and writes its last line into the sidebars that `sidebars/build.sh` built. `Running:` unchanged for 6 hours, or `Waiting:` for 24, shows as Stalled; an API error as Stopped; `Waiting: on you` as Needs you. It also fills in the right panel's last message and reply, so the sidebar files in `~/.config/cmux/sidebars` quote your chats, readable by you alone.

Add this to your `CLAUDE.md` (Claude Code) or `AGENTS.md` (Codex):

```markdown
## Closing line

End every reply with one closing line, and put nothing after it:

- When your work in this chat is done and nothing waits on me: 🟢 Safe to close: <why>
- When anything waits on me (a question, a decision, a step only I can take): 🔴 You: <what I must do>
- When work you started in this chat still runs: 🔴 Running: <what>
- When this chat is idle until another chat, a job, or a person reports back: ⏳ Waiting: <on what>

Write that line as plain text, without backticks or a list marker. If the chat is done only once I act ("safe to close once you merge"), use 🔴 You: instead.
```

The marks are optional: the words and the colon count.

**Needs:** the sidebars, not Socket Control Mode.

**Install:** `./install.py add closing-lines`. `~/.local/share/agent-launcher/closing-lines/closing_lines.py show` prints what it reads and changes nothing.

**Turn off:** `./install.py remove closing-lines` stops it and takes the chats' lines out of the sidebars, which then go by cmux's own states.

**Known limits:**

- Each write reloads the sidebar, so it writes only when a line changed, and otherwise every 4 minutes.
- A chat without a closing line goes by cmux's own state. Between a reply and the next reading, a chat shows as Not read yet; on a busy Mac that can take minutes.

**Writing your own job instead:** rewrite one line in each built sidebar, `const FEED = null;`, as `const FEED = {"read": 1766600000, "chats": {"<tab UUID>": {"id": "<session id>", "name": "<chat name>", "kind": "asks", "why": "<the line>", "at": 1766599000}}};`. `read` and `at` (the reply) are epoch seconds. `kind` is `prompt`, `asks`, `asked`, `stopped`, `stalled`, `running`, `waiting`, `done`, `working`, or `unknown`. The comment above that line in `sidebars/src/lib.js` lists the optional fields. Replace the file in one step (write a copy elsewhere, then rename it), only when something changed.

### Child chats

**What it does:** closes finished chats and keeps a list to reopen them from. It starts switched off. `child-chats` prints, for every open chat, `would close:` and why or `stays:` and what it waits for, then whether closing is on.

A chat closes only when the last line of its last reply says `Safe to close:`, in one of two ways:

1. A chat that another chat opened with the `agent-chats` skill, in which nobody else typed or answered a question: half a minute after its opener has read the result and gone on.
2. Any other chat: after 24 hours without use (see `after` below).

Either way, all of this must still hold right before the tab closes:

- The chat runs Claude Code or Codex. It never closes Antigravity or Grok chats.
- Nothing runs in it: Claude Code's session file says idle and no task or wake-up is scheduled, or no command runs under Codex.
- Its message box is empty, and no question is open in it.
- It isn't the tab in front, and no cmux message is waiting for it.
- No chat that it opened is still open.
- It isn't your Orchestrator chat (folder `orchestrator`, or a name starting with "Orchestrator") or a chat you told it to keep.
- cmux has run for 10 minutes, since after a restart chats come back one by one.

When anything can't be read, the chat stays open. At most five close per pass, every 20 seconds, and `recovery` leaves them closed.

| Command | Effect |
|---|---|
| `child-chats` | The list above |
| `child-chats on`, `child-chats off` | Turns closing by itself on or off |
| `child-chats after <hours>`, `child-chats after never` | How long an unused finished chat stays open (24 by default), or no closing by age |
| `child-chats keep <chat>`, `child-chats unkeep <chat>` | Never closes this open chat, or may close it again. `<chat>` is part of its name or the start of its session ID |
| `child-chats close <chat>` | Closes one chat now, if nothing runs in it, its message box is empty, and it isn't the tab in front. An agent may close only a chat that it opened, in which nobody else typed |
| `child-chats closed [n]` | The last `n` it closed (20 by default), newest first, with time, reason, and last line |
| `child-chats reopen <x>` | Opens a closed chat again in a new tab in its folder; run by an agent, in the background. `<x>` is a number from `closed`, part of a name, or a session ID |

**Needs:** Socket Control Mode set to Automation, and agents that end on [closing lines](#closing-lines). The first way needs the [`chat-orchestrator` plugin](#opening-and-messaging-chats-from-a-chat); without it, only the age rule applies.

**Install:** `./install.py add child-chats`, then `child-chats` to see what it would close, and `child-chats on`.

**Turn off or uninstall:** `child-chats off` stops closing and keeps the lists. `./install.py remove child-chats` takes it off this Mac; `--purge` also deletes its settings and lists in `~/.local/state/agent-launcher/child-chats`.

**Known limits:**

- I tested closing with throwaway Claude Code chats, and Codex chats only with made-up data.
- A reopened chat starts with your agent's usual permission settings, not the flags it first had.
- A chat whose folder is gone can't be reopened.
- When a workspace's last tab closes, cmux closes the workspace with it.

### Recovery

**What it does:** every 2 minutes it records which chats are open in cmux. When cmux starts again after a crash, a force quit, or a hang, it waits 4 minutes for cmux's own restore, reopens in new tabs the Claude Code, Codex, and Antigravity chats that still have no tab, and posts a notification. It only opens new tabs and never types into one. It leaves closed any chat that `child-chats` or `peek` closed, and any Claude Code chat whose last reply said "Safe to close" or "all done".

After a normal quit or a restart of the Mac it reopens nothing; a notification says how many chats didn't come back, if any, and suggests `chats-recover --yes`. The first pass after install only records.

`chats-recover` does it by hand; without `--yes` it is a dry run:

| Command | Effect |
|---|---|
| `chats-recover` | Prints what it would reopen, and why it skips the rest |
| `chats-recover --yes` | Reopens them one at a time; the table goes to `~/.local/state/agent-launcher/recovery/last-report.md` |
| `--in-place` | Types the resume command into a chat's blank tab that is still there, only at an empty shell prompt. Without it, the table gives you the command |
| `--keep-permissions` | Brings back `--dangerously-skip-permissions` and `bypassPermissions` where a chat had them. Without it, your agent's usual permission prompts apply |
| `--all` | Also reopens chats that said they were done |

Optional, for tabs left blank after a restart because cmux missed the shell's ready report, add to `~/.zshrc`:

```sh
source ~/.local/share/agent-launcher/recovery/ready-retry.zsh
```

It resends that report for up to three minutes, until a command runs. `export CMUX_NO_READY_RETRY=1` turns it off. The installer doesn't add the line.

**Needs:** Socket Control Mode set to Automation; zsh for the optional line.

**Install:** `./install.py add recovery`.

**Turn off or uninstall:** `./install.py remove recovery`, then take the `ready-retry.zsh` line out of `~/.zshrc` yourself. `--purge` also deletes the recorded chats and the last report.

**Known limits:**

- I tested reopening with a throwaway chat whose tab was closed and with made-up crash data, but never through a real cmux crash with this version.
- It doesn't reopen Grok chats, or a chat whose folder is gone.
- After three launches it can't confirm, it stops reopening for that run. `chats-recover --retry-uncertain` tries them again.

### Hover preview

**What it does:** rest the pointer on a chat in either sidebar, and after about a third of a second a panel beside the row shows its title, state, time, whole last message, and the buttons Open chat and Close chat. It never takes the keyboard; a click, key, or scroll hides it.

Close chat closes a chat that is safe to close in one click. Any other chat, and any doubt, gets a question first, such as "Unsent text in its box. Close anyway?", and a second click within five seconds closes it. After a close, the panel shows Reopen for a moment.

**Needs:** the sidebars, Socket Control Mode set to Automation, the Accessibility permission, and Apple's Command Line Tools to build it.

**Install:** `./install.py add peek` builds, tests, and starts `Chat Peek.app` in `~/.local/share/agent-launcher/peek`. When macOS asks, switch on Chat Peek under Privacy & Security, Accessibility. macOS ties the permission to the build, so a changed build needs it again; `add` rebuilds only when the source changed.

A program that already has the permission, such as BetterTouchTool, can start it instead: `./install.py add peek --no-start`, then have that program run `~/.local/share/agent-launcher/peek/Chat Peek.app/Contents/MacOS/cmux-peek` without `--agent`. It then uses that program's permission, quits without one, and quits 10 seconds after cmux.

**Turn off or uninstall:** `./install.py remove peek` stops it, takes back its Accessibility permission, and deletes the app.

**Known limits:**

- It finds the rows through cmux's Accessibility tree, so a cmux update that changes the window can hide them. `cmux-peek --probe` prints the rows it sees; the log is `~/Library/Logs/cmux-peek.log`.
- Once Reopen is gone, resume a closed chat with your agent's resume command or the [Alfred workflow](#alfred-workflow).

### Jump to bottom

**What it does:** puts a Jump to bottom button over a cmux chat pane scrolled up more than about a row and a half; a click scrolls to the bottom. It reads New output when output arrives meanwhile. The wheel and drags pass through to cmux.

**Needs:** a pane with a scroll bar, which cmux removes for full-screen programs, so Claude Code's fullscreen mode gets no button (it has its own). Classic Claude Code (`"tui": "default"` in its settings) and Codex with `alternate_screen = "never"` keep it. Also the Accessibility permission and Apple's Command Line Tools, not Socket Control Mode.

**Install:** `./install.py add jump` builds, tests, and starts `Jump to Bottom.app` in `~/.local/share/agent-launcher/jump`; switch it on when macOS asks. As with `peek`, a changed build needs the permission again, and another program with the permission can run `Jump to Bottom.app/Contents/MacOS/cmux-jump` without `--agent` after `./install.py add jump --no-start`.

**Turn off or uninstall:** `./install.py remove jump` stops it, takes back its Accessibility permission, and deletes the app.

**Known limits:**

- It looks at each pane every 150 ms while a cmux window is on screen, and hides the button where another window covers that spot.
- A click on the button also focuses that pane. `cmux-jump --probe` prints what it sees for each pane; the log is `~/Library/Logs/cmux-jump.log`.

## Alfred workflow

![Starting a chat](alfred/gallery/images/new.png)

Type a note in [Alfred](https://www.alfredapp.com) and a coding-agent chat starts on it in a project folder, in your terminal app. Find, resume, and message past chats from the same place. Works with Terminal, iTerm2, Ghostty, Warp, kitty, WezTerm, and cmux; cmux adds open-chat status and messaging of open chats.

### Download

Get the `.alfredworkflow` file from the [latest release](https://github.com/alectivism/agent-launcher/releases/latest) and open it. Alfred asks for your projects folder on install.

### Requirements

- macOS 14 or newer and Alfred 5 or newer with the Powerpack. Tested on Alfred 6.0.6 and macOS 27.2.
- At least one agent CLI: `claude`, `codex`, `agy`, or `grok`. If the one you pick is missing, the new window says so and links to its install page.
- `/usr/bin/python3`, which comes with Apple's Command Line Tools. macOS offers to install them the first time it is needed.
- Optional: cmux 0.65 or newer (tested on 0.65.2).

### Setup

Nothing to set up for Terminal, Warp, kitty, or WezTerm. iTerm2 and Ghostty ask once whether Alfred may control them: allow it, or later in System Settings, under Privacy & Security, Automation. For cmux, open the Automation section of cmux Settings and set Socket Control Mode to Automation; the default mode only lets programs started inside cmux control it. Automation mode lets any program running as your user control cmux, the same access Alfred already has to your terminal. The sidebars don't need this setting.

A Hotkey for the `agent` keyword ships unset, because Alfred drops hotkeys on import. <kbd>⌃</kbd><kbd>⌥</kbd><kbd>A</kbd> is a good choice: macOS doesn't use it, and neither do Raycast, Rectangle, or the ChatGPT and Claude apps by default. Set it in the Workflow's Configuration, under Hotkeys.

### Usage

Start a chat via the `agent` keyword: type what you want done, then pick the project folder. Start with a folder's name (`agent api-server add rate limits`) to skip the list. The note becomes the chat's first message.

| Key | Starts the chat in |
|---|---|
| <kbd>↩</kbd> | the default agent (Claude Code unless you change it) |
| <kbd>⌘</kbd><kbd>↩</kbd> | Claude Code |
| <kbd>⌥</kbd><kbd>↩</kbd> | Codex |
| <kbd>⌃</kbd><kbd>↩</kbd> | Gemini, through Google's Antigravity CLI (`agy`) |
| <kbd>⇧</kbd><kbd>↩</kbd> | Grok |

#### Where chats open

Open Chats In sets the app. Automatic uses the app macOS opens shell scripts with when it is one of those below; macOS has no other default-terminal setting, and apps that offer "make default" set this one. If none is set, or it isn't one of those, Automatic picks cmux if it is installed and Terminal otherwise.

| App | How the chat opens |
|---|---|
| Terminal | a new window |
| iTerm2, Ghostty | a new window, through AppleScript (macOS asks once) |
| Warp | a new window, from a one-use launch configuration in `~/.warp/launch_configurations` that the chat deletes as it starts |
| kitty, WezTerm | a new window, through the app's own command |
| cmux | a new tab in the sidebar item that already holds tabs for that folder |
| Alfred's Terminal setting | whatever Alfred Preferences → Features → Terminal runs, including your own AppleScript for other apps |

#### Model and effort

Name a model in the note and the chat starts on it. The row shows the model and effort before you press <kbd>↩</kbd>, and the note is sent as you typed it.

| Note | <kbd>↩</kbd> starts |
|---|---|
| `sonnet fix the login bug` | Claude Code on Sonnet |
| `opus max: plan the migration` | Claude Code on Opus at max effort |
| `fix the login bug, use sonnet at low effort` | Claude Code on Sonnet at low effort |
| `astra high: find the memory leak` | Codex on the newest Astra it lists, at high effort |
| `sonnet keeps crashing, find out why` | the default agent and model: Sonnet is the subject here |

- **Models:** `opus`, `sonnet`, `haiku`, and `fable` for Claude Code; `astra`, `sol`, `terra`, and `luna` for Codex, read from the model list in `~/.codex/models_cache.json`. The last three need a colon, an effort, or "use", because they are also ordinary words.
- **What counts:** a model at the start of the note, or a clause that is an instruction by itself ("use sonnet", "run this on opus", "at low effort"). The check is a set of text patterns, so look at the row if a note is about a model.
- **Modifier keys win:** <kbd>⌥</kbd><kbd>↩</kbd> on a Sonnet note starts Codex on its usual model, and still uses the effort you named.
- **Effort:** `low`, `medium`, `high`, `xhigh`, `max`, or `ultra`, lowered to the highest one the model offers (raised to its lowest if you go under it). It works for Claude Code, Codex, and Grok. Antigravity ignores it.
- **Extra arguments:** a model or effort in the note replaces the `--model` or effort set in the agent's arguments, for that chat only.

#### Add context

Set Add Context and the list gains a row, Add context with …, then start. Pick it and the new window shows a model adding a short block below your note: what finished looks like, what to check, what to do next, and how to prove it worked. Your note stays on top, word for word, and the block is marked as a model's suggestions that your note overrides. With no folder named, the model also picks one of your project folders, and when the note names no effort it can raise or lower the agent's effort. If it fails or takes over 90 seconds, or you press <kbd>⌃</kbd><kbd>C</kbd>, the chat starts with your note as typed. Off by default.

| Add Context | Who writes the block | Cost |
|---|---|---|
| Claude Code | your installed `claude`, with its tools, MCP servers, and hooks off, in an empty temporary folder | your Claude plan |
| Codex | your installed `codex`, read-only and unsaved, in an empty temporary folder, with your own Codex settings and MCP servers; slower, about a minute on our test Mac | your ChatGPT plan |
| Anthropic API key | one request to `api.anthropic.com` (model `claude-sonnet-5-6`; set a workflow variable `anthropic_model` to change it) | billed per request to your API account |

The model gets your note and your folder names, nothing else. The first time you use the API key option, the row asks for your key in a hidden box and keeps it in your login Keychain (item `com.alecfoster.agent-launcher`), never in Alfred's settings. To change or remove it, open Keychain Access and search for agent-launcher.

#### Selected text

Select text in any app, open Alfred's Universal Actions, and pick Start agent chat. Type your note as usual; the selected text goes below it, labelled as copied from another app. Add Context never sees the selected text, so a page someone else wrote can't steer it.

#### Finding chats

Search recent chats via the `chats` keyword. <kbd>↩</kbd> resumes a chat in a new window, or switches to its tab when it is open in cmux. <kbd>⇥</kbd> fills in `@<id> `: type a message and press <kbd>↩</kbd>. A closed chat resumes with the message as its next turn; a chat open in cmux gets it typed in without you leaving what you are doing, and <kbd>⌘</kbd><kbd>↩</kbd> sends it and switches to the chat. Each chat shows the start of its last reply. <kbd>⌘</kbd><kbd>↩</kbd> on a chat copies that reply (its session ID when there is none yet), <kbd>⇧</kbd> previews it with Quick Look, and <kbd>⌃</kbd><kbd>↩</kbd> reveals the chat's folder in Finder.

![Searching chats](alfred/gallery/images/chats.png)

The `cmux` keyword does both from one list: up to eight recent chats, then a new chat in each of up to twelve folders (with cmux installed, Open cmux comes first). Typed words match chats and also offer to start a chat with those words as the note; `cmux api-server add rate limits` starts a chat in that folder, and `cmux @<id> <message>` messages a chat.

| | Any terminal | With cmux |
|---|---|---|
| Start a chat, name its model | yes | yes |
| List, search, and resume recent chats | yes, from each agent's own session files | yes, from cmux's index |
| Resume a closed chat with a message | yes | yes |
| See which chats are open and what they're doing | no | yes |
| Switch to an open chat | no | yes |
| Message an open chat | no | yes |
| Put new tabs beside the folder's other tabs | no | yes |

### Configuration

To change these, open Alfred Preferences, select Agent Launcher under Workflows, and click Configure Workflow.

| Setting | Default | What it does |
|---|---|---|
| New Chat Keyword | `agent` | Starts a chat. |
| Search Keyword | `chats` | Finds, resumes, or messages a chat. |
| Everything Keyword | `cmux` | Chats and folders in one list. |
| Open Chats In | Automatic | The terminal app, as in [Where chats open](#where-chats-open). |
| Projects Folder | none, required | Each folder inside it is a project. |
| More Folders | empty | Other project folders, one path per line. |
| Agents | all four on | Uncheck the agents you don't use: their modifier key stops working and their chats leave the `chats` list. |
| Default Agent | Claude Code | The agent <kbd>↩</kbd> starts. If it is turned off, <kbd>↩</kbd> starts the first agent that is on. |
| Add Context | Off | Claude Code, Codex or your Anthropic API key adds the [add context](#add-context) row. |
| New Tabs Open | with other tabs for the same folder | cmux only. Or always in a new sidebar item. |
| Switch to cmux | on | cmux only. Off keeps new and resumed chats in the background. |
| Arguments for each agent | empty | Added to every command for that agent, for example `--permission-mode plan` for Claude Code. |

To use a cmux CLI outside `/Applications/cmux.app`, `~/Applications/cmux.app`, `/opt/homebrew/bin` or `/usr/local/bin`, add a workflow variable named `cmux_path` with its full path. The workflow runs whatever file that variable names.

### How it works

Agent Launcher is two Python files that use only the Python standard library: [`agentchats.py`](alfred/workflow/agentchats.py) (rows, launching, cmux) and [`agentfiles.py`](alfred/workflow/agentfiles.py) (reading recent chats from session files).

- A new or resumed chat runs from a one-use shell script in Alfred's cache folder. Your note, the folder, and the agent's arguments are quoted inside that script, so nothing you type is ever read as a shell command, and the script deletes itself when it starts. Terminals only receive the script's path: as a file to open (Terminal), an AppleScript argument (iTerm2, Ghostty), a command argument (kitty, WezTerm, Alfred), or a quoted string in a launch configuration (Warp).
- Outside cmux, the script puts the agent's own folder and your login shell's `PATH` in front, because terminals started by Alfred don't always run your login shell.
- Recent chats come from `cmux vault sessions` when cmux runs, and otherwise from each agent's own files: `~/.claude/projects` (or `CLAUDE_CONFIG_DIR`), `~/.codex/sessions` (or `CODEX_HOME`), `~/.gemini/antigravity-cli`, and `~/.grok`. The workflow reads only the start and end of each file, for the folder, title and last reply, keeps the list in Alfred's cache folder and refreshes it in the background at most once a minute. Scripted and headless runs are left out.
- With cmux, `cmux current --json` lists open chats and their state. Before a message is typed into a tab, the workflow checks with `ps` that the agent is the program in the foreground of that tab's terminal, so a message never lands in a plain shell after the agent quits. cmux itself refuses to type over unsent text or into an open question, and the workflow tells you when that happens.

The workflow makes no network requests of its own, except one request to `api.anthropic.com` per chat when Add Context uses your API key. The agents you start, and the Claude Code or Codex that adds context, talk to their own services as usual.

### Building from source

```sh
python3 alfred/build.py                                 # writes alfred/workflow/info.plist and alfred/dist/*.alfredworkflow
/usr/bin/python3 -m unittest discover -s alfred/tests    # tests, no cmux or terminal apps needed
python3 alfred/assets/make_icon.py                       # redraws the icons (needs Pillow)
```

`alfred/assets/demo/fake-cmux.py` stands in for cmux with made-up chats, for screenshots.

`./test.sh` runs the tests of every piece: the workflow, the sidebars, the shared code, `closing-lines`, `child-chats`, `recovery`, `peek`, and the installer, plus the Swift self-tests.

## AI disclosure

I designed the workflow, the sidebars, and the cmux tools. Claude Code and Codex wrote most of the code, and Codex and Gemini reviewed the plan for the cmux tools. The workflow started as my own launcher, which I use every day; this public version was rewritten from it, and mine is the same workflow with a few extras tied to my setup. The sidebars are the ones I run, with personal details removed, and the cmux tools are versions of the ones I run, without the parts tied to my setup.

## License

MIT
