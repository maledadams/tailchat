"""Runs install.sh against a fake herdr in a temp HOME."""
import os
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Install(unittest.TestCase):
    def run_install(self, with_herdr=True):
        home = tempfile.mkdtemp()
        bin_dir = os.path.join(home, "fakebin")
        os.makedirs(bin_dir)
        if with_herdr:
            with open(os.path.join(bin_dir, "herdr"), "w") as f:
                f.write("#!/bin/sh\necho \"$@\" >> \"$HOME/herdr.calls\"\n")
            os.chmod(os.path.join(bin_dir, "herdr"), 0o755)
        env = {"HOME": home, "PATH": bin_dir + ":/usr/bin:/bin"}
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
