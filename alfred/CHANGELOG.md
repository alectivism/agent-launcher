# Changelog

## 2.0.0

- Chats open in your terminal app: Terminal, iTerm2, Ghostty, Warp, kitty, WezTerm, cmux, or whatever Alfred's own Terminal setting runs. Automatic, the default, uses the app macOS opens shell scripts with, else cmux if it is installed (so nothing changes if you used this with cmux), else Terminal. cmux is now optional.
- Without cmux, `chats` lists recent chats from each agent's own session files, and resumes them in a new window, with or without a message. Seeing which chats are open, switching to them, and messaging an open chat still need cmux.
- New-chat rows show a green plus and chat rows a blue magnifier.
- Add Context (off by default): a model adds suggestions below your note (what done looks like, what to check) and picks the folder if you named none. Your note stays word for word. Uses your installed Claude Code or Codex, or your own Anthropic API key kept in the Keychain.
- Universal Action Start agent chat: selected text goes below your note.
- Chats show the start of their last reply; ⌘↩ copies it and ⇧ previews it with Quick Look.
- New name: Agent Launcher.
- A suggested Hotkey, ⌃⌥A, for the `agent` keyword. It ships unset.
- Antigravity is labelled Gemini (Antigravity).

## 1.3.0

- Name the model and effort in the note: `sonnet fix the login bug`, `opus max: plan the migration`, `fix the login bug, use sonnet at low effort`. The row shows both before you press ↩. A note that only mentions a model launches as before.
- A model or effort named in the note replaces the same setting in the agent's extra arguments.

## 1.2.0

- Homepage moved to github.com/alectivism/cmux-agent-chats; the repo now also holds cmux sidebars. No change to the workflow.

## 1.1.0

- The `cmux` keyword: recent chats and new chats in one list, with Open cmux first. Rename it in the Workflow Configuration like the other two.

## 1.0.0

- First public release: start chats with the `agent` keyword, find, open, resume and message them with `chats`.
- Checkboxes to turn off the agents you don't use.
