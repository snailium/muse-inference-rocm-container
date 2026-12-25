#!/usr/bin/env python3
"""Read test prompts from the backend-test-suite SKILL.md at runtime.

Why this exists: the prompts are the test. Hard-coding them into a runner
means a silent divergence the moment the skill changes - the runner would keep
testing last month's question while the report claims it tested this month's.
So nothing here is transcribed: every prompt is parsed out of the skill file at
run time, and the file's own hash is recorded with the results.

The skill marks each prompt like:

    **t1_html:**
    > 制作一个网页，...

and the quoted block runs to the next `**name:**` marker or a blank-line
section break. Ground truth is not parsed here - grading stays mechanical and
separate.
"""
import hashlib
import os
import re
import sys

DEFAULT_SKILL = os.path.expanduser(
    "~/.dsh/skills/backend-test-suite/SKILL.md")

# task id -> the marker name used in the skill
MARKERS = {
    "t1_html": "t1_html",
    "t2_svg": "t2_svg",
    "a1_security": "a1_security",
    "a2_hostinfo": "a2_hostinfo",
    "a3_snowfall": "a3_snowfall",
    "v1": "V1",
    "v2": "V2",
    "v3": "V3",
}


def skill_path():
    return os.environ.get("SKILL_FILE", DEFAULT_SKILL)


def skill_sha256(path=None):
    p = path or skill_path()
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def load_prompts(path=None):
    """Return {task_id: prompt} parsed from the skill.

    Raises if any expected prompt is missing, rather than falling back to a
    hard-coded copy - a missing prompt means the skill changed shape and the
    test needs a human decision, not a stale string.
    """
    p = path or skill_path()
    with open(p, encoding="utf-8") as f:
        lines = f.read().splitlines()

    prompts = {}
    for task, marker in MARKERS.items():
        pat = re.compile(r"^\*\*" + re.escape(marker) + r":\*\*\s*$")
        start = None
        for i, line in enumerate(lines):
            if pat.match(line.strip()):
                start = i
                break
        if start is None:
            raise KeyError(
                f"prompt marker **{marker}:** not found in {p} - the skill "
                f"changed shape; update this extractor rather than hard-coding "
                f"the prompt")

        # Collect the quoted ('> ') block that follows.
        out = []
        for line in lines[start + 1:]:
            s = line.strip()
            if not s:
                if out:
                    break
                continue
            if s.startswith(">"):
                out.append(s[1:].lstrip())
            elif out:
                break
        if not out:
            raise ValueError(f"prompt marker **{marker}:** has no quoted body")
        prompts[task] = "\n".join(out).strip()

    return prompts


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else None
    print(f"skill   : {path or skill_path()}")
    print(f"sha256  : {skill_sha256(path)}")
    ps = load_prompts(path)
    print(f"prompts : {len(ps)} parsed\n")
    for k, v in ps.items():
        print(f"--- {k} ({len(v)} chars) ---")
        print(v)
        print()