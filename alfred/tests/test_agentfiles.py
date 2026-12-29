"""Tests for agentfiles.py, on fake home folders.
Run: /usr/bin/python3 -m unittest discover -s alfred/tests -p 'test_agentfiles.py' -v"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "workflow"))
import agentfiles as af  # noqa: E402

PROJ = "/Users/x/proj"
A, B, C, D = ("aaaaaaaa-0000-0000-0000-%012d" % n for n in range(4))


def user(text, cwd=PROJ, **extra):
    return dict({"type": "user", "cwd": cwd, "message": {"role": "user", "content": text}}, **extra)


class Files(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)

    def write(self, rel, content, mtime=None):
        path = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if isinstance(content, list):
            content = "\n".join(x if isinstance(x, str) else json.dumps(x) for x in content) + "\n"
        elif isinstance(content, dict):
            content = json.dumps(content)
        with open(path, "wb") as f:
            f.write(content if isinstance(content, bytes) else content.encode())
        if mtime:
            os.utime(path, (mtime, mtime))
        return path

    def claude(self, sid, lines, slug="-Users-x-proj", mtime=None, root=".claude"):
        return self.write(f"{root}/projects/{slug}/{sid}.jsonl", lines, mtime)

    def codex(self, sid, lines=(), source="cli", meta_id=None, mtime=None):
        meta = {"type": "session_meta", "payload": {"id": meta_id or sid, "cwd": PROJ, "source": source}}
        return self.write(f".codex/sessions/2026/01/02/rollout-2026-01-02T03-04-05-{sid}.jsonl", [meta, *lines], mtime)

    def agy(self, chats, mtime=None):
        self.write(".gemini/antigravity-cli/cache/conversation_metadata.json", {"conversations": chats})
        for sid in chats:
            self.write(f".gemini/antigravity-cli/brain/{sid}/.system_generated/logs/transcript_full.jsonl", "{}\n", mtime)

    def chats(self, **kw):
        kw.setdefault("env", {})
        return af.recent_chats(home=self.home, **kw)

    def titles(self, **kw):
        return {c["id"]: c["title"] for c in self.chats(**kw)}


class Claude(Files):
    def test_custom_title_in_tail_beats_head(self):
        filler = {"type": "assistant", "text": "z" * 1000}
        self.claude(A, [user("first words"), {"type": "custom-title", "customTitle": "Old name"}]
                    + [filler] * 400 + [{"type": "custom-title", "customTitle": "New name"}], mtime=1000)
        self.assertEqual(self.chats(), [{"key": f"claude:{A}", "agent": "claude", "id": A, "cwd": PROJ,
                                         "title": "New name", "ts": 1000.0}])

    def test_first_prompt_skips_harness_lines(self):
        self.claude(A, ["{not json", "[1, 2]", user("<command-name>/x</command-name>"), user("meta", isMeta=True),
                        user("side", isSidechain=True), user("summary", isCompactSummary=True),
                        user("Caveat: the messages below"),
                        user([{"type": "tool_result"}, {"type": "text", "text": "Fix the login bug"}])])
        self.assertEqual(self.titles(), {A: "Fix the login bug"})

    def test_headless_subagent_and_binary_files_are_skipped(self):
        self.claude(A, [user("kept")])
        self.claude(B, [user("headless", entrypoint="sdk-cli")])
        self.write(f".claude/projects/-Users-x-proj/{A}/subagents/{C}.jsonl", [user("nested")])
        self.claude(D, b"\x00\xff\xfe\x80garbage\n\x9c{{{\n" + b"[" * 100000)
        self.claude("short", [user("bad id")])
        os.makedirs(os.path.join(self.home, ".claude/projects/-Users-x-proj/dddddddd-dir.jsonl"))
        self.assertEqual(self.titles(), {A: "kept"})

    def test_temp_folders_only_when_configured(self):
        self.claude(A, [user("temp", cwd="/private/tmp/work/sub")], slug="-private-tmp-work-sub")
        self.claude(B, [user("temp cwd, plain slug", cwd="/tmp/other")])
        self.assertEqual(self.chats(), [])
        self.assertEqual(set(self.titles(folders=["/private/tmp/work", "/tmp/other"])), {A, B})

    def test_config_dir_override(self):
        self.claude(A, [user("default")])
        self.claude(B, [user("other login")], root="other")
        env = {"CLAUDE_CONFIG_DIR": os.path.join(self.home, "other")}
        self.assertEqual(self.titles(env=env), {B: "other login"})

    def test_titles_are_cleaned_and_cut(self):
        self.claude(A, [user("red\x1b[31m and \u202eflipped \ud800 end")])
        self.claude(B, [user("w" * 200)])
        self.claude(C, [{"type": "assistant", "cwd": PROJ}])
        t = self.titles()
        self.assertEqual(t[A], "red [31m and flipped end")
        self.assertEqual(len(t[B]), 80)
        self.assertEqual(t[C], "Untitled chat")

    def test_newest_first_and_limit(self):
        for sid, when in ((A, 2000), (B, 4000), (C, 1000)):
            self.claude(sid, [user("x")], mtime=when)
        self.codex(D, mtime=3000)
        self.assertEqual([c["id"] for c in self.chats()], [B, D, A, C])
        self.assertEqual([c["id"] for c in self.chats(limit=2)], [B, D])
        self.assertEqual(self.chats(limit=0), [])


class Others(Files):
    def test_codex_titles_and_skips(self):
        def said(text):
            return {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                         "content": [{"type": "input_text", "text": text}]}}
        self.codex(A)
        self.codex(B, source="exec")
        self.codex(C, meta_id=A)
        self.codex(D, [said("<environment_context>x"), said("# AGENTS.md instructions"), said("Add a test")], source="vscode")
        sub = "eeeeeeee-0000-0000-0000-000000000000"
        self.codex(sub, source={"subagent": {}})
        self.write(".codex/session_index.jsonl", [{"id": A, "thread_name": "Old"}, "junk", {"id": A, "thread_name": "Named"}])
        self.assertEqual(self.titles(), {A: "Named", D: "Add a test"})
        env = {"CODEX_HOME": os.path.join(self.home, "elsewhere")}
        self.assertEqual(self.chats(env=env), [])

    def test_codex_scripted_runs_do_not_use_up_the_read_limit(self):
        self.codex(A, mtime=100)
        for i, sid in enumerate((B, C, D)):
            self.codex(sid, source="exec", mtime=200 + i)
        self.assertEqual(list(self.titles(limit=1)), [A])

    def test_agy(self):
        def chat(**summary):
            return {"summary": dict({"Title": "", "Preview": "Preview text",
                                     "WorkspaceURIs": ["file:///Users/x/my%20proj"]}, **summary)}
        self.agy({A: chat(), B: chat(Internal=True), C: dict(chat(), is_internal=True),
                  D: chat(WorkspaceURIs=[]), "eeeeeeee-cloud": chat(Cloud=True), "../../../escape": chat()}, mtime=500)
        self.write(".gemini/antigravity-cli/cache/conversation_metadata.json", {"conversations": {
            A: chat(), B: chat(Internal=True), C: dict(chat(), is_internal=True), D: chat(WorkspaceURIs=[]),
            "eeeeeeee-cloud": chat(Cloud=True), "ffffffff-no-transcript": chat(), "gggggggg-junk": "junk"}})
        self.assertEqual(self.chats(), [{"key": f"agy:{A}", "agent": "agy", "id": A, "cwd": "/Users/x/my proj",
                                         "title": "Preview text", "ts": 500.0}])

    def test_grok_new_and_old_layouts(self):
        self.write(f".grok/agent-host/sessions/{A}/meta.json", {"title": "New layout", "workspacePaths": [PROJ]}, mtime=100)
        self.write(f".grok/agent-host/projects/p/agent-transcripts/{A}/t.jsonl", "{}", mtime=900)
        self.write(f".grok/agent-host/sessions/{B}/meta.json", {"title": "No folder", "workspacePaths": []})
        self.write(f".grok/agent-host/sessions/{D}/meta.json", {"workspacePaths": [PROJ]}, mtime=200)
        self.write(f".grok/sessions/%2FUsers%2Fx%2Fold/{C}/summary.json", {"title": "Old layout"}, mtime=300)
        self.assertEqual([(c["id"], c["title"], c["cwd"], c["ts"]) for c in self.chats()],
                         [(A, "New layout", PROJ, 900.0), (C, "Old layout", "/Users/x/old", 300.0),
                          (D, "Untitled chat", PROJ, 200.0)])

    def test_broken_indexes_do_not_hide_other_agents(self):
        self.write(".gemini/antigravity-cli/cache/conversation_metadata.json", b"\xff{{")
        self.write(f".grok/agent-host/sessions/{B}/meta.json", "[]")
        self.write(".codex/session_index.jsonl", b"\x00\xff")
        self.claude(A, [user("still here")])
        self.assertEqual(self.titles(), {A: "still here"})

    def test_empty_home(self):
        self.assertEqual(self.chats(), [])


class Reading(Files):
    def test_partial_lines_are_dropped(self):
        path = self.write("f", "one\ntwo\nthree\n")
        self.assertEqual(af._head(path, 6), ["one"])
        self.assertEqual(af._tail(path, 6), ["three", ""])
        self.assertEqual(af._tail(path, 10), ["two", "three", ""])


if __name__ == "__main__":
    unittest.main()
