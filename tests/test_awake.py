"""Stay awake: a machine stays up while any terminal (local or ssh) runs something or an AI chat works,
then keeps up N minutes after the last activity, then goes back to sleep if tailchat woke it."""
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest

SRC = pathlib.Path(__file__).resolve().parent.parent / "tailchat.py"
_spec = importlib.util.spec_from_file_location("tailchat", SRC)
tc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tc)

PS = """    1     0 ??       0:05.00 /sbin/launchd
  200     1 ??       0:01.00 /usr/sbin/sshd
  210   200 ??       0:00.50 sshd-session: lucia
  220   210 ??       0:02.00 /bin/zsh
  230   220 ??      12:00.00 /usr/bin/python3 long_job.py
  300     1 ttys001  0:03.00 -zsh
  310   300 ttys001  1:30.00 /Applications/Visual Studio Code.app/Contents/MacOS/cargo build
  320     1 ??      99:00.00 /usr/libexec/backgroundd
"""


class ReadingProcesses(unittest.TestCase):
    def test_cpu_time_formats_from_macos_and_linux_ps(self):
        for text, secs in (("0:01.50", 1.5), ("1:02:03", 3723), ("00:00:07", 7), ("2-01:00:00", 176400)):
            self.assertEqual(tc.cpu_seconds(text), secs)

    def test_a_path_with_spaces_stays_in_the_command_name(self):
        procs = tc.parse_ps(PS)
        self.assertEqual(procs[6]["comm"], "/Applications/Visual Studio Code.app/Contents/MacOS/cargo build")
        self.assertEqual(procs[6]["tty"], "ttys001")

    def test_a_job_started_over_ssh_without_a_terminal_counts_as_running(self):
        procs = tc.parse_ps(PS)
        first = {p["pid"]: p["cpu"] for p in procs}
        later = {**first, 230: first[230] + 9, 320: first[320] + 9}  # the ssh job and a system daemon both burn CPU
        busy = tc.busy_pids(first, procs_with(procs, later), 10, me=0)
        self.assertEqual(busy, {230})  # the daemon has no terminal and no ssh parent: not "a terminal running code"

    def test_a_build_in_a_terminal_counts_but_the_idle_shell_does_not(self):
        procs = tc.parse_ps(PS)
        first = {p["pid"]: p["cpu"] for p in procs}
        later = {**first, 310: first[310] + 8, 300: first[300] + 0.1}
        self.assertEqual(tc.busy_pids(first, procs_with(procs, later), 10, me=0), {310})

    def test_a_process_below_ten_percent_of_a_core_is_not_running_anything(self):
        procs = tc.parse_ps(PS)
        first = {p["pid"]: p["cpu"] for p in procs}
        later = {**first, 310: first[310] + 0.9}
        self.assertEqual(tc.busy_pids(first, procs_with(procs, later), 10, me=0), set())

    def test_the_first_look_only_records_a_baseline_so_old_processes_are_not_busy(self):
        self.assertEqual(tc.busy_pids(None, tc.parse_ps(PS), 10, me=0), set())

    def test_the_watcher_never_counts_itself(self):
        procs = tc.parse_ps(PS)
        first = {p["pid"]: p["cpu"] for p in procs}
        later = {**first, 310: first[310] + 8}
        self.assertEqual(tc.busy_pids(first, procs_with(procs, later), 10, me=310), set())

    def test_an_ai_chat_that_is_working_keeps_the_machine_up_even_when_it_uses_no_cpu(self):
        data = {"result": {"agents": [{"agent_status": "idle"}, {"agent_status": "working"}]}}
        self.assertTrue(tc.agents_working(data))
        self.assertFalse(tc.agents_working({"result": {"agents": [{"agent_status": "idle"}]}}))
        self.assertFalse(tc.agents_working(None))


def procs_with(procs, cpu):
    return [{**p, "cpu": cpu[p["pid"]]} for p in procs]


def walk(k, start, end, busy, present, grace, can_sleep):
    """Poll every 10 s like the watcher does; return the result at `end`."""
    out = None
    for t in range(start, end + 1, 10):
        out = k.step(t, busy, present, grace, can_sleep)
    return out


def slept_then_woke(k, t, present=False, can_sleep=True):
    """The watcher polled at t-100, the machine slept, and the next poll is at t: a wake."""
    k.step(t - 100, False, False, 120, can_sleep)
    return k.step(t, False, present, 120, can_sleep)


