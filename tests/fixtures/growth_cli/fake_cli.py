"""A pretend coding tool for tests/test_growth_runtimes.py. It talks to nobody.

    fake_cli.py --version | --help | --env | auth status
    fake_cli.py run <case>     prints transcripts/<case>.jsonl, or plays one of: stuck, polite, huge, exit3

stuck and polite start a helper of their own and print "<own pid> <helper pid>". stuck ignores a request to
stop; polite ends when asked (SIGTERM, or its input closing on Windows), and its helper with it. With
FAKE_CLI_WORK set to a file, both and the helper add a line to it every 50 ms: work that must stop.
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
HELP = """Usage: fake-cli run [options] <case>

Options:
  --json            print events as JSON lines
  --model <id>      the exact model
  --sandbox <mode>  read-only or workspace-write
"""


def main(args):
    if args == ["--version"]:
        print("fake-cli 1.4.2 (build 77)")
    elif args[-1:] == ["--help"]:
        print(HELP)
    elif args == ["--env"]:
        print(" ".join(sorted(os.environ)))
    elif args == ["auth", "status"]:
        print('{"loggedIn": true}')
    elif args[:1] == ["run"] and len(args) == 2:
        return play(args[1])
    else:
        print("fake-cli: unknown arguments", file=sys.stderr)
        return 2
    return 0


def play(case):
    out = sys.stdout.buffer
    if case in ("stuck", "polite"):
        work = os.environ.get("FAKE_CLI_WORK", "")
        busy = ("import sys, time\nwhile True:\n    time.sleep(0.05)\n"
                "    if sys.argv[1]: open(sys.argv[1], 'a').write('helper\\n')\n")
        if case == "stuck" and hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        child = subprocess.Popen([sys.executable, "-c", busy, work])
        if case == "polite" and hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, lambda *args: (child.kill(), child.wait(), os._exit(0)))
        out.write(f"{os.getpid()} {child.pid}\n".encode())
        out.flush()
        if case == "polite" and sys.platform == "win32":
            sys.stdin.readline()  # the input closing is the request to stop
            child.kill()
            return 0
        if case == "stuck":
            sys.stdin.readline()
        for _ in range(2400):
            time.sleep(0.05)
            if work:
                with open(work, "a") as file:
                    file.write("tool\n")
    elif case == "huge":
        out.write(b'{"type":"start","id":"e1","session":"s1"}\n')
        for n in range(60000):
            out.write(b'{"type":"read","id":"h%d","session":"s1","path":"%s"}\n' % (n, b"x" * 60))
        out.write(b'{"type":"end","id":"e2","session":"s1"}\n')
    elif case == "exit3":
        out.write(b'{"type":"start","id":"e1","session":"s1"}\n{"type":"read","id":"e2","session":"s1","path":"a.py"}\n')
        sys.stderr.write("working...\n")
        return 3
    else:
        out.write((HERE / "transcripts" / f"{case}.jsonl").read_bytes())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
