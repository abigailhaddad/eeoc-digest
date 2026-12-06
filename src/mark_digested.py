"""Mark the files a digest read as digested. The weekly workflow runs this after the newsletter step succeeded, so a
week whose email failed isn't marked and is read again.

    python src/mark_digested.py digests/2026-12-07.json
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import data  # noqa: E402


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    n = data.mark_digested(Path(argv[0]))
    print(f"marked {n} files digested" if n else "no files to mark (quiet week, held digest or test run)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
