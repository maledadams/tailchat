"""Chats across machines: list them, message one, read its answer. Run: python3 -m unittest discover -s tests"""
import json
import pathlib
import tempfile
import os
import unittest
import unittest.mock

from test_tailchat import Patched, done, tc

SID = "21234284-04aa-4a87-b063-f8c97fa2d43a"
MAC = {"label": "mac", "target": "macbook", "herdr": "mac", "wol": None, "via": None}
HERE = {"label": "this machine", "target": None, "herdr": None, "wol": None, "via": None}


def line(kind, content, **extra):
    return json.dumps({"type": kind, "message": {"role": kind, "content": content}, **extra})


def text(t):
    return {"type": "text", "text": t}


def agent(name=None, pane="w1:p4", status="idle", kind="claude", sid=SID, title="Pong test"):
    a = {"agent": kind, "pane_id": pane, "agent_status": status, "terminal_title_stripped": title,
         "agent_session": {"agent": kind, "kind": "id", "value": sid}}
    if name:
        a["name"] = name
    return a


def herdr_ok(result):
    return json.dumps({"id": "cli", "result": result})


def herdr_err(code, message):
    return json.dumps({"error": {"code": code, "message": message}, "id": "cli"})


class AnswerFromTranscript(unittest.TestCase):
    def test_is_the_text_written_after_the_last_prompt(self):
        lines = [line("user", "first question"), line("assistant", [text("old answer")]),
                 line("user", "ping?"), line("assistant", [text("pong")])]
        self.assertEqual(tc.last_reply(lines), "pong")

    def test_keeps_text_on_both_sides_of_a_tool_call_and_drops_the_tool_noise(self):
        lines = [line("user", "check it"),
                 line("assistant", [{"type": "thinking", "thinking": "hmm"}, text("checking")]),
                 line("assistant", [{"type": "tool_use", "name": "Bash", "input": {}}]),
                 line("user", [{"type": "tool_result", "content": "ok"}]),  # not a new prompt
                 line("assistant", [text("all good")])]
        self.assertEqual(tc.last_reply(lines), "checking\n\nall good")

    def test_ignores_subagents_hook_notes_and_torn_lines(self):
        lines = [line("user", [text("go")]),
                 line("assistant", [text("subagent chatter")], isSidechain=True),
                 line("user", "hook note", isMeta=True),
                 '{"type": "assistant", "mess',  # the chat is still writing this line
                 line("assistant", [text("done")])]
        self.assertEqual(tc.last_reply(lines), "done")

    def test_a_background_task_notice_is_not_a_new_prompt(self):
        # found live: `tailchat last mac w8:p4` showed the screen; the notice after the answer wiped it
        lines = [line("user", "ping?"), line("assistant", [text("pong")]),
                 line("user", "<task-notification>\n<task-id>a05e</task-id>\n</task-notification>"),
                 line("user", "<local-command-stdout>ok</local-command-stdout>")]
        self.assertEqual(tc.last_reply(lines), "pong")

    def test_is_empty_while_the_chat_has_not_answered(self):
        self.assertEqual(tc.last_reply([line("assistant", [text("old")]), line("user", "new?")]), "")


