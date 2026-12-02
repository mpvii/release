"""Pure version and release-note logic for the GitHub release action.

Ported from the GitLab `release` template (REL-2489) and deliberately reduced:
there is no Slack, no Vault, no model call and no cross-repository scan. What
remains is the part that decides the version and writes the note, so every rule
below is a unit test rather than an integration test.

The two decisions this serves:

  * the next version, from the subjects of the commits since the last tag (the
    version is never written down, so there is nothing to keep in step);
  * the note: what changed, and whether a consumer has to do anything.
"""

from __future__ import annotations

import re

# --------------------------------------------------------------------------
# Conventional commits -> a version bump
# --------------------------------------------------------------------------

CONVENTIONAL = re.compile(
    r"^(?P<type>[a-zA-Z]+)(?:\((?P<scope>[^)]*)\))?(?P<breaking>!)?:\s*(?P<desc>.+)$"
)

# What each commit type is worth. Anything *unrecognised* is a patch on
# purpose: a change that ships but is never released is worse than a patch
# release nobody needed. The types that mean "no release" are the ones that
# cannot change what a consumer runs.
BUMP_BY_TYPE = {
    "feat": "minor",
    "fix": "patch",
    "perf": "patch",
    "revert": "patch",
    "chore": "none",
    "docs": "none",
    "style": "none",
    "refactor": "none",
    "test": "none",
    "ci": "none",
    "build": "none",
}

RANK = {"none": 0, "patch": 1, "minor": 2, "major": 3}

BREAKING = re.compile(r"^BREAKING[ -]CHANGE:", re.MULTILINE)

TAG_RE = re.compile(
    r"^(?P<prefix>[a-zA-Z][a-zA-Z0-9._-]*?)?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)$"
)


def classify(subject: str, body: str = "") -> tuple[str, str]:
    """One commit -> (bump, why). `why` is written for a human reading a log."""
    subject = (subject or "").strip()
    body = body or ""

    match = CONVENTIONAL.match(subject)
    if (match and match.group("breaking")) or BREAKING.search(body):
        return "major", "breaking change"

    if not match:
        return "patch", "no conventional-commit prefix"

    commit_type = match.group("type").lower()
    bump = BUMP_BY_TYPE.get(commit_type)
    if bump is None:
        return "patch", "unknown type %r" % commit_type
    return bump, commit_type


def bump_from_commits(commits) -> tuple[str, list]:
    """commits: iterable of (sha, subject, body) -> (bump, deciding commits).

    The deciding commits are the ones that carried the bump, so the plan can
    say *why* a merge will cut a minor rather than a patch.
    """
    best = "none"
    deciding = []
    for sha, subject, body in commits:
        bump, why = classify(subject, body)
        if RANK[bump] > RANK[best]:
            best = bump
            deciding = [(sha, (subject or "").strip(), why)]
        elif bump != "none" and RANK[bump] == RANK[best]:
            deciding.append((sha, (subject or "").strip(), why))
    return best, deciding


def parse_tag(tag):
    """'v1.2.3' -> ('v', (1, 2, 3)); anything else -> None."""
    if not tag:
        return None
    match = TAG_RE.match(tag.strip())
    if not match:
        return None
    return match.group("prefix") or "", (
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
    )


def newest_tag(tags):
    """The highest semver tag in `tags`, or None. Sorts numbers, not strings."""
    parsed = [(parse_tag(t), t) for t in tags]
    parsed = [(p, t) for p, t in parsed if p]
    if not parsed:
        return None
    parsed.sort(key=lambda pair: pair[0][1])
    return parsed[-1][1]


def next_tag(last_tag, bump, prefix="v", pre_1_0=True):
    """The tag this release should carry, or None when nothing is releasable.

    Before 1.0 a breaking change moves the minor, as semver says: throwing a
    v1.0.0 on a project that has not settled overstates how safe it is.
    """
    if bump == "none":
        return None

    parsed = parse_tag(last_tag)
    if parsed is None:
        # No tag yet. The first release starts from 0.0.0 and lands on 0.0.1
        # (or higher), which is honest: nobody has released this before.
        prefix, (major, minor, patch) = prefix, (0, 0, 0)
    else:
        prefix, (major, minor, patch) = parsed

    if bump == "major":
        if pre_1_0 and major == 0:
            minor, patch = minor + 1, 0
        else:
            major, minor, patch = major + 1, 0, 0
    elif bump == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1

    return "%s%d.%d.%d" % (prefix, major, minor, patch)


def decide_release(last_tag, commits, override="", prefix="v", pre_1_0=True):
    """The whole decision, in one place, for both the plan and the publish run.

    `override` is the escape hatch for the day the commits do not describe what
    happened: a bump name (patch/minor/major/none) or an explicit tag.
    """
    bump, deciding = bump_from_commits(commits)

    if override:
        if parse_tag(override):
            return {"bump": "override", "tag": override, "deciding": deciding,
                    "overridden": True}
        if override in RANK:
            bump = override
        else:
            raise ValueError(
                "bump=%r is neither a bump (none, patch, minor, major) nor a "
                "version such as v1.3.0" % override)

    return {"bump": bump, "tag": next_tag(last_tag, bump, prefix, pre_1_0),
            "deciding": deciding, "overridden": bool(override)}


