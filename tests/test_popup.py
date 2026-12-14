"""Drives the real popup in a pseudo-terminal, the way herdr's popup pane feeds it mouse clicks."""
import fcntl, os, pty, re, select, struct, sys, tempfile, termios, time, unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")




class Popup:
    def __init__(self, rows=14, cols=52):
        home = tempfile.mkdtemp()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ.update(TERM="xterm-256color", HOME=home, HERDR_BIN_PATH="false")
            os.execv(sys.executable, [sys.executable, os.path.join(ROOT, "tailchat.py"), "ui"])
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.first = self.read(2, raw=True)
        self.sgr = "?1006" in self.first  # macOS curses only asks for the legacy encoding

    def mouse(self, button, col, row, release=False):
        """1-based cell, in the encoding the popup turned on, as herdr would forward it."""
        if self.sgr:
            return f"\x1b[<{button};{col};{row}{'m' if release else 'M'}".encode()
        return b"\x1b[M" + bytes([32 + (3 if release else button), 32 + col, 32 + row])

    def read(self, secs, raw=False):
        out, end = b"", time.time() + secs
        while time.time() < end:
            if select.select([self.fd], [], [], 0.05)[0]:
                try:
                    out += os.read(self.fd, 65536)
                except OSError:
                    break
        if raw:
            return out.decode("utf-8", "replace")
        return re.sub(r"\x1b\[[0-9;?<>]*[A-Za-z]|\x1b[()=>][A-Z0-9]?", "", out.decode("utf-8", "replace"))

    def send(self, data, secs=0.7):
        os.write(self.fd, data)
        return self.read(secs)

    def close(self):
        for _ in range(2):  # the first q only closes an open menu
            try:
                self.send(b"q", 1)
            except OSError:  # already gone
                break
            done, status = os.waitpid(self.pid, os.WNOHANG)
            if done:
                return os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
        done, status = os.waitpid(self.pid, os.WNOHANG)
        if not done:
            os.kill(self.pid, 9)
            os.waitpid(self.pid, 0)
        return done == self.pid


class BrokenHerdr(unittest.TestCase):
    def test_a_failing_herdr_is_explained_on_the_message_line_not_printed_over_the_screen(self):
        p = Popup()
        try:
            screen = re.sub(r"\x1b\[[0-9;?<>]*[A-Za-z]|\x1b[()=>][A-Z0-9]?", "", p.first)
            self.assertIn("only this machine listed", screen)
            self.assertNotIn("tailchat: herdr", screen)  # the stderr form, written over curses
        finally:
            self.assertTrue(p.close())


class ClickingShutDown(unittest.TestCase):
    def test_a_click_on_shut_down_waits_for_yes_instead_of_cancelling_on_button_release(self):
        p = Popup()
        try:
            menu = p.send(p.mouse(2, 6, 3) + p.mouse(2, 6, 3, release=True))
            self.assertIn("Shut down", menu)
            # menu opens at the click: row 3 is "Wake up", row 7 is "Shut down"
            asked = p.send(p.mouse(0, 12, 7) + p.mouse(0, 12, 7, release=True))
            self.assertIn("y / n", asked)
            self.assertNotIn("cancelled", asked)
            self.assertIn("cancelled", p.send(b"n"))
        finally:
            self.assertTrue(p.close())

    def test_a_slow_click_with_the_release_well_after_the_press_also_waits_for_yes(self):
        p = Popup()
        try:
            menu = p.send(p.mouse(2, 6, 3), 0.4) + p.send(p.mouse(2, 6, 3, release=True))
            self.assertIn("Shut down", menu)
            asked = p.send(p.mouse(0, 12, 7), 0.4) + p.send(p.mouse(0, 12, 7, release=True))
            self.assertIn("y / n", asked)
            self.assertNotIn("cancelled", asked)
            self.assertIn("cancelled", p.send(b"n"))
        finally:
            self.assertTrue(p.close())

    def test_the_keyboard_alone_reaches_shut_down_and_n_backs_out(self):
        p = Popup()
        try:
            self.assertIn("Wake up", p.send(b"\r"))
            p.send(b"\x1bOB" * 4, 0.4)  # down arrow in keypad mode
            asked = p.send(b"\r")
            self.assertIn("y / n", asked)
            # (Lucia, 2026-12-14) wake works only from sleep: say so before powering off
            self.assertIn("can't wake it", asked)
            self.assertIn("cancelled", p.send(b"n"))
        finally:
            self.assertTrue(p.close())


class TinyWindow(unittest.TestCase):
    def test_opening_the_menu_in_a_window_too_small_for_it_does_not_crash_the_popup(self):
        p = Popup(rows=3, cols=10)
        try:
            p.send(b"\r")
            p.send(b"\x1bOB")
        finally:
            self.assertTrue(p.close(), "popup died instead of closing on q")


if __name__ == "__main__":
    unittest.main()
