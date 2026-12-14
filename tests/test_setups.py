"""End-to-end: tailchat as a stranger would run it, in a throwaway HOME with fake `herdr` and `ssh` on PATH.
Nothing here can reach the real herdr, the real config or a real machine."""
import importlib.util
import json
import os
import pathlib
import socket
import stat
import subprocess
import sys
import tempfile
import unittest

SRC = pathlib.Path(__file__).resolve().parent.parent / "tailchat.py"
_spec = importlib.util.spec_from_file_location("tailchat", SRC)
tc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tc)

MAC = "02:00:5e:10:00:01"
FAKE_SSH = """#!/bin/sh
echo "$@" >> "$HOME/ssh.log"
for t in $(echo "$FAKE_UP" | tr ',' ' '); do
  case " $* " in *" $t "*) exit 0 ;; esac
done
echo "ssh: Connection timed out" >&2
exit 255
"""


class Home:
    """A user's machine: empty HOME, only the tools they have."""

    def __init__(self, herdr_machines=None, up=""):
        self.home = tempfile.mkdtemp(prefix="tc")
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        self._tool("ssh", FAKE_SSH)
        if herdr_machines is not None:
            self._tool("herdr", "#!/bin/sh\n[ \"$1 $2\" = \"machine list\" ] && echo '%s' && exit 0\nexit 1\n"
                       % json.dumps(herdr_machines))
        self.env = {"HOME": self.home, "PATH": self.bin + ":/usr/bin:/bin", "FAKE_UP": up}

    def _tool(self, name, body):
        p = os.path.join(self.bin, name)
        with open(p, "w") as f:
            f.write(body)
        os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)

    def run(self, *args):
        return subprocess.run([sys.executable, str(SRC), *args], env=self.env, capture_output=True, text=True,
                              cwd=self.home)

    def config(self):
        with open(os.path.join(self.home, ".config/tailchat/machines.json")) as f:
            return json.load(f)

    def ssh_log(self):
        try:
            with open(os.path.join(self.home, "ssh.log")) as f:
                return f.read()
        except FileNotFoundError:
            return ""


class PlainTerminalWithoutHerdr(unittest.TestCase):
    # (Lucia, 2026-12-14) tailchat must work for someone who has no herdr and no Machines sidebar

    def test_without_herdr_it_lists_this_machine_and_exits_zero(self):
        r = Home().run("list", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([m["label"] for m in json.loads(r.stdout)], ["this machine"])

    def test_add_declares_a_machine_with_no_herdr_at_all(self):
        h = Home(up="lab.local")
        self.assertEqual(h.run("add", "lab", "lab.local", "--wol", MAC).returncode, 0)
        rows = {m["label"]: m for m in json.loads(h.run("list", "--json").stdout)}
        self.assertEqual((rows["lab"]["target"], rows["lab"]["wol"], rows["lab"]["state"]),
                         ("lab.local", MAC, "awake"))

    def test_wake_shorthand_on_an_awake_machine_turns_its_screen_on_over_ssh(self):
        h = Home(up="lab.local")
        h.run("add", "lab", "lab.local")
        r = h.run("wake", "lab")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "lab is awake"))
        self.assertIn("tailchat local wake", h.ssh_log())

    def test_a_sleeping_machine_without_a_wake_address_says_how_to_add_one(self):
        h = Home()
        h.run("add", "lab", "lab.local")
        r = h.run("wake", "lab")
        self.assertEqual(r.returncode, 1)
        self.assertIn("tailchat add", r.stdout)

    def test_power_shorthand_covers_every_action(self):
        h = Home(up="lab.local")
        h.run("add", "lab", "lab.local")
        for act in tc.ACTIONS:
            self.assertEqual(h.run(act, "lab").returncode, 0, act)
        self.assertIn("tailchat local shutdown", h.ssh_log())

    def test_chats_on_a_machine_herdr_does_not_know_say_so_instead_of_crashing(self):
        h = Home(herdr_machines=[])  # herdr installed, this machine not linked in it
        h.run("add", "lab", "lab.local")
        r = h.run("chats")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("not linked in herdr", r.stdout)
        r = h.run("tell", "lab", "x", "hi")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not linked in herdr", r.stdout)

    def test_remove_forgets_a_machine_and_a_missing_one_fails(self):
        h = Home()
        h.run("add", "lab", "lab.local")
        self.assertEqual(h.run("remove", "lab").returncode, 0)
        self.assertEqual(h.config(), {})
        self.assertEqual(h.run("remove", "lab").returncode, 1)

    def test_add_refuses_what_ssh_or_the_wake_packet_would_misread(self):
        h = Home()
        for bad in (["lab", "-oProxyCommand=x"], ["la b", "lab.local"], ["lab", "lab.local", "--wol", "zz"],
                    ["lab", "lab.local", "--via", "-x"], ["lab", "lab.local", "--broadcast", "not-an-ip"],
                    ["this machine", "lab.local"], ["local", "lab.local"]):
            self.assertEqual(h.run("add", *bad).returncode, 1, bad)
        self.assertFalse(os.path.exists(os.path.join(h.home, ".config/tailchat/machines.json")))

    def test_add_again_updates_instead_of_duplicating(self):
        h = Home()
        h.run("add", "lab", "lab.local")
        h.run("add", "lab", "10.0.0.5", "--wol", MAC)
        self.assertEqual(h.config(), {"lab": {"ssh": "10.0.0.5", "wol": MAC}})

    def test_a_hand_edited_config_entry_without_ssh_still_means_a_herdr_machine(self):
        # as before: {"mac": {"wol": ...}} decorates a herdr machine and never creates one
        h = Home()
        os.makedirs(os.path.join(h.home, ".config/tailchat"))
        with open(os.path.join(h.home, ".config/tailchat/machines.json"), "w") as f:
            json.dump({"mac": {"wol": MAC}}, f)
        self.assertEqual([m["label"] for m in json.loads(h.run("list", "--json").stdout)], ["this machine"])


