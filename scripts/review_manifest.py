"""Makes the review manifest of this checkout: what Growth's checks find in the source now, for the app
that is built from it (jarvis.spec does the same and packs the file next to BUILD).

    python scripts/review_manifest.py              # writes build/stamp/REVIEW.json and prints what is in it
    python scripts/review_manifest.py <folder>     # writes it there

The file has paths and hashes, public names, rule ids and the findings: no source text, no path of this PC,
no key and nothing of the user's. Make it only from a checkout you trust: the built app shows its findings
as "build evidence".
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from plugins.growth import manifest

if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else manifest.build.ROOT / "build" / "stamp"
    made = manifest.read(manifest.write(folder))
    if made.get("unusable"):
        sys.exit(f"The manifest couldn't be made ({made['unusable']}).")
    print(f"{folder / manifest.NAME}: build {made['build']}{'' if made['clean'] else ' (with uncommitted changes)'}, "
          f"{made['files']} files, {len(made['checked'])} checks, {len(made['findings'])} findings "
          f"({', '.join(f'{count} {kind}' for kind, count in made['counts'].items()) or 'none'})")
