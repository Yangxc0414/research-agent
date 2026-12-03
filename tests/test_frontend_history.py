import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "web" / "src"


class RuntimeHistoryContractTest(unittest.TestCase):
    def test_messages_and_runtime_artifacts_carry_provenance(self):
        types = (WEB / "domain" / "types.ts").read_text(encoding="utf-8")
        self.assertIn('HistoryOrigin = "teaching" | "recorded_run" | "live_run"', types)
        self.assertIn("origin?: HistoryOrigin", types)
        self.assertIn("data?: Record<string, unknown>", types)
        self.assertIn("sha256?: string", types)

    def test_live_run_archives_old_transcript_and_keeps_all_events(self):
        store = (WEB / "state" / "workspaceStore.ts").read_text(encoding="utf-8")
        self.assertIn("transcriptOrigin(item)", store)
        self.assertIn("replay: undefined", store)
        self.assertIn('"live_run" as const', store)
        self.assertNotIn(".slice(-40)", store)
        self.assertIn('"stage_complete", "stage_reused"', store)
        self.assertEqual(store.count("data: event.data"), 2)
        flow = (WEB / "components" / "FlowDemo.tsx").read_text(encoding="utf-8")
        self.assertIn("activeTranscript(selectedTask)", flow)
        self.assertIn("withRecordedOrigin(seedEseStudy())", store)
        self.assertIn("artifactErrors", store)

    def test_conversation_separates_prior_history_and_names_basis(self):
        conversation = (WEB / "components" / "Conversation.tsx").read_text(encoding="utf-8")
        self.assertIn("history-basis", conversation)
        self.assertIn("prior-history", conversation)
        self.assertIn("真实运行产物回放", conversation)
        self.assertIn("教学演示历史", conversation)
        self.assertIn("问句与总结为整理", conversation)
        self.assertIn("readOnly", conversation)
        self.assertIn('{runtimeCard ? "运行" : "回放"}', conversation)

    def test_history_view_uses_real_events_and_hashes_without_inventing_model_text(self):
        component = (WEB / "components" / "RuntimeHistory.tsx").read_text(encoding="utf-8")
        helper = (WEB / "domain" / "runtimeHistory.ts").read_text(encoding="utf-8")
        self.assertIn("buildRuntimeHistory", component)
        self.assertIn("artifact.sha256.slice(0, 12)", component)
        self.assertIn("API 默认不保存模型正文", component)
        self.assertIn("artifactOrigin", helper)
        self.assertIn('return "human"', helper)
        self.assertIn('return "execution"', helper)

    def test_seeded_transcripts_get_immutable_origin(self):
        seed = (WEB / "domain" / "seed.ts").read_text(encoding="utf-8")
        self.assertIn("withRecordedOrigin", seed)
        self.assertIn('origin: "teaching"', seed)
        self.assertIn('].map(withRecordedOrigin)', seed)

    def test_runtime_artifact_manifest_computes_sha256(self):
        jobs = (ROOT / "research_agent" / "runtime" / "jobs.py").read_text(encoding="utf-8")
        self.assertIn("sha256_file(resolved)", jobs)
        self.assertIn('"sha256": digest', jobs)

    def test_default_source_is_not_guessed_from_language(self):
        snapshot = (WEB / "domain" / "runtimeSnapshot.ts").read_text(encoding="utf-8")
        self.assertIn('export function defaultRuntimeSource(_task: ResearchTask): RuntimeSource {\n  return "fixture";', snapshot)


if __name__ == "__main__":
    unittest.main()
