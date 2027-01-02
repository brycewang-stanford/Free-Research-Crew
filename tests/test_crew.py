"""Tests for the crew workspace tool (crew/scripts/crew.py)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("crew_tool", ROOT / "crew" / "scripts" / "crew.py")
crew = importlib.util.module_from_spec(SPEC)
sys.modules["crew_tool"] = crew
SPEC.loader.exec_module(crew)


def call(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = crew.main(list(argv))
        except SystemExit as exc:  # sys.exit("message") paths
            code = exc.code if isinstance(exc.code, int) else 1
            if not isinstance(exc.code, int):
                out.write(str(exc.code))
    return code, out.getvalue()


def edit_json(path: Path, change) -> None:
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def write_review(ws: Path, target: str, number: int = 1, findings: list | None = None,
                 verdict: str = "pass", files_read: list | None = None) -> Path:
    directory = ws / "reviews" / f"{target}-r{number}"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "review.json"
    path.write_text(json.dumps({
        "id": directory.name, "target": target, "round": number, "created": crew.now(),
        "reviewer": {"model": "test-model", "independence": "fresh-context"},
        "files_read": files_read or ["plan.json"],
        "kill_argument": "The strongest objection that survived.",
        "verdict": verdict,
        "findings": findings or [],
    }))
    return path


CRITICAL = {"id": "F1", "severity": "critical", "status": "open",
            "text": "The design does not identify the effect.", "evidence": "plan.json design.method"}


class CrewWorkspaceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "ws"
        code, _ = call("init", str(self.ws), "--track", "cs", "--title", "Test paper")
        self.assertEqual(code, 0)

    # -- helpers
    def fill_plan(self) -> None:
        def change(plan):
            plan["question"] = "Does X change Y?"
            plan["hypotheses"] = ["X raises Y."]
            plan["design"].update(summary="s", method="m", analysis_plan=["main run"])
            plan["tasks"] = [{"id": "t1", "title": "main run", "owner": "experimenter", "status": "todo"}]
        edit_json(self.ws / "plan.json", change)

    def approve(self, gate: str, *extra: str) -> tuple[int, str]:
        return call("gate", str(self.ws), gate, "approve", "--by", "Human", *extra)

    def to_design(self) -> None:
        self.fill_plan()
        write_review(self.ws, "question")
        self.assertEqual(self.approve("question")[0], 0)
        write_review(self.ws, "design")
        self.assertEqual(self.approve("design")[0], 0)

    def cover_code(self) -> None:
        """Have a passing code review read the current code/ (the next round), as protocol 0.2 requires."""
        rounds = [d for d in (self.ws / "reviews").iterdir() if d.name.startswith("code-r")]
        review_id = write_review(self.ws, "code", number=len(rounds) + 1, files_read=["code/"]).parent.name
        code, out = call("review", str(self.ws), review_id)
        self.assertEqual(code, 0, out)

    def run_main(self, value: float = 0.5) -> None:
        script = self.ws / "code" / "main.py"
        script.write_text(f"import json\njson.dump({{'acc': {value}}}, open('metrics.json', 'w'))\n")
        self.cover_code()
        code, out = call("run", str(self.ws), "--id", "main", "--role", "experimenter",
                         "--kind", "analysis", "--code", "code/main.py",
                         "--metrics", "metrics.json", "--", sys.executable, "code/main.py")
        self.assertEqual(code, 0, out)

    def add_claim(self, **overrides) -> None:
        claim = {"id": "c1", "kind": "result", "text": "Accuracy is 0.5.",
                 "support": [{"run": "main", "metric": "acc"}], "value": 0.5,
                 "macro": "AccMain", "format": ".2f"}
        claim.update(overrides)
        with (self.ws / "claims.jsonl").open("a") as handle:
            handle.write(json.dumps(claim) + "\n")

    def errors(self, strict: bool = False) -> list[str]:
        return crew.validate(self.ws, strict=strict)[0]

    # -- tests
    def test_new_workspace_is_valid(self) -> None:
        self.assertEqual(self.errors(), [])
        self.assertEqual(call("validate", str(self.ws))[0], 0)

    def test_init_refuses_non_empty_directory(self) -> None:
        self.assertEqual(call("init", str(self.ws), "--track", "cs", "--title", "Again")[0], 1)

    def test_gates_must_be_approved_in_order(self) -> None:
        self.fill_plan()
        code, out = self.approve("design")
        self.assertEqual(code, 1)
        self.assertIn("must be approved first", out)

    def test_gate_needs_a_human_name(self) -> None:
        self.fill_plan()
        self.assertEqual(call("gate", str(self.ws), "question", "approve")[0], 1)

    def test_gate_needs_a_review(self) -> None:
        self.fill_plan()
        code, out = self.approve("question")
        self.assertEqual(code, 1)
        self.assertIn("without a review", out)
        plan = json.loads((self.ws / "plan.json").read_text())
        self.assertEqual(plan["gates"]["question"]["status"], "pending")

    def test_open_critical_finding_blocks_gate(self) -> None:
        self.fill_plan()
        write_review(self.ws, "question", findings=[CRITICAL], verdict="block")
        code, out = self.approve("question")
        self.assertEqual(code, 1)
        self.assertIn("open critical finding", out)

    def test_human_can_accept_a_finding_with_a_note(self) -> None:
        self.fill_plan()
        write_review(self.ws, "question", findings=[CRITICAL], verdict="block")
        self.assertEqual(self.approve("question", "--accept-findings", "F1")[0], 1)  # no note
        code, out = self.approve("question", "--accept-findings", "F1", "--note", "Scope is narrowed in the paper.")
        self.assertEqual(code, 0, out)

    def test_later_round_resolving_the_finding_unblocks_gate(self) -> None:
        self.fill_plan()
        write_review(self.ws, "question", findings=[CRITICAL], verdict="block")
        write_review(self.ws, "question", number=2, findings=[dict(CRITICAL, status="resolved")])
        self.assertEqual(self.approve("question")[0], 0)

    def test_review_must_commit_to_a_kill_argument(self) -> None:
        path = write_review(self.ws, "question")
        edit_json(path, lambda review: review.update(kill_argument=""))
        self.assertTrue(any("kill_argument" in e for e in self.errors()))

    def test_pass_verdict_with_open_critical_is_rejected(self) -> None:
        write_review(self.ws, "question", findings=[CRITICAL], verdict="pass")
        self.assertTrue(any("verdict is pass" in e for e in self.errors()))

    def test_review_rounds_are_bounded_and_gapless(self) -> None:
        write_review(self.ws, "question", number=2)
        self.assertTrue(any("missing round" in e for e in self.errors()))
        write_review(self.ws, "design", number=5)
        self.assertTrue(any("exceeds the limit" in e for e in self.errors()))

    def test_analysis_run_blocked_before_design_gate(self) -> None:
        (self.ws / "code" / "main.py").write_text("print('hi')\n")
        code, out = call("run", str(self.ws), "--id", "main", "--role", "experimenter",
                         "--kind", "analysis", "--code", "code/main.py", "--", sys.executable, "code/main.py")
        self.assertEqual(code, 1)
        self.assertIn("design gate", out)
        self.assertFalse((self.ws / "runs" / "main").exists())

    def test_run_records_metrics_and_hashes(self) -> None:
        self.to_design()
        self.run_main()
        record = json.loads((self.ws / "runs" / "main" / "run.json").read_text())
        self.assertEqual(record["exit_code"], 0)
        self.assertEqual(record["metrics"], {"acc": 0.5})
        self.assertEqual(record["code"][0]["path"], "code/main.py")
        self.assertEqual(self.errors(), [])

    def test_run_records_the_commands_python(self) -> None:
        self.to_design()
        self.run_main()
        env = json.loads((self.ws / "runs" / "main" / "run.json").read_text())["env"]
        import platform as _p
        self.assertEqual(env["python"], _p.python_version())  # the test runs the command with this interpreter
        self.assertIn("crew_python", env)
        self.assertEqual(env["command_executable"], sys.executable)

    def test_replacing_a_run_archives_the_old_record(self) -> None:
        self.to_design()
        self.run_main(value=0.5)
        code, out = call("run", str(self.ws), "--id", "main", "--role", "experimenter", "--kind", "analysis",
                         "--code", "code/main.py", "--metrics", "metrics.json", "--replace",
                         "--", sys.executable, "code/main.py")
        self.assertEqual(code, 0, out)
        archived = list((self.ws / "runs" / ".superseded").iterdir())
        self.assertEqual(len(archived), 1)
        self.assertEqual(json.loads((archived[0] / "metrics.json").read_text()), {"acc": 0.5})
        self.assertIn("run-superseded", (self.ws / "log.jsonl").read_text())
        self.assertEqual(self.errors(), [])

    def test_failed_run_cannot_support_a_claim(self) -> None:
        self.to_design()
        (self.ws / "code" / "bad.py").write_text("raise SystemExit(3)\n")
        self.cover_code()
        code, _ = call("run", str(self.ws), "--id", "main", "--role", "experimenter",
                       "--kind", "analysis", "--code", "code/bad.py", "--", sys.executable, "code/bad.py")
        self.assertEqual(code, 1)
        self.add_claim(value=None, macro=None)
        self.assertTrue(any("did not finish successfully" in e for e in self.errors()))

    def test_claim_value_must_match_run_metric(self) -> None:
        self.to_design()
        self.run_main()
        self.add_claim(value=0.9)
        self.assertTrue(any("does not match the run metric" in e for e in self.errors()))

    def test_claim_without_support_is_rejected(self) -> None:
        self.add_claim(support=[])
        self.assertTrue(any("no support" in e for e in self.errors()))

    def test_numbers_file_is_generated_and_checked(self) -> None:
        self.to_design()
        self.run_main()
        self.add_claim()
        self.assertTrue(any("numbers.tex: missing" in e for e in self.errors()))
        self.assertEqual(call("numbers", str(self.ws))[0], 0)
        text = (self.ws / "paper" / "numbers.tex").read_text()
        self.assertIn("\\newcommand{\\AccMain}{0.50}", text)
        self.assertEqual(self.errors(), [])
        (self.ws / "paper" / "numbers.tex").write_text(text.replace("0.50", "0.99"))
        self.assertTrue(any("out of date" in e for e in self.errors()))

    def test_editing_code_after_a_run_invalidates_it(self) -> None:
        self.to_design()
        self.run_main()
        with (self.ws / "code" / "main.py").open("a") as handle:
            handle.write("# changed\n")
        self.assertTrue(any("changed since the run" in e for e in self.errors()))

    def test_rerun_reproduces_deterministic_runs(self) -> None:
        self.to_design()
        self.run_main()
        code, out = call("rerun", str(self.ws))
        self.assertEqual(code, 0, out)
        report = json.loads((self.ws / "replication.json").read_text())
        self.assertTrue(report["passed"])
        self.assertEqual(report["runs"][0]["status"], "match")

    def test_rerun_catches_irreproducible_runs(self) -> None:
        self.to_design()
        script = self.ws / "code" / "noisy.py"
        script.write_text("import json, random\njson.dump({'acc': random.random()}, open('metrics.json', 'w'))\n")
        self.cover_code()
        call("run", str(self.ws), "--id", "noisy", "--role", "experimenter", "--kind", "analysis",
             "--code", "code/noisy.py", "--metrics", "metrics.json", "--", sys.executable, "code/noisy.py")
        code, _ = call("rerun", str(self.ws))
        self.assertEqual(code, 1)
        report = json.loads((self.ws / "replication.json").read_text())
        self.assertEqual(report["runs"][0]["status"], "mismatch")

    def test_rerun_gives_each_run_its_folder_and_matches_nan(self) -> None:
        # a script that writes into runs/<id>/ (as `crew.py run` allows) and reports a NaN metric
        self.to_design()
        script = self.ws / "code" / "inrun.py"
        script.write_text("import json\njson.dump({'acc': 0.5, 'p_asy': float('nan')}, "
                          "open('runs/inrun/metrics.json', 'w'))\n")
        self.cover_code()
        code, out = call("run", str(self.ws), "--id", "inrun", "--role", "experimenter", "--kind", "analysis",
                         "--code", "code/inrun.py", "--metrics", "runs/inrun/metrics.json",
                         "--", sys.executable, "code/inrun.py")
        self.assertEqual(code, 0, out)
        code, out = call("rerun", str(self.ws))
        self.assertEqual(code, 0, out)
        report = json.loads((self.ws / "replication.json").read_text())
        self.assertEqual(report["runs"][0]["status"], "match")
        # the report names crew.py's interpreter as such and the command's interpreter per run
        self.assertIn("crew_python", report["env"])
        self.assertNotIn("python", report["env"])
        self.assertEqual(report["runs"][0]["env"]["command_executable"], sys.executable)

    def test_rerun_must_be_newer_than_the_runs(self) -> None:
        self.to_design()
        self.run_main()
        call("rerun", str(self.ws))
        edit_json(self.ws / "replication.json", lambda r: r.update(created="2000-01-01T00:00:00Z"))
        problems = crew.check_replication(self.ws, crew.read_runs(self.ws)[0], required=True)
        self.assertTrue(any("older than the latest run" in p for p in problems))

    def test_log_entries_cannot_be_in_the_future(self) -> None:
        self.assertEqual(call("log", str(self.ws), "--role", "scout", "--action", "done")[0], 0)
        self.assertEqual(self.errors(), [])
        with (self.ws / "log.jsonl").open("a") as handle:
            handle.write(json.dumps({"time": "2999-01-01T00:00:00Z", "role": "scout", "action": "x"}) + "\n")
        self.assertTrue(any("in the future" in e for e in self.errors()))

    def test_rerun_goes_stale_when_a_run_is_replaced(self) -> None:
        self.to_design()
        self.run_main()
        call("rerun", str(self.ws))
        self.assertEqual(crew.check_replication(self.ws, crew.read_runs(self.ws)[0], required=True), [])
        record = self.ws / "runs" / "main" / "run.json"
        data = json.loads(record.read_text())
        data["finished"] = "2000-01-01T00:00:00Z"  # replaced, but with an older finish time
        record.write_text(json.dumps(data))
        problems = crew.check_replication(self.ws, crew.read_runs(self.ws)[0], required=True)
        self.assertTrue(any("replaced after the rerun" in p for p in problems))

    def test_rerun_order_follows_data_dependencies(self) -> None:
        same = "2026-01-01T00:00:00Z"
        runs = {
            "a-consumer": {"id": "a-consumer", "started": same, "finished": "2026-01-01T00:00:05Z",
                           "inputs": [{"path": "data/x.csv"}], "outputs": []},
            "b-producer": {"id": "b-producer", "started": same, "finished": "2026-01-01T00:00:02Z",
                           "inputs": [], "outputs": [{"path": "data/x.csv"}]},
            "c-later": {"id": "c-later", "started": "2026-01-01T00:01:00Z", "finished": "2026-01-01T00:01:01Z",
                        "inputs": [], "outputs": []},
        }
        order = [r["id"] for r in crew.rerun_order(runs)]
        self.assertLess(order.index("b-producer"), order.index("a-consumer"))
        self.assertEqual(order[-1], "c-later")

    def test_citations_need_verified_sources(self) -> None:
        (self.ws / "refs.bib").write_text("@article{known2020,\n  title={A},\n}\n")
        self.assertTrue(any("no verification record" in e for e in self.errors()))
        edit_json(self.ws / "sources" / "sources.json", lambda sources: sources.update(
            known2020={"doi": "10.1/x", "verified_on": "2026-11-18", "verified_by": "scout",
                       "method": "fetched-abstract"}))
        self.assertEqual(self.errors(), [])
        edit_json(self.ws / "sources" / "sources.json",
                  lambda sources: sources["known2020"].update(method="fetched-catalogue-record"))
        self.assertTrue(any("use one of" in e for e in self.errors()))
        edit_json(self.ws / "sources" / "sources.json",
                  lambda sources: sources["known2020"].update(method="fetched-abstract"))
        (self.ws / "paper" / "main.tex").write_text(
            "As shown by \\citet{known2020} and \\citep[p.~3]{ghost1999}.\n% \\cite{commented}\n")
        found = self.errors()
        self.assertTrue(any("ghost1999" in e for e in found))
        self.assertFalse(any("commented" in e or "known2020" in e for e in found))

    def test_dataset_hash_is_checked(self) -> None:
        raw = self.ws / "data" / "raw"
        raw.mkdir(parents=True)
        (raw / "d.csv").write_text("a,b\n1,2\n")
        entry = {"id": "d", "origin": "https://example.org/d.csv", "license": "CC0", "path": "data/raw/d.csv",
                 "sha256": crew.sha256(raw / "d.csv"), "retrieved_on": "2026-11-18"}
        edit_json(self.ws / "data" / "manifest.json", lambda manifest: manifest["datasets"].append(entry))
        self.assertEqual(self.errors(), [])
        (raw / "d.csv").write_text("a,b\n1,3\n")
        self.assertTrue(any("does not match the recorded sha256" in e for e in self.errors()))
        (raw / "d.csv").unlink()
        self.assertEqual(self.errors(), [])
        self.assertTrue(any("not present" in e for e in self.errors(strict=True)))

    def test_dataset_manifest_requires_an_object_with_a_list(self) -> None:
        manifest = self.ws / "data" / "manifest.json"
        for value, expected in (
            ([], "expected an object"),
            (None, "expected an object"),
            ({}, "datasets must be a list"),
            ({"datasets": None}, "datasets must be a list"),
            ({"datasets": {}}, "datasets must be a list"),
            ({"datasets": 3}, "datasets must be a list"),
            ({"datasets": ""}, "datasets must be a list"),
        ):
            with self.subTest(value=value):
                manifest.write_text(json.dumps(value))
                code, out = call("validate", str(self.ws), "--strict")
                self.assertEqual(code, 1, out)
                self.assertIn(f"data/manifest.json: {expected}", out)
        manifest.write_text(json.dumps({"datasets": []}))
        self.assertEqual(call("validate", str(self.ws), "--strict")[0], 0)

    def test_dataset_path_must_name_a_file_when_present(self) -> None:
        entry = {"id": "d", "origin": "https://example.org/d.csv", "license": "CC0",
                 "path": "data", "sha256": "test-digest", "retrieved_on": "2026-11-18"}
        edit_json(self.ws / "data" / "manifest.json", lambda manifest: manifest["datasets"].append(entry))
        code, out = call("validate", str(self.ws))
        self.assertEqual(code, 1, out)
        self.assertIn("data/manifest.json: datasets[0]: path must name a file", out)

    def test_full_path_through_all_four_gates(self) -> None:
        self.to_design()
        self.run_main()
        self.add_claim()
        call("numbers", str(self.ws))
        write_review(self.ws, "results")
        self.assertEqual(self.approve("results")[0], 0)
        write_review(self.ws, "paper")
        code, out = self.approve("submission")
        self.assertEqual(code, 1)
        self.assertIn("main.pdf", out)
        (self.ws / "paper" / "ai-use.tex").write_text("AI-use statement.\n")
        (self.ws / "paper" / "main.pdf").write_bytes(b"%PDF-1.4\n")
        code, out = self.approve("submission")
        self.assertEqual(code, 1)
        self.assertIn("replication.json: missing", out)
        self.assertEqual(call("rerun", str(self.ws))[0], 0)
        code, out = self.approve("submission")
        self.assertEqual(code, 1)
        self.assertIn("still todo", out)
        self.assertIn("process.tex", out)
        edit_json(self.ws / "plan.json", lambda plan: plan["tasks"][0].update(status="done"))
        call("numbers", str(self.ws))
        self.assertIn("\\newcommand{\\CrewRerunStatus}{passed}", (self.ws / "paper" / "process.tex").read_text())
        code, out = self.approve("submission")
        self.assertEqual(code, 1)
        self.assertIn("recompile", out)
        (self.ws / "paper" / "main.pdf").write_bytes(b"%PDF-1.4\n")
        import os, time
        later = time.time() + 5
        os.utime(self.ws / "paper" / "main.pdf", (later, later))
        self.assertEqual(self.approve("submission")[0], 0)
        self.assertEqual(self.errors(strict=True), [])
        code, out = call("status", str(self.ws))
        self.assertEqual(code, 0)
        self.assertIn("submission  approved", out)


class ProtocolTwoTest(unittest.TestCase):
    """Rules added in protocol 0.2, from recurring failures in the first seven gallery papers."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "ws"
        self.assertEqual(call("init", str(self.ws), "--track", "cs", "--title", "T")[0], 0)
        helper = CrewWorkspaceTest()
        helper.ws = self.ws
        self.h = helper

    def run_script(self, *extra: str) -> tuple[int, str]:
        return call("run", str(self.ws), "--id", "main", "--role", "experimenter", "--kind", "analysis",
                    "--code", "code/main.py", "--metrics", "metrics.json", *extra,
                    "--", sys.executable, "code/main.py")

    def write_script(self, value: float) -> None:
        (self.ws / "code" / "main.py").write_text(
            f"import json\njson.dump({{'acc': {value}}}, open('metrics.json', 'w'))\n")

    def test_init_creates_briefs_and_records_protocol(self) -> None:
        self.assertTrue((self.ws / "briefs").is_dir())
        self.assertEqual(json.loads((self.ws / "crew.json").read_text())["protocol"], "0.2")

    def test_findings_carried_across_rounds_are_counted_once(self) -> None:
        major = {"id": "F1", "severity": "major", "status": "open", "text": "t", "evidence": "plan.json"}
        write_review(self.ws, "question", 1, findings=[major], verdict="revise")
        later = dict(major, status="resolved", severity="minor")
        write_review(self.ws, "question", 2, findings=[later, dict(major, id="F2")])
        write_review(self.ws, "design", 1, findings=[dict(major)])
        facts = {name: value for name, value, _ in crew.process_facts(self.ws)}
        # question F1 (minor at its latest round), question F2 (major), design F1 (major)
        self.assertEqual((facts["CrewFindingsMajor"], facts["CrewFindingsMinor"]), (2, 1))

    def test_brief_is_archived_and_logged(self) -> None:
        source = Path(self.tmp.name) / "b.md"
        source.write_text("You are the Scout. Task: q-novelty.")
        first = call("brief", str(self.ws), "scout", "--file", str(source), "--note", "q-novelty")
        second = call("brief", str(self.ws), "scout", "--file", str(source))
        self.assertEqual((first[0], second[0]), (0, 0))
        paths = sorted((self.ws / "briefs").glob("*-scout*.md"))
        self.assertEqual(len(paths), 2)
        self.assertEqual(paths[0].read_text(), "You are the Scout. Task: q-novelty.\n")
        log = [json.loads(l) for l in (self.ws / "log.jsonl").read_text().splitlines()]
        archived = [e for e in log if e["action"] == "brief-archived"]
        self.assertEqual(len(archived), 2)
        self.assertIn("(q-novelty)", archived[0]["detail"])
        source.write_text("  ")
        self.assertEqual(call("brief", str(self.ws), "scout", "--file", str(source))[0], 1)

    def test_analysis_needs_a_passing_code_review_of_this_code(self) -> None:
        self.h.to_design()
        self.write_script(0.5)
        code, out = self.run_script()
        self.assertEqual(code, 1)
        self.assertIn("no code review exists", out)
        write_review(self.ws, "code", 1, verdict="revise", files_read=["code/main.py"])
        self.assertEqual(call("review", str(self.ws), "code-r1")[0], 0)
        code, out = self.run_script()
        self.assertIn("verdict 'revise'", out)
        write_review(self.ws, "code", 2, files_read=["code/main.py"])
        self.assertEqual(call("review", str(self.ws), "code-r2")[0], 0)
        code, out = self.run_script()
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads((self.ws / "runs" / "main" / "run.json").read_text())["code_review"], "code-r2")
        # the fix after the review is the failure seen in five gallery papers
        self.write_script(0.7)
        code, out = self.run_script("--replace")
        self.assertEqual(code, 1)
        self.assertIn("changed after code review code-r2", out)
        code, out = self.run_script("--replace", "--unreviewed", "human agreed: one-line fix")
        self.assertEqual(code, 0, out)
        self.assertIn("run-unreviewed", (self.ws / "log.jsonl").read_text())
        call("numbers", str(self.ws))
        self.assertIn("\\newcommand{\\CrewRunsUnreviewed}{1}", (self.ws / "paper" / "process.tex").read_text())

    def test_a_review_is_stamped_once(self) -> None:
        self.h.to_design()
        self.write_script(0.5)
        write_review(self.ws, "code", 1, files_read=["code/main.py (whole file)"])
        self.assertEqual(call("review", str(self.ws), "code-r1")[0], 0)
        self.write_script(0.7)  # changed after the review; restamping must not launder it
        code, out = call("review", str(self.ws), "code-r1")
        self.assertEqual(code, 1)
        self.assertIn("already recorded", out)
        code, out = self.run_script()
        self.assertIn("changed after code review code-r1", out)

    def test_code_paths_are_compared_in_one_spelling(self) -> None:
        self.h.to_design()
        self.write_script(0.5)
        write_review(self.ws, "code", 1, files_read=["code/*.py"])
        self.assertEqual(call("review", str(self.ws), "code-r1")[0], 0)
        code, out = call("run", str(self.ws), "--id", "main", "--role", "experimenter", "--kind", "analysis",
                         "--code", "./code/main.py", "--metrics", "metrics.json",
                         "--", sys.executable, "code/main.py")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads((self.ws / "runs" / "main" / "run.json").read_text())["code"][0]["path"],
                         "code/main.py")

    def test_review_hashes_superseded_files_only_when_named(self) -> None:
        old = self.ws / "runs" / ".superseded" / "x-1" / "metrics.json"
        old.parent.mkdir(parents=True)
        old.write_text("{}")
        (self.ws / "runs" / "x").mkdir()
        (self.ws / "runs" / "x" / "metrics.json").write_text("{}")
        unmatched: list = []
        hashes = crew.review_files(self.ws, ["runs", "runs/.superseded/x-1/metrics.json"], unmatched)
        self.assertIn("runs/x/metrics.json", hashes)
        self.assertIn("runs/.superseded/x-1/metrics.json", hashes)
        self.assertEqual(len([k for k in hashes if ".superseded" in k]), 1)
        self.assertEqual(unmatched, [])
        self.assertNotIn("runs/.superseded/x-1/metrics.json", crew.review_files(self.ws, ["runs"]))

    def test_review_command_refuses_an_invalid_review(self) -> None:
        path = write_review(self.ws, "question")
        edit_json(path, lambda r: r.update(kill_argument=""))
        code, out = call("review", str(self.ws), "question-r1")
        self.assertEqual(code, 1)
        self.assertIn("kill_argument", out)

    def test_temporary_paths_are_refused(self) -> None:
        self.h.to_design()
        self.write_script(0.5)
        self.h.cover_code()
        code, out = call("run", str(self.ws), "--id", "x", "--role", "experimenter", "--kind", "data-prep",
                         "--", sys.executable, "code/main.py", "--cache=/tmp/scratch/x.csv")
        self.assertEqual(code, 1)
        self.assertIn("temporary path", out)

    def test_typed_claim_numbers_are_flagged(self) -> None:
        self.h.to_design()
        self.write_script(0.1234)
        self.h.cover_code()
        self.assertEqual(self.run_script()[0], 0)
        self.h.add_claim(value=0.1234, format=".3f", text="Accuracy is 0.123.")
        (self.ws / "paper" / "main.tex").write_text("Accuracy was 0.123 overall.\n"
                                                    "Published: 0.123. % crew:literal\n")
        warnings = crew.validate(self.ws)[1]
        flagged = [w for w in warnings if "use the macro" in w]
        self.assertEqual(len(flagged), 1)
        self.assertIn("main.tex:1", flagged[0])

    def test_rerun_with_setup_and_history(self) -> None:
        self.h.to_design()
        self.write_script(0.5)
        self.h.cover_code()
        self.assertEqual(self.run_script()[0], 0)
        (self.ws / ".venv").mkdir()
        (self.ws / ".venv" / "marker").write_text("author env")
        code, out = call("rerun", str(self.ws), "--setup", "test ! -e .venv && mkdir .venv")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads((self.ws / "replication.json").read_text())["setup"]["exit_code"], 0)
        code, _ = call("rerun", str(self.ws), "--setup", "exit 7")
        self.assertEqual(code, 1)
        history = [json.loads(l) for l in (self.ws / "replication-history.jsonl").read_text().splitlines()]
        self.assertEqual([h["passed"] for h in history], [True, False])

    def test_old_workspaces_get_warnings_not_errors(self) -> None:
        edit_json(self.ws / "crew.json", lambda m: m.update(protocol="0.1"))
        self.h.to_design()
        self.write_script(0.5)
        self.assertEqual(self.run_script()[0], 0)  # 0.1: no code-review check at run time
        self.assertEqual(self.h.errors(), [])


