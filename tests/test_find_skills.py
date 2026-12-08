import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tools import find_skills


def skill(name, collection="c", trigger="", tags=(), flags=(), path=None):
    return {"name": name, "collection": collection, "trigger": trigger, "tags": list(tags),
            "flags": list(flags), "path": path or f"skills/{collection}/{name}/SKILL.md"}


INDEX = {
    "tags": ["causal-inference", "statistics", "peer-review"],
    "skills": [
        skill("did-analysis", trigger="Difference-in-differences estimation with event studies.",
              tags=["causal-inference"]),
        skill("rdd-analysis", trigger="Regression discontinuity design.", tags=["causal-inference"]),
        skill("ols-regression", trigger="Run OLS regression.", tags=["statistics"]),
        skill("rebuttal", collection="a", trigger="Answer the referees.", tags=["peer-review"]),
        skill("rebuttal", collection="a", trigger="Answer the referees.", tags=["peer-review"],
              path="skills/a/codex/rebuttal/SKILL.md"),
        skill("rebuttal", collection="b", trigger="Answer the referees.", tags=["peer-review"], flags=["dup"]),
        skill("template-skill", trigger="Regression template.", flags=["template"]),
    ],
}


class SearchTests(unittest.TestCase):
    def names(self, *args, **kwargs):
        return [(h.skill["name"], h.skill["path"]) for h in find_skills.search(INDEX, *args, **kwargs)]

    def test_full_phrase_in_name_beats_a_partial_match(self) -> None:
        hits = self.names("regression discontinuity")
        self.assertEqual(hits[0][0], "rdd-analysis")  # both terms, via the trigger
        self.assertIn("ols-regression", [n for n, _ in hits])
        self.assertLess([n for n, _ in hits].index("rdd-analysis"), [n for n, _ in hits].index("ols-regression"))

    def test_stems_match_and_stopwords_are_ignored(self) -> None:
        self.assertEqual(self.names("difference in differences")[0][0], "did-analysis")
        self.assertEqual(self.names("regress")[0][0], "ols-regression")

    def test_duplicates_and_templates_hidden_unless_all(self) -> None:
        self.assertNotIn("template-skill", [n for n, _ in self.names("regression")])
        self.assertIn("template-skill", [n for n, _ in self.names("regression", include_all=True)])
        self.assertEqual(len(self.names("rebuttal")), 2)
        self.assertEqual(len(self.names("rebuttal", include_all=True)), 3)

    def test_ties_prefer_the_shallower_copy(self) -> None:
        self.assertEqual(self.names("rebuttal")[0][1], "skills/a/rebuttal/SKILL.md")

    def test_filters(self) -> None:
        self.assertEqual({n for n, _ in self.names("", tag="statistics")}, {"ols-regression"})
        self.assertEqual({n for n, _ in self.names("analysis", collection="c")}, {"did-analysis", "rdd-analysis"})

    def test_no_match_is_empty(self) -> None:
        self.assertEqual(self.names("quantum chromodynamics"), [])


class ByPathTests(unittest.TestCase):
    def test_exact_paths_in_order_including_dups_and_templates(self) -> None:
        hits, missing = find_skills.by_path(INDEX, ["skills/c/template-skill/SKILL.md",
                                                    "./skills/b/rebuttal/SKILL.md", "skills/x/SKILL.md"])
        self.assertEqual([h.skill["path"] for h in hits],
                         ["skills/c/template-skill/SKILL.md", "skills/b/rebuttal/SKILL.md"])
        self.assertEqual(missing, ["skills/x/SKILL.md"])


