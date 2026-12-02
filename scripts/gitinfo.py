"""Thin wrappers over git, so the release script reads as decisions.

Deliberately not unit tested: every function here is one `git` invocation whose
output the tests of release_lib already cover. What is tested is what the
release script does with the result.
"""

from __future__ import annotations

import subprocess

RECORD = "\x1e"
FIELD = "\x1f"


def git(*args, check=True):
    proc = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), proc.stderr.strip()))
    return proc.stdout


def fetch_tags():
    """A runner clone does not always carry every tag; the last one decides the bump."""
    git("fetch", "--tags", "--force", "--quiet", check=False)


def tags_merged_into_head():
    return [line.strip() for line in git("tag", "--merged", "HEAD").splitlines()
            if line.strip()]


def _parse_log(fmt_args):
    raw = git(*fmt_args)
    commits = []
    for record in raw.split(RECORD):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split(FIELD)
        sha = parts[0].strip()
        subject = parts[1].strip() if len(parts) > 1 else ""
        body = parts[2].strip() if len(parts) > 2 else ""
        commits.append((sha, subject, body))
    return commits


def commits_since(rev):
    """[(sha, subject, body)] for every non-merge commit since `rev` (or all).

    Squash merges produce ordinary commits and are covered by this. A repository
    that merges with a merge commit is covered too, because the branch's own
    commits are what carry the conventional-commit subject. Only a range made of
    nothing but merge commits falls through, and that is handled by asking for
    the merge subjects instead of reporting "no commits".
    """
    fmt = ["log", "--no-merges", "--format=%H" + FIELD + "%s" + FIELD + "%b" + RECORD]
    if rev:
        fmt.append("%s..HEAD" % rev)
    else:
        fmt.append("HEAD")
    commits = _parse_log(fmt)
    if commits:
        return commits

    merged = ["log", "--merges", "--format=%H" + FIELD + "%s" + FIELD + "%b" + RECORD]
    merged.append("%s..HEAD" % rev if rev else "HEAD")
    return _parse_log(merged)