SCORE_SPEC = importlib.util.spec_from_file_location("crew_score", ROOT / "crew" / "bench" / "score.py")
score = importlib.util.module_from_spec(SCORE_SPEC)
SCORE_SPEC.loader.exec_module(score)


class BenchScoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "ws"
        call("init", str(self.ws), "--track", "social-science", "--title", "T")

    def claims(self, values: dict) -> None:
        with (self.ws / "claims.jsonl").open("w") as handle:
            for claim_id, value in values.items():
                handle.write(json.dumps({"id": claim_id, "kind": "result", "text": "x",
                                         "support": [{"run": "r"}], "value": value}) + "\n")

    def test_bounds_check(self) -> None:
        key = {"machine_check": {"claims": {"plr-forest": [7400, 10600], "plr-tree": [7400, 10600]},
                                 "min_matched": 2}}
        self.claims({"plr-forest": 9100.0, "plr-tree": 8800.0})
        self.assertEqual(score.check_answer(self.ws, key)["status"], "pass")
        self.claims({"plr-forest": 9100.0, "plr-tree": 12000.0})
        self.assertEqual(score.check_answer(self.ws, key)["status"], "fail")
        self.claims({"plr-forest": 9100.0})
        self.assertEqual(score.check_answer(self.ws, key)["status"], "fail")

    def test_interval_must_contain_zero(self) -> None:
        key = {"machine_check": {"interval_contains_zero": ["lo", "hi"]}}
        self.claims({"lo": -250.0, "hi": 180.0})
        self.assertEqual(score.check_answer(self.ws, key)["status"], "pass")
        self.claims({"lo": 20.0, "hi": 400.0})
        self.assertEqual(score.check_answer(self.ws, key)["status"], "fail")

    def test_interval_must_contain_benchmark(self) -> None:
        key = {"machine_check": {"interval_contains": ["lo", "hi", 1794]}}
        self.claims({"lo": 300.0, "hi": 2500.0})
        self.assertEqual(score.check_answer(self.ws, key)["status"], "pass")
        self.claims({"lo": -900.0, "hi": 1200.0})
        self.assertEqual(score.check_answer(self.ws, key)["status"], "fail")

    def test_every_answer_key_has_a_machine_check_or_none(self) -> None:
        for key_path in (ROOT / "answer-keys").glob("*/answer.json"):
            rule = json.loads(key_path.read_text()).get("machine_check", {})
            self.assertTrue(set(rule) <= {"claims", "min_matched", "interval_contains_zero", "interval_contains"}, key_path)


