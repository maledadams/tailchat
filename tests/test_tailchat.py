"""Unit tests for tailchat power. Run: python3 -m unittest discover -s tests"""
import os
import importlib.util
import pathlib
import unittest

_SRC = pathlib.Path(__file__).resolve().parent.parent / "tailchat.py"
_spec = importlib.util.spec_from_file_location("tailchat", _SRC)
tc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tc)

MAC = "02:00:5e:10:00:01"


class FakeShell:
    """ssh is the slow, external boundary; this records argv and answers from a script."""

    def __init__(self, reachable_after=None):
        self.calls = []
        self.reachable_after = reachable_after  # probe number at which the target answers; None = never

    def __call__(self, argv):
        self.calls.append(argv)
        if "true" == argv[-1]:  # reachability probe
            probes = sum(1 for a in self.calls if a[-1] == "true")
            return 0 if self.reachable_after is not None and probes >= self.reachable_after else 255
        return 0


class MagicPacket(unittest.TestCase):
    def test_is_six_ff_bytes_then_the_address_sixteen_times(self):
        p = tc.magic_packet(MAC)
        self.assertEqual(len(p), 102)
        self.assertEqual(p[:6], b"\xff" * 6)
        self.assertEqual(p[6:12], bytes([0x02, 0x00, 0x5E, 0x10, 0x00, 0x01]))
        self.assertEqual(p[96:102], p[6:12])

    def test_accepts_dash_separated_addresses_like_windows_prints_them(self):
        self.assertEqual(tc.magic_packet("02-00-5E-10-00-01"), tc.magic_packet(MAC))

    def test_refuses_a_malformed_address_instead_of_waking_nobody(self):
        for bad in ["02:00:5e:10:00", "zz:00:5e:10:00:01", "", "02:00:5e:10:00:01:00"]:
            with self.assertRaises(ValueError, msg=bad):
                tc.magic_packet(bad)


class LocalPlan(unittest.TestCase):
    def test_sleeping_a_mac_lifts_keep_awake_first_or_a_resting_mac_never_sleeps(self):
        steps = tc.local_plan("sleep", "darwin")
        self.assertEqual(steps[0], ["sudo", "-n", "/usr/bin/pmset", "-a", "disablesleep", "0"])
        self.assertEqual(steps[-1], ["/usr/bin/pmset", "sleepnow"])

    def test_keep_awake_on_a_mac_turns_the_screen_off_but_keeps_it_running(self):
        steps = tc.local_plan("rest", "darwin")
        self.assertIn(["sudo", "-n", "/usr/bin/pmset", "-a", "disablesleep", "1"], steps)
        self.assertEqual(steps[-1], ["/usr/bin/pmset", "displaysleepnow"])

    def test_mac_restart_and_shutdown_never_wait_for_a_password(self):
        self.assertEqual(tc.local_plan("restart", "darwin"), [["sudo", "-n", "/sbin/shutdown", "-r", "now"]])
        self.assertEqual(tc.local_plan("shutdown", "darwin"), [["sudo", "-n", "/sbin/shutdown", "-h", "now"]])

    def test_waking_a_mac_turns_its_screen_on_and_holds_idle_sleep_off_while_herdr_reconnects(self):
        self.assertEqual(tc.local_plan("wake", "darwin"),
                         [["/usr/bin/caffeinate", "-u", "-t", "2"], ["/usr/bin/caffeinate", "-i", "-t", "600"]])

    def test_windows_pc_power_goes_through_windows_not_the_linux_vm(self):
        # full paths: a plain ssh session into WSL has no /mnt/c on its PATH
        self.assertEqual(tc.local_plan("shutdown", "wsl"), [[tc.WIN + "/shutdown.exe", "/s", "/t", "0"]])
        self.assertEqual(tc.local_plan("restart", "wsl"), [[tc.WIN + "/shutdown.exe", "/r", "/t", "0"]])
        self.assertIn("SetSuspendState", " ".join(tc.local_plan("sleep", "wsl")[0]))

    def test_unknown_action_is_refused(self):
        with self.assertRaises(ValueError):
            tc.local_plan("format-disk", "darwin")


class Machines(unittest.TestCase):
    HERDR = [
        {"label": "mac", "target": "macbook", "enabled": True},
        {"label": "old", "target": "gone", "enabled": False},
        {"label": "windows", "target": "home-pc", "enabled": True},
    ]

    def test_lists_enabled_links_with_their_wake_address(self):
        ms = tc.machines(self.HERDR, {"mac": {"wol": MAC, "via": "home-pc"}})
        self.assertEqual([m["label"] for m in ms], ["mac", "windows"])
        self.assertEqual(ms[0]["wol"], MAC)
        self.assertEqual(ms[0]["via"], "home-pc")
        self.assertIsNone(ms[1]["wol"])

    def test_wake_address_can_be_keyed_by_ssh_target_too(self):
        ms = tc.machines(self.HERDR, {"macbook": {"wol": MAC}})
        self.assertEqual(ms[0]["wol"], MAC)
        self.assertIsNone(ms[0]["via"])


