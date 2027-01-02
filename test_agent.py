"""Offline tests: the models are faked, so these cost nothing."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import agent
import loop
import quotegate as q
import scout

CODE = "LIMIT = 11\n\n\ndef ok(n):\n    return n < LIMIT\n"


def usage(cost=0.001):
    return {"calls": 1, "turns": 1, "cost": cost, "input": 100, "output": 10}


class Fake:
    """Haiku points at app.py and at output lines; Opus gives the prepared replies."""

    def __init__(self, *boss, output_lines="LINES: none", cost=0.001):
        self.boss, self.output_lines, self.cost = list(boss), output_lines, cost
        self.prompts, self.outputs, self.systems, self.went_on = [], [], [], []

    def __call__(self, model, system, prompt, talk=None):
        if system == scout.SYSTEM:
            return "LINES: app.py:1-5", usage()
        if system == agent.OUTPUT_SYSTEM:
            self.outputs.append(prompt)
            return self.output_lines, usage()
        self.prompts.append(prompt)
        self.systems.append(system)
        self.went_on.append(bool(talk and talk.id))
        if talk:
            talk.id, talk.last, talk.size = "x", time.monotonic(), 0
        reply = self.boss.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply, usage(self.cost)


def edit(old, new, name="app.py"):
    return f"EDIT: {name}\n@@OLD\n{old}\n@@NEW\n{new}\n@@END"


class HelperTest(unittest.TestCase):
    def test_the_job_goes_on_when_the_helper_does_not_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "app.py").write_text(CODE)
            boss = Fake("CHECK: python\n@@NEW\nfor n in range(2000): print('line', n)\n@@END", "DONE: ok")

            def llm(model, system, prompt):
                if system in (scout.SYSTEM, agent.OUTPUT_SYSTEM):
                    raise RuntimeError("overloaded")
                return boss(model, system, prompt)
            result = agent.run(folder, "x", llm=llm, confirm=lambda command: True)
        self.assertTrue(result["finished"])
        self.assertIn("did not answer (overloaded)", boss.prompts[0])
        self.assertIn("app.py", boss.prompts[0])
        self.assertIn("1| line 0", boss.prompts[1])
        self.assertIn("2000| line 1999", boss.prompts[1])


class ConversationTest(unittest.TestCase):
    """The steps as one conversation: each message holds only what is new."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(CODE)
        self.chat = q.Talk()
        self.addCleanup(self.chat.close)

    def go(self, *replies):
        self.fake = Fake(*replies)
        result = agent.run(self.root, "Raise it", llm=self.fake, chat=self.chat, confirm=lambda command: True)
        self.assertTrue(result["finished"], result["report"])
        return self.fake.prompts

    def test_later_messages_have_only_what_is_new(self):
        (self.root / "b.py").write_text("B = 1\n")
        first, second, third = self.go("SHOW: b.py:1", "NOTE: seen", "DONE: ok")
        self.assertIn("TASK: Raise it", first)
        self.assertIn("1| LIMIT = 11", first)
        self.assertNotIn("LIMIT", second)
        self.assertNotIn("TASK", second)
        self.assertIn("1| B = 1", second)
        self.assertNotIn("B = 1", third)
        self.assertEqual(self.fake.systems[0], agent.CHAT_SYSTEM + agent.LOOK_SYSTEM)
        self.assertEqual(self.fake.went_on, [False, True, True])

    def test_its_own_edit_is_not_sent_back(self):
        _, second = self.go(edit("LIMIT = 11", "LIMIT = 12"), "DONE: ok")
        self.assertNotIn("LIMIT = 12", second)

    def test_what_a_command_changed_is_news(self):
        _, second = self.go("CHECK: python\n@@NEW\nopen('app.py', 'a').write('LAST = 9\\n')\n@@END", "DONE: ok")
        self.assertIn("6| LAST = 9", second)
        self.assertNotIn("LIMIT", second)

    def test_lines_asked_for_by_name_are_sent_again(self):
        _, second = self.go("SHOW: app.py:1", "DONE: ok")
        self.assertIn("1| LIMIT = 11", second)
        self.assertNotIn("return n", second)

    def test_a_cold_or_long_conversation_starts_afresh_with_the_desk(self):
        for late in ({"last": -10_000.0}, {"size": q.Talk.LONG}):
            real = Fake.__call__

            def then_cold(fake, model, system, prompt, talk=None):
                answer = real(fake, model, system, prompt, talk)
                if talk:
                    vars(talk).update(late)
                return answer
            with mock.patch.object(Fake, "__call__", then_cold):
                _, second = self.go("NOTE: the plan", "DONE: ok")
            self.assertEqual(self.fake.went_on, [False, False])
            for part in ("TASK: Raise it", "the plan", "1| LIMIT = 11"):
                self.assertIn(part, second)

    def test_a_failed_call_is_tried_once_as_a_fresh_start(self):
        prompts = self.go("NOTE: a", RuntimeError("no such conversation"), "DONE: ok")
        self.assertEqual(self.fake.went_on, [False, True, False])
        self.assertIn("1| LIMIT = 11", prompts[2])

    def test_what_does_not_fit_in_a_message_can_be_asked_for_next(self):
        (self.root / "big.py").write_text("".join(f"value_{n} = {n}\n" for n in range(300)))
        with mock.patch.object(agent, "MESSAGE_CHARS", 2000):
            prompts = self.go("SHOW: big.py:1-300", "SHOW: big.py:250-260", "DONE: ok")
        self.assertIn("no room on the desk for big.py:", prompts[1])
        self.assertIn("SHOW it in your next reply", prompts[1])
        self.assertNotIn("value_299", prompts[1])
        self.assertIn("250| value_249", prompts[2])
        self.assertNotIn("value_10 ", prompts[2])


