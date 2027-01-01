"""A pretend coding tool for tests/test_growth_runtimes.py. It talks to nobody.

    fake_cli.py --version | --help | --env | auth status
    fake_cli.py run <case>     prints transcripts/<case>.jsonl, or plays one of: stuck, polite, huge, exit3
"""
import os
import signal
import subprocess
import sys
import threading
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
        # "stuck" hears nothing: it ignores the request to end and a closed stdin. "polite" ends itself and
        # what it started when asked. Both say they are ready only after that is set up.
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])

        def leave(*_):
            child.terminate()
            child.wait(10)
            sys.exit(0)

        signal.signal(signal.SIGTERM, signal.SIG_IGN if case == "stuck" else leave)
        out.write(f"{os.getpid()} {child.pid}\n".encode())
        out.flush()
        # Not a blocking read here: a signal that comes just before one is only heard after it, which is never
        closed = threading.Event()
        threading.Thread(target=lambda: (os.read(0, 1), closed.set()), daemon=True).start()
        while not closed.wait(0.1):
            pass
        if case == "polite":
            leave()
        time.sleep(120)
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