class WhenToSleep(unittest.TestCase):
    GRACE = 120

    def test_activity_keeps_it_up_and_it_sleeps_grace_seconds_after_the_last_one(self):
        k = tc.Keeper(0)
        slept_then_woke(k, 1000)  # a long sleep passed: woken by tailchat
        self.assertEqual(walk(k, 1010, 1030, True, False, self.GRACE, True), (True, False))  # task running to 1030
        self.assertEqual(walk(k, 1040, 1140, False, False, self.GRACE, True), (True, False))  # 110 s after the last
        self.assertEqual(k.step(1150, False, False, self.GRACE, True), (False, True))  # 120 s: back to sleep
        self.assertEqual(k.step(1160, False, False, self.GRACE, True), (False, False))  # asks only once

    def test_a_wake_with_no_activity_still_stays_up_for_the_grace_so_you_can_log_in(self):
        k = tc.Keeper(0)
        self.assertEqual(slept_then_woke(k, 1000), (True, False))
        self.assertEqual(walk(k, 1010, 1100, False, False, self.GRACE, True), (True, False))

    def test_a_person_at_the_machine_is_never_put_to_sleep(self):
        k = tc.Keeper(0)
        slept_then_woke(k, 1000, present=True)  # lid opened by a person: not ours
        self.assertEqual(walk(k, 1010, 1500, False, False, self.GRACE, True), (False, False))

    def test_a_machine_nobody_woke_is_released_but_never_forced_to_sleep(self):
        k = tc.Keeper(1000)
        self.assertEqual(walk(k, 1010, 1100, True, False, self.GRACE, True), (True, False))
        self.assertEqual(walk(k, 1110, 1400, False, False, self.GRACE, True), (False, False))

    def test_keep_awake_mode_or_linux_never_force_a_sleep(self):
        k = tc.Keeper(0)
        slept_then_woke(k, 1000, can_sleep=False)
        self.assertEqual(walk(k, 1010, 1400, False, False, self.GRACE, False), (False, False))

    def test_a_clock_jump_while_busy_means_it_slept_mid_task_and_the_grace_starts_again(self):
        k = tc.Keeper(1000)
        k.step(1010, True, False, self.GRACE, True)
        self.assertEqual(k.step(5000, False, False, self.GRACE, True), (True, False))


class StartingTheService(unittest.TestCase):
    def test_starting_the_service_is_not_a_wake_so_it_never_puts_a_running_mac_to_sleep(self):
        # found live: `tailchat watch` on a Mac nobody had woken counted its own first poll as a wake
        k = tc.Keeper(0)
        self.assertEqual(walk(k, 5000, 5300, False, False, 120, True), (False, False))


