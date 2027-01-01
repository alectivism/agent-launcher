# Agent Launcher

Agent Launcher is an Alfred workflow for people who run coding agents (Claude Code, Codex, Gemini through Antigravity `agy`, and Grok) in a terminal. This repo also holds two optional cmux sidebars. Install either one, or both; neither needs the other.

- **[Sidebars](#sidebars):** two custom [cmux](https://cmux.com) sidebars: your projects on the left, and on the right every chat sorted by what needs you, with the details of the chat in front of you. Plain JavaScript files that cmux loads; no Alfred needed.
- **[Agent Launcher](#alfred-workflow):** type a note in [Alfred](https://www.alfredapp.com) and a chat starts on it in a project folder, in Terminal, iTerm2, Ghostty, Warp, kitty, WezTerm, or cmux. Find, resume, and message past chats from the same place.

## Sidebars

The left sidebar says where your chats are, the right panel what they are doing.

| Sidebar | Where | What it shows |
|---|---|---|
| `chats-projects` | left | Your Orchestrator chat, pinned. Then one row per project, by name, with what goes on in it ("1 needs you, 4 running, 1 waiting"), then the chats of the project in front, in the order of their tabs |
| `chat-details` | right panel | The chat in front of you: its state, project, your last message and the reply. Then every chat by status: Needs you, Not read yet, Running, Waiting, Safe to close, No status. Then its subagents, pull requests and running servers |
| `chats-details` | left | The same as the right panel, under the pinned chat, for when that panel is closed or shows something else |

The Projects / Chats bar switches between the two left views. A click on a project brings it to the front; a click on its "1 needs you" opens the chat that has waited longest. A project is a folder: every cmux workspace in the same folder counts as one project, named after the folder. Orange means a chat needs you, blue an agent at work, violet that it waits on something else, green that it is safe to close, grey idle. The open chat keeps its place in its list, outlined in blue; opening one doesn't move the others.

**The Orchestrator** is a chat that runs your other chats, for instance with the `chat-orchestrator` plugin named below. The sidebars know it by its folder, `orchestrator`, or by a name that starts with "Orchestrator". It stays at the top of the left sidebar, has no X there, is never part of Close all, and is listed on the right only while it needs you. Without one, nothing is pinned. If it also has a page, a browser tab in cmux titled "Orchestrator's page", the pinned row opens that page, a button at its end opens the chat, and no list counts the page as a chat.

**Temporary chats**, the ones in a temporary folder or with a name that starts with `TEST`, are listed last and not counted, unless one needs you.

### Closing chats

Every chat in a list has an X. A chat that is [safe to close](#closing-lines) always shows it, and one click closes the tab. On any other chat, and on one whose tab runs a server, the X appears while the pointer is on the row; the first click turns it into a red `Close?` and a second click within five seconds closes the tab. Closing a tab ends the agent in it, as closing it in cmux does, and a project's last chat takes its workspace with it. The conversation itself stays on disk: resume it with your agent's resume command or the [Alfred workflow](#alfred-workflow).

The X on the Safe to close heading closes every chat in that list. The first click turns it into a red `Close 12?` (`Close 12, stop 1 server?` when one of them runs a server); a second click within five seconds closes them, the open chat last. The list is read again at that second click, so a chat that went back to work in between stays open. A chat that cmux did not close is back in the list after 10 to 40 seconds, marked `didn't close`. To undo, press cmux's Reopen Last Closed (Command-Shift-T) once per tab. A sidebar can't see text you typed and didn't send; closing a chat loses it.

### Closing lines

cmux knows whether an agent is working, not what it said last, so a chat that asked you something looks the same as one that is finished. If your agents end every reply with a fixed line, the sidebars can sort chats by it:

| Last line | List |
|---|---|
| `🔴 You: <what you must do>` | Needs you, longest waiting first |
| `🔴 Running: <what>` | Running |
| `⏳ Waiting: <what it waits on>` | Waiting: the chat is idle until another chat, a job or somebody else reports back |
| `🟢 Safe to close: <why>` | Safe to close, newest first |
| not read yet: the chat has moved on since the last reading | Not read yet |
| none | No status |

This part needs a job on your Mac, which this repo doesn't include, because a sidebar can't read files and agents store their transcripts in different places. The job reads each chat's last reply and rewrites one line in each installed sidebar, `const FEED = null;`, as `const FEED = {"read": 1766600000, "chats": {"<tab UUID>": {"id": "<session id>", "name": "<chat name>", "kind": "asks", "why": "<the line>", "at": 1766599000}}};`. `read` is when the reading began and `at` is when the reply came, both in epoch seconds. cmux also counts an agent's own notes, such as Claude Code's recap, as activity; so that these don't move a chat to Not read yet, the job can look once more just before it writes and add `"checked": <that time>` beside `read`, with `"later": true` on each chat that has begun another turn since `read`. Two more fields beside `read` are optional: `"asks": 12`, how many open questions your Orchestrator keeps for you, shown on the pinned chat, and `"folders": {"<path>": "<real path>"}` for workspace folders that are links, so that a project goes by its folder's real name. `kind` is `prompt`, `asks`, `asked` (a question, while the chat's background agents still run), `stopped`, `stalled`, `running`, `waiting`, `done`, `working` or `unknown`. cmux reloads a sidebar when its file changes and keeps your scroll position. Replace the file in one step (write a copy elsewhere, then rename it), only when something changed.

The sidebar checks each entry against what cmux says now: an agent at work is Running unless its chat has asked you something, and an entry is ignored once its tab has another session, a newer prompt, or a turn that ended after `read`. Without the job, the lists go by cmux's own states.

To have one chat open, message, wait for and close other agent chats, install the `chat-orchestrator` plugin from [cross-model-agent-delegation](https://github.com/alectivism/cross-model-agent-delegation): `claude plugin install chat-orchestrator --marketplace alectivism/cross-model-agent-delegation`. The plugin and this repo don't depend on each other; each works without the other.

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

To change a sidebar, edit `sidebars/src/*.js` (`lib.js` holds the shared colours, state logic and switcher) and run `sidebars/build.sh` again; cmux reloads open sidebars. cmux's guide to custom sidebars: https://github.com/manaflow-ai/cmux/blob/main/docs/custom-sidebars.md

### Known limits (cmux 0.65.2)

- cmux wraps every custom sidebar in one scroll view, so the switcher scrolls away with the list.
- After you click Files, Find, Vault or Feed in the right panel, cmux shows no Custom tab to get back to `chat-details`. Use This chat in the left switcher instead.
- A sidebar has no hover event, so it can't show a preview by itself. Behind each chat's row stand two texts too small and faint to see: `chat:{...}` (tab, session, transcript, state) at its top edge and `/chat:<tab>` at its bottom edge. A helper app with macOS's Accessibility permission can read them and draw a preview beside the row under the pointer. VoiceOver reads them too.
- A sidebar can't open cmux's Option-Command-F search, so search stays on that shortcut.
- cmux learns a chat's state from the agent's hooks. An interrupted Claude Code turn (Esc) sends no Stop hook, so that chat can show as working until its next turn ends.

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

`./test.sh` runs the workflow tests and the sidebar build tests together.

## AI disclosure

I designed both add-ons, and Claude Code and Codex wrote most of the code. The workflow started as my own launcher, which I use every day; this public version was rewritten from it, and mine is the same workflow with a few extras tied to my setup. The sidebars are the ones I run, with personal details removed.

## License

MIT