def format_plan(project, last_tag, decision, commits, profile=""):
    """The plan's output - the same words whether it is a dry run or real."""
    lines = ["release plan", "  project    %s" % project,
             "  last tag   %s" % (last_tag or "(none)")]
    if decision.get("initial"):
        lines.append("  initial    this is the first release; using the configured initial version")
    elif decision["overridden"]:
        lines.append("  overridden by the bump input")
    if decision["tag"] is None:
        lines.append("  next tag   nothing to release")
        kinds = {}
        for _, subject, _ in commits:
            kinds[classify(subject)[1]] = kinds.get(classify(subject)[1], 0) + 1
        lines.append("  since then %d commit(s), none of which ship a change: %s"
                     % (len(commits), ", ".join("%s x%d" % kv for kv in sorted(kinds.items()))
                        or "none"))
        return "\n".join(lines)

    lines.append("  next tag   %s (%s)" % (decision["tag"], decision["bump"]))
    lines.append("  because    %s" % (", ".join(
        "%s %s" % (sha[:8], subject) for sha, subject, _ in decision["deciding"])
        or "the bump input"))
    lines.append("  commits    %d since %s" % (len(commits), last_tag or "the beginning"))
    if profile:
        lines.append("  ships      %s" % profile)
    return "\n".join(lines)


# --------------------------------------------------------------------------
# What this repository ships
# --------------------------------------------------------------------------

PROFILE_CI_TEMPLATE = "ci-template"
PROFILE_CHART = "chart"
PROFILE_TAG = "tag"

PROFILES = (PROFILE_CI_TEMPLATE, PROFILE_CHART, PROFILE_TAG)

CHART_NAME_LINE = re.compile(r"^\s*name:\s*(?P<value>.+?)\s*$", re.MULTILINE)


def chart_name(chart_yaml_text):
    """`name:` out of a Chart.yaml, or "". One regex, deliberately not a parse."""
    match = CHART_NAME_LINE.search(chart_yaml_text or "")
    return match.group("value").strip().strip("'\"") if match else ""


def distribution(template_file="", chart_name="", override=""):
    """What this repository ships: `ci-template`, `chart`, or a bare `tag`.

    Order matters. A named template file is the strongest evidence; a chart
    name is next; anything else is a tag, and the note says so instead of
    inventing consumers. `distribution` overrides the reading when the evidence
    is wrong.
    """
    override = (override or "").strip().lower()
    if override == "argo":  # the first name this was documented under
        override = PROFILE_CHART
    if override in PROFILES:
        return override
    if template_file:
        return PROFILE_CI_TEMPLATE
    if chart_name:
        return PROFILE_CHART
    return PROFILE_TAG


# --------------------------------------------------------------------------
# The release note
# --------------------------------------------------------------------------

SECOND_QUESTION = {
    PROFILE_CI_TEMPLATE: "Do you need to upgrade?",
    PROFILE_CHART: "Do you need to do anything?",
    PROFILE_TAG: "Do you need to do anything?",
}

SECTION_LABELS = {
    "breaking": "Breaking changes",
    "feat": "Features",
    "fix": "Fixes",
    "perf": "Performance",
    "revert": "Reverts",
    "refactor": "Refactors",
}
SECTION_ORDER = ["breaking", "feat", "fix", "perf", "revert", "refactor"]


def upgrade_hint(profile=PROFILE_TAG, tag="", chart_name=""):
    """One sentence telling the reader how much they have to care.

    A reusable workflow or action is re-pinned; a chart moves by version; a bare
    tag has nobody to tell. The heading follows the profile too, so the note
    never asks a tag's reader to re-pin something.
    """
    if profile == PROFILE_CHART:
        named = "the `%s` chart" % chart_name if chart_name else "the chart"
        return ("Nothing by hand. This repository publishes %s, and each "
                "deployment moves when its `targetRevision` matches this "
                "release." % named)
    if profile == PROFILE_CI_TEMPLATE:
        target = "`%s`" % tag if tag else "this tag"
        return ("Recommended. Re-pin the `uses:` line in your workflow to %s "
                "- no configuration change is needed." % target)
    return ("Nothing to do here. This repository releases a git tag and declares "
            "no consumer of its own - the tag is the record, and whoever "
            "consumes it chooses when to move.")


def fallback_notes(project, new_tag, previous_tag, commits, compare_url, hint,
                   heading="Do you need to do anything?"):
    """The note, assembled from the commits.

    Unlike the GitLab template's fallback this lists *every* commit, including
    ones without a conventional prefix: personal repositories write "Add the
    thing" as often as "feat: add the thing", and dropping those from the note
    would hide the change that caused the release.
    """
    sections = {key: [] for key in SECTION_ORDER}
    other, seen = [], set()

    for _sha, subject, body in commits:
        subject = (subject or "").strip()
        if not subject or subject in seen:
            continue
        seen.add(subject)

        match = CONVENTIONAL.match(subject)
        if not match:
            other.append(subject)
            continue

        description = match.group("desc").strip().rstrip(".")
        if match.group("breaking") or BREAKING.search(body or ""):
            sections["breaking"].append("%s (breaking)" % description)
            continue

        commit_type = match.group("type").lower()
        if commit_type in sections:
            sections[commit_type].append(description)
        else:
            other.append(subject)

    out = ["## What's new", ""]
    wrote = False
    for key in SECTION_ORDER:
        items = sections.get(key) or []
        if not items:
            continue
        wrote = True
        out.append("**%s**" % SECTION_LABELS.get(key, key.title()))
        out.extend("- %s" % item for item in items)
        out.append("")

    if other:
        wrote = True
        out.append("**Other changes**")
        out.extend("- %s" % item for item in other)
        out.append("")

    if not wrote:
        out.extend(["- No changes recorded.", ""])

    out.extend(["## %s" % heading, "", hint, ""])
    if previous_tag:
        out.append("Comparing `%s`...`%s`: <%s>" % (previous_tag, new_tag, compare_url))
        out.append("")
    return "\n".join(out).strip()
