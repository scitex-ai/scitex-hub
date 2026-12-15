# stx-allow-file: STX-S001  (reason: stdlib build-host lint run by build.sh before any SciTeX env exists; produces no data)
"""Refuse an Apptainer definition that could touch the build host's files.

In an unprivileged build, host paths such as /tmp are bind-mounted into the
build, so a "cleanup" inside %post can delete the builder's files (incident
2026-12-04, ISMS 0.3.16). Rules, checked on every section's shell text:

* no ``%setup`` section (it runs on the HOST, as the builder);
* every ``rm`` target must be an absolute path under an image-only prefix
  (``/opt/scitex``, ``/usr/local``, ``/var/lib/apt/lists``); no globs at the
  top of a shared path, no variables, no relative paths;
* every ``find`` that deletes or changes files must carry ``-xdev``.

Usage: ``python3 -I deflint.py jupyter.def`` (exit 1 and a list on violation).
"""

from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

IMAGE_ONLY_PREFIXES = ("/opt/scitex/", "/usr/local/", "/var/lib/apt/lists/")
_SECTION_RE = re.compile(r"^%(\w+)", re.MULTILINE)


def sections(text: str) -> dict[str, str]:
    """``{name: body}`` for each ``%name`` section of a definition file."""
    out: dict[str, str] = {}
    matches = list(_SECTION_RE.finditer(text))
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out[match.group(1)] = text[match.end() : end]
    return out


def _commands(body: str) -> list[list[str]]:
    """Shell words of each command, split on newlines and ; && || |."""
    cmds = []
    for line in body.splitlines():
        line = line.split("#", 1)[0] if not line.lstrip().startswith("#") else ""
        for part in re.split(r"&&|\|\||;|\|", line):
            try:
                words = shlex.split(part)
            except ValueError:
                words = part.split()
            if words:
                cmds.append(words)
    return cmds


def _bad_rm_target(arg: str) -> bool:
    if not arg.startswith("/") or "$" in arg or "~" in arg or ".." in arg:
        return True
    return not any(arg.startswith(p) and len(arg) > len(p) for p in IMAGE_ONLY_PREFIXES)


def lint(text: str) -> list[str]:
    problems = []
    secs = sections(text)
    if "setup" in secs:
        problems.append("%setup runs on the build host; not allowed")
    for name, body in secs.items():
        for words in _commands(body):
            prog = words[0].rsplit("/", 1)[-1]
            if prog == "rm":
                for arg in (w for w in words[1:] if not w.startswith("-")):
                    if _bad_rm_target(arg):
                        problems.append(f"%{name}: rm target outside the image: {arg}")
            if prog == "find" and ({"-delete", "-exec", "-execdir"} & set(words)):
                if "-xdev" not in words:
                    problems.append(f"%{name}: find that modifies files needs -xdev")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: deflint.py <file.def>", file=sys.stderr)
        return 2
    problems = lint(Path(argv[1]).read_text(encoding="utf-8"))
    for problem in problems:
        print(f"deflint: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