class InstallTests(unittest.TestCase):
    class Gate:
        def __init__(self, flagged=()):
            self.flagged_dirs = set(flagged)

        def flagged(self, skill_dir):
            return skill_dir in self.flagged_dirs

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for rel in ("skills/c/one/SKILL.md", "skills/c/two/SKILL.md", "skills/c/SKILL.md"):
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
        self.dest = self.root / "dest"

    def run_install(self, hits, gate=None, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = find_skills.install(hits, self.dest, kwargs.get("dry_run", False), kwargs.get("force", False),
                                       kwargs.get("allow_flagged", False), root=self.root, gate=gate or self.Gate())
        return code, out.getvalue()

    def hit(self, name, path):
        return find_skills.Hit(1.0, skill(name, path=path))

    def test_copies_and_refuses_overwrite(self) -> None:
        hits = [self.hit("one", "skills/c/one/SKILL.md")]
        self.assertEqual(self.run_install(hits)[0], 0)
        self.assertTrue((self.dest / "one" / "SKILL.md").exists())
        code, out = self.run_install(hits)
        self.assertEqual(code, 1)
        self.assertIn("already exists", out)
        self.assertEqual(self.run_install(hits, force=True)[0], 0)

    def test_flagged_skill_is_skipped_unless_allowed(self) -> None:
        hits = [self.hit("one", "skills/c/one/SKILL.md"), self.hit("two", "skills/c/two/SKILL.md")]
        code, out = self.run_install(hits, gate=self.Gate({"skills/c/two"}))
        self.assertEqual(code, 0)
        self.assertIn("SKIP skills/c/two", out)
        self.assertFalse((self.dest / "two").exists())
        self.assertEqual(self.run_install(hits, gate=self.Gate({"skills/c/two"}), allow_flagged=True,
                                          force=True)[0], 0)
        self.assertTrue((self.dest / "two").exists())

    def test_refuses_name_clash_and_collection_root(self) -> None:
        clash = [self.hit("one", "skills/c/one/SKILL.md"), self.hit("one", "skills/c/two/SKILL.md")]
        self.assertIn("would overwrite each other", self.run_install(clash)[1])
        root_skill = [self.hit("c", "skills/c/SKILL.md")]
        code, out = self.run_install(root_skill)
        self.assertEqual(code, 1)
        self.assertIn("root skill", out)

    def test_unsafe_names_are_refused(self) -> None:
        for name in ("", "../x", "/abs", ".hidden", "a/b"):
            code, out = self.run_install([self.hit(name, "skills/c/one/SKILL.md")], force=True)
            self.assertEqual(code, 1, name)
            self.assertIn("not a safe directory name", out)
        self.assertFalse(self.dest.exists())

    def test_force_replaces_a_symlinked_install_not_its_target(self) -> None:
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "keep.txt").write_text("keep")
        self.dest.mkdir()
        (self.dest / "one").symlink_to(elsewhere, target_is_directory=True)
        hits = [self.hit("one", "skills/c/one/SKILL.md")]
        self.assertEqual(self.run_install(hits)[0], 1)  # exists: needs --force
        self.assertEqual(self.run_install(hits, force=True)[0], 0)
        self.assertFalse((self.dest / "one").is_symlink())
        self.assertTrue((self.dest / "one" / "SKILL.md").exists())
        self.assertTrue((elsewhere / "keep.txt").exists())

    def test_dry_run_writes_nothing(self) -> None:
        code, out = self.run_install([self.hit("one", "skills/c/one/SKILL.md")], dry_run=True)
        self.assertEqual(code, 0)
        self.assertIn("would copy", out)
        self.assertFalse(self.dest.exists())


class CliTests(unittest.TestCase):
    def test_real_index_answers_a_query(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = find_skills.main(["difference", "in", "differences", "--limit", "3", "--tag", "causal-inference"])
        self.assertEqual(code, 0)
        self.assertIn("Showing 3 of", out.getvalue())

    def test_path_selects_one_skill_and_rejects_unknown_or_mixed_use(self) -> None:
        index = find_skills.load_index()
        path = next(s["path"] for s in index["skills"] if " " in s["path"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(find_skills.main(["--path", path, "--json"]), 0)
        self.assertEqual([s["path"] for s in json.loads(out.getvalue())], [path])
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(find_skills.main(["--path", "skills/none/SKILL.md"]), 1)
            with self.assertRaises(SystemExit):
                find_skills.main(["rebuttal", "--path", path])
        self.assertIn("no catalogued skill has the path", err.getvalue())

    def test_unknown_tag_is_an_error(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(find_skills.main(["x", "--tag", "nope"]), 1)
        self.assertIn("unknown tag", err.getvalue())


if __name__ == "__main__":
    unittest.main()
