"""Runs install.sh against a fake herdr in a temp HOME."""
import os
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Install(unittest.TestCase):
    def run_install(self, with_herdr=True, python_ok=True, extra_path=""):
        home = tempfile.mkdtemp()
        bin_dir = os.path.join(home, "fakebin")
        os.makedirs(bin_dir)
        if with_herdr:
            with open(os.path.join(bin_dir, "herdr"), "w") as f:
                f.write("#!/bin/sh\necho \"$@\" >> \"$HOME/herdr.calls\"\n")
            os.chmod(os.path.join(bin_dir, "herdr"), 0o755)
        if not python_ok:  # e.g. the macOS python3 stub before Command Line Tools are installed
            with open(os.path.join(bin_dir, "python3"), "w") as f:
                f.write("#!/bin/sh\nexit 1\n")
            os.chmod(os.path.join(bin_dir, "python3"), 0o755)
        path = bin_dir + ":/usr/bin:/bin"
        env = {"HOME": home, "PATH": (extra_path.replace("~", home) + ":" + path) if extra_path else path}
        r = subprocess.run(["sh", os.path.join(REPO, "install.sh")], env=env, capture_output=True, text=True)
        return r, home

    def test_a_clean_install_succeeds_on_every_os_and_links_the_plugin(self):
        r, home = self.run_install()
        self.assertEqual(r.returncode, 0, r.stderr)  # the Darwin-only hint used to make Linux exit 1
        self.assertTrue(os.path.islink(os.path.join(home, ".local/bin/tailchat")))
        with open(os.path.join(home, "herdr.calls")) as f:
            self.assertIn("plugin link " + REPO, f.read())

    def test_without_herdr_it_says_so_instead_of_a_shell_error(self):
        r, _ = self.run_install(with_herdr=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("herdr", r.stderr)
        self.assertIn("herdr.dev", r.stderr)

    def test_warns_when_the_tailchat_command_would_not_be_found(self):
        r, _ = self.run_install()
        self.assertIn("~/.local/bin", r.stdout)
        self.assertIn("PATH", r.stdout)

    def test_no_path_warning_when_local_bin_is_already_on_path(self):
        r, _ = self.run_install(extra_path="~/.local/bin")
        self.assertNotIn("PATH", r.stdout)

    def test_a_python_that_cannot_run_tailchat_stops_the_install_with_a_reason(self):
        r, home = self.run_install(python_ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Python 3.9", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(home, "herdr.calls")))