class Settings(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.real = tc.AWAKE_CONFIG
        tc.AWAKE_CONFIG = os.path.join(d, "t", "stay-awake.json")

    def tearDown(self):
        tc.AWAKE_CONFIG = self.real

    def test_two_minutes_when_nothing_was_ever_set(self):
        self.assertEqual(tc.awake_minutes(), 2)

    def test_a_chosen_duration_is_kept_and_off_turns_it_off(self):
        tc.set_awake("15")
        self.assertEqual(tc.awake_minutes(), 15)
        tc.set_awake("off")
        self.assertIsNone(tc.awake_minutes())
        tc.set_awake("3")
        self.assertEqual(tc.awake_minutes(), 3)

    def test_nonsense_is_refused_and_a_damaged_file_falls_back_to_the_default(self):
        for bad in ("0", "-1", "abc", "1441", "2.5", ""):
            with self.assertRaises(ValueError):
                tc.set_awake(bad)
        os.makedirs(os.path.dirname(tc.AWAKE_CONFIG))
        with open(tc.AWAKE_CONFIG, "w") as f:
            f.write("{nope")
        self.assertEqual(tc.awake_minutes(), 2)


class Services(unittest.TestCase):
    def test_the_launchd_job_runs_the_watcher_at_login_and_restarts_it(self):
        text = tc.launchd_plist("/usr/bin/python3", "/Users/a b/t&c/tailchat.py", "/Users/a b/log")
        self.assertIn("<string>/Users/a b/t&amp;c/tailchat.py</string>", text)  # & escaped, space kept
        self.assertIn("<key>RunAtLoad</key><true/>", text)
        self.assertIn("<key>KeepAlive</key><true/>", text)
        self.assertIn("<string>watch</string>", text)

    def test_the_systemd_unit_quotes_paths_and_escapes_percent(self):
        text = tc.systemd_unit("/usr/bin/python3", "/home/a b/100%/tailchat.py")
        self.assertIn('ExecStart="/usr/bin/python3" "/home/a b/100%%/tailchat.py" watch', text)
        self.assertIn("Restart=always", text)
        with self.assertRaises(ValueError):
            tc.systemd_unit("/usr/bin/python3", '/home/x"y/tailchat.py')

    def test_the_path_line_is_added_once_and_only_when_missing(self):
        line = 'export PATH="$HOME/.local/bin:$PATH"'
        self.assertEqual(tc.with_path_line("alias a=b\n"), "alias a=b\n" + line + "\n")
        self.assertEqual(tc.with_path_line(""), line + "\n")
        done = tc.with_path_line("x")
        self.assertEqual(tc.with_path_line(done), done)
        self.assertEqual(tc.with_path_line("export PATH=$HOME/.local/bin:$PATH\n"), "export PATH=$HOME/.local/bin:$PATH\n")


class WatcherLoop(unittest.TestCase):
    def test_holds_while_a_task_runs_then_releases_and_sleeps_the_machine_it_woke(self):
        log, t = [], [1000.0]

        class Hold:
            def set(self, on, now):
                log.append(("hold", on))

        busy = [False]
        w = tc.Watcher(read_busy=lambda: busy[0], read_idle=lambda: 3600, hold=Hold(),
                       sleep_machine=lambda: log.append("sleep"), clock=lambda: t[0], can_sleep=lambda: True)
        w.tick(); t[0] += 100; w.tick()        # a long gap: the machine slept and woke
        busy[0] = True; t[0] += 10; w.tick()
        busy[0] = False
        for _ in range(12):
            t[0] += 10; w.tick()
        self.assertIn(("hold", True), log)
        self.assertEqual(log[-2:], [("hold", False), "sleep"])

    def test_with_stay_awake_off_it_never_holds_or_sleeps_anything(self):
        log, t = [], [1000.0]

        class Hold:
            def set(self, on, now):
                log.append(on)

        w = tc.Watcher(read_busy=lambda: True, read_idle=lambda: 0, hold=Hold(), sleep_machine=lambda: log.append("sleep"),
                       clock=lambda: t[0], can_sleep=lambda: True, minutes=lambda: None)
        w.tick(); t[0] += 10; w.tick()
        self.assertEqual([x for x in log if x], [])

    def test_the_hold_renews_itself_before_it_runs_out_and_stops_when_released(self):
        started = []

        class P:
            def __init__(self, argv, **k):
                started.append(argv); self.dead = False
            def poll(self):
                return 0 if self.dead else None
            def terminate(self):
                self.dead = True

        h = tc.Holder("darwin", popen=P, pmset=lambda v: 1, sleep_disabled=lambda: False, marker="/nonexistent/x")
        h.set(True, 100)
        h.set(True, 110)       # still 50 s left: nothing new
        h.set(True, 150)       # under 15 s from the end of the 60 s hold: renew
        self.assertEqual(len(started), 2)
        self.assertEqual(started[0][0], tc.CAFFEINATE)
        h.set(False, 160)
        self.assertTrue(all(p.dead for p in h.children))


class SetupDoesItAll(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.real = tc.AWAKE_CONFIG
        tc.AWAKE_CONFIG = os.path.join(d, "stay-awake.json")

    def tearDown(self):
        tc.AWAKE_CONFIG = self.real

    def test_the_question_has_a_default_so_enter_alone_keeps_two_minutes(self):
        asked = []
        tc.choose_minutes(None, True, lambda q: asked.append(q) or "")
        self.assertEqual(tc.awake_minutes(), 2)
        self.assertIn("[2]", asked[0])

    def test_a_typed_answer_is_saved_and_a_bad_one_is_asked_again(self):
        answers = iter(["banana", "7"])
        tc.choose_minutes(None, True, lambda q: next(answers))
        self.assertEqual(tc.awake_minutes(), 7)

    def test_with_no_terminal_it_never_blocks_and_keeps_what_was_set(self):
        tc.set_awake("9")
        tc.choose_minutes(None, False, lambda q: self.fail("asked without a terminal"))
        self.assertEqual(tc.awake_minutes(), 9)

    def test_the_minutes_flag_answers_the_question_for_scripts(self):
        tc.choose_minutes("20", True, lambda q: self.fail("asked although --minutes was given"))
        self.assertEqual(tc.awake_minutes(), 20)

    def test_setup_on_a_mac_ends_with_the_watcher_installed_and_reported(self):
        import contextlib, io
        seen = []
        real = (tc.system, tc.subprocess.call, tc.install_watcher, tc.local_info, tc.ensure_path)
        tc.system = lambda: "darwin"
        tc.subprocess.call = lambda *a, **k: 0
        tc.install_watcher = lambda os_name: seen.append(os_name) or ""
        tc.local_info = lambda: {"os": "darwin", "wake_on_network": True, "mac": "00:aa:bb:00:00:01",
                                 "watcher": True, "stay_minutes": 2}
        tc.ensure_path = lambda: ""
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                tc.setup(["--minutes", "2"])
        finally:
            tc.system, tc.subprocess.call, tc.install_watcher, tc.local_info, tc.ensure_path = real
        self.assertEqual(seen, ["darwin"])
        self.assertIn("stay awake: running", out.getvalue())

    def test_a_service_that_would_not_start_is_said_plainly_not_hidden(self):
        import contextlib, io
        real = (tc.system, tc.subprocess.call, tc.install_watcher, tc.local_info, tc.ensure_path)
        tc.system = lambda: "linux"
        tc.subprocess.call = lambda *a, **k: 0
        tc.install_watcher = lambda os_name: "systemd --user is not available here"
        tc.local_info = lambda: {"os": "linux", "wake_on_network": None, "mac": None, "watcher": False, "stay_minutes": 2}
        tc.ensure_path = lambda: ""
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                tc.setup(["--minutes", "2"])
        finally:
            tc.system, tc.subprocess.call, tc.install_watcher, tc.local_info, tc.ensure_path = real
        self.assertIn("systemd --user is not available here", out.getvalue())
        self.assertIn("NOT running", out.getvalue())

    def test_a_machine_without_the_service_is_told_to_run_setup_by_check(self):
        tips = tc.wake_advice({"os": "darwin", "wake_on_network": True, "mac": "00:aa:bb:00:00:01",
                               "watcher": False}, {"label": "mac2", "wol": "00:aa:bb:00:00:01", "target": "x"})
        self.assertTrue(any("tailchat setup" in t and "stay" in t for t in tips))


class ClosedLid(unittest.TestCase):
    """A closed MacBook sleeps whatever caffeinate says, unless `pmset disablesleep` is 1. The service sets it
    while work runs and puts it back, so work keeps running with the lid shut."""

    def make(self, disabled_by_someone=False):
        self.calls = []
        self.marker = os.path.join(tempfile.mkdtemp(), "lid-hold")

        class P:
            def __init__(s, *a, **k): pass
            def poll(s): return None
            def terminate(s): pass

        return tc.Holder("darwin", popen=P, pmset=lambda v: self.calls.append(v) or 0,
                         sleep_disabled=lambda: disabled_by_someone, marker=self.marker)

    def test_it_lets_the_closed_lid_keep_running_while_work_runs_and_restores_it_after(self):
        h = self.make()
        h.set(True, 100); h.set(True, 110)
        self.assertEqual(self.calls, ["1"])  # once, not every poll
        self.assertTrue(os.path.exists(self.marker))
        h.set(False, 120)
        self.assertEqual(self.calls, ["1", "0"])
        self.assertFalse(os.path.exists(self.marker))

    def test_a_keep_awake_the_person_turned_on_is_left_alone(self):
        h = self.make(disabled_by_someone=True)
        h.set(True, 100); h.set(False, 110)
        self.assertEqual(self.calls, [])

    def test_a_crash_that_left_the_lid_setting_on_is_undone_when_the_service_restarts(self):
        h = self.make()
        h.set(True, 100)  # service dies here: marker stays on disk
        again = tc.Holder("darwin", popen=h.popen, pmset=lambda v: self.calls.append(v) or 0,
                          sleep_disabled=lambda: True, marker=self.marker)
        again.recover()
        self.assertEqual(self.calls, ["1", "0"])
        self.assertFalse(os.path.exists(self.marker))

    def test_without_setup_it_does_not_retry_the_failing_command_every_poll(self):
        h = self.make()
        h.pmset = lambda v: self.calls.append(v) or 1  # sudo needs a password: setup was never run
        h.set(True, 100); h.set(True, 110); h.set(True, 120)
        self.assertEqual(self.calls, ["1"])
        h.set(False, 130); h.set(True, 140)  # a new task is worth one new try
        self.assertEqual(self.calls, ["1", "1"])

    def test_linux_never_touches_pmset(self):
        calls = []
        h = tc.Holder("linux", popen=lambda *a, **k: type("P", (), {"poll": lambda s: None, "terminate": lambda s: None})(),
                      pmset=lambda v: calls.append(v) or 0)
        h.set(True, 100); h.set(False, 110)
        self.assertEqual(calls, [])
