"""May this build be published as a release? Asked by .github/workflows/release.yml right before
the installer is attached, and answered by exit code: 0 publish, 1 don't.

    python scripts/release_gate.py --ref refs/tags/v0.12.3 --tests success \\
        --tested <sha the tests ran on> --tagged <sha the tag names> --built <sha the installer is of>

Published only when the ref is a version tag, the test job of this very run ended "success",
and the tests, the tag and the installer are all of one commit. Tests that are missing, skipped,
cancelled, failed or of another commit all mean no. A build without publishing (a branch, or
"Run workflow" by hand) is never stopped by this: it simply isn't a release.
"""
import argparse
import re
import sys

TAG = re.compile(r"refs/tags/v\d+\.\d+\.\d+")
SHA = re.compile(r"[0-9a-f]{40}")


def decide(ref: str, tests: str, tested: str, tagged: str, built: str) -> tuple[bool, str]:
    """(publish?, why) for one run."""
    if not TAG.fullmatch(ref or ""):
        return False, f"Not a release: {ref or 'no ref'} is not a version tag. Nothing is published."
    if tests != "success":
        return False, f"Blocked: the tests of this commit ended as “{tests or 'missing'}”, not “success”."
    for name, sha in (("tests", tested), ("tag", tagged), ("installer", built)):
        if not SHA.fullmatch(sha or ""):
            return False, f"Blocked: no commit is known for the {name}."
    if not tested == tagged == built:
        return False, (f"Blocked: stale. The tag names {tagged[:12]}, the tests ran on {tested[:12]}, "
                       f"the installer is of {built[:12]}.")
    return True, f"Publish {ref.removeprefix('refs/tags/')}: tests passed on {tagged[:12]}, which the installer is built from."


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("ref", "tests", "tested", "tagged", "built"):
        parser.add_argument(f"--{name}", default="")
    args = parser.parse_args()
    publish, why = decide(args.ref, args.tests, args.tested, args.tagged, args.built)
    print(why)
    sys.exit(0 if publish else 1)


if __name__ == "__main__":
    main()