class HandEditedConfig(unittest.TestCase):
    def test_a_non_text_value_is_reported_by_file_name_not_as_a_traceback(self):
        h = Home()
        os.makedirs(os.path.join(h.home, ".config/tailchat"))
        with open(os.path.join(h.home, ".config/tailchat/machines.json"), "w") as f:
            json.dump({"lab": {"ssh": 5}}, f)
        r = h.run("list")
        self.assertEqual(r.returncode, 1)
        self.assertIn("machines.json", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


class HerdrSidebarSetup(unittest.TestCase):
    HERDR = [{"label": "mac", "target": "macbook", "enabled": True, "id": "m1"}]

    def test_machines_from_the_sidebar_and_from_add_sit_in_one_list(self):
        h = Home(self.HERDR, up="macbook")
        h.run("add", "lab", "lab.local")
        rows = {m["label"]: m for m in json.loads(h.run("list", "--json").stdout)}
        self.assertEqual(sorted(rows), ["lab", "mac", "this machine"])
        self.assertEqual(rows["mac"]["state"], "awake")
        self.assertEqual(rows["mac"]["herdr"], "mac")
        self.assertIsNone(rows["lab"]["herdr"])

    def test_adding_a_machine_herdr_already_has_does_not_list_it_twice(self):
        h = Home(self.HERDR, up="macbook")
        h.run("add", "mac", "macbook", "--wol", MAC)
        labels = [m["label"] for m in json.loads(h.run("list", "--json").stdout)]
        self.assertEqual(labels.count("mac"), 1)

    def test_a_wake_relay_can_be_a_machine_added_by_hand(self):
        ms = tc.machines(self.HERDR, {"mac": {"wol": MAC, "via": "lab"}, "lab": {"ssh": "lab.local"}})
        self.assertEqual(next(m for m in ms if m["label"] == "mac")["via"], "lab.local")


class AnyNetwork(unittest.TestCase):
    def test_every_kind_of_address_is_accepted_as_an_ssh_target(self):
        # Tailscale name, MagicDNS, ZeroTier/WireGuard/LAN IPv4, mDNS .local, IPv6, user@host
        h = Home()
        for i, t in enumerate(["macbook", "macbook.tail1234.ts.net", "100.64.0.9", "10.0.0.5", "192.168.1.20",
                               "lab.local", "fd00::5", "me@lab.local"]):
            self.assertEqual(h.run("add", f"m{i}", t).returncode, 0, t)

    def test_waking_over_the_same_wifi_needs_no_relay_and_no_overlay_network(self):
        sent, calls = [], []
        real = tc.send_wol
        tc.send_wol = lambda mac, addr=None, port=9: sent.append((mac, addr)) or 0
        try:
            m = {"label": "lab", "target": "lab.local", "wol": MAC, "via": None, "broadcast": "192.168.1.255"}
            ticks = iter(range(0, 1000, 5))
            ok, msg = tc.wake(m, run=lambda argv: calls.append(argv) or (0 if len(calls) > 2 else 255),
                              sleep=lambda s: None, now=lambda: next(ticks))
        finally:
            tc.send_wol = real
        self.assertTrue(ok, msg)
        self.assertEqual(sent, [(MAC, "192.168.1.255")])  # aimed at the LAN, not the VPN a default route may prefer

    def test_the_wake_packet_reaches_the_address_it_is_aimed_at(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as rx:
            rx.bind(("127.0.0.1", 0))
            rx.settimeout(2)
            real = tc.system
            tc.system = lambda: "linux"
            try:
                self.assertEqual(tc.send_wol(MAC, "127.0.0.1", rx.getsockname()[1]), 0)
            finally:
                tc.system = real
            self.assertEqual(rx.recv(200), tc.magic_packet(MAC))

    def test_a_bad_broadcast_address_is_refused_not_sent_to_the_wrong_place(self):
        with self.assertRaises(ValueError):
            tc.send_wol(MAC, "lab.local")


class InstallWithoutHerdr(unittest.TestCase):
    def test_install_still_gives_the_tailchat_command_when_herdr_is_missing(self):
        home = tempfile.mkdtemp(prefix="tc")
        r = subprocess.run(["sh", str(SRC.parent / "install.sh")], capture_output=True, text=True,
                           env={"HOME": home, "PATH": "/usr/bin:/bin"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.islink(os.path.join(home, ".local/bin/tailchat")))
        self.assertIn("herdr", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()


class LinuxSetup(unittest.TestCase):
    def test_the_polkit_rule_allows_exactly_the_three_power_actions_for_one_user(self):
        rule = tc.polkit_rule("lucia")
        self.assertIn('subject.user == "lucia"', rule)
        for a in ("suspend", "reboot", "power-off"):
            self.assertIn(f'"org.freedesktop.login1.{a}"', rule)
        self.assertNotIn("hibernate", rule)

    def test_a_user_name_that_could_break_out_of_the_rule_is_refused(self):
        for bad in ('x"); evil(); ("', "a b", "", "-x"):
            with self.assertRaises(ValueError):
                tc.polkit_rule(bad)

    def test_setup_on_wsl_prints_the_windows_steps_and_runs_no_sudo(self):
        import contextlib
        import io
        calls = []
        real = (tc.system, tc.subprocess.call)
        tc.system, tc.subprocess.call = (lambda: "wsl"), (lambda *a, **k: calls.append(a) or 0)
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                tc.setup()
        finally:
            tc.system, tc.subprocess.call = real
        self.assertEqual(calls, [])
        self.assertIn("Device Manager", out.getvalue())


class NativeWindows(unittest.TestCase):
    def test_windows_power_uses_its_own_tools_not_systemctl_or_sh(self):
        self.assertEqual(tc.local_plan("shutdown", "windows"), [["shutdown.exe", "/s", "/t", "0"]])
        self.assertEqual(tc.local_plan("restart", "windows"), [["shutdown.exe", "/r", "/t", "0"]])
        self.assertEqual(tc.local_plan("sleep", "windows")[0][0], "rundll32.exe")
        self.assertEqual(tc.local_plan("wake", "windows"), [])

    def test_the_popup_without_curses_says_so_instead_of_a_traceback(self):
        h = Home()
        r = subprocess.run([sys.executable, "-c",
                            "import sys; sys.modules['curses']=None; sys.argv=['t']; "
                            f"exec(open({str(SRC)!r}).read().replace('__main__','x')); ui()"],
                           env=h.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("tailchat list", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


class NoHerdrAtAll(unittest.TestCase):
    def test_chats_say_herdr_is_missing_not_that_the_machine_is_unlinked(self):
        m = {"label": "lab", "target": "lab.local", "herdr": None}
        real = (tc.HERDR_DIRS, os.environ.pop("HERDR_BIN_PATH", None), os.environ.get("PATH"))
        tc.HERDR_DIRS, os.environ["PATH"] = [], "/nonexistent"  # this box may really have herdr
        try:
            with self.assertRaisesRegex(FileNotFoundError, "herdr not found"):
                tc.herdr_argv(m, "agent", "list")
        finally:
            tc.HERDR_DIRS, _, os.environ["PATH"] = real


class WakeHoldsUp(unittest.TestCase):
    MACHINE = {"label": "mac2", "target": "mac2.local", "wol": "02:00:5e:10:00:02", "via": None, "broadcast": None}

    def test_the_wake_packet_is_sent_again_while_waiting_because_one_packet_is_easily_lost(self):
        sent, clock = [], [0.0]
        real = tc.send_wol
        tc.send_wol = lambda mac, addr=None: sent.append(mac) or 0
        try:
            tc.wake(self.MACHINE, run=lambda argv: 255, sleep=lambda s: clock.__setitem__(0, clock[0] + s),
                    now=lambda: clock[0], timeout=60)
        finally:
            tc.send_wol = real
        self.assertEqual(len(sent), 4)  # t=0, 15, 30, 45

    def test_a_failed_wake_on_a_mac_points_at_the_check_that_finds_the_cause(self):
        real, tc.send_wol = tc.send_wol, lambda *a, **k: 0  # the CI runner's network may not allow a broadcast
        try:
            ok, msg = tc.wake(self.MACHINE, run=lambda argv: 255 if "wol" not in argv else 0,
                              sleep=lambda s: None, now=iter(range(0, 999, 40)).__next__, timeout=60)
        finally:
            tc.send_wol = real
        self.assertFalse(ok)
        self.assertIn("tailchat check mac2", msg)

    def test_advice_names_wake_on_network_being_off_and_a_wrong_wake_address(self):
        info = {"os": "darwin", "wake_on_network": False, "mac": "aa:bb:cc:dd:ee:ff"}
        tips = tc.wake_advice(info, self.MACHINE)
        self.assertTrue(any("tailchat setup" in t for t in tips))
        self.assertTrue(any("aa:bb:cc:dd:ee:ff" in t and "02:00:5e:10:00:02" in t for t in tips))

    def test_advice_for_a_ready_machine_says_the_rest_is_up_to_wi_fi(self):
        info = {"os": "darwin", "wake_on_network": True, "mac": "02:00:5e:10:00:02"}
        tips = tc.wake_advice(info, self.MACHINE)
        self.assertEqual(len(tips), 1)
        self.assertIn("Keep awake", tips[0])


class CheckThisMachine(unittest.TestCase):
    def test_checking_this_machine_never_tells_you_to_add_it_to_itself(self):
        this = {"label": "this machine", "target": None, "wol": None, "via": None}
        tips = tc.wake_advice({"os": "darwin", "wake_on_network": True, "mac": "aa:bb:cc:dd:ee:ff"}, this)
        self.assertFalse(any("add this" in t or "None" in t for t in tips), tips)
        self.assertIn("aa:bb:cc:dd:ee:ff", " ".join(tips))  # it still reports the address to give other machines


class SetupTellsYouEverything(unittest.TestCase):
    def test_a_mac_report_confirms_each_step_and_gives_the_wake_address_and_the_wifi_warning(self):
        text = "\n".join(tc.setup_report({"os": "darwin", "wake_on_network": True, "mac": "aa:bb:cc:dd:ee:ff"}))
        self.assertIn("wake on network: on", text)
        self.assertIn("--wol aa:bb:cc:dd:ee:ff", text)
        self.assertIn("Keep awake", text)

    def test_a_mac_whose_wake_on_network_stayed_off_is_reported_as_a_failure_not_ready(self):
        text = "\n".join(tc.setup_report({"os": "darwin", "wake_on_network": False, "mac": "aa:bb:cc:dd:ee:ff"}))
        self.assertIn("wake on network is still OFF", text)

    def test_windows_and_wsl_get_the_manual_steps_because_nothing_can_be_set_from_here(self):
        for os_name in ("wsl", "windows"):
            text = "\n".join(tc.setup_report({"os": os_name, "wake_on_network": None, "mac": None}))
            self.assertIn("Device Manager", text)
            self.assertIn("BIOS", text)

    def test_linux_without_a_known_wol_state_says_how_to_check_it(self):
        text = "\n".join(tc.setup_report({"os": "linux", "wake_on_network": None, "mac": "aa:bb:cc:dd:ee:ff"}))
        self.assertIn("ethtool", text)
        self.assertIn("BIOS", text)


class MacAddressPitfalls(unittest.TestCase):
    # (Lucia, 2026-12-14) Terminal.app on macOS 15 got 02:00:00:00:00:00 from ifconfig; setup printed it as the wake address.
    def test_the_all_zero_placeholder_macos_gives_privacy_limited_apps_is_never_a_wake_address(self):
        ifc = "\tether 02:00:00:00:00:00\n"
        ns = "Ethernet Address: 00:aa:bb:00:00:01 (Device: en0)\n"
        self.assertEqual(tc.pick_mac(ifc, ns), "00:aa:bb:00:00:01")
        self.assertIsNone(tc.pick_mac(ifc, ""))

    def test_a_real_address_from_ifconfig_wins_over_the_hardware_one(self):
        ifc = "\tether 2a:bb:cc:00:00:09\n"
        ns = "Ethernet Address: 00:aa:bb:00:00:01 (Device: en0)\n"
        self.assertEqual(tc.pick_mac(ifc, ns), "2a:bb:cc:00:00:09")

    def test_a_private_wifi_address_is_flagged_because_it_can_change_and_break_wake(self):
        text = "\n".join(tc.setup_report({"os": "darwin", "wake_on_network": True, "mac": "2a:bb:cc:00:00:09"}))
        self.assertIn("Private Wi-Fi Address", text)
        plain = "\n".join(tc.setup_report({"os": "darwin", "wake_on_network": True, "mac": "00:aa:bb:00:00:01"}))
        self.assertNotIn("Private Wi-Fi Address", plain)

    def test_no_readable_address_says_so_instead_of_printing_nothing(self):
        text = "\n".join(tc.setup_report({"os": "darwin", "wake_on_network": True, "mac": None}))
        self.assertIn("could not read", text)


class MachinesLearnEachOther(unittest.TestCase):
    # (Lucia, 2026-12-14) Any machine wakes any other, so each one must know every wake address without typing them.
    def ms(self):
        return [{"label": "this machine", "target": None, "wol": None},
                {"label": "mac", "target": "m1", "wol": "00:00:00:00:00:01"},
                {"label": "pc", "target": "p1", "wol": None},
                {"label": "off", "target": "o1", "wol": None}]

    def fetch(self, target):
        return {"m1": {"mac": "00:AA:BB:00:00:01"}, "p1": {"mac": "00:aa:bb:00:00:02"}, "o1": None}[target]

    def test_it_learns_missing_addresses_and_fixes_stale_ones_of_machines_that_are_awake(self):
        self.assertEqual(tc.learn_wake_addresses(self.ms(), self.fetch),
                         {"mac": "00:aa:bb:00:00:01", "pc": "00:aa:bb:00:00:02"})

    def test_a_machine_that_is_asleep_keeps_what_it_had(self):
        self.assertNotIn("off", tc.learn_wake_addresses(self.ms(), self.fetch))

    def test_an_address_that_is_already_right_is_not_rewritten_in_another_case(self):
        ms = [{"label": "mac", "target": "m1", "wol": "00:aa:bb:00:00:01"}]
        self.assertEqual(tc.learn_wake_addresses(ms, self.fetch), {})

    def test_sync_saves_what_it_learned_and_keeps_the_relay_and_the_rest_of_each_entry(self):
        real, tc.CONFIG = tc.CONFIG, os.path.join(tempfile.mkdtemp(), "machines.json")
        self.addCleanup(setattr, tc, "CONFIG", real)
        tc._save({"mac": {"wol": "00:00:00:00:00:01", "via": "relay"}})
        tc.sync(self.ms(), self.fetch)
        self.assertEqual(tc._config()["mac"], {"wol": "00:aa:bb:00:00:01", "via": "relay"})
        self.assertEqual(tc._config()["pc"], {"wol": "00:aa:bb:00:00:02"})

    def test_the_sync_command_runs_to_the_end_and_says_what_it_did(self):
        r = Home(herdr_machines=[]).run("sync")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already has the right wake address", r.stdout)


class WindowsAddressReadsItself(unittest.TestCase):
    # (Lucia, 2026-12-14) A Windows or WSL PC had to be asked for its address by hand (ipconfig); now it tells the others.
    def test_windows_prints_dashes_and_capitals_and_the_wake_address_is_lowercase_with_colons(self):
        self.assertEqual(tc.windows_mac("00-AA-BB-00-00-03\r\n"), "00:aa:bb:00:00:03")

    def test_anything_that_is_not_an_address_is_no_address(self):
        for text in ("", "Get-NetAdapter : no match", "AA-BB-CC", "00-00-00-00-00-00"):
            self.assertIsNone(tc.windows_mac(text), text)
