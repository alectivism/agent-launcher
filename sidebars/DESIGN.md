# Design

Audience and job: one person with 5 to 25 agent chats open all day. Left: go to a project. Right: see what needs you and answer it.
Reference: Things 3 — a pinned item and fixed projects on the left, a list grouped by state on the right.
Type: the system font. 15 bold for the open chat, 13 for projects, 12 for chats and headings, 11 for the second line, 10 mono for ages.
Colour: the window's own ground and text. State colours, readable on white and on #1E1E1E: needs you #E8590C, running #1C7ED6, waiting #845EF7, safe to close #2F9E44, idle #868E96. The open chat: #1C7ED6 outline on its 18% tint; the project in front: the tint alone.
Motion: none.

## Screens
- Projects (left): goal, open the right project; first of all the Orchestrator.
- Chats (right): goal, answer the chat that has waited longest; Needs you comes first and its question can be read whole.

## Rules
- Each sidebar has one job. The left never sorts by status, the right never groups by project. A chat stands on the left only in the project in front.
- Nothing moves under the pointer. Projects stand by name, chats by tab on the left and by time on the right; the top of the right panel has a fixed height; the chats of the project in front stand below the projects, not between them.
- No state that a reload would lose (cmux reloads a sidebar about once a minute): no expandable rows.
- Counts are words ("4 running"), three at most, so no colour has to be learned.
- Titles take two lines before they are cut. Headings are in sentence case, without an extra line below them.
- State dots beside headings are this app's own language: they match the colours in the left sidebar.