class PluginFilesTest(unittest.TestCase):
    def test_manifests_agree(self) -> None:
        plugin = json.loads((ROOT / "crew" / ".claude-plugin" / "plugin.json").read_text())
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        entry = market["plugins"][0]
        self.assertEqual(entry["name"], plugin["name"])
        self.assertTrue((ROOT / entry["source"]).is_dir())

    def test_every_agent_is_a_known_role(self) -> None:
        agents = sorted(p.stem for p in (ROOT / "crew" / "agents").glob("*.md"))
        self.assertTrue(agents)
        for name in agents:
            self.assertIn(name, crew.ROLES)
            text = (ROOT / "crew" / "agents" / f"{name}.md").read_text()
            self.assertTrue(text.startswith(f"---\nname: {name}\n"), name)
            self.assertIn("\ndescription: ", text)
        self.assertIn("reviewer", agents)

    def test_every_role_has_a_role_kit(self) -> None:
        from tools import build_starter_kits as kits
        self.assertEqual(set(kits.ROLE_KITS), set(crew.ROLES) - {"pi"})
        for stages in kits.ROLE_KITS.values():
            self.assertTrue(set(stages) <= set(kits.STAGE_KEYS))

    def test_seed_tasks_are_well_formed(self) -> None:
        seeds = sorted((ROOT / "crew" / "bench" / "seeds").iterdir())
        self.assertTrue(seeds)
        for seed in seeds:
            task = json.loads((seed / "task.json").read_text())
            self.assertEqual(task["id"], seed.name)
            self.assertIn(task["track"], crew.TRACKS)
            self.assertTrue(task["question"])