class RemoteCommand(unittest.TestCase):
    def test_runs_tailchat_on_the_target_without_a_prompt(self):
        argv = tc.remote_argv("macbook", ["local", "sleep"])
        self.assertEqual(argv[:2], ["ssh", "-o"])
        self.assertIn("BatchMode=yes", argv)
        self.assertIn("macbook", argv)
        self.assertTrue(argv[-1].endswith("tailchat local sleep"))

    def test_refuses_a_target_ssh_would_read_as_an_option(self):
        with self.assertRaises(ValueError):
            tc.remote_argv("-oProxyCommand=touch /tmp/x", ["local", "sleep"])

    def test_refuses_shell_metacharacters_in_arguments(self):
        with self.assertRaises(ValueError):
            tc.remote_argv("macbook", ["local", "sleep; rm -rf ~"])


class Sudoers(unittest.TestCase):
    def test_grants_only_the_exact_power_commands(self):
        text = tc.sudoers("alex")
        self.assertIn("alex ALL=(root) NOPASSWD:", text)
        for cmd in ["/usr/bin/pmset -a disablesleep 0", "/usr/bin/pmset -a disablesleep 1",
                    "/sbin/shutdown -r now", "/sbin/shutdown -h now"]:
            self.assertIn(cmd, text)
        self.assertNotIn("ALL\n", text.replace("ALL=(root)", ""))

    def test_refuses_a_user_name_that_could_inject_a_rule(self):
        for bad in ["alex\nALL ALL=(ALL) ALL", "al ex", "", "root,ALL"]:
            with self.assertRaises(ValueError, msg=bad):
                tc.sudoers(bad)


