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