class ProofTest(unittest.TestCase):
    """What the program itself finds out about the work, whatever the report says."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = Path(self.tmp.name) / "app.py"
        self.app.write_text(CODE)

    def go(self, *replies):
        self.fake = Fake(*replies)
        return agent.run(self.tmp.name, "x", llm=self.fake, confirm=lambda command: True)

    def test_the_report_says_that_the_last_run_failed(self):
        report = self.go(edit("LIMIT = 11", "LIMIT = 12") + "\nRUN: exit 3", "DONE: all tests pass")["report"]
        self.assertEqual(report, "all tests pass\n\nNoted by the program: the last run of exit 3 ended "
                                 "with exit code 3.")

    def test_a_later_pass_clears_the_note(self):
        change = "CHECK: python\n@@NEW\nimport app; assert app.LIMIT == 12\n@@END\n"
        result = self.go(change, edit("LIMIT = 11", "LIMIT = 12") + "\nCHECK: again", "DONE: ok")
        self.assertEqual(result["report"], "ok")

    def test_unchecked_code_is_named_but_not_prose(self):
        note = "CREATE: a.md\n@@NEW\nhello\n@@END\n"
        self.assertEqual(self.go(note, "DONE: ok")["report"], "ok")
        self.assertIn("no command was run to check app.py.",
                      self.go(edit("LIMIT = 11", "LIMIT = 12"), "DONE: ok")["report"])

    def test_a_file_that_an_edit_broke_is_said_until_it_is_mended(self):
        bad, worse = edit("LIMIT = 11", "LIMIT = (11"), edit("LIMIT = (11", "LIMIT = ((11")
        result = self.go(bad + "\nRUN: exit 0\nDONE IF PASS: ok", worse, "DONE: ok")
        self.assertIn("app.py has an error in it since your edit: line 1", self.fake.prompts[1])
        self.assertIn("DONE was ignored: a file you changed has an error in it", self.fake.prompts[1])
        self.assertIn("app.py has an error in it since your edit", self.fake.prompts[2])
        self.assertIn("app.py has an error in it (line 1", result["report"])
        result = self.go(edit("LIMIT = ((11", "LIMIT = 11") + "\nRUN: exit 0\nDONE IF PASS: ok")
        self.assertNotIn("error in it", result["report"])

    def test_a_file_that_never_could_be_read_is_left_alone(self):
        self.app.write_text("print 'python 2'\nLIMIT = 11\n")
        self.go(edit("LIMIT = 11", "LIMIT = 12") + "\nRUN: exit 0\nDONE IF PASS: ok")
        self.assertEqual(agent.newly_broken(["a.json"], {"a.json": ["// x", "{}"]}, {"a.json": ["// y", "{}"]}), {})

    def test_a_break_mended_in_the_same_step_is_not_reported(self):
        result = self.go(edit("LIMIT = 11", "LIMIT = (11") + "\n" + edit("LIMIT = (11", "LIMIT = (11)")
                         + "\nRUN: exit 0\nDONE IF PASS: ok")
        self.assertEqual(result["steps"], 1)

    def test_a_run_without_tests_proves_nothing(self):
        self.go(edit("LIMIT = 11", "LIMIT = 12") + "\nRUN: echo Ran 0 tests in 0.000s\nDONE IF PASS: ok",
                "DONE: ok")
        self.assertIn("it found no tests to run", self.fake.prompts[1])
        self.assertFalse(agent.tested_nothing("Ran 0 tests\nRan 12 tests in 1s"))

    def test_what_changed_since_a_command_passed_is_told(self):
        script = "CHECK: python\n@@NEW\nimport app; assert app.LIMIT == 11\n@@END"
        self.go(script, edit("LIMIT = 11", "LIMIT = 12") + "\nCHECK: again", "DONE: ok")
        self.assertIn("It passed earlier. Changed since then: app.py", self.fake.prompts[2])

    def test_only_the_indentation_was_wrong(self):
        self.go(edit("def ok(n):\nreturn n < LIMIT", "x"), "DONE: ok")  # not the same shift on every line
        self.assertIn("The closest place differs first at line 5, which is:     return n < LIMIT",
                      self.fake.prompts[1])
        self.go(edit("return n < LIMIT", "if n:\n    return n < LIMIT"), "DONE: ok")
        self.assertTrue(self.app.read_text().endswith("    if n:\n        return n < LIMIT\n"))
        self.go(edit("            if n:\n                return n < LIMIT", "            return 1"), "DONE: ok")
        self.assertTrue(self.app.read_text().endswith("def ok(n):\n    return 1\n"))

    def test_lines_that_occur_more_than_once_are_placed(self):
        why = agent.locate(["a", "b", "a"], ["a"], ["c"], "are missing")[3]
        self.assertIn("occur 2 times, at lines 1, 3", why)
        self.assertIsNone(agent.locate(["  a", "    a"], ["a"], ["c"], "are missing")[0])


class PictureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(CODE)
        (self.root / "part.png").write_bytes(b"picture")

    def go(self, *replies, **kw):
        fake, seen = Fake(*replies), []

        def llm(model, system, prompt, images=None):
            if system not in (scout.SYSTEM, agent.OUTPUT_SYSTEM):
                seen.append(images)
            return fake(model, system, prompt)
        agent.run(self.root, "x", llm=llm, **kw)
        return fake, seen

    def test_the_picture_goes_with_the_next_message_only(self):
        fake, seen = self.go("LOOK: part.png\nDONE: early", "NOTE: a cube", "DONE: ok", sees=True)
        self.assertEqual(seen, [None, [("image/png", "cGljdHVyZQ==")], None])
        self.assertIn("LOOK part.png: picture 1", fake.prompts[1])

    def test_what_cannot_be_shown_is_said(self):
        fake, seen = self.go("LOOK: ../x.png\nLOOK: app.py\nLOOK: none.png", "DONE: ok", sees=True)
        self.assertEqual(seen, [None, None])
        for said in ("outside the project", "only .png", "no such file"):
            self.assertIn(said, fake.prompts[1])

    def test_a_thinker_that_cannot_see_is_not_offered_it(self):
        fake, seen = self.go("LOOK: part.png", "DONE: ok")
        self.assertNotIn("LOOK", fake.systems[0])
        self.assertEqual(seen, [None, None])

    def test_the_picture_reaches_claude_as_a_message(self):
        answer = '{"type": "system"}\n{"type": "result", "result": "a cube"}\n'
        with mock.patch.object(q.subprocess, "run", return_value=mock.Mock(stdout=answer)) as ran:
            text, _ = q.call_claude("m", "s", "What is it?", images=[("image/png", "AA==")])
        self.assertEqual(text, "a cube")
        self.assertIn("stream-json", ran.call_args.args[0])
        content = json.loads(ran.call_args.kwargs["input"])["message"]["content"]
        self.assertEqual([one["type"] for one in content], ["image", "text"])


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "project"
        self.root.mkdir()
        self.app = self.root / "app.py"
        self.app.write_bytes(CODE.replace("\n", "\r\n").encode())
        self.asked = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_agent(self, fake, allow=True, **kw):
        def confirm(command):
            self.asked.append(command)
            return allow
        return agent.run(self.root, "Make the limit 12", llm=fake, confirm=confirm, **kw)

    def test_each_call_and_command_is_timed(self):
        fake = Fake("RUN: echo hi", "DONE: ok")

        def llm(model, system, prompt):
            reply, usage = fake(model, system, prompt)
            return reply, {**usage, "api_ms": 1}

        result = self.run_agent(llm)
        who = [one["who"] for one in result["times"]]
        self.assertEqual(who.count("thinker"), 2)
        self.assertEqual(who.count("command"), 1)
        self.assertIn("thinker 2 calls", agent.time_line(result["times"], result["seconds"]))
        self.assertIn("commands 1 run,", agent.time_line(result["times"], result["seconds"]))

    def test_edit_keeps_line_endings_and_saves_the_original(self):
        result = self.run_agent(Fake(edit("LIMIT = 11", "LIMIT = 12") + "\nDONE: changed"))
        self.assertTrue(result["finished"])
        self.assertEqual(self.app.read_bytes(), CODE.replace("11", "12").replace("\n", "\r\n").encode())
        self.assertEqual((Path(result["backup"]) / "app.py").read_bytes(),
                         CODE.replace("\n", "\r\n").encode())
        self.assertEqual(result["edited"], ["app.py"])
        self.assertEqual(self.asked, [])

    def test_edit_keeps_a_byte_order_mark_and_a_missing_last_newline(self):
        self.app.write_bytes("\ufeffa = 1\r\nb = 2".encode("utf-8"))
        self.run_agent(Fake(edit("b = 2", "b = 3\nc = 4"), "DONE: ok"))
        self.assertEqual(self.app.read_bytes(), "\ufeffa = 1\r\nb = 3\r\nc = 4".encode("utf-8"))

    def test_protected_folders_cannot_be_reached_by_another_spelling(self):
        files = agent.Files(self.root)
        for name in (".GIT/config", ".git./config", "new.py::$DATA", ".Quotegate/x", ".env."):
            self.assertIsNone(files.target(name), name)

    def test_a_failed_model_call_still_reports_what_was_done(self):
        fake = Fake(edit("LIMIT = 11", "LIMIT = 12"))  # no second reply prepared

        def llm(model, system, prompt):
            if system == agent.SYSTEM and not fake.boss:
                raise RuntimeError("claude call failed: limit")
            return fake(model, system, prompt)

        result = self.run_agent(llm)
        self.assertFalse(result["finished"])
        self.assertIn("limit", result["report"])
        self.assertEqual(result["edited"], ["app.py"])

    def test_a_command_with_hidden_characters_is_not_offered(self):
        self.run_agent(Fake("RUN: echo \u202e hi", "DONE: no"))
        self.assertEqual(self.asked, [])

    def test_line_numbers_copied_into_an_edit_are_dropped(self):
        self.run_agent(Fake(edit("1| LIMIT = 11", "1| LIMIT = 12") + "\nDONE: changed"))
        self.assertIn(b"LIMIT = 12\r\n", self.app.read_bytes())

    def test_a_failed_edit_changes_nothing_and_blocks_done(self):
        fake = Fake(edit("LIMIT = 1", "LIMIT = 12") + "\nDONE: changed", "DONE: could not")
        result = self.run_agent(fake)
        self.assertEqual(result["report"], "could not")
        self.assertEqual(self.app.read_bytes(), CODE.replace("\n", "\r\n").encode())
        self.assertIn("are not in the file as written", fake.prompts[1])
        self.assertIn("DONE was ignored", fake.prompts[1])

    def test_lines_that_occur_twice_are_not_edited(self):
        self.app.write_text("a = 1\nb = 2\na = 1\n", encoding="utf-8")
        fake = Fake(edit("a = 1", "a = 3"), "DONE: no")
        self.run_agent(fake)
        self.assertIn("occur 2 times", fake.prompts[1])

    def test_nothing_outside_the_project_or_secret_is_written(self):
        outside = self.root.parent / "outside.py"
        fake = Fake("CREATE: ../outside.py\n@@NEW\nx\n@@END\nCREATE: .env\n@@NEW\nx\n@@END\n"
                    "CREATE: .git/hooks/pre-commit\n@@NEW\nx\n@@END", "DONE: no")
        self.run_agent(fake)
        self.assertFalse(outside.exists())
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse((self.root / ".git").exists())
        self.assertEqual(fake.prompts[1].count("refused"), 6)  # the done-list and the results

    def test_nobody_to_ask_means_the_command_is_not_run(self):
        piped = mock.Mock(isatty=lambda: False)   # an app's open pipe: input() would wait for ever
        with mock.patch("sys.stdin", piped), mock.patch("builtins.input", side_effect=AssertionError), \
                mock.patch("builtins.print"):
            self.assertFalse(agent.ask_user("echo hi"))

    def test_a_command_the_user_refuses_does_not_run(self):
        mark = self.root / "ran.txt"
        fake = Fake(f"RUN: echo x > {mark.name}", "DONE: not run")
        result = self.run_agent(fake, allow=False)
        self.assertEqual(len(self.asked), 1)
        self.assertFalse(mark.exists())
        self.assertIn("the user did not allow it", result["log"][-1])

    def test_done_waits_until_the_output_was_read(self):
        fake = Fake(f'RUN: "{sys.executable}" -c "print(6*7)"\nDONE: it prints 41', "DONE: prints 42")
        result = self.run_agent(fake)
        self.assertEqual(result["report"], "prints 42")
        self.assertIn("exit code 0\n42", fake.prompts[1])

    def python(self, code):
        return f'RUN: "{sys.executable}" -c "{code}"'

    def check(self, code):
        return f"CHECK: python\n@@NEW\n{code}\n@@END"

    def test_a_check_script_imports_the_project_and_leaves_nothing_in_it(self):
        fake = Fake(edit("LIMIT = 11", "LIMIT = 12") + "\n"
                    + self.check("import app\nassert app.LIMIT == 12 and open('app.py')")
                    + "\nDONE IF PASS: set to 12")
        result = self.run_agent(fake)
        self.assertEqual(result["steps"], 1, fake.prompts[-1])
        self.assertEqual([p.name for p in self.root.iterdir() if p.name != ".quotegate"], ["app.py"])
        self.assertIn("import app\nassert", self.asked[0])  # the user sees the script

    def test_a_failed_check_is_shown_and_can_be_run_again(self):
        fake = Fake(self.check("import app\nassert app.LIMIT == 12"),
                    edit("LIMIT = 11", "LIMIT = 12") + "\nCHECK: again\nDONE IF PASS: ok")
        result = self.run_agent(fake)
        self.assertEqual((result["finished"], result["steps"]), (True, 2))
        self.assertIn("Your last CHECK script:\nimport app\n", fake.prompts[1])

    def test_the_command_allowed_in_advance_runs_without_asking(self):
        # -B: the fake models edit faster than a compiled file's one-second clock notices
        command = 'python -B -c "import app; assert app.LIMIT == 12"'
        systems = []
        fake = Fake(edit("LIMIT = 11", "LIMIT = 13") + f"\nRUN: {command}\nDONE IF PASS: ok",
                    edit("LIMIT = 13", "LIMIT = 12") + f"\nRUN: {command}\nDONE IF PASS: ok")

        def llm(model, system, prompt):
            systems.append(system)
            return fake(model, system, prompt)
        result = agent.run(self.root, "Make the limit 12", llm=llm, confirm=None, allowed=command)
        self.assertEqual((result["finished"], result["steps"]), (True, 2), fake.prompts[-1])
        self.assertIn("AssertionError", fake.prompts[1])
        self.assertIn(f"RUN: {command}\n", systems[-1])
        self.assertIn("every other RUN", systems[-1])

    def test_only_that_exact_command_is_allowed_in_advance(self):
        command = "python -c pass"
        others = (command + " & echo x>made.txt", command + " x", "echo x>made.txt")
        for other in others:
            with self.subTest(other), mock.patch.object(agent, "run_command") as ran:
                fake = Fake(f"RUN: {other}\nDONE IF PASS: ok", self.check("pass"), "DONE: no")
                agent.run(self.root, "x", llm=fake, confirm=None, allowed=command)
                ran.assert_not_called()
                self.assertIn(f"Allowed in advance: RUN: {command}", fake.prompts[1])
        self.run_agent(Fake(f"RUN: {others[1]}", f"RUN: {command}", "DONE: no"), allow=False,
                       allowed=command)
        self.assertEqual(self.asked, [others[1]])  # with somebody there, others are still asked about

    def test_a_test_command_that_can_hide_a_failure_is_refused(self):
        for bad in ("pytest | more", "pytest & echo x", "", "  "):
            with self.subTest(bad), mock.patch.object(sys, "argv", ["agent.py", "x", "--test", bad]), \
                    mock.patch.object(sys, "stderr"), mock.patch.object(agent, "run") as ran:
                self.assertRaises(SystemExit, agent.main)
                ran.assert_not_called()

    def test_a_check_edit_does_not_hide_why_it_stopped(self):
        change = "CHECK: edit\n@@OLD\npass\n@@NEW\nimport app\n@@END"
        result = self.run_agent(Fake(self.check("pass"), change), steps=2)
        self.assertIn("the 2 steps ran out", result["report"])

    def test_a_mistake_in_a_check_is_edited_and_run_again(self):
        fix = "CHECK: edit\n@@OLD\nassert app.LIMIT == 99\n@@NEW\nassert app.LIMIT == 12\n@@END\n"
        fake = Fake(edit("LIMIT = 11", "LIMIT = 12") + "\n"
                    + self.check("import app\nassert app.LIMIT == 99") + "\nDONE IF PASS: ok",
                    fix + "CHECK: again\nDONE IF PASS: ok")
        result = self.run_agent(fake)
        self.assertEqual((result["finished"], result["steps"]), (True, 2), fake.prompts[-1])
        self.assertIn("LIMIT == 12", self.asked[-1])  # the user sees the changed script
        self.assertEqual(result["edited"], ["app.py"])

    def test_an_edited_check_proves_nothing_until_it_ran(self):
        change = "CHECK: edit\n@@OLD\n{}\n@@NEW\npass\n@@END\n"
        for second, why in ((change.format("import app"), "no command checked"),
                            (change.format("import nothing") + "CHECK: again", "not every action")):
            with self.subTest(why):
                fake = Fake(self.check("import app\nassert app.LIMIT"), second + "\nDONE IF PASS: ok",
                            "DONE: read it")
                self.assertEqual(self.run_agent(fake)["report"], "read it")
                self.assertIn(why, fake.prompts[2])
        self.assertIn("Your last CHECK script:\nimport app", fake.prompts[2])  # to copy it right
        fake = Fake(change.format("x"), "DONE: no")
        self.run_agent(fake)
        self.assertIn("no earlier CHECK", fake.prompts[1])

    def test_a_check_that_cannot_run_says_why(self):
        for first, why in (("CHECK: again", "no earlier CHECK"),
                           ("CHECK: rm\n@@NEW\nx\n@@END", "it needs python or node"),
                           (self.check("x = '\u202e'"), "hidden characters")):
            with self.subTest(why):
                fake = Fake(first + "\nDONE IF PASS: ok", "DONE: no")
                self.assertEqual(self.run_agent(fake)["report"], "no")
                self.assertIn(why, fake.prompts[1].split("RESULTS:")[1])
        self.assertEqual(self.asked, [])

    def test_edits_do_not_count_toward_the_limit(self):
        many = [f"CREATE: f{n}.md\n@@NEW\nx\n@@END" for n in range(agent.MAX_ACTIONS + 5)]
        result = self.run_agent(Fake("\n".join(many + [self.python("pass")]) + "\nDONE IF PASS: made"))
        self.assertEqual((result["steps"], len(result["created"])), (1, len(many)))

    def test_opus_is_told_when_nobody_can_allow_commands(self):
        systems = []

        def llm(model, system, prompt):
            systems.append(system)
            return ("LINES: none" if system == scout.SYSTEM else "DONE: untested"), usage()

        agent.run(self.root, "x", llm=llm, confirm=None)
        self.assertIn("Nobody can allow commands", systems[-1])

    def test_only_failures_that_matter_are_noted(self):
        def noted(*runs):
            checks = agent.Checks()
            for command, code in runs:
                checks.ran(command, code)
            return [command for command, _ in checks.failed()]
        tests, one = "python -m pytest", "python -m pytest tests/test_a.py"
        self.assertEqual(noted((tests, 0), ("python app.py --wrong", 1)), [])
        self.assertEqual(noted((one, 1), (tests, 0)), [])
        self.assertEqual(noted((tests, 0), (one, 1)), [one])
        self.assertEqual(noted((tests, 1), ("python app.py", 0)), [tests])
        self.assertEqual(noted(("python app.py", 0), ("python app.py", 1), (tests, 0)), ["python app.py"])
        self.assertEqual(noted(("python app.py", 1)), ["python app.py"])
        self.assertEqual(noted((tests, None)), [tests])

    def test_done_if_pass_finishes_in_the_same_step(self):
        result = self.run_agent(Fake(edit("LIMIT = 11", "LIMIT = 12") + "\n"
                                     + self.python("import app; assert app.LIMIT == 12")
                                     + "\nDONE IF PASS: set to 12"))
        self.assertTrue(result["finished"])
        self.assertEqual(result["steps"], 1)
        self.assertTrue(result["report"].startswith("set to 12\n"))
        self.assertIn("import app; assert", result["report"])

    def test_done_if_pass_goes_on_when_something_is_not_proven(self):
        good, change = self.python("pass"), edit("LIMIT = 11", "LIMIT = 12")
        for first, reason in (
                (self.python("raise SystemExit(3)") + "\n" + good, "did not pass"),
                (edit("LIMIT = 99", "LIMIT = 12") + "\n" + good, "not every action"),
                (good + "\n" + edit("LIMIT = 11", "LIMIT = 11  # max"), "after the last RUN"),
                (self.check("assert False"), "did not pass"),
                ("CREATE: new.md\n@@NEW\nx\n@@END", "no command"),
                ("GREP: LIMIT\n" + good, "searched"),
                (good + " | more", "hide a failure"),
                ("\n".join([good] * (agent.MAX_ACTIONS + 1)), "not every action")):
            with self.subTest(reason):
                fake = Fake(first + "\nDONE IF PASS: it works", "DONE: read it")
                result = self.run_agent(fake)
                self.assertEqual(result["report"].split("\n")[0], "read it")
                self.assertIn("DONE was ignored: ", fake.prompts[1])
                self.assertIn(reason, fake.prompts[1])

    def test_done_if_pass_needs_the_users_yes(self):
        fake = Fake(self.python("pass") + "\nDONE IF PASS: it works", "DONE: not checked")
        self.assertEqual(self.run_agent(fake, allow=False)["report"], "not checked")

    def test_done_if_pass_without_actions_is_done(self):
        result = self.run_agent(Fake(self.python("pass"), "DONE IF PASS: seen"))
        self.assertEqual((result["report"], result["steps"]), ("seen", 2))

    def test_which_commands_can_hide_a_failure(self):
        for command in ("a | b", "a & b", "a || b"):
            self.assertTrue(agent.hides_failure(command), command)
        for command in ("a && b", "a > log 2>&1", 'python -c "a; b | c"'):
            self.assertFalse(agent.hides_failure(command), command)

    def test_long_output_is_picked_by_the_helper_and_keeps_its_end(self):
        code = "for i in range(1, 401): print('line', i, 'x' * 20)"
        fake = Fake(f'RUN: "{sys.executable}" -c "{code}"', "DONE: seen", output_lines="LINES: 7-8")
        self.run_agent(fake)
        shown = fake.prompts[1]
        self.assertIn("7| line 7 ", shown)
        self.assertIn("400| line 400 ", shown)
        self.assertNotIn("100| line 100 ", shown)
        self.assertEqual(len(fake.outputs), 1)

    def test_a_command_that_runs_too_long_is_stopped(self):
        code, _ = agent.run_command(f'"{sys.executable}" -c "import time; time.sleep(30)"',
                                    self.root, seconds=1)
        self.assertIsNone(code)

    def test_commands_do_not_get_keys_tokens_or_passwords(self):
        secrets = {"ANTHROPIC_API_KEY": "a", "GH_TOKEN": "b", "NPMTOKEN": "c", "PGPASSWORD": "d",
                   "MYSQL_PWD": "e", "AZURE_STORAGE_CONNECTION_STRING": "f",
                   "MY_DATABASE": "postgres://me:hunter2@db/app", "ODDLY_NAMED": "g"}
        plain = {"KEYBOARD_LAYOUT": "us", "MY_DATABASE_HOST": "postgres://db/app", "PWD": "/tmp",
                 "TOKENIZERS_PARALLELISM": "false"}
        named = {"thinker": {"key_env": "ODDLY_NAMED"}}  # the key of a model, whatever its name
        with mock.patch.dict(os.environ, {**secrets, **plain}), \
                mock.patch.object(agent.models, "read", return_value=named):
            os.environ.pop(agent.KEEP_ENV, None)
            passed = agent.project_env()
            self.assertEqual([name for name in secrets if name in passed], [])
            self.assertEqual({name: passed.get(name) for name in plain}, plain)
            _, output = agent.run_command(
                f'"{sys.executable}" -c "import os; print(os.environ.get(\'GH_TOKEN\'))"', self.root)
            self.assertEqual(output, "None")
            code, output = agent.run_command(
                f'"{sys.executable}" -c "import os; os.environ[\'GH_TOKEN\']"', self.root)
            self.assertNotEqual(code, 0)
            self.assertIn("DESK_AGENT_KEEP=GH_TOKEN", output)
            os.environ[agent.KEEP_ENV] = "gh_token, PGPASSWORD"
            passed = agent.project_env()
            self.assertEqual((passed["GH_TOKEN"], passed["PGPASSWORD"]), ("b", "d"))
            self.assertNotIn("ANTHROPIC_API_KEY", passed)

    @staticmethod
    def desk(prompt):
        return prompt.split("YOUR DESK:")[1].split("RESULTS:")[0]

    def test_the_desk_stays_and_shows_the_file_as_it_is_now(self):
        fake = Fake(edit("LIMIT = 11", "# a\n# b\nLIMIT = 12"), "NOTE: nothing new", "DONE: ok")
        self.run_agent(fake)
        for prompt in fake.prompts[1:]:
            self.assertIn("3| LIMIT = 12", self.desk(prompt))
            self.assertIn("7|     return n < LIMIT", self.desk(prompt))
            self.assertNotIn("LIMIT = 11", self.desk(prompt))

    def test_grep_names_every_file_that_contains_the_text(self):
        (self.root / "notes.md").write_text("The Limit is here.\n", encoding="utf-8")
        fake = Fake("GREP: limit", "GREP: nowhere at all", "DONE: ok")
        self.run_agent(fake)
        self.assertIn("notes.md (1)", fake.prompts[1])
        self.assertIn("app.py:1| LIMIT = 11", fake.prompts[1])
        self.assertIn("no line contains it", fake.prompts[2])

    def test_grep_finds_code_about_passwords_and_says_what_it_did_not_search(self):
        (self.root / "password_rules.py").write_text("def long_enough(p):\n    return len(p) > 8\n",
                                                     encoding="utf-8")
        (self.root / "secrets.py").write_text("API = 'do-not-send'\ndef long_enough(): pass\n",
                                              encoding="utf-8")
        fake = Fake("GREP: long_enough", "GREP: nowhere at all", "DONE: ok")
        self.run_agent(fake)
        note = "(not searched, named like secrets: secrets.py)"
        self.assertIn("password_rules.py:1| def long_enough(p):", fake.prompts[1])
        self.assertIn(note, fake.prompts[1])
        self.assertIn("no line contains it\n" + note, fake.prompts[2])
        self.assertNotIn("do-not-send", "".join(fake.prompts))

    def test_a_search_by_the_helper_says_what_it_did_not_search_too(self):
        (self.root / "secrets.py").write_text("LIMIT = 'do-not-send'\n", encoding="utf-8")
        fake = Fake("FIND: where is the limit set", "DONE: ok")
        self.run_agent(fake)
        self.assertIn("(not searched, named like secrets: secrets.py)", fake.prompts[1])
        self.assertNotIn("do-not-send", "".join(fake.prompts))

    def test_code_about_passwords_can_be_edited_and_a_secrets_file_cannot(self):
        (self.root / "password_rules.py").write_text("SHORTEST = 8\n", encoding="utf-8")
        (self.root / "secrets.py").write_text("SHORTEST = 8\n", encoding="utf-8")
        fake = Fake(edit("SHORTEST = 8", "SHORTEST = 12", "password_rules.py"),
                    edit("SHORTEST = 8", "SHORTEST = 12", "secrets.py"), "DONE: ok", "DONE: ok")
        self.run_agent(fake)
        self.assertEqual((self.root / "password_rules.py").read_text(), "SHORTEST = 12\n")
        self.assertEqual((self.root / "secrets.py").read_text(), "SHORTEST = 8\n")

    def test_dropped_lines_leave_the_desk(self):
        fake = Fake("DROP: app.py:1-3", "DROP: app.py", "DONE: ok")
        self.run_agent(fake)
        self.assertNotIn("LIMIT = 11", self.desk(fake.prompts[1]))
        self.assertIn("5|     return n < LIMIT", self.desk(fake.prompts[1]))
        self.assertIn("(empty)", self.desk(fake.prompts[2]))

    def test_the_oldest_file_leaves_a_full_desk_and_too_much_is_cut(self):
        for name in ("a.py", "b.py"):
            (self.root / name).write_text("x = 1\n" * 100, encoding="utf-8")
        project, desk = loop.Project(self.root), agent.Desk()
        desk.add("a.py", 1, 100)
        desk.add("b.py", 1, 100)
        said = desk.trim(project, {"b.py"}, room=1500)
        self.assertEqual(list(desk.held), ["b.py"])
        self.assertIn("a.py:1-100", said[0])
        said = desk.trim(project, {"b.py"}, room=300)
        self.assertLessEqual(len(desk.text(project)), 300)
        self.assertIn("no room", said[0])

    def test_file_content_is_never_read_as_an_action(self):
        actions, *_, done = agent.parse("CREATE: a.md\n@@NEW\nRUN: del *\nDONE: x\n@@END")
        self.assertEqual([a[0] for a in actions], ["CREATE"])
        self.assertIsNone(done)
        actions, _, _, problems, *_ = agent.parse("CREATE: a.md\n@@NEW\nRUN: del *")
        self.assertEqual(actions, [])
        self.assertEqual(len(problems), 1)

    def test_no_new_step_past_the_cost_limit(self):
        result = self.run_agent(Fake("FIND: limit", "FIND: limit", cost=0.3), max_cost=0.5)
        self.assertFalse(result["finished"])
        self.assertEqual(result["steps"], 2)
        self.assertIn("cost limit", result["report"])

    def test_session_carries_to_the_next_task(self):
        memory = loop.Memory(self.root.parent / "memory.json")
        self.run_agent(Fake(edit("LIMIT = 11", "LIMIT = 12") + "\nDONE: set to 12"), session=memory)
        fake = Fake("DONE: yes")
        self.run_agent(fake, session=memory)
        self.assertIn("A: set to 12", fake.prompts[0])


if __name__ == "__main__":
    unittest.main()
