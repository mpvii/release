"""Unit tests for release_lib. Standard library only, no network, no clock.

Run them the way the action's own CI does:

    python3 -m unittest discover -s scripts/tests -p '*_test.py'
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import release_lib as R  # noqa: E402


class ClassifyTest(unittest.TestCase):
    def test_types_that_move_the_version(self):
        self.assertEqual(R.classify("feat: add a job")[0], "minor")
        self.assertEqual(R.classify("feat(scope): add a job")[0], "minor")
        self.assertEqual(R.classify("fix: stop the loop")[0], "patch")
        self.assertEqual(R.classify("perf: halve the run")[0], "patch")
        self.assertEqual(R.classify("revert: undo that")[0], "patch")

    def test_types_that_do_not(self):
        for subject in ("chore: bump a dep", "docs: fix a typo", "style: spaces",
                        "refactor: rename", "test: add a case", "ci: tweak",
                        "build: pin an image"):
            self.assertEqual(R.classify(subject)[0], "none", subject)

    def test_breaking_change_is_major(self):
        self.assertEqual(R.classify("feat!: drop the old variable")[0], "major")
        self.assertEqual(R.classify("chore!: drop it")[0], "major")
        self.assertEqual(
            R.classify("fix: something", "body\n\nBREAKING CHANGE: it moved")[0],
            "major")
        self.assertEqual(
            R.classify("fix: something", "BREAKING-CHANGE: it moved")[0], "major")

    def test_unrecognised_subjects_ship_as_a_patch(self):
        # Personal repositories write both styles; neither may silently never
        # release.
        self.assertEqual(R.classify("Add the digest")[0], "patch")
        self.assertEqual(R.classify("REL-2005: clear the inherited script")[0], "patch")
        self.assertEqual(R.classify("weirdtype: hello")[0], "patch")
        self.assertEqual(R.classify("")[0], "patch")
        self.assertEqual(R.classify("no prefix here")[0], "patch")


class BumpFromCommitsTest(unittest.TestCase):
    def test_the_highest_bump_wins(self):
        bump, deciding = R.bump_from_commits([
            ("a", "fix: one", ""),
            ("b", "feat: two", ""),
            ("c", "docs: three", ""),
        ])
        self.assertEqual(bump, "minor")
        self.assertEqual([sha for sha, _, _ in deciding], ["b"])

    def test_breaking_beats_everything(self):
        bump, deciding = R.bump_from_commits([
            ("a", "feat: one", ""),
            ("b", "feat!: two", ""),
        ])
        self.assertEqual(bump, "major")
        self.assertEqual(deciding[0][0], "b")

    def test_only_chores_release_nothing(self):
        bump, deciding = R.bump_from_commits([("a", "chore: x", "")])
        self.assertEqual(bump, "none")
        self.assertEqual(deciding, [])


class TagsTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(R.parse_tag("v1.2.3"), ("v", (1, 2, 3)))
        self.assertEqual(R.parse_tag("1.2.3"), ("", (1, 2, 3)))
        self.assertEqual(R.parse_tag("release-1.2.3"), ("release-", (1, 2, 3)))
        self.assertIsNone(R.parse_tag("release-1.2"))
        self.assertIsNone(R.parse_tag("main"))
        self.assertIsNone(R.parse_tag(""))
        self.assertIsNone(R.parse_tag(None))

    def test_newest_is_numeric_not_lexicographic(self):
        self.assertEqual(R.newest_tag(["v1.9.0", "v1.10.0", "v1.2.0"]), "v1.10.0")

    def test_newest_ignores_non_versions(self):
        self.assertEqual(R.newest_tag(["nightly", "v0.2.0", "latest"]), "v0.2.0")
        self.assertIsNone(R.newest_tag(["nightly", "latest"]))
        self.assertIsNone(R.newest_tag([]))

    def test_first_release_starts_from_zero(self):
        self.assertEqual(R.next_tag(None, "patch"), "v0.0.1")
        self.assertEqual(R.next_tag(None, "minor"), "v0.1.0")
        self.assertEqual(R.next_tag(None, "major", pre_1_0=True), "v0.1.0")
        self.assertEqual(R.next_tag(None, "major", pre_1_0=False), "v1.0.0")

    def test_before_one_point_oh_breaking_moves_the_minor(self):
        self.assertEqual(R.next_tag("v0.3.4", "major", pre_1_0=True), "v0.4.0")
        self.assertEqual(R.next_tag("v1.3.4", "major", pre_1_0=True), "v2.0.0")
        self.assertEqual(R.next_tag("v0.3.4", "major", pre_1_0=False), "v1.0.0")

    def test_bumps(self):
        self.assertEqual(R.next_tag("v1.2.3", "patch"), "v1.2.4")
        self.assertEqual(R.next_tag("v1.2.3", "minor"), "v1.3.0")
        self.assertIsNone(R.next_tag("v1.2.3", "none"))

    def test_a_custom_prefix_is_kept(self):
        self.assertEqual(R.next_tag("rel-1.2.3", "minor"), "rel-1.3.0")
        self.assertEqual(R.next_tag(None, "minor", prefix="rel-"), "rel-0.1.0")


class DecideReleaseTest(unittest.TestCase):
    COMMITS = [("aaaaaaa1", "feat: a thing", ""), ("bbbbbbb2", "chore: nothing", "")]

    def test_decides_from_the_commits(self):
        decision = R.decide_release("v1.2.0", self.COMMITS)
        self.assertEqual(decision["tag"], "v1.3.0")
        self.assertEqual(decision["bump"], "minor")
        self.assertFalse(decision["overridden"])
        self.assertEqual(decision["deciding"][0][1], "feat: a thing")

    def test_nothing_releasable(self):
        decision = R.decide_release("v1.2.0", [("a", "chore: x", "")])
        self.assertIsNone(decision["tag"])
        self.assertEqual(decision["bump"], "none")

    def test_a_bump_can_be_forced(self):
        decision = R.decide_release("v1.2.0", [("a", "chore: x", "")], override="minor")
        self.assertEqual(decision["tag"], "v1.3.0")
        self.assertTrue(decision["overridden"])

    def test_an_explicit_version_wins_outright(self):
        decision = R.decide_release("v1.2.0", self.COMMITS, override="v1.4.2")
        self.assertEqual(decision["tag"], "v1.4.2")
        self.assertEqual(decision["bump"], "override")

    def test_a_nonsense_override_is_refused(self):
        with self.assertRaises(ValueError):
            R.decide_release("v1.2.0", self.COMMITS, override="banana")

    def test_the_plan_says_why(self):
        plan = R.format_plan("mpvii/fpl-assistant", "v1.2.0",
                             R.decide_release("v1.2.0", self.COMMITS), self.COMMITS)
        self.assertIn("mpvii/fpl-assistant", plan)
        self.assertIn("next tag   v1.3.0 (minor)", plan)
        self.assertIn("aaaaaaa1 feat: a thing", plan)
        self.assertIn("2 since v1.2.0", plan)

    def test_the_plan_says_when_there_is_nothing_to_release(self):
        commits = [("a", "docs: x", "")]
        plan = R.format_plan("p", "v1.0.0", R.decide_release("v1.0.0", commits), commits)
        self.assertIn("nothing to release", plan)
        self.assertIn("docs x1", plan)


class DistributionTest(unittest.TestCase):
    def test_a_template_file_is_the_strongest_evidence(self):
        self.assertEqual(R.distribution("action.yml", "", ""), R.PROFILE_CI_TEMPLATE)

    def test_a_chart_name_is_next(self):
        self.assertEqual(R.distribution("", "sentry", ""), R.PROFILE_CHART)

    def test_a_bare_tag_is_the_fallback(self):
        self.assertEqual(R.distribution("", "", ""), R.PROFILE_TAG)

    def test_an_override_wins(self):
        self.assertEqual(R.distribution("action.yml", "", "tag"), R.PROFILE_TAG)
        self.assertEqual(R.distribution("", "", " Chart "), R.PROFILE_CHART)

    def test_a_template_file_still_wins_over_a_chart_next_to_it(self):
        self.assertEqual(R.distribution("action.yml", "sentry"),
                         R.PROFILE_CI_TEMPLATE)

    def test_chart_name_is_read_from_chart_yaml(self):
        self.assertEqual(R.chart_name("apiVersion: v2\nname: sentry\n"), "sentry")
        self.assertEqual(R.chart_name('name: "homepage"\n'), "homepage")
        self.assertEqual(R.chart_name("apiVersion: v2\n"), "")
        self.assertEqual(R.chart_name(""), "")


class UpgradeHintTest(unittest.TestCase):
    def test_a_reusable_action_is_re_pinned(self):
        hint = R.upgrade_hint(R.PROFILE_CI_TEMPLATE, "v1.4.0")
        self.assertIn("uses:", hint)
        self.assertIn("v1.4.0", hint)

    def test_a_chart_moves_by_version(self):
        hint = R.upgrade_hint(R.PROFILE_CHART, "v1.4.0", "homepage")
        self.assertIn("targetRevision", hint)
        self.assertIn("homepage", hint)

    def test_a_bare_tag_has_nobody_to_tell(self):
        hint = R.upgrade_hint(R.PROFILE_TAG, "v1.4.0")
        self.assertIn("declares no consumer", hint)
        self.assertIn("tag is the record", hint)

    def test_the_heading_follows_the_profile(self):
        self.assertEqual(R.SECOND_QUESTION[R.PROFILE_CI_TEMPLATE],
                         "Do you need to upgrade?")
        self.assertEqual(R.SECOND_QUESTION[R.PROFILE_TAG],
                         "Do you need to do anything?")


class FallbackNotesTest(unittest.TestCase):
    COMMITS = [
        ("a", "feat: add the incremental switch", ""),
        ("b", "fix(scope): stop re-posting", ""),
        ("c", "docs: note the limit", ""),
        ("d", "Add the digest", ""),
        ("e", "REL-2429: housekeeping", ""),
    ]

    def notes(self, commits=None, previous="v1.2.0", profile=R.PROFILE_TAG):
        if commits is None:
            commits = self.COMMITS
        return R.fallback_notes(
            "mpvii/fpl-assistant", "v1.3.0", previous, commits,
            "https://github.com/mpvii/fpl-assistant/compare/v1.2.0...v1.3.0",
            R.upgrade_hint(profile, "v1.3.0"),
            R.SECOND_QUESTION[profile])

    def test_groups_conventional_commits(self):
        notes = self.notes()
        self.assertIn("**Features**", notes)
        self.assertIn("- add the incremental switch", notes)
        self.assertIn("**Fixes**", notes)
        self.assertIn("- stop re-posting", notes)

    def test_lists_commits_without_a_conventional_prefix(self):
        # The whole point of the GitHub adaptation: "Add the digest" is a real
        # change and must not vanish from the note.
        notes = self.notes()
        self.assertIn("**Other changes**", notes)
        self.assertIn("- Add the digest", notes)
        self.assertIn("- REL-2429: housekeeping", notes)

    def test_links_the_comparison(self):
        self.assertIn("Comparing `v1.2.0`...`v1.3.0`", self.notes())
        self.assertIn("https://github.com/mpvii/fpl-assistant/compare/", self.notes())

    def test_without_a_previous_tag(self):
        notes = self.notes(previous=None)
        self.assertNotIn("Comparing", notes)
        self.assertIn("**Features**", notes)

    def test_survives_an_empty_range(self):
        notes = self.notes(commits=[])
        self.assertIn("No changes recorded.", notes)

    def test_the_heading_follows_the_profile(self):
        self.assertIn("## Do you need to upgrade?", self.notes(profile=R.PROFILE_CI_TEMPLATE))
        self.assertIn("## Do you need to do anything?", self.notes(profile=R.PROFILE_TAG))
        self.assertNotIn("Do you need to upgrade?", self.notes(profile=R.PROFILE_TAG))

    def test_deduplicates_repeated_subjects(self):
        notes = self.notes(commits=[("a", "feat: x", ""), ("b", "feat: x", "")])
        self.assertEqual(notes.count("- x"), 1)


if __name__ == "__main__":
    unittest.main()