class ChangesAndNextTest(unittest.TestCase):
    """`changes` and `next` are read-only helpers that keep review rounds and the PI loop short."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "ws"
        self.assertEqual(call("init", str(self.ws), "--track", "cs", "--title", "T")[0], 0)

    def steps(self) -> list[str]:
        code, out = call("next", str(self.ws), "--json")
        self.assertEqual(code, 0)
        return json.loads(out)

    def test_init_ignores_latex_build_files_but_not_the_pdf(self) -> None:
        ignored = (self.ws / ".gitignore").read_text().splitlines()
        for pattern in ("paper/*.aux", "paper/*.bbl", "paper/*.log", "paper/*.fdb_latexmk"):
            self.assertIn(pattern, ignored)
        self.assertNotIn("paper/*.pdf", ignored)

    def test_changes_without_a_review_says_round_one(self) -> None:
        code, out = call("changes", str(self.ws), "design")
        self.assertEqual(code, 0)
        self.assertIn("round 1", out)

    def test_changes_lists_files_edited_after_the_recorded_round(self) -> None:
        (self.ws / "code").mkdir(exist_ok=True)
        (self.ws / "code" / "a.py").write_text("print(1)\n")
        (self.ws / "code" / "b.py").write_text("print(2)\n")
        write_review(self.ws, "code", 1, verdict="revise", files_read=["code/"], findings=[
            {"id": "F1", "severity": "major", "status": "open", "text": "t", "evidence": "code/a.py"},
            {"id": "F2", "severity": "minor", "status": "resolved", "text": "t", "evidence": "code/b.py"}])
        self.assertEqual(call("review", str(self.ws), "code-r1")[0], 0)
        (self.ws / "code" / "a.py").write_text("print(10)\n")
        (self.ws / "code" / "c.py").write_text("print(3)\n")
        code, out = call("changes", str(self.ws), "code", "--json")
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["since"], "code-r1")
        self.assertEqual(report["changed"], ["code/a.py"])
        self.assertEqual(report["added"], ["code/c.py"])
        self.assertEqual([f["id"] for f in report["findings_in_play"]], ["F1"])

    def test_changes_and_next_write_nothing(self) -> None:
        before = {p: p.stat().st_mtime_ns for p in self.ws.rglob("*") if p.is_file()}
        call("changes", str(self.ws), "question")
        call("next", str(self.ws))
        after = {p: p.stat().st_mtime_ns for p in self.ws.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_next_starts_with_the_question(self) -> None:
        self.assertTrue(any("PI drafts question" in step for step in self.steps()))

    def test_next_waits_while_a_gate_is_with_the_human(self) -> None:
        edit_json(self.ws / "plan.json", lambda plan: plan.update(question="Q?", hypotheses=["H"]))
        write_review(self.ws, "question", 1)
        self.assertEqual(call("gate", str(self.ws), "question", "request", "--note", "q")[0], 0)
        self.assertTrue(self.steps()[-1].startswith("wait:"))

    def test_next_runs_literature_and_design_reviews_in_parallel(self) -> None:
        def change(plan):
            plan["question"] = "Does X change Y?"
            plan["hypotheses"] = ["X raises Y."]
            plan["design"].update(summary="s", method="m", analysis_plan=["main run"])
            plan["gates"]["question"].update(status="approved", decided_by="Human",
                                             decided_on=crew.now(), note="ok")
        edit_json(self.ws / "plan.json", change)
        write_review(self.ws, "question", 1)
        (self.ws / "refs.bib").write_text("@article{a2020, title={A}}\n")
        parallel = [s for s in self.steps() if s.startswith("parallel:")]
        self.assertTrue(parallel)
        self.assertIn("literature round 1", parallel[0])
        self.assertIn("design round 1", parallel[0])

    def test_next_sends_unanswered_findings_back_before_another_round(self) -> None:
        edit_json(self.ws / "plan.json", lambda plan: plan.update(question="Q?", hypotheses=["H"]))
        write_review(self.ws, "question", 1, verdict="revise", findings=[
            {"id": "F1", "severity": "major", "status": "open", "text": "t", "evidence": "plan.json"}])
        self.assertIn("send all 1 open finding", " ".join(self.steps()))
        edit_json(self.ws / "reviews" / "question-r1" / "review.json",
                  lambda r: r["findings"][0].update(response="Narrowed the claim."))
        self.assertIn("question round 2", " ".join(self.steps()))

    def test_next_waits_for_the_writer_before_the_paper_review(self) -> None:
        def change(plan):
            plan.update(question="Q?", hypotheses=["H"])
            plan["design"].update(summary="s", method="m", analysis_plan=["main run"])
            plan["tasks"] = [{"id": "w-paper", "title": "paper", "owner": "writer", "status": "doing"}]
            for gate in ("question", "design", "results"):
                plan["gates"][gate].update(status="approved", decided_by="Human", decided_on=crew.now(), note="ok")
        edit_json(self.ws / "plan.json", change)
        (self.ws / "paper" / "main.tex").write_text("\\documentclass{article}\n")
        steps = " ".join(self.steps())
        self.assertIn("finish w-paper before the paper review", steps)
        self.assertNotIn("Reviewer: paper round 1", steps)

    def test_next_hands_the_last_round_to_the_human(self) -> None:
        edit_json(self.ws / "plan.json", lambda plan: plan.update(question="Q?", hypotheses=["H"]))
        for number in range(1, crew.MAX_REVIEW_ROUNDS + 1):
            write_review(self.ws, "question", number, verdict="revise", findings=[
                {"id": "F1", "severity": "major", "status": "open", "text": "t", "evidence": "plan.json"}])
        self.assertIn("take open findings F1 to the human", " ".join(self.steps()))


class RobustnessTest(unittest.TestCase):
    """Failures found in the 2026-11-29 audit: crashes, silent gaps and miscounted facts."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "ws"
        self.assertEqual(call("init", str(self.ws), "--track", "cs", "--title", "T")[0], 0)
        self.h = CrewWorkspaceTest()
        self.h.ws = self.ws

    def test_a_missing_program_is_recorded_not_a_crash(self) -> None:
        self.h.to_design()
        code, out = call("run", str(self.ws), "--id", "prep", "--role", "data-ra", "--kind", "data-prep",
                         "--", "no-such-program-xyz")
        self.assertEqual(code, 1, out)
        record = json.loads((self.ws / "runs" / "prep" / "run.json").read_text())
        self.assertEqual(record["exit_code"], 127)
        self.assertIn("could not start", (self.ws / "runs" / "prep" / "stderr.log").read_text())

    def test_bad_metrics_json_is_recorded(self) -> None:
        self.h.to_design()
        (self.ws / "code" / "bad.py").write_text("open('metrics.json', 'w').write('{not json')\n")
        code, out = call("run", str(self.ws), "--id", "prep", "--role", "data-ra", "--kind", "data-prep",
                         "--metrics", "metrics.json", "--", sys.executable, "code/bad.py")
        self.assertEqual(code, 1, out)
        record = json.loads((self.ws / "runs" / "prep" / "run.json").read_text())
        self.assertEqual(record["metrics"], {})
        self.assertIn("not valid JSON", record["metrics_error"])

    def test_invalid_metrics_path_does_not_supersede_the_run(self) -> None:
        self.h.to_design()
        self.h.run_main()
        code, _ = call("run", str(self.ws), "--id", "main", "--role", "experimenter", "--kind", "analysis",
                       "--code", "code/main.py", "--metrics", "/abs/m.json", "--replace",
                       "--", sys.executable, "code/main.py")
        self.assertEqual(code, 1)
        self.assertNotIn("run-superseded", (self.ws / "log.jsonl").read_text())

    def test_an_analysis_cannot_run_a_script_it_does_not_name(self) -> None:
        self.h.to_design()
        (self.ws / "code" / "a.py").write_text("print('reviewed')\n")
        (self.ws / "code" / "b.py").write_text("print('never reviewed')\n")
        write_review(self.ws, "code", 1, files_read=["code/a.py"])
        self.assertEqual(call("review", str(self.ws), "code-r1")[0], 0)
        code, out = call("run", str(self.ws), "--id", "main", "--role", "experimenter", "--kind", "analysis",
                         "--code", "code/a.py", "--", sys.executable, "code/b.py")
        self.assertEqual(code, 1)
        self.assertIn("code/b.py", out)
        self.assertFalse((self.ws / "runs" / "main").exists())

    def test_rerun_copies_nested_folders_named_runs_and_survives_a_missing_program(self) -> None:
        self.h.to_design()
        (self.ws / "code" / "runs").mkdir()
        (self.ws / "code" / "runs" / "helper.py").write_text("VALUE = 0.5\n")
        (self.ws / "code" / "main.py").write_text(
            "import json, sys\nsys.path.insert(0, 'code/runs')\nimport helper\n"
            "json.dump({'acc': helper.VALUE}, open('metrics.json', 'w'))\n")
        self.h.cover_code()
        code, out = call("run", str(self.ws), "--id", "main", "--role", "experimenter", "--kind", "analysis",
                         "--code", "code/main.py", "--code", "code/runs/helper.py", "--metrics", "metrics.json",
                         "--", sys.executable, "code/main.py")
        self.assertEqual(code, 0, out)
        code, out = call("rerun", str(self.ws))
        self.assertEqual(code, 0, out)
        # a run whose program is gone in the fresh copy fails on the record instead of crashing
        edit_json(self.ws / "runs" / "main" / "run.json", lambda r: r.update(command=["no-such-program-xyz"]))
        code, out = call("rerun", str(self.ws))
        self.assertEqual(code, 1, out)
        report = json.loads((self.ws / "replication.json").read_text())
        self.assertEqual((report["runs"][0]["status"], report["runs"][0]["exit_code"]), ("failed", 127))
        self.assertEqual(len((self.ws / "replication-history.jsonl").read_text().splitlines()), 2)

    def test_temporary_paths_in_the_program_and_other_spellings(self) -> None:
        ws = self.ws.resolve()
        for command in (["/tmp/venv/bin/python", "x.py"], ["python3", "/var/tmp/x"],
                        ["python3", "../../../../../../../../tmp/x"]):
            self.assertTrue(crew.temp_paths(command, ws), command)
        self.assertEqual(crew.temp_paths(["python3", "code/main.py", "--out=data/x.csv"], ws), [])

    def test_nocite_star_is_not_a_missing_key(self) -> None:
        (self.ws / "paper" / "main.tex").write_text("\\nocite{*}\n")
        self.assertFalse([e for e in crew.validate(self.ws)[0] if "cites *" in e])

    def test_reviewer_models_are_collected_from_every_review(self) -> None:
        a = write_review(self.ws, "question", 1, findings=[dict(CRITICAL, id="F1", severity="minor")])
        b = write_review(self.ws, "question", 2)
        edit_json(a, lambda r: r["reviewer"].update(model="gpt-x", independence="cross-family"))
        edit_json(b, lambda r: r["reviewer"].update(model="claude-y"))
        facts = {name: value for name, value, _ in crew.process_facts(self.ws)}
        self.assertEqual(facts["CrewReviewerModels"], "claude-y, gpt-x")
        self.assertEqual(facts["CrewReviewIndependence"], "cross-family, fresh-context")

    def test_malformed_claims_and_tasks_are_errors_not_crashes(self) -> None:
        edit_json(self.ws / "plan.json", lambda p: p.update(tasks=3))
        with (self.ws / "claims.jsonl").open("a") as handle:
            handle.write(json.dumps({"id": "c1", "kind": "citation", "text": "t", "support": [{"source": ["k"]}]}) + "\n")
            handle.write(json.dumps({"id": "c2", "kind": "result", "text": "t", "support": [{"run": ["a"]}]}) + "\n")
        errors = crew.validate(self.ws)[0]
        self.assertIn("plan.json: tasks must be a list", errors)
        self.assertTrue(any("support needs" in e for e in errors), errors)
        self.assertEqual(call("status", str(self.ws))[0], 0)

    def test_init_checks_the_seed(self) -> None:
        base = Path(self.tmp.name)
        code, out = call("init", str(base / "a"), "--track", "cs", "--title", "T", "--seed", "nope")
        self.assertEqual(code, 1)
        self.assertIn("known seeds", out)
        code, out = call("init", str(base / "b"), "--track", "cs", "--title", "T", "--seed", "ss-dml-401k")
        self.assertEqual(code, 1)
        self.assertIn("social-science track", out)
        self.assertEqual(call("init", str(base / "c"), "--track", "social-science", "--title", "T",
                              "--seed", "ss-dml-401k")[0], 0)

    def test_gates_are_requested_in_order_and_once(self) -> None:
        code, out = call("gate", str(self.ws), "design", "request")
        self.assertEqual(code, 1)
        self.assertIn("'question' must be approved", out)
        self.h.fill_plan()
        write_review(self.ws, "question")
        self.assertEqual(self.h.approve("question")[0], 0)
        code, out = call("gate", str(self.ws), "question", "request")
        self.assertEqual(code, 1)
        self.assertIn("already approved", out)
        self.assertEqual(call("gate", str(self.ws), "design", "request")[0], 0)


