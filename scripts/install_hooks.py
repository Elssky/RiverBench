#!/usr/bin/env python3
"""Install the RiverBench Git pre-commit hook without replacing an existing hook."""

from pathlib import Path
import os
import subprocess
import sys


HOOK = b"""#!/bin/sh
# RiverBench compliance hook
set -eu
cd "$(git rev-parse --show-toplevel)"
checker=scripts/check_compliance.py
if ! test -f "$checker"; then
    if git cat-file -e "HEAD:$checker" 2>/dev/null ||
       git cat-file -e ":$checker" 2>/dev/null; then
        echo "RiverBench compliance checker is missing from the worktree." >&2
        exit 1
    fi
    # A linked worktree can be on a branch that predates the checker.
    exit 0
fi

for interpreter in python3 python; do
    if "$interpreter" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; then
        exec "$interpreter" "$checker" --staged
    fi
done
echo "RiverBench pre-commit requires Python 3.8 or later." >&2
exit 1
"""


def main():
    try:
        common_dir = subprocess.check_output(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            stderr=subprocess.PIPE,
        )
        hook_path = subprocess.check_output(
            ["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-commit"],
            stderr=subprocess.PIPE,
        )
        hook = Path(os.fsdecode(hook_path).rstrip("\r\n"))
        default_hook = Path(os.fsdecode(common_dir).rstrip("\r\n")) / "hooks" / "pre-commit"
        # A custom core.hooksPath can point to a directory shared by unrelated repositories.
        if hook.resolve() != default_hook.resolve():
            print(f"Custom hooks directory configured. Add the staged check to {hook}.",
                  file=sys.stderr)
            return 1
        if hook.is_symlink():
            print(f"Existing hook preserved at {hook}. Add the staged check there.", file=sys.stderr)
            return 1

        hook.parent.mkdir(parents=True, exist_ok=True)
        try:
            with hook.open("xb") as target:
                target.write(HOOK)
        except FileExistsError:
            if not hook.is_file() or hook.read_bytes() != HOOK:
                print(f"Existing hook preserved at {hook}. Add the staged check there.",
                      file=sys.stderr)
                return 1
        hook.chmod(hook.stat().st_mode | 0o111)
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Could not install RiverBench pre-commit hook: {error}", file=sys.stderr)
        return 1

    print(f"RiverBench pre-commit hook installed at {hook}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