class TranscriptOnDisk(unittest.TestCase):
    def test_is_found_in_any_project_folder_of_the_claude_config(self):
        with tempfile.TemporaryDirectory() as root:
            d = pathlib.Path(root, "projects", "-tmp")
            d.mkdir(parents=True)
            (d / f"{SID}.jsonl").write_text(line("user", "ping?") + "\n" + line("assistant", [text("pong")]) + "\n")
            self.assertEqual(tc.transcript_reply(SID, root), "pong")

    def test_a_chat_on_another_account_is_found_from_inside_an_account_chat(self):
        # (Lucia, 2026-12-14) one account or many, even on one machine
        with tempfile.TemporaryDirectory() as home:
            work, personal = pathlib.Path(home, ".claude-work"), pathlib.Path(home, ".claude")
            d = personal / "projects" / "-tmp"
            d.mkdir(parents=True)
            work.mkdir()
            (d / f"{SID}.jsonl").write_text(line("user", "hi") + "\n" + line("assistant", [text("from personal")]) + "\n")
            env = {"HOME": home, "CLAUDE_CONFIG_DIR": str(work)}
            with unittest.mock.patch.dict(tc.os.environ, env):
                self.assertEqual(tc.transcript_reply(SID), "from personal")

    def test_missing_transcript_gives_no_answer_instead_of_crashing(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(tc.transcript_reply(SID, root))

    def test_a_session_id_cannot_walk_out_of_the_config_folder(self):
        with self.assertRaises(ValueError):
            tc.transcript_reply("../../etc/passwd", "/nonexistent")


class ChatList(unittest.TestCase):
    def test_names_each_chat_by_its_herdr_name_or_else_its_pane(self):
        out = herdr_ok({"agents": [agent("api", pane="w9:p8", status="working"), agent(pane="w1:p4")]})
        self.assertEqual(tc.chat_rows("mac", out),
                         [("mac", "api", "working", "Pong test"), ("mac", "w1:p4", "idle", "Pong test")])

    def test_an_unreachable_machine_shows_as_one_row_not_a_crash(self):
        rows = tc.chat_rows("mac2", "Error: machine 'mac2': ssh: connect to host port 22: Connection timed out")
        self.assertEqual(rows, [("mac2", "-", "asleep / offline", "")])

    @unittest.mock.patch.dict(os.environ, {"HERDR_BIN_PATH": "herdr"})  # CI has no herdr installed
    def test_this_machine_is_asked_without_naming_a_machine(self):
        self.assertEqual(tc.herdr_argv(HERE, "agent", "list")[1:], ["agent", "list"])
        self.assertEqual(tc.herdr_argv(MAC, "agent", "list")[1:], ["--machine", "mac", "agent", "list"])

    def test_herdr_is_given_its_own_machine_name_not_the_ssh_target(self):
        ms = tc.machines([{"id": "abc", "label": "mac", "target": "me@laptop", "enabled": True},
                          {"id": "def", "target": "box", "enabled": True}], {})
        self.assertEqual([m["herdr"] for m in ms], ["mac", "def"])  # unlabelled: herdr knows it by id


class Tell(unittest.TestCase):
    def runner(self, *replies):
        """Fake the external commands in order; record what was run."""
        self.ran, queue = [], list(replies)

        def run(argv, *a, **k):
            self.ran.append(argv)
            rc, out, *err = queue.pop(0)
            return tc.subprocess.CompletedProcess(argv, rc, out, err[0] if err else "")
        return run

    def test_sends_the_message_and_returns_the_remote_chats_answer(self):
        run = self.runner((0, herdr_ok({"agent": agent("api")})), (0, "pong\n"))
        with Patched(sub_run=run, herdr_bin=lambda: "herdr"):
            ok, msg = tc.tell(MAC, "api", "ping?")
        self.assertTrue(ok)
        self.assertEqual(msg, "pong")
        self.assertEqual(self.ran[0][:6], ["herdr", "--machine", "mac", "agent", "prompt", "api"])
        self.assertEqual(self.ran[0][6], "ping?")  # the message travels as one argument, never through a shell
        self.assertEqual(self.ran[1][-1].split()[-2:], ["_reply", SID])  # read on the machine that owns the chat

    def test_falls_back_to_the_chats_screen_when_the_transcript_cannot_be_read(self):
        run = self.runner((0, herdr_ok({"agent": agent("api")})), (127, ""),
                          (0, "❯ ping?\n● pong\n"))
        with Patched(sub_run=run, herdr_bin=lambda: "herdr"):
            ok, msg = tc.tell(MAC, "api", "ping?")
        self.assertTrue(ok)
        self.assertIn("● pong", msg)
        self.assertEqual(self.ran[2][3:5], ["agent", "read"])

    def test_a_chat_that_is_not_claude_is_read_from_its_screen(self):
        run = self.runner((0, herdr_ok({"agent": agent("cx", kind="codex")})), (0, "codex says hi\n"))
        with Patched(sub_run=run, herdr_bin=lambda: "herdr"):
            ok, msg = tc.tell(MAC, "cx", "hi")
        self.assertEqual((ok, msg), (True, "codex says hi"))

    def test_an_unknown_chat_is_reported_with_the_machine_name(self):
        run = self.runner((0, herdr_err("agent_not_found", "agent target nope not found")))
        with Patched(sub_run=run, herdr_bin=lambda: "herdr"):
            self.assertEqual(tc.tell(MAC, "nope", "hi"), (False, "mac: agent target nope not found"))

    def test_herdrs_error_on_stderr_is_read_too_not_shown_raw(self):
        # found live: `tailchat tell local nope hi` printed herdr's JSON
        run = self.runner((1, "", herdr_err("agent_not_found", "agent target nope not found")))
        with Patched(sub_run=run, herdr_bin=lambda: "herdr"):
            self.assertEqual(tc.tell(MAC, "nope", "hi"), (False, "mac: agent target nope not found"))

    def test_a_chat_waiting_for_approval_says_so(self):
        run = self.runner((0, herdr_ok({"agent": agent("api", status="blocked")})))
        with Patched(sub_run=run, herdr_bin=lambda: "herdr"):
            ok, msg = tc.tell(MAC, "api", "hi")
        self.assertFalse(ok)
        self.assertIn("waiting for approval", msg)

    def test_a_long_job_points_to_where_the_answer_will_be(self):
        run = self.runner((0, herdr_err("timeout", "timed out")))
        with Patched(sub_run=run, herdr_bin=lambda: "herdr"):
            ok, msg = tc.tell(MAC, "api", "big job")
        self.assertFalse(ok)
        self.assertIn("tailchat last mac api", msg)

    def test_a_sleeping_machine_is_named_not_dumped_as_a_rust_error(self):
        run = self.runner((1, "Error: Custom { kind: Other, error: \"ssh: connect to host: Connection timed out\" }"))
        with Patched(sub_run=run, herdr_bin=lambda: "herdr"):
            self.assertEqual(tc.tell(MAC, "api", "hi"), (False, "mac is asleep or offline"))

    def test_without_herdr_there_is_nothing_to_talk_to(self):
        with Patched(herdr_bin=lambda: None):
            ok, msg = tc.tell(MAC, "api", "hi")
        self.assertFalse(ok)
        self.assertIn("herdr", msg)

    def test_an_empty_message_is_not_sent(self):
        with Patched(sub_run=self.runner(), herdr_bin=lambda: "herdr"):
            self.assertEqual(tc.tell(MAC, "api", "  "), (False, "nothing to send"))
        self.assertEqual(self.ran, [])


class LastAnswer(unittest.TestCase):
    def test_reads_a_chats_answer_without_sending_anything(self):
        ran = []

        def run(argv, *a, **k):
            ran.append(argv)
            out = herdr_ok({"agent": agent("api")}) if "get" in argv else "pong\n"
            return tc.subprocess.CompletedProcess(argv, 0, out, "")
        with Patched(sub_run=run, herdr_bin=lambda: "herdr"):
            self.assertEqual(tc.last(MAC, "api"), (True, "pong"))
        self.assertFalse(any("prompt" in a for a in ran))


if __name__ == "__main__":
    unittest.main()
