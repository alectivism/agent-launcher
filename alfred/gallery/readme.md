## Setup

Nothing to set up for Terminal, Warp, kitty, or WezTerm. iTerm2 and Ghostty ask once whether Alfred may control them; allow it. To use [cmux](https://cmux.com), open the Automation section of cmux Settings and set Socket Control Mode to Automation: the default mode refuses Alfred.

## Usage

Start a coding-agent chat in your terminal app via the `agent` keyword. Type what you want done, then pick the project folder. Start with a folder's name to skip the list.

![Starting a chat](images/new.png)

* <kbd>↩</kbd> Start the chat with the default agent.
* <kbd>⌘</kbd><kbd>↩</kbd> Start it in Claude Code.
* <kbd>⌥</kbd><kbd>↩</kbd> Start it in Codex.
* <kbd>⌃</kbd><kbd>↩</kbd> Start it in Gemini (Antigravity).
* <kbd>⇧</kbd><kbd>↩</kbd> Start it in Grok.

What you typed becomes the chat's first message. The chat opens in a new window of the terminal set under Open Chats In: Automatic uses the app macOS opens shell scripts with, or Terminal when none is set. With [cmux](https://cmux.com), it opens as a tab beside the other tabs for that folder.

Name a model or effort in the note to start the chat on it: `sonnet fix the login bug`, `opus max: plan the migration`, or `fix the login bug, use sonnet at low effort`. The row shows both before you press <kbd>↩</kbd>. A note that only mentions a model starts the chat as usual, and a modifier key still picks the agent.

Search your recent chats via the `chats` keyword.

![Searching chats](images/chats.png)

* <kbd>↩</kbd> Resume the chat in a new window, or switch to its cmux tab if it is open there.
* <kbd>⇥</kbd> Write a message to the chat.
* <kbd>⌘</kbd><kbd>↩</kbd> Copy the session ID.
* <kbd>⌃</kbd><kbd>↩</kbd> Reveal the chat's folder in Finder.

After <kbd>⇥</kbd>, type the message and press <kbd>↩</kbd>. A closed chat resumes with your message as its next turn. A chat open in cmux gets the message without you leaving what you are doing; <kbd>⌘</kbd><kbd>↩</kbd> sends it and switches to the chat.

![Messaging a chat](images/message.png)

Do both from one list via the `cmux` keyword. Type words to match chats and to start a chat with those words as its note, start with a folder's name to start a chat there, or start with `@` to message a chat.

Configure the Hotkey for faster triggering. <kbd>⌃</kbd><kbd>⌥</kbd><kbd>A</kbd> is a good choice: macOS doesn't use it.

### What needs cmux

Seeing which chats are open and what they are doing, switching to an open chat's tab, and messaging an open chat need cmux. Starting, finding, and resuming chats work in any of the supported terminals: Terminal, iTerm2, Ghostty, Warp, kitty, and WezTerm, plus any other app you set in Alfred's own Terminal preferences.

### Fuller brief

Set Fuller Brief to Claude Code or Codex to add a row that turns your note into a fuller brief before the chat starts. Your own installed app writes it in the new window, with its own login and plan and no API key. It gets the note and your folder names; Claude Code runs with its tools off and Codex runs read-only in an empty folder. With no folder named, it also picks the folder. Off by default.

All three keywords, project folders, the terminal, which agents you use, the default agent, extra arguments for each agent, and cmux tab placement are set in the Workflow’s Configuration. Uncheck an agent you don’t use and its key and chats disappear.
