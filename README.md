# release

**Newest version:** <https://github.com/mpvii/release/releases>

One step in a workflow, and a repository releases itself: the commit that lands
on the default branch decides the version, the tag is created, and a GitHub
Release is published with a written note.

This is the personal GitHub counterpart of the Relax GitLab
[`release`](https://git.relax.ai/relax/engineering/ci-templates/release)
template (REL-2489). It keeps the part that decides and records a version and
drops the parts that only make sense inside that estate: Vault, Slack, the model
call, and the group-wide consumer scan.

## Usage

```yaml
# .github/workflows/release.yml
name: release
on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  plan:
    if: github.event_name == 'pull_request'
    permissions:
      contents: read
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0          # the last tag decides the bump
      - uses: mpvii/release@v1.0.0
        with:
          initial_version: v0.1.0  # only used until the first tag exists

  publish:
    if: github.event_name == 'push'
    permissions:
      contents: write           # create the tag and the Release
    runs-on: ubuntu-latest
    concurrency:
      group: release-${{ github.repository }}
      cancel-in-progress: false
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
      - uses: mpvii/release@v1.0.0
        with:
          initial_version: v0.1.0
```

`fetch-depth: 0` is required: a shallow clone has no tags and no history, so the
action would think every commit is the first release.

On a pull request the action only **plans**: it prints the tag the merge would
cut and what that means for a consumer, to the job summary. On a push to the
default branch it **publishes**: it creates the annotated tag and the Release.

Nothing is written back to the repository. There is no `VERSION` file and no
version in any file, because every copy of a version is a copy that can go
stale. The tag is the version; the Release is the record; the `uses:` line in a
consumer is the only other place it appears, and that is theirs to change.

## How the version is decided

From the subjects of the commits since the last tag:

| subject | bump |
| --- | --- |
| `feat: ...` | minor |
| `fix: ...`, `perf: ...`, `revert: ...` | patch |
| `chore: ...`, `docs: ...`, `style: ...`, `refactor: ...`, `test: ...`, `ci: ...`, `build: ...` | none |
| any type with `!`, or a `BREAKING CHANGE:` footer | major |
| no conventional prefix | patch |

The last line is deliberate. Personal repositories write `Add the digest` as
often as `feat: add the digest`; a change that ships but is never released is
worse than a patch release nobody needed.

Before 1.0, a breaking change moves the minor (`v0.3.4` → `v0.4.0`), as semver
says. After 1.0 it moves the major. Set `pre_1_0: "false"` to make a breaking
change cut `v1.0.0` instead.

If the commits are wrong, override them:

```yaml
      - uses: mpvii/release@v1.0.0
        with:
          bump: minor       # or patch, major, none, v2.3.4
```

## Inputs

| Input | Default | Notes |
| --- | --- | --- |
| `bump` | `""` | `none`, `patch`, `minor`, `major`, or an exact tag. Empty derives it. |
| `tag_prefix` | `v` | Prefix for derived tags. |
| `pre_1_0` | `true` | Before 1.0, a breaking change moves the minor. |
| `initial_version` | `""` | The first release's version, before any tag exists. Ignored after that. |
| `template_file` | `""` | The file this repository ships, e.g. `action.yml`. Makes the note ask consumers to re-pin. |
| `distribution` | `""` | `ci-template`, `chart`, or `tag`; empty reads the evidence. |

Outputs: `tag`, `released` (`"true"` / `"false"`), `release_url`.

## The note

The note is assembled from the commits, with no model call:

```markdown
## What's new

**Features**
- add the gameweek digest

**Other changes**
- Add the waiver helper
- REL-2429: tidy the config

## Do you need to do anything?

Nothing to do here. This repository releases a git tag and declares no consumer
of its own - the tag is the record, and whoever consumes it chooses when to
move.

Comparing `v0.1.0`...`v0.2.0`: <https://github.com/mpvii/fpl-assistant/compare/...>
```

The second section follows what the repository ships:

* **a reusable action or workflow** (`template_file` set): re-pin the `uses:`
  line; no configuration change.
* **a Helm chart** (`Chart.yaml` found): deployment moves when `targetRevision`
  matches; nothing is re-pinned by hand.
* **a bare tag** (everything else): no consumer is declared, so there is
  nothing to re-pin.

Unlike the GitLab fallback, commits without a conventional prefix are listed
under **Other changes** rather than dropped. On a personal repository they are
usually the actual change.

## What it deliberately does not do

* **No Slack.** The GitHub Release is the record. If you want a notification,
  add a workflow step after this one, or subscribe to the repository's releases.
* **No Vault.** The only credential is the workflow's own `GITHUB_TOKEN`, with
  `contents: write` granted by the caller.
* **No model-written note.** A release must never be blocked by an API key,
  billing, or an outage. The note is deterministic and reviewable.
* **No group-wide consumer scan.** A `GITHUB_TOKEN` is scoped to the repository
  the workflow runs in, so it cannot read other repositories' workflows and
  report who is behind. The note says "no consumer declared" rather than
  inventing a list.
* **No `VERSION` file.** The tag is the only version.

## Limits worth knowing

* **Pin an exact tag.** Consumers should write `@v1.0.0`, not `@v1` or `@main`.
  A release note tells them when to re-pin.
* **`GITHUB_TOKEN` releases do not trigger another workflow.** GitHub suppresses
  recursive runs. If you need a follow-on workflow, use
  `workflow_dispatch`/`repository_dispatch` after the release, or a separate
  workflow on `release: types: [published]` that is triggered by a later event.
* **Tag protection can block the bot.** If the repository has a ruleset that
  restricts who may create tags, the `GITHUB_TOKEN` may be refused. Allow the
  GitHub Actions bot, or create tags by hand and let the action publish the
  Release.
* **The action is public.** Its scripts are fetched from the pinned tag; there is
  no vendoring and no duplicated copy.
* **`fetch-depth: 0` is required.** See above.

## Development

The logic is standard-library Python, with no network and no clock, so the rules
are unit tests:

```sh
python3 -m unittest discover -s scripts/tests -p '*_test.py' -v
python3 -m py_compile scripts/*.py
```

The repository releases itself with its own action: `.github/workflows/release.yml`
runs the working-tree copy on a pull request and on `main`, so a change to the
action is exercised before it is tagged. The first release is pinned by
`initial_version: v1.0.0`.

## License

MIT. See [LICENSE](LICENSE).