class ToolUpgradeTest(unittest.TestCase):
    """2026-12-07 pass: gate check, task board, review gaps, atomic approval, small fixes."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "ws"
        self.assertEqual(call("init", str(self.ws), "--track", "cs", "--title", "T")[0], 0)
        self.h = CrewWorkspaceTest()
        self.h.ws = self.ws

    def test_review_command_refuses_a_gap_in_rounds(self) -> None:
        write_review(self.ws, "code", 1)
        write_review(self.ws, "code", 3)
        self.assertEqual(call("review", str(self.ws), "code-r1")[0], 0)  # its own gap does not block round 1
        code, out = call("review", str(self.ws), "code-r3")
        self.assertEqual(code, 1)
        self.assertIn("missing round(s) 2 ", out)
        self.assertNotIn("recorded", json.loads((self.ws / "reviews" / "code-r3" / "review.json").read_text()))

    def test_gap_check_needs_recorded_integer_rounds(self) -> None:
        write_review(self.ws, "design", 1)  # written, not recorded
        write_review(self.ws, "design", 2)
        code, out = call("review", str(self.ws), "design-r2")
        self.assertEqual(code, 1)
        self.assertIn("missing round(s) 1", out)
        edit_json(self.ws / "reviews" / "design-r1" / "review.json", lambda r: r.update(round=True))
        self.assertEqual(call("review", str(self.ws), "design-r2")[0], 1)  # `true` is not round 1

    def test_gate_commands_survive_a_non_object_gate(self) -> None:
        edit_json(self.ws / "plan.json", lambda p: p["gates"].update(question="x"))
        code, out = call("gate", str(self.ws), "design", "check")
        self.assertEqual(code, 1)
        self.assertIn("'question' must be approved first", out)
        code, out = call("gate", str(self.ws), "question", "request")
        self.assertEqual(code, 1)
        self.assertIn("is not an object", out)

    def test_gitignore_anchoring_is_kept(self) -> None:
        (self.ws / ".gitignore").write_text("/notes.md\n*.tmp\npaper/*.log\n")
        patterns = crew.ignore_patterns(self.ws)
        self.assertTrue(crew.ignored("notes.md", patterns))
        self.assertFalse(crew.ignored("paper/notes.md", patterns))
        self.assertTrue(crew.ignored("code/deep/x.tmp", patterns))
        self.assertTrue(crew.ignored("paper/main.log", patterns))
        self.assertFalse(crew.ignored("main.log", patterns))

    def test_gate_check_shows_findings_and_writes_nothing(self) -> None:
        self.h.fill_plan()
        write_review(self.ws, "question", verdict="block", findings=[CRITICAL])
        plan_before = (self.ws / "plan.json").read_bytes()
        log_before = (self.ws / "log.jsonl").read_bytes()
        code, out = call("gate", str(self.ws), "question", "check")
        self.assertEqual(code, 1)
        self.assertIn("F1 [critical] open", out)
        self.assertIn("Kill argument: The strongest objection", out)
        self.assertIn("open critical finding(s) F1", out)
        self.assertEqual((self.ws / "plan.json").read_bytes(), plan_before)
        self.assertEqual((self.ws / "log.jsonl").read_bytes(), log_before)

    def test_gate_check_passes_when_approval_would(self) -> None:
        self.h.fill_plan()
        write_review(self.ws, "question")
        code, out = call("gate", str(self.ws), "question", "check")
        self.assertEqual(code, 0, out)
        self.assertIn("would go through", out)
        code, out = call("gate", str(self.ws), "design", "check")
        self.assertEqual(code, 1)
        self.assertIn("'question' must be approved first", out)

    def test_failed_approval_never_touches_plan_json(self) -> None:
        self.h.fill_plan()
        before = (self.ws / "plan.json").read_bytes()
        code, _ = self.h.approve("question")  # no review yet
        self.assertEqual(code, 1)
        self.assertEqual((self.ws / "plan.json").read_bytes(), before)

        def boom(*args, **kwargs):
            raise RuntimeError("interrupted")
        original = crew.validate
        crew.validate = boom
        try:
            with self.assertRaises(RuntimeError):
                self.h.approve("question")
        finally:
            crew.validate = original
        self.assertEqual((self.ws / "plan.json").read_bytes(), before)

    def test_repeated_request_keeps_the_first_request_time(self) -> None:
        self.assertEqual(call("gate", str(self.ws), "question", "request", "--note", "a")[0], 0)
        edit_json(self.ws / "plan.json",
                  lambda p: p["gates"]["question"].update(requested_on="2026-01-01T00:00:00Z"))
        self.assertEqual(call("gate", str(self.ws), "question", "request", "--note", "b")[0], 0)
        gate = json.loads((self.ws / "plan.json").read_text())["gates"]["question"]
        self.assertEqual(gate["requested_on"], "2026-01-01T00:00:00Z")
        self.assertEqual(gate["summary"], "b")

    def test_task_add_and_move_are_logged(self) -> None:
        code, out = call("task", str(self.ws), "add", "t1", "--owner", "scout", "--title", "find sources")
        self.assertEqual(code, 0, out)
        code, out = call("task", str(self.ws), "blocked", "t1", "--note", "paywalled")
        self.assertEqual(code, 0, out)
        task = json.loads((self.ws / "plan.json").read_text())["tasks"][0]
        self.assertEqual((task["status"], task["owner"], task["note"]), ("blocked", "scout", "paywalled"))
        self.assertIn("t1 todo -> blocked", (self.ws / "log.jsonl").read_text())
        self.assertEqual(crew.validate(self.ws)[0], [])

    def test_task_errors_name_the_fix(self) -> None:
        call("task", str(self.ws), "add", "t1", "--owner", "scout", "--title", "x")
        code, out = call("task", str(self.ws), "done", "t9")
        self.assertEqual(code, 1)
        self.assertIn("known: t1", out)
        self.assertEqual(call("task", str(self.ws), "add", "t1", "--owner", "scout", "--title", "y")[0], 1)
        self.assertEqual(call("task", str(self.ws), "add", "t2")[0], 1)  # needs --owner and --title

    def test_protocol_plan_example_has_valid_gates(self) -> None:
        text = (ROOT / "crew" / "PROTOCOL.md").read_text(encoding="utf-8")
        block = text.split("### `plan.json`", 1)[1].split("```json", 1)[1].split("```", 1)[0]
        example = json.loads(block.replace("…", "x"))
        for name in crew.GATES:
            self.assertIn(example["gates"][name].get("status"), crew.GATE_STATUSES, name)

    def test_percent_format_is_escaped_for_latex(self) -> None:
        text = crew.render_numbers([{"id": "c1", "kind": "result", "macro": "Share",
                                     "value": 0.1234, "format": ".1%"}])
        self.assertIn("\\newcommand{\\Share}{12.3\\%}", text)

    def test_percent_value_typed_by_hand_is_flagged(self) -> None:
        claims = [{"id": "c1", "kind": "result", "macro": "Share", "value": 0.1234, "format": ".1%"}]
        (self.ws / "paper" / "main.tex").write_text("The share is 12.3\\% here.\n")
        found = crew.hand_typed_numbers(self.ws, claims, {})
        self.assertEqual(len(found), 1, found)
        self.assertIn("\\Share", found[0])

    def test_status_survives_a_broken_plan(self) -> None:
        (self.ws / "plan.json").write_text("{not json")
        code, out = call("status", str(self.ws))
        self.assertEqual(code, 0, out)
        self.assertIn("run `crew.py validate`", out)
        (self.ws / "plan.json").write_text(json.dumps({"gates": {"question": "x"}, "tasks": ["x"]}))
        self.assertEqual(call("status", str(self.ws))[0], 0)

    def test_brief_from_a_missing_file_is_an_error(self) -> None:
        code, out = call("brief", str(self.ws), "scout", "--file", str(self.ws / "nope.md"))
        self.assertEqual(code, 1)
        self.assertIn("ERROR: cannot read the brief", out)

    def test_changes_skips_ignored_build_files_but_not_derived_data(self) -> None:
        write_review(self.ws, "paper", 1, files_read=["paper/main.tex"])
        (self.ws / "paper" / "main.tex").write_text("x\n")
        self.assertEqual(call("review", str(self.ws), "paper-r1")[0], 0)
        stamp = json.loads((self.ws / "reviews" / "paper-r1" / "review.json").read_text())["recorded"]
        later = crew.parse_time(stamp).timestamp() + 5
        (self.ws / "data" / "derived").mkdir(parents=True, exist_ok=True)
        for name in ("paper/main.aux", "paper/main.log", "paper/notes.tex", "data/derived/panel.csv"):
            path = self.ws / name
            path.write_text("x\n")
            import os
            os.utime(path, (later, later))
        code, out = call("changes", str(self.ws), "paper", "--json")
        self.assertEqual(code, 0, out)
        elsewhere = json.loads(out)["other_files_modified"]
        self.assertIn("paper/notes.tex", elsewhere)
        self.assertIn("data/derived/panel.csv", elsewhere)
        self.assertNotIn("paper/main.aux", elsewhere)
        self.assertNotIn("paper/main.log", elsewhere)

    def test_validate_hashes_each_file_once(self) -> None:
        self.h.to_design()
        self.h.run_main()
        calls: list[str] = []
        original = crew.hashlib.sha256

        def counting(*args, **kwargs):
            calls.append("x")
            return original(*args, **kwargs)
        crew.hashlib.sha256 = counting
        try:
            errors = crew.validate(self.ws)[0]
            first = len(calls)
            crew.validate(self.ws)
        finally:
            crew.hashlib.sha256 = original
        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 2 * first)  # the memo lives for one validate only
        self.assertIsNone(crew._HASH_MEMO)


class DoctorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "ws"
        self.assertEqual(call("init", str(self.ws), "--track", "cs", "--title", "T")[0], 0)

    def add_run(self, run_id: str, command: list[str], python: str | None = None) -> None:
        run_dir = self.ws / "runs" / run_id
        run_dir.mkdir(parents=True)
        env = {"python": python} if python else {}
        (run_dir / "run.json").write_text(json.dumps({"id": run_id, "command": command, "env": env}))

    def doctor(self, *extra: str) -> tuple[int, dict]:
        code, out = call("doctor", *extra, "--json")
        return code, json.loads(out)

    def test_machine_without_latex_fails_and_without_reviewers_warns(self) -> None:
        with unittest.mock.patch.object(crew.shutil, "which", return_value=None):
            code, report = self.doctor()
        status = {c["check"]: c["status"] for c in report["machine"]}
        self.assertEqual(code, 1)
        self.assertEqual(status, {"python": "ok", "latex": "missing", "cross-family review": "warn"})
        with unittest.mock.patch.object(crew.shutil, "which", side_effect=lambda name, **_: f"/bin/{name}"):
            code, report = self.doctor()
        self.assertEqual(code, 0)
        self.assertTrue(all(c["status"] == "ok" for c in report["machine"]))

    def test_workspace_flags_missing_executables_and_python_drift(self) -> None:
        code, report = self.doctor(str(self.ws))
        checks = {c["check"]: c for c in report[f"workspace {self.ws}"]}
        self.assertEqual(checks["runs"]["detail"], "no runs recorded yet")
        self.add_run("a", [".venv/bin/python", "a.py"])
        self.add_run("b", ["no-such-tool-xyz", "--go"])
        self.add_run("c", [sys.executable, "c.py"], python="3.8.1")
        self.add_run("d", [sys.executable, "d.py"], python=f"{sys.version_info[0]}.{sys.version_info[1]}.0")
        report = self.doctor(str(self.ws))[1][f"workspace {self.ws}"]
        details = " | ".join(c["detail"] for c in report)
        self.assertIn(".venv/bin/python not found (`rerun --setup` can create it)", details)
        self.assertIn("no-such-tool-xyz not found; `rerun` would fail on 1 run(s): b", details)
        drift = [c for c in report if c["check"] == "python drift"]
        self.assertEqual(len(drift), 1)
        self.assertIn(f"recorded Python 3.8 and {sys.version_info[0]}.{sys.version_info[1]}", drift[0]["detail"])

    def test_workspace_judges_commands_as_rerun_runs_them(self) -> None:
        (self.ws / "tool.sh").write_text("#!/bin/sh\n")  # present, not executable
        outside = Path(self.tmp.name) / "outside"
        outside.write_text("#!/bin/sh\n")
        outside.chmod(0o755)
        self.add_run("a", ["tool.sh"])
        self.add_run("a2", ["./tool.sh"])
        self.add_run("b", ["../outside"])
        self.add_run("c", "true")  # a string: rerun would run "t"
        self.add_run("d", ["./.venv/bin/python", "d.py"])
        self.add_run("e", [sys.executable, "e.py"], python="3.\u00b2")  # odd digits must not crash
        report = self.doctor(str(self.ws))[1][f"workspace {self.ws}"]
        details = " | ".join(c["detail"] for c in report)
        self.assertIn("./tool.sh is not an executable file", details)
        self.assertIn("tool.sh not found; `rerun` would fail on 1 run(s): a |", details)  # a bare name is looked up on PATH
        self.assertIn("../outside is outside the workspace", details)
        self.assertIn("'true' is not a list of arguments", details)
        self.assertIn("./.venv/bin/python not found (`rerun --setup` can create it)", details)
        self.assertNotIn("every command's executable is found", details)

    def test_text_output_lists_sections(self) -> None:
        code, out = call("doctor", str(self.ws))
        self.assertIn("machine\n", out)
        self.assertIn(f"workspace {self.ws}\n", out)
        self.assertRegex(out, r"\n  ok +validate: no errors")


class UsageAttributionTest(unittest.TestCase):
    def test_read_only_gate_check_is_not_a_pi_session(self) -> None:
        spec = importlib.util.spec_from_file_location("crew_usage2", ROOT / "crew" / "scripts" / "usage.py")
        usage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(usage)
        self.assertTrue(usage.PI_ACTION.search("python3 crew.py init ws --track cs --title T"))
        self.assertTrue(usage.PI_ACTION.search("crew.py gate ws question request --note n"))
        self.assertFalse(usage.PI_ACTION.search("crew.py gate ws question check"))
        self.assertFalse(usage.PI_ACTION.search("crew.py gate gallery/pull-request-study question check"))
        self.assertTrue(usage.PI_ACTION.search("crew.py gate ws question \\\n  request --note n"))
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "t.jsonl"
            transcript.write_text('{"cmd": "crew.py status other-ws"}\n')
            spaces = [usage.Workspace(Path(tmp) / "my-ws")]
            self.assertFalse(usage.could_be_pi(transcript, spaces))
            transcript.write_text('{"cmd": "crew.py gate my-ws question request"}\n')
            self.assertTrue(usage.could_be_pi(transcript, spaces))

    def test_a_workspace_is_not_mentioned_by_a_longer_name(self) -> None:
        spec = importlib.util.spec_from_file_location("crew_usage", ROOT / "crew" / "scripts" / "usage.py")
        usage = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(usage)
        with tempfile.TemporaryDirectory() as tmp:
            ws = usage.Workspace(Path(tmp) / "ss-null-effect")
            self.assertFalse(ws.mentioned_in("read gallery/ss-null-effect-codex/plan.json"))
            self.assertFalse(ws.mentioned_in(f"{ws.path}-codex/plan.json"))
            self.assertTrue(ws.mentioned_in("read gallery/ss-null-effect/plan.json"))
            self.assertTrue(ws.mentioned_in(f"cd {ws.path} && ls"))


if __name__ == "__main__":
    unittest.main()