class Wake(unittest.TestCase):
    MACHINE = {"label": "mac", "target": "macbook", "wol": MAC, "via": "home-pc"}

    def test_an_awake_machine_only_gets_its_screen_turned_on(self):
        sh = FakeShell(reachable_after=1)
        ok, msg = tc.wake(self.MACHINE, run=sh, sleep=lambda s: None)
        self.assertTrue(ok, msg)
        self.assertFalse(any("wol" in a for call in sh.calls for a in call))
        self.assertTrue(sh.calls[-1][-1].endswith("tailchat local wake"))

    def test_a_sleeping_machine_is_woken_through_the_relay_then_waited_for(self):
        sh = FakeShell(reachable_after=3)
        ok, msg = tc.wake(self.MACHINE, run=sh, sleep=lambda s: None)
        self.assertTrue(ok, msg)
        relay = [c for c in sh.calls if "home-pc" in c]
        self.assertTrue(relay and relay[0][-1].endswith("tailchat wol " + MAC))

    def test_gives_up_with_a_reason_instead_of_hanging(self):
        clock = [0.0]
        sh = FakeShell(reachable_after=None)
        ok, msg = tc.wake(self.MACHINE, run=sh, sleep=lambda s: clock.__setitem__(0, clock[0] + s),
                          now=lambda: clock[0], timeout=60)
        self.assertFalse(ok)
        self.assertIn("did not wake", msg)
        self.assertLessEqual(clock[0], 70)

    def test_a_machine_without_a_wake_address_says_so(self):
        sh = FakeShell(reachable_after=None)
        ok, msg = tc.wake({"label": "x", "target": "x", "wol": None, "via": None}, run=sh, sleep=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("no wake address", msg)


if __name__ == "__main__":
    unittest.main()


class RemoteFailureNamesTheMachine(unittest.TestCase):
    def test_a_refusal_from_another_machine_says_which_machine_needs_setup(self):
        hint = "power commands need `tailchat setup` once on this Mac (it asks for its password)"
        real = tc.subprocess.run
        tc.subprocess.run = lambda *a, **k: tc.subprocess.CompletedProcess(a[0], 1, hint + "\n", "")
        try:  # ssh is the external boundary; the remote's own reply is what we fake
            ok, msg = tc.act({"label": "mac2", "target": "studio", "wol": None, "via": None}, "rest")
        finally:
            tc.subprocess.run = real
        self.assertFalse(ok)
        self.assertEqual(msg, "mac2: " + hint)


class BrokenConfig(unittest.TestCase):
    def test_a_config_that_is_not_an_object_of_objects_stops_with_its_path_not_a_traceback(self):
        import tempfile
        for body in ('["x"]', '{"mac": "02:00:5e:10:00:01"}'):
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
                f.write(body)
            real, tc.CONFIG = tc.CONFIG, f.name
            try:
                with self.assertRaises(SystemExit) as e:
                    tc.load()
            finally:
                tc.CONFIG = real
                os.unlink(f.name)
            self.assertIn(f.name, str(e.exception.code), body)


class BadWakeSettings(unittest.TestCase):
    def wake_with(self, wol, via):
        real = tc._shell
        tc._shell = lambda argv: 255  # ssh is the boundary: the machine is asleep
        try:
            return tc.act({"label": "mac2", "target": "studio", "wol": wol, "via": via}, "wake")
        finally:
            tc._shell = real

    def test_a_typo_in_the_wake_address_is_reported_instead_of_crashing_the_popup_worker(self):
        self.assertEqual(self.wake_with("zz", None), (False, "mac2: not a MAC address: 'zz'"))

    def test_a_relay_that_looks_like_an_ssh_option_is_refused_before_anything_runs(self):
        ok, msg = self.wake_with("02:00:5e:10:00:02", "-oProxyCommand=touch /tmp/x")
        self.assertFalse(ok)
        self.assertIn("unsafe", msg)

    def test_an_unsafe_herdr_target_is_refused_for_every_action_not_only_wake(self):
        ok, msg = tc.act({"label": "evil", "target": "-oProxyCommand=x", "wol": None, "via": None}, "sleep")
        self.assertEqual((ok, msg), (False, "evil: unsafe ssh target: '-oProxyCommand=x'"))


class Patched:
    """Swap module attributes for one test; ssh, sudo and OS commands are the external boundary."""

    def __init__(self, **swaps):
        self.swaps, self.saved = swaps, {}

    def __enter__(self):
        for k, v in self.swaps.items():
            obj, name = self.where(k)
            self.saved[k] = getattr(obj, name)
            setattr(obj, name, v)

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            obj, name = self.where(k)
            setattr(obj, name, v)

    @staticmethod
    def where(k):
        for prefix, mod in (("sub_", tc.subprocess), ("shutil_", tc.shutil)):
            if k.startswith(prefix):
                return mod, k[len(prefix):]
        return tc, k


def done(rc=0, out="", err=""):
    return lambda argv, *a, **k: tc.subprocess.CompletedProcess(argv, rc, out, err)


class OtherPeoplesMachines(unittest.TestCase):
    def test_a_machine_without_tailchat_says_so_instead_of_a_shell_error(self):
        with Patched(sub_run=done(127, "", "zsh:1: command not found: tailchat\n")):
            self.assertEqual(tc.act({"label": "studio", "target": "studio", "wol": None, "via": None}, "sleep"),
                             (False, "studio: tailchat is not installed there (run install.sh on it)"))

    def test_relay_can_be_named_by_its_herdr_label_not_only_its_ssh_target(self):
        herdr = [{"label": "pc", "target": "home-pc"}, {"label": "mac", "target": "macbook"}]
        ms = tc.machines(herdr, {"mac": {"wol": MAC, "via": "pc"}})
        self.assertEqual(ms[1]["via"], "home-pc")

    def test_a_herdr_entry_without_an_ssh_target_is_skipped_not_a_crash(self):
        self.assertEqual(tc.machines([{"label": "local", "enabled": True}], {}), [])

    def test_ssh_refusing_the_login_is_not_reported_as_asleep(self):
        self.assertEqual(tc.probe_state(255, "user@studio: Permission denied (publickey).\n"),
                         "ssh login refused")
        self.assertEqual(tc.probe_state(255, "Host key verification failed.\n"),
                         "unknown host key: ssh to it once by hand")
        self.assertEqual(tc.probe_state(255, "ssh: connect to host studio port 22: Operation timed out\n"),
                         "asleep / offline")
        self.assertEqual(tc.probe_state(0, ""), "awake")


class LinuxAndWindowsHosts(unittest.TestCase):
    def test_keep_awake_on_linux_or_windows_says_unsupported_instead_of_claiming_always_on(self):
        for os_name in ("linux", "wsl"):
            with Patched(system=lambda o=os_name: o):
                ok, msg = tc.run_local("rest")
            self.assertFalse(ok, os_name)
            self.assertIn("not supported", msg)

    def test_waking_a_linux_box_that_answered_ssh_reports_it_awake(self):
        with Patched(system=lambda: "linux"):
            self.assertEqual(tc.run_local("wake"), (True, "this machine is awake"))

    def test_linux_restart_refused_by_polkit_is_reported_not_claimed_done(self):
        started = []
        with Patched(system=lambda: "linux", sub_run=done(0, 's "challenge"\n'), shutil_which=lambda exe: exe,
                     sub_Popen=lambda *a, **k: started.append(a)):
            ok, msg = tc.run_local("restart")
        self.assertFalse(ok)
        self.assertIn("password", msg)
        self.assertEqual(started, [])

    def test_linux_restart_allowed_by_polkit_goes_ahead(self):
        started = []
        with Patched(system=lambda: "linux", sub_run=done(0, 's "yes"\n'), shutil_which=lambda exe: exe,
                     sub_Popen=lambda *a, **k: started.append(a)):
            self.assertEqual(tc.run_local("restart"), (True, "restart: done"))
        self.assertEqual(len(started), 1)

    def test_restart_with_windows_interop_off_is_an_error_not_a_silent_done(self):
        started = []
        with Patched(system=lambda: "wsl", WIN="/nonexistent/System32", sub_Popen=lambda *a, **k: started.append(a)):
            ok, msg = tc.run_local("restart")
        self.assertEqual(started, [])
        self.assertFalse(ok)
        self.assertIn("shutdown.exe", msg)

    def test_wake_packet_failure_returns_an_error_code_not_a_traceback(self):
        def missing(argv, *a, **k):
            raise FileNotFoundError(2, "No such file or directory", argv[0])
        with Patched(system=lambda: "wsl", sub_call=missing):
            self.assertEqual(tc.send_wol(MAC), 1)


class MacWithoutSetup(unittest.TestCase):
    def test_sleep_still_works_before_setup_when_keep_awake_was_never_on(self):
        ran, started = [], []
        def run(argv, *a, **k):
            ran.append(argv)
            if argv[0] == "sudo":
                return tc.subprocess.CompletedProcess(argv, 1, "", "sudo: a password is required\n")
            return tc.subprocess.CompletedProcess(argv, 0, " SleepDisabled\t\t0\n", "")
        with Patched(system=lambda: "darwin", sub_run=run, sub_Popen=lambda *a, **k: started.append(a),
                     shutil_which=lambda exe: exe):
            self.assertEqual(tc.run_local("sleep"), (True, "sleep: done"))
        self.assertEqual(len(started), 1)

    def test_sleep_before_setup_with_keep_awake_on_asks_for_setup(self):
        def run(argv, *a, **k):
            if argv[0] == "sudo":
                return tc.subprocess.CompletedProcess(argv, 1, "", "sudo: a password is required\n")
            return tc.subprocess.CompletedProcess(argv, 0, " SleepDisabled\t\t1\n", "")
        with Patched(system=lambda: "darwin", sub_run=run, sub_Popen=lambda *a, **k: None):
            ok, msg = tc.run_local("sleep")
        self.assertFalse(ok)
        self.assertIn("tailchat setup", msg)


class Cli(unittest.TestCase):
    def test_help_is_not_an_error(self):
        with self.assertRaises(SystemExit) as e:
            tc.main(["--help"])
        self.assertEqual(e.exception.code, 0)

    def test_list_checks_machines_at_the_same_time_not_one_after_another(self):
        import io, contextlib, time as t
        ms = [{"label": f"m{i}", "target": f"h{i}", "wol": None, "via": None} for i in range(4)]
        with Patched(load=lambda: ms, probe=lambda target: (t.sleep(0.5), "awake")[1]):
            start = t.monotonic()
            with contextlib.redirect_stdout(io.StringIO()):
                tc.main(["list"])
            self.assertLess(t.monotonic() - start, 1.2)


class HerdrNotOnPath(unittest.TestCase):
    def test_finds_homebrew_herdr_when_ssh_gives_a_bare_path(self):
        with Patched(shutil_which=lambda exe, path=None: "/opt/homebrew/bin/herdr"
                     if path and "/opt/homebrew/bin" in path.split(os.pathsep) else None):
            real = os.environ.pop("HERDR_BIN_PATH", None)
            try:
                self.assertEqual(tc.herdr_bin(), "/opt/homebrew/bin/herdr")
            finally:
                if real is not None:
                    os.environ["HERDR_BIN_PATH"] = real

    def test_says_so_when_herdr_is_missing_instead_of_listing_only_this_machine(self):
        import io, contextlib
        err = io.StringIO()
        with Patched(herdr_bin=lambda: None, CONFIG="/nonexistent/machines.json"), contextlib.redirect_stderr(err):
            ms = tc.load()
        self.assertEqual([m["label"] for m in ms], ["this machine"])
        self.assertIn("herdr not found", err.getvalue())
