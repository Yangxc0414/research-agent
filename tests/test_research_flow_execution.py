"""Execution contract tests: only temporary repositories and controlled Python scripts."""

import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from research_agent.project import init_project, new_run_dir
from research_agent.storage import write_json_atomic
from research_agent import research_flow_execution as execution


class ResearchFlowExecutionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.project = self.root / "project"
        init_project(self.project)
        self.run = new_run_dir(self.project)
        self.run_id = self.run.name
        self.repo = self.project / "inputs" / "repo"
        self.repo.mkdir()
        self.put("engine.py", """import json, os, pathlib, sys
request = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
assert request['problem'] == 'controlled test'
pathlib.Path('harness.json').write_text(pathlib.Path('harness-template.json').read_text(encoding='utf-8'), encoding='utf-8')
print(os.environ.get('OPENAI_API_KEY', 'no-model-key'))
""")
        self.put("validate.py", """import json, os, pathlib, sys
out = pathlib.Path(sys.argv[1])
(out / 'validation.json').write_text(json.dumps({'ok': True, 'model_key_present': 'OPENAI_API_KEY' in os.environ}), encoding='utf-8')
print('validated')
""")
        self.put("experiment.py", """import json, os, pathlib, sys
out = pathlib.Path(sys.argv[1])
plan = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding='utf-8'))
assert 'OPENAI_API_KEY' not in os.environ
rows = [{'rq_id':'RQ-1','method':'baseline','dataset':'toy','condition':'default',
         'metric':'score','unit':'ratio','seed':seed,'value':-0.25} for seed in plan['seeds']]
(out / 'metrics.json').write_text(json.dumps({'rows':rows}), encoding='utf-8')
print('experiment complete')
""")
        self.put("data.csv", "x,y\n1,2\n")
        self.harness = {
            "validation_command": [sys.executable, "validate.py", "{output_dir}"],
            "experiment_command": [sys.executable, "experiment.py", "{output_dir}", "{experiment_plan}"],
            "validation_outputs": ["validation.json"], "result_file": "metrics.json",
            "methods": ["baseline"], "datasets": ["toy"], "metrics": [{"id": "score", "unit": "ratio"}],
        }
        self.save_harness()
        self.config = {"backend": "command", "command": [sys.executable, "engine.py", "{task_file}"],
                       "repository_path": "inputs/repo", "python": sys.executable, "timeout_seconds": 10}
        self.task = {"problem": "controlled test", "solution": "read local data only"}
        self.bindings = {"problem_sha256": "a" * 64, "nested": {"selected": [1, 2]}}
        self.experiment_plan = {"seeds": [1, 2]}
        self.experiment_plan["plan_sha256"] = execution._hash(self.experiment_plan)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, content):
        with (self.repo / name).open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)

    def save_harness(self):
        write_json_atomic(self.repo / "harness-template.json", self.harness)

    def prepare(self, purpose="validation", config=None):
        bindings = self.bindings if purpose == "validation" else {
            "experiment_plan_sha256": self.experiment_plan["plan_sha256"], "paper_sha256": "b" * 64}
        task = dict(self.task)
        if purpose == "confirmatory":
            task["experiment_plan"] = self.experiment_plan
        return execution.prepare_execution(self.project, self.run_id, purpose, config or self.config, bindings, task)

    def execute(self, plan):
        return execution.execute_prepared(self.project, self.run_id, plan["purpose"], plan["plan_sha256"], allow_execute=True)

    def validated(self):
        plan = self.prepare()
        result = self.execute(plan)
        self.assertTrue(result["verified"], result)
        return plan, result

    def test_prepare_and_ingest_never_launch_and_consent_is_required(self):
        with patch.object(execution.subprocess, "Popen") as start:
            plan = self.prepare()
            self.assertEqual(plan["status"], "prepared")
            self.assertFalse(execution.ingest_prepared(self.project, self.run_id, "validation")["verified"])
            with self.assertRaisesRegex(execution.ResearchFlowExecutionError, "allow-execute"):
                execution.execute_prepared(self.project, self.run_id, "validation", plan["plan_sha256"])
            start.assert_not_called()
        self.assertFalse((self.project / plan["paths"]["workspace"]).exists())
        self.assertFalse((self.run / "research-session.json").exists())

    def test_real_validation_and_confirmatory_negative_metrics(self):
        original = execution._tree(self.repo)
        _, validation = self.validated()
        self.assertEqual(validation["bindings"], self.bindings)
        self.assertEqual(validation["harness"]["methods"], ["baseline"])
        plan = self.prepare("confirmatory")
        result = self.execute(plan)
        self.assertTrue(result["verified"], result)
        self.assertEqual([row["value"] for row in result["metrics"]["rows"]], [-0.25, -0.25])
        self.assertEqual(result["code_sha256"], validation["code_sha256"])
        self.assertNotEqual(result["paths"]["output_dir"], validation["paths"]["output_dir"])
        self.assertEqual(execution._tree(self.repo), original)
        receipt = execution._json(self.project / result["paths"]["receipt"])
        self.assertEqual(result["execution_sha256"], execution._unsigned(receipt, "execution_sha256"))
        self.assertEqual([row["label"] for row in receipt["commands"]], ["confirmatory"])
        self.assertFalse((self.run / "research-session.json").exists())
        self.assertEqual(execution.ingest_prepared(self.project, self.run_id, "confirmatory"), result)

    def test_static_validation_leaves_experiment_execution_to_confirmatory(self):
        del self.harness["validation_command"]
        del self.harness["validation_outputs"]
        self.save_harness()
        plan = self.prepare(config=dict(self.config, validation_mode="static"))
        result = self.execute(plan)
        self.assertTrue(result["verified"], result)
        self.assertEqual(result["metrics"]["rows"], [])
        self.assertEqual(result["static_checks"]["python_scripts_compiled"], ["experiment.py"])
        self.assertFalse(result["static_checks"]["experiment_executed"])
        receipt = execution._json(self.project / result["paths"]["receipt"])
        self.assertEqual([row["label"] for row in receipt["commands"]], ["headless"])
        self.assertEqual(set(receipt["outputs"]), {"static-check.json"})
        formal = self.execute(self.prepare("confirmatory"))
        self.assertTrue(formal["verified"], formal)
        self.assertTrue(formal["metrics"]["rows"])

    def test_static_validation_records_present_but_unvalidated_data(self):
        del self.harness["validation_command"]
        del self.harness["validation_outputs"]
        self.save_harness()
        (self.repo / "data").mkdir()
        (self.repo / "data" / "toy.json").write_text('{"records": []}\n', encoding="utf-8")
        result = self.execute(self.prepare(config=dict(self.config, validation_mode="static")))
        self.assertTrue(result["verified"], result)
        readiness = result["data_readiness"]
        self.assertFalse(readiness["ready"])
        self.assertTrue(readiness["files_present"])
        self.assertEqual(readiness["datasets"][0]["status"], "present_unvalidated")
        self.assertEqual(readiness["datasets"][0]["contract_status"], "not_declared")
        self.assertEqual(readiness["datasets"][0]["validation_status"], "not_checked")
        self.assertEqual(result["static_checks"]["data_readiness"], readiness)

    def test_static_revalidation_reuses_generated_workspace_without_coding(self):
        del self.harness["validation_command"]
        del self.harness["validation_outputs"]
        self.save_harness()
        external = self.root / "reuse-work"
        workspace = external / "generated"
        workspace.mkdir(parents=True)
        (workspace / "harness.json").write_text(json.dumps(self.harness), encoding="utf-8")
        (workspace / "experiment.py").write_text("print('static only')\n", encoding="utf-8")
        digest = execution._tree(workspace)["sha256"]
        config = dict(self.config, validation_mode="static", workspace_root=str(external), command=[],
                      reuse_workspace={"path": str(workspace), "sha256": digest})
        result = self.execute(self.prepare(config=config))
        self.assertTrue(result["verified"], result)
        self.assertTrue(result["reused_workspace"])
        receipt = execution._json(self.project / result["paths"]["receipt"])
        self.assertEqual(receipt["commands"], [])
        self.assertEqual(result["static_checks"]["python_scripts_compiled"], ["experiment.py"])

    def test_replay_data_is_bound_outside_the_validated_workspace(self):
        self.harness["datasets"] = [execution.REPLAY_DATASET]
        self.harness["metrics"] = [{"id": "min_stratum_coverage", "unit": "ratio"}]
        self.save_harness()
        self.put("experiment.py", """import json, os, pathlib, sys
manifest = pathlib.Path(os.environ["SHADOWFPR_DATASETS_MANIFEST"])
splits = json.loads(manifest.read_text(encoding="utf-8"))["datasets"]["coraza_shadow_replay_v1"]
assert set(splits) == {"train", "holdout"}
assert all(pathlib.Path(path).read_text() == name for name, path in splits.items())
plan = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8"))
rows = [dict(plan["cells"][0], seed=seed, value=0) for seed in plan["seeds"]]
(pathlib.Path(sys.argv[1]) / "metrics.json").write_text(json.dumps({"rows": rows}))
""")
        self.experiment_plan = {"seeds": [1], "cells": [
            dict(rq_id="RQ-1", method="baseline", condition="default", dataset=execution.REPLAY_DATASET,
                 metric="min_stratum_coverage", unit="ratio")]}
        self.experiment_plan["plan_sha256"] = execution._hash(self.experiment_plan)
        _, validation = self.validated()
        missing = self.prepare("confirmatory")
        self.assertEqual(missing["status"], "needs_input")
        self.assertEqual(missing["data_input"]["missing_files"], ["train.jsonl", "holdout.jsonl"])
        directory = self.root / "external data"
        directory.mkdir()
        config = dict(self.config, data_directory=str(directory))
        (directory / "train.jsonl").write_text("train")
        holdout = directory / "holdout.jsonl"
        holdout.touch()
        partial = self.prepare("confirmatory", config)
        self.assertEqual(partial["data_input"]["missing_files"], ["holdout.jsonl"])
        holdout.write_text("holdout")
        stale = self.prepare("confirmatory", config)
        self.assertEqual(stale["status"], "prepared")
        holdout.write_text("changed")
        with patch.object(execution.subprocess, "Popen") as start:
            self.assertIn("数据已变化", self.execute(stale)["error"])
            start.assert_not_called()
        holdout.write_text("holdout")
        result = self.execute(self.prepare("confirmatory", config))
        self.assertTrue(result["verified"], result)
        self.assertTrue(result["data_readiness"]["files_present"])
        self.assertEqual(result["code_sha256"], validation["code_sha256"])
        holdout.write_text("changed")
        self.assertFalse(execution.ingest_prepared(self.project, self.run_id, "confirmatory")["verified"])

    def test_replay_data_rejects_workspace_and_requires_suite_for_other_metrics(self):
        harness = {"datasets": [execution.REPLAY_DATASET]}
        experiment = {"cells": [{"metric": "penalized_score"}]}
        data = execution.replay_data_input(harness, experiment, self.repo)
        self.assertIn("suite.jsonl", data["required_files"])
        inside = execution.replay_data_input(harness, experiment, self.repo, str(self.repo / "data"))
        self.assertIn("工作副本之外", inside["error"])

    def test_failed_experiment_reports_inner_error_and_its_log(self):
        self.put("experiment.py", "import sys\nprint('warning', file=sys.stderr)\nsys.exit('missing input file')\n")
        self.validated()
        result = self.execute(self.prepare("confirmatory"))
        self.assertFalse(result["verified"])
        self.assertIn("confirmatory.stderr.log", result["error"])
        self.assertIn("missing input file", result["error"])

    def test_confirmatory_validates_declared_data_contract(self):
        del self.harness["validation_command"]
        del self.harness["validation_outputs"]
        self.harness["data_contracts"] = {"toy": {"path": "data/toy.json", "required_fields": ["x", "query_id", "split_id"],
                                                     "split_field": "split_id", "required_splits": ["calibration", "evaluation"],
                                                     "unique_field": "x", "disjoint_field": "query_id"}}
        self.save_harness()
        (self.repo / "data").mkdir()
        (self.repo / "data" / "toy.json").write_text(json.dumps({"records": [
            {"x": 1, "query_id": "C1", "split_id": "calibration"}, {"x": 2, "query_id": "Q1", "split_id": "evaluation"}]}), encoding="utf-8")
        static = self.execute(self.prepare(config=dict(self.config, validation_mode="static")))
        self.assertTrue(static["verified"], static)
        formal = self.execute(self.prepare("confirmatory"))
        self.assertTrue(formal["verified"], formal)
        self.assertTrue(formal["data_validation"]["ok"])
        self.assertTrue(formal["data_readiness"]["ready"])
        self.assertEqual(formal["data_readiness"]["datasets"][0]["contract_status"], "declared")

    def test_confirmatory_rejects_invalid_data_contract_before_execution(self):
        del self.harness["validation_command"]
        del self.harness["validation_outputs"]
        self.harness["data_contracts"] = {"toy": {"path": "data/toy.json", "required_fields": ["x", "split_id"],
                                                     "split_field": "split_id", "required_splits": ["calibration", "evaluation"]}}
        self.save_harness()
        (self.repo / "data").mkdir()
        (self.repo / "data" / "toy.json").write_text(json.dumps({"records": [{"x": 1}]}), encoding="utf-8")
        static = self.execute(self.prepare(config=dict(self.config, validation_mode="static")))
        self.assertTrue(static["verified"], static)
        formal = self.execute(self.prepare("confirmatory"))
        self.assertFalse(formal["verified"])
        receipt = execution._json(self.project / formal["paths"]["receipt"])
        self.assertFalse(receipt["data_validation"]["ok"])
        self.assertEqual(receipt["commands"], [])

    def test_confirmatory_rejects_split_overlap_before_execution(self):
        del self.harness["validation_command"]
        del self.harness["validation_outputs"]
        self.harness["data_contracts"] = {"toy": {"path": "data/toy.json", "required_fields": ["x", "query_id", "split_id"],
                                                     "split_field": "split_id", "required_splits": ["calibration", "evaluation"],
                                                     "disjoint_field": "query_id"}}
        self.save_harness()
        (self.repo / "data").mkdir()
        (self.repo / "data" / "toy.json").write_text(json.dumps({"records": [
            {"x": 1, "query_id": "Q1", "split_id": "calibration"}, {"x": 2, "query_id": "Q1", "split_id": "evaluation"}]}), encoding="utf-8")
        static = self.execute(self.prepare(config=dict(self.config, validation_mode="static")))
        self.assertTrue(static["verified"], static)
        formal = self.execute(self.prepare("confirmatory"))
        self.assertFalse(formal["verified"])
        receipt = execution._json(self.project / formal["paths"]["receipt"])
        self.assertFalse(receipt["data_validation"]["ok"])
        self.assertTrue(any("split overlap" in error for error in receipt["data_validation"]["errors"]))

    def test_static_validation_rejects_an_invalid_python_entry(self):
        self.put("experiment.py", "def incomplete(")
        result = self.execute(self.prepare(config=dict(self.config, validation_mode="static")))
        self.assertFalse(result["verified"])
        self.assertTrue(any("Python entry syntax error" in warning for warning in result["warnings"]))

    def test_static_validation_compiles_local_imports(self):
        with (self.repo / "experiment.py").open("a", encoding="utf-8") as handle:
            handle.write("\nfrom helper import VALUE\n")
        self.put("helper.py", "VALUE = 1\n")
        result = self.execute(self.prepare(config=dict(self.config, validation_mode="static")))
        self.assertTrue(result["verified"], result)
        self.assertEqual(result["static_checks"]["python_scripts_compiled"], ["experiment.py", "helper.py"])

    def test_static_validation_compiles_relative_local_imports(self):
        package = self.repo / "pkg"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
        (package / "run.py").write_text("from .helper import VALUE\n", encoding="utf-8")
        self.harness["experiment_command"] = [sys.executable, "pkg/run.py", "{output_dir}", "{experiment_plan}"]
        self.save_harness()
        result = self.execute(self.prepare(config=dict(self.config, validation_mode="static")))
        self.assertTrue(result["verified"], result)
        self.assertEqual(result["static_checks"]["python_scripts_compiled"], ["pkg/helper.py", "pkg/run.py"])

    def test_static_validation_rejects_an_invalid_local_import(self):
        with (self.repo / "experiment.py").open("a", encoding="utf-8") as handle:
            handle.write("\nfrom helper import VALUE\n")
        self.put("helper.py", "def incomplete(")
        result = self.execute(self.prepare(config=dict(self.config, validation_mode="static")))
        self.assertFalse(result["verified"])
        self.assertTrue(any("Python module syntax error" in warning for warning in result["warnings"]))

    def test_external_workspace_is_bound_to_validation_and_reused_by_confirmatory(self):
        external = self.root / "experiments"
        external.mkdir()
        plan = self.prepare(config=dict(self.config, validation_mode="static", workspace_root=str(external)))
        workspace = external / self.run_id / plan["attempt_id"] / "workspace"
        self.assertEqual(Path(plan["paths"]["workspace"]), workspace)
        self.assertFalse(workspace.exists())
        self.assertTrue(self.execute(plan)["verified"])
        self.assertTrue((workspace / "harness.json").is_file())
        self.assertTrue((self.project / plan["paths"]["receipt"]).is_file())
        self.assertFalse((workspace.parent / "receipt.json").exists())
        formal = self.prepare("confirmatory", config=dict(self.config, workspace_root=str(self.root / "changed")))
        self.assertEqual(formal["paths"]["workspace"], str(workspace))
        self.assertTrue(self.execute(formal)["verified"])
        (workspace / "experiment.py").write_text("pass", encoding="utf-8")
        self.assertFalse(execution.ingest_prepared(self.project, self.run_id, "validation")["verified"])

    def test_github_baseline_reuses_clean_checkout_and_keeps_pinned_version_after_refresh(self):
        git = execution._resolve_executable("git")
        if not git:
            self.skipTest("Git is required for the local clone test")
        def git_in_repo(*args):
            return subprocess.check_output([git, "-C", str(self.repo), *args], text=True).strip()

        git_in_repo("init", "--quiet")
        def commit_file(content):
            self.put("baseline.txt", content)
            git_in_repo("add", ".")
            git_in_repo("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                        "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", content)
            return git_in_repo("rev-parse", "HEAD")

        first_commit = commit_file("original")
        url = "https://github.com/example/fixture"
        root = self.root / "work"
        root.mkdir()
        config = dict(self.config, repository_path="", repository_url=url, validation_mode="static",
                      workspace_root=str(root), allow_network=True, timeout_seconds=45)
        original_command = execution._command
        pulls = []
        def local_transport(argv, cwd, attempt, label, deadline, env, secrets, stdin_path=None):
            if label == "clone":
                pulls.append(label)
                argv = [argv[0], "-c", "protocol.file.allow=always",
                        *(self.repo.as_uri() if arg == url else arg for arg in argv[1:])]
            return original_command(argv, cwd, attempt, label, deadline, env, secrets, stdin_path)

        with patch.object(execution, "_command", side_effect=local_transport):
            first = self.prepare(config=config)
            self.assertEqual(first["baseline"]["mode"], "download")
            self.assertEqual(pulls, [])
            result = self.execute(first)
            self.assertTrue(result["verified"], result)
            self.assertEqual(result["baseline_commit"], first_commit)
            (Path(first["paths"]["workspace"]) / "baseline.txt").write_text("agent edits", encoding="utf-8")

            original_run = self.run_id
            pinned_run = new_run_dir(self.project).name
            self.run_id = pinned_run
            pinned = self.prepare(config=dict(config, allow_network=False))
            self.assertEqual(pinned["baseline"]["commit"], first_commit)
            self.assertEqual(pinned["status"], "prepared")
            self.run_id = original_run

            latest_commit = commit_file("updated")
            refresh = self.prepare(config=dict(config, refresh_baseline=True))
            self.assertEqual(refresh["baseline"]["mode"], "refresh")
            result = self.execute(refresh)
            self.assertTrue(result["verified"], result)
            self.assertEqual(result["baseline_commit"], latest_commit)
            self.assertEqual(self.prepare(config=config)["baseline"]["commit"], latest_commit)

            self.run_id = pinned_run
            result = self.execute(pinned)
            self.assertTrue(result["verified"], result)
            self.assertEqual(result["baseline_commit"], first_commit)
            self.assertEqual((Path(pinned["paths"]["workspace"]) / "baseline.txt").read_text(), "original")
            self.assertEqual(pulls, ["clone", "clone"])

    def test_dsh_two_installations_receive_task_on_stdin(self):
        for name in ("install one", "第二套"):
            with self.subTest(name=name):
                install = self.root / name
                install.mkdir()
                entry = install / "runner.py"
                overlay = install / "profile.yml"
                overlay.touch()
                entry.write_text(
                    "import json, pathlib, sys\n"
                    "assert sys.argv[1:] == ['--profile','headless','--patch',str(pathlib.Path(__file__).with_name('profile.yml')),"
                    "'--permission-mode','workspace-write','--approval-policy','never','-']\n"
                    "task = json.loads(sys.stdin.buffer.read().decode('utf-8'))\n"
                    "assert task['problem'] == 'controlled test'\n"
                    "assert pathlib.Path.cwd() == pathlib.Path(task['_execution']['workspace'])\n"
                    "pathlib.Path('harness.json').write_bytes(pathlib.Path('harness-template.json').read_bytes())\n",
                    encoding="utf-8")
                config = dict(self.config, backend="dsh-headless", command=[], validation_mode="static",
                              dsh={"executable": sys.executable, "entry": str(entry), "overlay": str(overlay)})
                plan = self.prepare(config=config)
                self.assertEqual(plan["status"], "prepared")
                result = self.execute(plan)
                self.assertTrue(result["verified"], result["warnings"])
                self.assertFalse(result["static_checks"]["experiment_executed"])
                self.assertFalse((self.repo / "harness.json").exists())

    def test_independent_attempts_and_replay_rejected(self):
        first, receipt = self.validated()
        second = self.prepare()
        self.assertNotEqual(first["attempt_id"], second["attempt_id"])
        self.assertTrue((self.project / receipt["paths"]["receipt"]).is_file())
        with self.assertRaisesRegex(execution.ResearchFlowExecutionError, "hash mismatch"):
            self.execute(first)
        second_result = self.execute(second)
        self.assertTrue(second_result["verified"], second_result)
        with self.assertRaisesRegex(execution.ResearchFlowExecutionError, "already started"):
            self.execute(second)
        self.assertTrue((self.project / receipt["paths"]["output_dir"] / "validation.json").is_file())

    def test_plan_hash_drift_and_wrong_hash_launch_nothing(self):
        plan = self.prepare()
        with patch.object(execution.subprocess, "Popen") as start:
            with self.assertRaisesRegex(execution.ResearchFlowExecutionError, "hash mismatch"):
                execution.execute_prepared(self.project, self.run_id, "validation", "0" * 64, allow_execute=True)
            path = self.project / plan["plan_path"]
            stored = execution._json(path)
            stored["timeout_seconds"] = 3600
            write_json_atomic(path, stored)
            with self.assertRaisesRegex(execution.ResearchFlowExecutionError, "hash/identity drift"):
                self.execute(plan)
            start.assert_not_called()
        self.assertFalse(execution.ingest_prepared(self.project, self.run_id, "validation")["verified"])

    def test_source_drift_leaves_failed_receipt_without_launch(self):
        plan = self.prepare()
        self.put("data.csv", "x,y\n9,8\n")
        with patch.object(execution.subprocess, "Popen") as start:
            result = self.execute(plan)
            start.assert_not_called()
        self.assertFalse(result["verified"])
        self.assertIn("source repository drift", " ".join(result["warnings"]))
        self.assertTrue((self.project / plan["paths"]["receipt"]).is_file())

    def test_task_drift_launches_nothing(self):
        plan = self.prepare()
        write_json_atomic(self.project / plan["paths"]["task"], {"problem": "changed"})
        with patch.object(execution.subprocess, "Popen") as start:
            with self.assertRaisesRegex(execution.ResearchFlowExecutionError, "task hash drift"):
                self.execute(plan)
            start.assert_not_called()

    def test_project_and_run_validation(self):
        with self.assertRaises(ValueError):
            execution.prepare_execution(self.root, self.run_id, "validation", self.config, {}, {})
        for run_id in ("../elsewhere", "RUN-../../elsewhere", "RUN-does-not-exist"):
            with self.assertRaises(ValueError):
                execution.prepare_execution(self.project, run_id, "validation", self.config, {}, {})
        with self.assertRaisesRegex(ValueError, "purpose"):
            execution.prepare_execution(self.project, self.run_id, "exploratory", self.config, {}, {})

    def test_source_root_fence_and_no_recursive_project_copy(self):
        for repository in (str(self.root), str(self.project), "../outside", str(self.run)):
            with self.assertRaises(ValueError):
                self.prepare(config=dict(self.config, repository_path=repository))
        # Explicit server root authorizes a sibling source, never a request config root.
        sibling = self.root / "sibling"
        sibling.mkdir()
        (sibling / "readme.txt").write_bytes(b"input")
        config = dict(self.config, repository_path=str(sibling), source_root=str(self.root))
        with self.assertRaises(ValueError):
            self.prepare(config=config)
        authorized = execution.prepare_execution(self.project, self.run_id, "validation", config, {}, self.task,
                                                 source_root=self.root)
        self.assertEqual(authorized["status"], "prepared")
        with patch.dict(os.environ, {"RESEARCH_FLOW_BROKER_ROOT": str(self.project)}):
            with self.assertRaises(ValueError):
                execution.prepare_execution(self.project, self.run_id, "validation", config, {}, self.task,
                                            source_root=self.root)
            with patch.object(execution.subprocess, "Popen") as start:
                result = self.execute(authorized)
                start.assert_not_called()
                self.assertFalse(result["verified"])

    def test_symlink_escape_is_rejected(self):
        outside = self.root / "outside"
        outside.mkdir()
        link = self.repo / "escape"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("OS does not permit symlink creation")
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.prepare()

    def test_output_paths_cannot_escape(self):
        for relative in ("../stale.json", "/tmp/result.json", "C:/metrics.json", "nested/../../bad", "a\\b", "metrics.json:stream"):
            with self.subTest(relative=relative):
                self.harness["validation_outputs"] = [relative]
                self.save_harness()
                result = self.execute(self.prepare())
                self.assertFalse(result["verified"])
                self.assertEqual(result["status"], "failed")

    def test_old_validation_output_is_not_accepted(self):
        self.put("validation.json", '{"ok":true}')
        self.put("validate.py", "print('successful but no fresh output')\n")
        result = self.execute(self.prepare())
        self.assertFalse(result["verified"])
        self.assertIn("missing fresh output", " ".join(result["warnings"]))

    def test_prepopulated_attempt_output_is_refused_without_launch(self):
        plan = self.prepare()
        path = self.project / plan["paths"]["output_dir"]
        path.mkdir()
        (path / "validation.json").write_bytes(b"{}")
        with patch.object(execution.subprocess, "Popen") as start:
            result = self.execute(plan)
            start.assert_not_called()
        self.assertFalse(result["verified"])
        self.assertIn("stale output", " ".join(result["warnings"]))

    def test_coding_cannot_prepopulate_verified_output(self):
        self.put("engine.py", """import json,pathlib,sys
request=json.loads(pathlib.Path(sys.argv[1]).read_text())
pathlib.Path('harness.json').write_text(pathlib.Path('harness-template.json').read_text())
out=pathlib.Path(request['_execution']['output_dir']); out.mkdir()
(out/'validation.json').write_text('{}')
""")
        result = self.execute(self.prepare())
        self.assertFalse(result["verified"])
        self.assertIn("output existed", " ".join(result["warnings"]))

    def test_missing_harness_and_nonzero_command_fail_with_receipts(self):
        for script, text in (("engine.py", "print('I succeeded')\n"),
                             ("engine.py", "raise SystemExit(7)\n")):
            self.put(script, text)
            plan = self.prepare()
            result = self.execute(plan)
            self.assertFalse(result["verified"])
            self.assertEqual(result["status"], "failed")
            self.assertTrue((self.project / result["paths"]["receipt"]).is_file())

    def test_nonzero_validation_is_not_verified_even_with_output(self):
        with (self.repo / "validate.py").open("a", encoding="utf-8") as handle:
            handle.write("\nraise SystemExit(3)\n")
        result = self.execute(self.prepare())
        self.assertFalse(result["verified"])
        receipt = execution._json(self.project / result["paths"]["receipt"])
        self.assertEqual(receipt["commands"][-1]["returncode"], 3)

    def test_timeout_leaves_failed_receipt(self):
        self.put("validate.py", "import time\ntime.sleep(30)\n")
        result = self.execute(self.prepare())
        self.assertFalse(result["verified"])
        self.assertEqual(result["status"], "timeout")
        self.assertEqual(result["metrics"], {"rows": []})

    def test_harness_validates_analysis_capability_references(self):
        harness = copy.deepcopy(self.harness)
        harness["analysis_capabilities"] = {"methods": {"baseline": {"features": ["x"], "outcomes": ["score"],
            "covariates": [], "supports_unclassifiable": False, "requires_fit": True}},
            "metrics": {"score": {"role": "effect"}}}
        harness["data_contracts"] = {"toy": {"required_fields": ["x"]}}
        self.assertEqual(execution._harness(harness, legacy_validation=False)["analysis_capabilities"], harness["analysis_capabilities"])
        harness["analysis_capabilities"]["methods"]["baseline"]["features"] = ["ghost_field"]
        with self.assertRaisesRegex(execution.ResearchFlowExecutionError, "undeclared fields"):
            execution._harness(harness, legacy_validation=False)
        harness["analysis_capabilities"]["methods"]["baseline"]["features"] = ["x"]
        harness["analysis_capabilities"]["methods"]["invented"] = {"features": [], "outcomes": [], "covariates": []}
        with self.assertRaisesRegex(execution.ResearchFlowExecutionError, "unknown method"):
            execution._harness(harness, legacy_validation=False)

    def test_harness_requires_measurable_metrics(self):
        self.harness["metrics"] = [{"id": "score"}]
        self.save_harness()
        result = self.execute(self.prepare())
        self.assertFalse(result["verified"])
        self.assertIn("id and unit", " ".join(result["warnings"]))

    def test_verified_receipt_moves_with_project_without_source_repository(self):
        _, validation = self.validated()
        receipt = execution._json(self.project / validation["paths"]["receipt"])
        self.assertEqual(receipt["environment"]["broker_python"], execution.platform.python_version())
        moved = self.root / "elsewhere" / "project"
        moved.parent.mkdir()
        self.project.rename(moved)
        self.project = moved
        self.repo = moved / "inputs" / "repo"
        import shutil
        shutil.rmtree(self.repo)
        again = execution.ingest_prepared(self.project, self.run_id, "validation")
        self.assertTrue(again["verified"], again)
        self.assertEqual(again["code_sha256"], validation["code_sha256"])
        self.assertEqual(again["environment"]["recorded"], receipt["environment"])
        formal = self.execute(self.prepare("confirmatory"))
        self.assertTrue(formal["verified"], formal)

    def test_interpreter_change_is_recorded_not_rejected(self):
        _, validation = self.validated()
        original_hash = execution._file_hash
        def other_build(path, allow_hardlinks=False):
            if Path(path).resolve() == Path(sys.executable).resolve():
                return "0" * 64
            return original_hash(path, allow_hardlinks)
        with patch.object(execution, "_file_hash", side_effect=other_build):
            again = execution.ingest_prepared(self.project, self.run_id, "validation")
            self.assertTrue(again["verified"], again)
            self.assertIn("interpreter differs", " ".join(again["warnings"]))
            formal = self.execute(self.prepare("confirmatory"))
        self.assertTrue(formal["verified"], formal)
        self.assertEqual(formal["code_sha256"], validation["code_sha256"])

    def test_confirmatory_python_change_is_a_warning(self):
        self.validated()
        with patch.object(execution, "_resolve_executable",
                          side_effect=lambda raw: raw if raw == "other-python" else sys.executable):
            plan = self.prepare("confirmatory", dict(self.config, python="other-python"))
        self.assertIn("differs from validation python", " ".join(plan["warnings"]))

    def test_code_drift_invalidates_validation_and_confirmatory(self):
        _, validation = self.validated()
        plan = self.prepare("confirmatory")
        workspace = self.project / validation["paths"]["workspace"]
        (workspace / "data.csv").write_bytes(b"different data")
        self.assertFalse(execution.ingest_prepared(self.project, self.run_id, "validation")["verified"])
        with patch.object(execution.subprocess, "Popen") as start:
            result = self.execute(plan)
            start.assert_not_called()
        self.assertFalse(result["verified"])
        self.assertIn("dependency drift", " ".join(result["warnings"]))

    def test_confirmatory_cannot_modify_workspace(self):
        with (self.repo / "experiment.py").open("a", encoding="utf-8") as handle:
            handle.write("\npathlib.Path('data.csv').write_text('modified')\n")
        self.validated()
        result = self.execute(self.prepare("confirmatory"))
        self.assertFalse(result["verified"])
        self.assertIn("drift during execution", " ".join(result["warnings"]))

    def test_output_and_receipt_tamper_invalidate_ingest(self):
        _, result = self.validated()
        output = self.project / result["paths"]["output_dir"] / "validation.json"
        output.write_bytes(b"changed")
        self.assertFalse(execution.ingest_prepared(self.project, self.run_id, "validation")["verified"])
        _, result = self.validated()
        path = self.project / result["paths"]["receipt"]
        receipt = execution._json(path)
        receipt["bindings"] = {"forged": True}
        write_json_atomic(path, receipt)
        self.assertFalse(execution.ingest_prepared(self.project, self.run_id, "validation")["verified"])

    def test_log_tamper_invalidates_ingest(self):
        _, result = self.validated()
        path = (self.project / result["paths"]["receipt"]).parent / "validation.stdout.log"
        path.write_bytes(b"forged log")
        result = execution.ingest_prepared(self.project, self.run_id, "validation")
        self.assertFalse(result["verified"])
        self.assertIn("log hash drift", " ".join(result["warnings"]))

    def test_confirmatory_bindings_and_experiment_plan_drift(self):
        self.validated()
        with self.assertRaisesRegex(ValueError, "paper_sha256"):
            execution.prepare_execution(self.project, self.run_id, "confirmatory", self.config,
                {"experiment_plan_sha256": execution._hash(self.experiment_plan)}, {"experiment_plan": self.experiment_plan})
        with self.assertRaisesRegex(ValueError, "does not match"):
            execution.prepare_execution(self.project, self.run_id, "confirmatory", self.config,
                {"experiment_plan_sha256": "c" * 64, "paper_sha256": "b" * 64}, {"experiment_plan": self.experiment_plan})
        plan = self.prepare("confirmatory")
        write_json_atomic((self.project / plan["plan_path"]).parent / "experiment-plan.json", {"seeds": [999]})
        with patch.object(execution.subprocess, "Popen") as start:
            result = self.execute(plan)
            start.assert_not_called()
        self.assertFalse(result["verified"])

    def test_missing_confirmatory_metrics_never_reuses_validation_files(self):
        self.put("metrics.json", '{"rows":[{"value":99}]}')
        self.put("experiment.py", "print('no new metrics')\n")
        self.validated()
        result = self.execute(self.prepare("confirmatory"))
        self.assertFalse(result["verified"])
        self.assertEqual(result["metrics"], {"rows": []})

    def test_invalid_json_rows_and_nonfinite_metrics_are_rejected(self):
        for text in ("not json", '{"rows":[]}', '{"rows":[{"value":1}]}',
                     '{"rows":[{"rq_id":"r","method":"m","dataset":"d","condition":"c","metric":"x","unit":"u","seed":1,"value":NaN}]}',
                     '{"rows":[{"rq_id":"r","method":"m","dataset":"d","condition":"c","metric":"x","unit":"u","seed":1,"value":true}]}'):
            with self.subTest(text=text):
                self.put("experiment.py", "import pathlib,sys\n(pathlib.Path(sys.argv[1])/'metrics.json').write_text(%r)\n" % text)
                self.validated()
                result = self.execute(self.prepare("confirmatory"))
                self.assertFalse(result["verified"])
                self.assertEqual(result["metrics"], {"rows": []})

    def test_metrics_rejects_plan_outside_rows_and_duplicates(self):
        plan = {"seeds": [1], "cells": [{"rq_id": "RQ-1", "method": "baseline", "dataset": "toy",
                "condition": "default", "split_id": "default", "metric": "score", "unit": "ratio"}],
                "rq_designs": [{"rq_id": "RQ-1", "answerability": {"result_table": {"row_key": ["method"]}}}]}
        row = {"rq_id": "RQ-1", "method": "baseline", "dataset": "toy", "condition": "default",
               "metric": "score", "unit": "ratio", "seed": 1, "value": 0.5}
        path = self.root / "metrics.json"
        for rows in ([dict(row, method="invented")], [row, dict(row)], [dict(row, seed=2)]):
            with self.subTest(rows=rows):
                write_json_atomic(path, {"rows": rows})
                with self.assertRaises(execution.ResearchFlowExecutionError):
                    execution._metrics(path, plan, {})

    def test_metrics_allows_distinct_group_rows_and_requires_declared_columns(self):
        plan = {"seeds": [1], "cells": [{"rq_id": "RQ-1", "method": "baseline", "dataset": "toy",
                "condition": "default", "split_id": "default", "metric": "score", "unit": "ratio"}],
                "rq_designs": [{"rq_id": "RQ-1", "answerability": {"result_table": {"row_key": ["method", "group_name"]}}}]}
        row = {"rq_id": "RQ-1", "method": "baseline", "dataset": "toy", "condition": "default",
               "metric": "score", "unit": "ratio", "seed": 1, "value": 0.5}
        path = self.root / "metrics.json"
        write_json_atomic(path, {"rows": [dict(row, group_name="A"), dict(row, group_name="B")]})
        self.assertEqual(len(execution._metrics(path, plan, {"output_columns": ["group_name"]})["rows"]), 2)
        write_json_atomic(path, {"rows": [row]})
        with self.assertRaisesRegex(execution.ResearchFlowExecutionError, "output_columns"):
            execution._metrics(path, plan, {"output_columns": ["group_name"]})

    def test_missing_backends_and_repository_are_honest_and_never_probed_by_process(self):
        with patch.object(execution.subprocess, "Popen") as start:
            for backend in ("opencode", "dsh-headless"):
                plan = self.prepare(config={"backend": backend, "repository_path": "inputs/repo"})
                self.assertEqual(plan["status"], "needs_environment")
                self.assertFalse(plan["executable_available"])
                result = self.execute(plan)
                self.assertFalse(result["verified"])
            no_repo = self.prepare(config={"backend": "command", "command": [sys.executable, "--version"]})
            self.assertEqual(no_repo["status"], "needs_input")
            start.assert_not_called()

    def test_github_clone_falls_back_to_codeload_zip(self):
        attempt = self.root / "attempt"
        attempt.mkdir()
        workspace = self.root / "workspace"
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr("repo-main/README.md", "fallback repository\n")
            archive.writestr("repo-main/src/module.py", "VALUE = 1\n")
        plan = {"repository": {"url": "https://github.com/example/repo"}, "allow_network": True}

        def fail_clone(args, label):
            raise execution.ResearchFlowExecutionError("simulated clone failure")

        with patch.object(execution, "urlopen", return_value=io.BytesIO(payload.getvalue())):
            commit, snapshot, mode = execution._checkout_github(self.project, attempt, plan, workspace, fail_clone)
        self.assertEqual(commit, "")
        self.assertEqual(mode, "codeload_zip:main")
        self.assertTrue((workspace / "README.md").is_file())
        self.assertTrue((workspace / "src" / "module.py").is_file())
        self.assertEqual(json.loads((attempt / "github-download.json").read_text(encoding="utf-8"))["mode"], "codeload_zip")
        self.assertTrue(snapshot)

    def test_explicit_github_only_and_no_prepare_clone(self):
        for url in ("https://user:token@github.com/a/b", "https://github.com/a/b?x=1", "https://github.com/a/b#main",
                    "http://github.com/a/b", "https://example.com/a/b", "https://github.com/a/b/tree/main"):
            with self.assertRaises(ValueError):
                self.prepare(config=dict(self.config, repository_path=None, repository_url=url))
        with patch.object(execution.subprocess, "Popen") as start:
            plan = self.prepare(config=dict(self.config, repository_path=None, repository_url="https://github.com/owner/repo"))
            self.assertEqual(plan["status"], "needs_input")
            result = self.execute(plan)
            self.assertFalse(result["verified"])
            start.assert_not_called()

    def test_explicit_headless_model_environment_redacted_not_forwarded(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "controlled-test-secret", "UNRELATED_SECRET": "must-not-leak"}):
            plan = self.prepare(config=dict(self.config, headless_env_names=["OPENAI_API_KEY"]))
            result = self.execute(plan)
        self.assertTrue(result["verified"], result)
        attempt = (self.project / result["paths"]["receipt"]).parent
        log = (attempt / "headless.stdout.log").read_text(encoding="utf-8")
        self.assertIn("[REDACTED]", log)
        for path in attempt.glob("*.json"):
            self.assertNotIn("controlled-test-secret", path.read_text(encoding="utf-8"))
        validation = execution._json(self.project / result["paths"]["output_dir"] / "validation.json")
        self.assertFalse(validation["model_key_present"])
        with self.assertRaisesRegex(ValueError, "environment"):
            self.prepare(config=dict(self.config, headless_env_names=["PYTHONPATH"]))

    def test_actual_harness_hint_and_tree_limits(self):
        write_json_atomic(self.repo / "harness.json", self.harness)
        plan = self.prepare()
        self.assertEqual(plan["harness"], self.harness)
        with patch.object(execution, "MAX_TREE_FILES", 1):
            with self.assertRaisesRegex(ValueError, "limits"):
                self.prepare()
        for timeout in (0, 9, 3601, "60", True):
            with self.assertRaisesRegex(ValueError, "timeout_seconds"):
                self.prepare(config=dict(self.config, timeout_seconds=timeout))

    def test_shell_and_relative_executables_are_not_supported(self):
        for command in (["bash", "-c", "true"], ["cmd.exe", "/c", "ver"], ["pip", "install", "example"]):
            with self.assertRaises(ValueError):
                self.prepare(config=dict(self.config, command=command))
        plan = self.prepare(config=dict(self.config, command=["./python", "--version"]))
        self.assertEqual(plan["status"], "needs_environment")

    def test_declared_command_path_escape_fails(self):
        self.harness["validation_command"] = [sys.executable, "../outside.py", "{output_dir}"]
        self.save_harness()
        result = self.execute(self.prepare())
        self.assertFalse(result["verified"])
        self.assertIn("path argument escapes", " ".join(result["warnings"]))

    def test_gate_commands_cannot_be_registered_as_adapters(self):
        for action in ("local-approve", "sweep-approve", "claim", "sign"):
            with self.assertRaisesRegex(ValueError, "gate/signature"):
                self.prepare(config=dict(self.config, command=[sys.executable, "-m", "research_agent", "experiment", action]))

    def test_python_alias_is_resolved_without_cwd(self):
        impostor = self.root / Path(sys.executable).name
        impostor.write_bytes(b"impostor")
        with patch.dict(os.environ, {"PATH": os.pathsep.join([".", str(Path(sys.executable).parent)])}), patch("pathlib.Path.cwd", return_value=self.root):
            self.assertEqual(Path(execution._resolve_executable("python")), Path(sys.executable).resolve())

    def test_executable_resolution_drift_is_not_authorized_by_basename(self):
        plan = self.prepare()
        original_expand = execution._expand
        def changed(argv, variables):
            result = original_expand(argv, variables)
            result[0] = str(self.root / "different-python.exe")
            return result
        with patch.object(execution, "_expand", side_effect=changed), patch.object(execution.subprocess, "Popen") as start:
            result = self.execute(plan)
            start.assert_not_called()
        self.assertFalse(result["verified"])
        self.assertIn("resolution drift", " ".join(result["warnings"]))

    def test_active_pointer_cannot_escape(self):
        plan = self.prepare()
        pointer = (self.project / plan["plan_path"]).parent.parent / "active-plan.json"
        write_json_atomic(pointer, {"attempt_id": "../elsewhere", "plan_sha256": plan["plan_sha256"]})
        with patch.object(execution.subprocess, "Popen") as start:
            self.assertFalse(execution.ingest_prepared(self.project, self.run_id, "validation")["verified"])
            with self.assertRaises(ValueError):
                self.execute(plan)
            start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
