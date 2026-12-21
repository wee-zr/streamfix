"""Integration tests with synthetic silence, an actual terminal and a local HTTP socket."""

import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import wave

CLI = [sys.executable, "-m", "streamfix_player"]


def silence(path, seconds):
    with wave.open(str(path), "wb") as w:
        w.setparams((2, 2, 48000, 0, "NONE", ""))
        w.writeframes(bytes(48000 * 4 * seconds))


class TestCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.wav = Path(temp.name) / "output.wav"
        self.audio = Path(temp.name) / "silence.wav"

    def test_file(self):
        silence(self.audio, 1)
        cmd = CLI + ["--no-playback", "--record", str(self.wav), str(self.audio)]
        subprocess.run(cmd, check=True, timeout=15, capture_output=True)
        with wave.open(str(self.wav)) as w:
            self.assertEqual(w.getnframes(), 48000)
        before = self.wav.read_bytes()
        again = subprocess.run(cmd, timeout=15, capture_output=True)
        self.assertNotEqual(again.returncode, 0)
        self.assertEqual(before, self.wav.read_bytes())

    def start_terminal(self, *args):
        import pty

        pid, self.fd = pty.fork()
        if not pid:
            os.execv(CLI[0], CLI + list(args))
        self.pid = pid
        self.log = b""
        self.addCleanup(self.cleanup)

    def cleanup(self):
        if self.pid:
            try:
                os.kill(self.pid, 9)
            except ProcessLookupError:
                pass
            os.waitpid(self.pid, 0)
        os.close(self.fd)

    def expect(self, message):
        end = time.monotonic() + 12
        while message.encode() not in self.log:
            if not select.select([self.fd], [], [], max(0, end - time.monotonic()))[0]:
                self.fail(self.log)
            try:
                data = os.read(self.fd, 4096)
            except OSError:
                data = b""
            self.assertTrue(data, self.log)
            self.log += data

    def interrupt(self):
        start = time.monotonic()
        os.write(self.fd, b"\x03")
        while True:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.pid = None
                break
            self.assertLess(time.monotonic() - start, 2, self.log)
            if select.select([self.fd], [], [], 0.01)[0]:
                try:
                    self.log += os.read(self.fd, 4096)
                except OSError:
                    pass
        self.assertIn(b"Beendet.", self.log)
        self.assertNotIn(b"Traceback", self.log)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0, self.log)
        print(f"Ctrl+C: {time.monotonic() - start:.3f} s")
        with wave.open(str(self.wav)) as w:
            self.assertEqual(self.wav.stat().st_size, 44 + w.getnframes() * 4)

    def connect(self):
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(10)
        self.start_terminal(
            "--no-playback",
            "--record",
            str(self.wav),
            f"http://127.0.0.1:{listener.getsockname()[1]}/radio",
        )
        conn, _ = listener.accept()
        self.addCleanup(conn.close)
        conn.settimeout(5)
        self.assertIn(b"GET", conn.recv(4096))
        return conn

    @unittest.skipUnless(os.name == "posix", "requires a POSIX pseudo-terminal")
    def test_stalled_open(self):
        self.connect()
        self.interrupt()

    @unittest.skipUnless(os.name == "posix", "requires a POSIX pseudo-terminal")
    def test_retry(self):
        conn = self.connect()
        conn.sendall(
            b"HTTP/1.1 404 Not Found\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
        )
        conn.close()
        self.expect("Neuer Versuch")
        self.interrupt()

    @unittest.skipUnless(os.name == "posix", "requires a POSIX pseudo-terminal")
    def test_stalled_read(self):
        silence(self.audio, 5)
        conn = self.connect()
        conn.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: audio/wav\r\nContent-Length: 9999999\r\n\r\n"
            + self.audio.read_bytes()[:-4096]
        )
        self.expect("Aufnahme · Filter")
        os.write(self.fd, b"\r")
        self.expect("Filter ausgeschaltet")
        self.interrupt()
        self.assertGreater(self.wav.stat().st_size, 44)

    @unittest.skipUnless(
        os.name == "posix" and os.getenv("STREAMFIX_DEVICE_TEST") == "1",
        "optional audio device test",
    )
    def test_playback(self):
        silence(self.audio, 12)
        self.start_terminal("--record", str(self.wav), str(self.audio))
        self.expect("Wiedergabe · Filter")
        time.sleep(0.4)
        os.write(self.fd, b"\r")
        self.expect("Filter ausgeschaltet")
        self.interrupt()


if __name__ == "__main__":
    unittest.main()
