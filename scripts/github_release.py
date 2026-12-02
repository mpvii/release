#!/usr/bin/env python3
"""Plan or publish a release for the repository the action runs in.

The action is a composite action, so this runs in the caller's checkout with
the caller's `GITHUB_TOKEN`. It reads the commits since the last tag, decides
the next tag, and on the default branch creates the tag and the GitHub Release.

Nothing is written back to the repository except the tag. There is no VERSION
file and no version in any file, because every copy of a version is a copy that
can go stale: the tag is the version and the Release is the record.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gitinfo as G  # noqa: E402
import release_lib as R  # noqa: E402


def env(name, default=""):
    return os.environ.get(name) or default


def write_output(name, value):
    path = env("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("%s=%s\n" % (name, str(value).replace("\n", " ")))


def summary(markdown):
    path = env("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(markdown.rstrip() + "\n")


def run(*args, check=True):
    proc = subprocess.run(args, capture_output=True, text=True, env=os.environ)
    if check and proc.returncode != 0:
        raise RuntimeError("%s failed: %s" % (" ".join(args), proc.stderr.strip()))
    return proc


def detect_chart_name():
    """`name:` from a Chart.yaml in `helm/` or the root, or ""."""
    for directory in ("helm", "."):
        path = os.path.join(directory, "Chart.yaml")
        try:
            with open(path, encoding="utf-8") as handle:
                name = R.chart_name(handle.read())
        except OSError:
            continue
        if name:
            return name
    return ""


def tag_exists(tag):
    return bool(G.git("rev-parse", "--verify", "refs/tags/%s" % tag, check=False).strip())


def tag_commit(tag):
    return G.git("rev-parse", "--verify", "%s^{commit}" % tag, check=False).strip()


def head_commit():
    return G.git("rev-parse", "HEAD").strip()


def remote_tag_exists(tag):
    proc = run("git", "ls-remote", "--tags", "origin", "refs/tags/%s" % tag, check=False)
    return bool(proc.stdout.strip())


def ensure_tag(tag, message):
    """Create and push an annotated tag, or accept one that is already there."""
    G.fetch_tags()
    if tag_exists(tag):
        print("tag %s already exists locally" % tag)
        return
    if remote_tag_exists(tag):
        G.fetch_tags()
        print("tag %s already exists on the remote" % tag)
        return

    G.git("config", "user.name", "github-actions[bot]")
    G.git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    G.git("tag", "-a", tag, "-m", message)
    proc = run("git", "push", "origin", tag, check=False)
    if proc.returncode != 0:
        # A second run may have won the race. That is a release, not an error.
        G.fetch_tags()
        if tag_exists(tag) or remote_tag_exists(tag):
            print("tag %s was created by another run" % tag)
            return
        raise RuntimeError("git push %s failed: %s" % (tag, proc.stderr.strip()))
    print("tag %s created" % tag)


def release_exists(tag):
    proc = run("gh", "release", "view", tag, "--repo", env("GITHUB_REPOSITORY"), check=False)
    return proc.returncode == 0


def create_release(tag, title, notes_path):
    last = None
    for attempt in range(3):
        last = run(
            "gh", "release", "create", tag,
            "--repo", env("GITHUB_REPOSITORY"),
            "--title", title,
            "--notes-file", notes_path,
            "--verify-tag",
            check=False,
        )
        if last.returncode == 0:
            return
        # A tag pushed a moment ago can take a beat to be visible to the API.
        if attempt < 2:
            time.sleep(2)
    raise RuntimeError("gh release create failed: %s" % (last.stderr.strip() if last else ""))


def main():
    event = env("GITHUB_EVENT_NAME")
    ref = env("GITHUB_REF")
    default_branch = env("DEFAULT_BRANCH") or "main"
    repository = env("GITHUB_REPOSITORY")
    project = repository.rsplit("/", 1)[-1] or repository

    if event == "pull_request":
        mode = "plan"
    elif event in ("push", "workflow_dispatch") and ref == "refs/heads/" + default_branch:
        mode = "publish"
    else:
        print("release: %s on %s is not a release event; nothing to do" % (event, ref))
        return 0

    template_file = env("RELEASE_TEMPLATE_FILE")
    chart = detect_chart_name()
    profile = R.distribution(template_file, chart, env("RELEASE_DISTRIBUTION"))
    prefix = env("RELEASE_TAG_PREFIX", "v")
    pre_1_0 = env("RELEASE_PRE_1_0", "true").lower() not in ("0", "false")
    override = env("RELEASE_BUMP", "")
    initial_version = env("RELEASE_INITIAL_VERSION", "")

    G.fetch_tags()
    last_tag = R.newest_tag(G.tags_merged_into_head())
    commits = G.commits_since(last_tag)
    decision = R.decide_release(last_tag, commits, override, prefix, pre_1_0)

    # The first release of a repository has no previous tag to count from. An
    # explicit initial version makes that release deliberate (v0.1.0) instead of
    # whatever the first commit's subject happens to imply (v0.0.1).
    if initial_version and not last_tag and not override and commits:
        decision = dict(decision, tag=initial_version, overridden=True, initial=True)

    plan = R.format_plan(project, last_tag, decision, commits, profile)
    print(plan)

    tag = decision["tag"]
    hint = R.upgrade_hint(profile, tag or "", chart)

    if mode == "plan":
        summary("## Release plan\n\n```\n%s\n```\n\n**What it means:** %s\n" % (plan, hint))
        write_output("tag", tag or "")
        write_output("released", "false")
        write_output("release_url", "")
        return 0

    if not tag:
        print("\nnothing to release in this commit")
        summary("## Nothing to release\n\nNo commit since %s ships a change."
                % (last_tag or "the beginning"))
        write_output("tag", "")
        write_output("released", "false")
        write_output("release_url", "")
        return 0

    if release_exists(tag):
        url = "https://github.com/%s/releases/tag/%s" % (repository, tag)
        print("\n%s already exists; nothing to do" % tag)
        summary("## Already released\n\n[%s](%s) already exists." % (tag, url))
        write_output("tag", tag)
        write_output("released", "false")
        write_output("release_url", url)
        return 0

    # The tag may exist from an earlier run that failed before the Release was
    # created. Only continue when it points at this commit; a tag that points
    # at an older commit is already a release, and reusing it would publish the
    # wrong note.
    if tag_exists(tag) and tag_commit(tag) != head_commit():
        print("\ntag %s already exists at another commit; nothing to do" % tag)
        summary("## Already released\n\nTag `%s` already exists at another commit." % tag)
        write_output("tag", tag)
        write_output("released", "false")
        write_output("release_url", "https://github.com/%s/releases/tag/%s" % (repository, tag))
        return 0

    compare_url = ("https://github.com/%s/compare/%s...%s" % (repository, last_tag, tag)
                   if last_tag else
                   "https://github.com/%s/commits/%s" % (repository, tag))
    heading = R.SECOND_QUESTION.get(profile, R.SECOND_QUESTION[R.PROFILE_TAG])
    note = R.fallback_notes(project, tag, last_tag, commits, compare_url, hint, heading)

    notes_path = ".release/notes.md"
    os.makedirs(os.path.dirname(notes_path), exist_ok=True)
    with open(notes_path, "w", encoding="utf-8") as handle:
        handle.write(note + "\n")

    message = "Release %s" % tag
    deciding = decision["deciding"][:5]
    if deciding:
        message += "\n\n" + "\n".join("* %s %s" % (sha[:8], subject)
                                      for sha, subject, _ in deciding)

    ensure_tag(tag, message)
    create_release(tag, "%s %s" % (project, tag), notes_path)

    url = "https://github.com/%s/releases/tag/%s" % (repository, tag)
    print("\nrelease created: %s" % url)
    summary("## Released %s\n\n[%s](%s)\n\n%s\n" % (tag, tag, url, note))
    write_output("tag", tag)
    write_output("released", "true")
    write_output("release_url", url)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # a failed release must still close the outputs
        print("::error::release failed: %s" % error)
        write_output("released", "false")
        sys.exit(1)
