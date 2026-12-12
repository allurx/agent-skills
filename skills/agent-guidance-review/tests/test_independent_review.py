"""Regression cases for the independent reviewer's isolation checks and diagnostics."""

import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import independent_review


MEMORY_RULE = (
    "- 我明确授权在后续任务全过程中，按相关性和实际复用价值自动读取、新增、更新、合并和删除记忆。"
    "该授权持续有效，直到我撤销，范围内无需逐条重复询问。执行时遵守“记忆维护”的要求。"
)
OTHER_RULE = (
    "- 全面的设计与用户体验审查以目标用户在实际环境中清楚、顺畅、可靠地完成任务为判断基准，"
    "结合项目定位和已确认范围，主动确定应覆盖的页面类型、操作链、状态和使用环境，"
    "不因用户未逐项点名而遗漏适用的响应式布局、移动端适配或可访问性检查。"
)


def message(role, text):
    return {"type": "message", "role": role, "content": [{"type": "input_text", "text": text}]}


class ReviewCommandTests(unittest.TestCase):
    def test_approval_config_reaches_probe_exec_and_resume(self):
        thread_id = "40781091-aaab-4af3-948e-e1445d925655"
        argv = ["review", "run", "--model", "test-model", "--global-file", "AGENTS.md", "--skills-dir", "skills"]

        def run_cli(args, **kwargs):
            if "debug" in args:
                output = json.dumps([message("user", args[-1])])
            else:
                events = [
                    {"type": "thread.resumed" if "resume" in args else "thread.started", "thread_id": thread_id},
                    {"type": "item.completed", "item": {"type": "agent_message", "text": "answer"}},
                    {"type": "turn.completed"},
                ]
                output = "\n".join(map(json.dumps, events))
            return subprocess.CompletedProcess(args, 0, stdout=output.encode())

        # Exercise the actual CLI argument construction without a login or session files.
        profile = patch.multiple(
            independent_review,
            command=Mock(return_value=["codex"]),
            verify_login=Mock(),
            source_files=Mock(return_value=[("AGENTS.md", "rules")]),
            verify=Mock(return_value={}),
        )
        streams = patch.multiple(sys, argv=argv, stdin=io.TextIOWrapper(io.BytesIO(b"goal")), stdout=io.StringIO())
        with profile, streams, patch.object(subprocess, "run", side_effect=run_cli) as cli:
            self.assertEqual(independent_review.main(), 0)

        probe, first, second = [call.args[0] for call in cli.call_args_list]
        self.assertIn("prompt-input", probe)
        self.assertIn("exec", first)
        self.assertIn("resume", second)
        for args in (probe, first, second):
            configs = [value for flag, value in zip(args, args[1:]) if flag == "-c"]
            self.assertEqual([c for c in configs if c.startswith("approval_policy=")], ['approval_policy="never"'])


class RecordedContextTests(unittest.TestCase):
    def setUp(self):
        self.context = {"model": "test-model", "effort": "high", "sandbox_policy": {"type": "read-only"},
                        "approval_policy": "never"}

    def verify(self, *turns, effort="high"):
        rows = [{"type": "session_meta", "payload": {"id": "test-thread"}}]
        for contexts in turns:
            rows.extend({"type": "turn_context", "payload": ctx} for ctx in contexts)
            rows.extend([
                {"type": "response_item", "payload": message("user", "goal")},
                {"type": "response_item", "payload": message("assistant", "answer")},
                {"type": "event_msg", "payload": {"type": "task_complete"}},
            ])

        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "sessions" / "test-thread.jsonl"
            log.parent.mkdir()
            log.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            return independent_review.verify(Path(tmp), "test-thread", [("goal", "answer")] * len(turns),
                                             "test-model", effort, [])

    def test_approval_drift_is_rejected_even_if_a_later_record_matches(self):
        changed = dict(self.context, approval_policy="on-request", cwd="private fixture")
        with self.assertRaises(ValueError) as error:
            self.verify([self.context], [changed, self.context])
        diagnostic = str(error.exception)
        self.assertIn("Turn 2", diagnostic)
        self.assertIn("approval_policy expected never, got on-request", diagnostic)
        self.assertNotIn("model", diagnostic)
        self.assertNotIn("private fixture", diagnostic)

    def test_reports_all_mismatches_without_dumping_structured_data(self):
        changed = {"model": "other", "effort": "low", "approval_policy": {"custom": "private fixture"},
                   "sandbox_policy": {"type": "workspace-write", "writable_roots": ["private fixture"]}}
        with self.assertRaises(ValueError) as error:
            self.verify([changed])
        diagnostic = str(error.exception)
        self.assertIn("model expected test-model, got other", diagnostic)
        self.assertIn("effort expected high, got low", diagnostic)
        self.assertIn("sandbox_policy.type expected read-only, got workspace-write", diagnostic)
        self.assertIn("approval_policy expected never", diagnostic)
        self.assertNotIn("private fixture", diagnostic)

    def test_missing_record_or_required_policy_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "turn_context"):
            self.verify([])
        del self.context["approval_policy"]
        with self.assertRaisesRegex(ValueError, "approval_policy expected never, got <missing>"):
            self.verify([self.context])

    def test_effort_is_required_only_when_requested(self):
        del self.context["effort"]
        self.assertEqual(self.verify([self.context], effort=None)["verified_turns"], 1)
        with self.assertRaisesRegex(ValueError, "effort expected high, got <missing>"):
            self.verify([self.context])


class TurnDiagnosticTests(unittest.TestCase):
    def test_cli_failure_reports_stage_and_only_an_available_thread_id(self):
        thread_id = "40781091-aaab-4af3-948e-e1445d925655"
        started = json.dumps({"type": "thread.started", "thread_id": thread_id}).encode()
        private_text = b"private fixture output"
        cases = [
            (None, b"", "First turn", False),
            (None, started + b"\n" + private_text, "First turn", True),
            (thread_id, b"", "Second turn", True),
        ]
        for resume_id, stdout, stage, has_id in cases:
            with self.subTest(resume_id=resume_id, stdout=stdout):
                result = subprocess.CompletedProcess([], 7, stdout=stdout, stderr=private_text)
                with patch.object(subprocess, "run", return_value=result), self.assertRaises(ValueError) as error:
                    independent_review.execute_turn(["codex"], {}, Path("."), "goal", resume_id)
                diagnostic = str(error.exception)
                self.assertIn(stage, diagnostic)
                self.assertIn("exit 7", diagnostic)
                self.assertEqual(has_id, thread_id in diagnostic)
                self.assertNotIn(private_text.decode(), diagnostic)


class StartupIsolationTests(unittest.TestCase):
    def probe(self, *context, sources=None, references=()):
        marker = "test-review-start"
        messages = [
            message("user", "<environment_context>neutral fixture</environment_context>"),
            *context,
            message("user", marker),
        ]
        if sources is None:
            sources = [("AGENTS.md", MEMORY_RULE + "\n" + OTHER_RULE)]
        result = subprocess.CompletedProcess([], 0, stdout=json.dumps(messages).encode())
        with patch.object(subprocess, "run", return_value=result):
            independent_review.startup_probe(["codex"], {}, Path("."), sources, marker, references)

    def test_neutral_memory_heading_is_allowed(self):
        self.probe(message("developer", "## Memory\nThis example documents how a program allocates memory."))

    def test_untagged_rule_is_detected_even_with_a_longer_source_rule(self):
        with self.assertRaises(ValueError):
            self.probe(message("developer", MEMORY_RULE))

    def test_structured_personal_context_is_rejected(self):
        for tag in ("user_instructions", "skills_instructions"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                self.probe(message("developer", f"<{tag}>Private fixture</{tag}>"))

    def test_unexpected_user_message_is_rejected(self):
        with self.assertRaises(ValueError):
            self.probe(message("user", "Notes from an earlier conversation."))

    def test_personal_skill_description_in_a_catalog_is_detected(self):
        description = "Check whether an exported report still matches its source for this personal workflow."
        source = '---\nname: report-review\ndescription: "' + description + '"\n---'
        catalog = "## Available skills\n- report-review: " + description
        with self.assertRaisesRegex(ValueError, "report-review"):
            self.probe(message("developer", catalog), sources=[("report-review", source)])

    def test_shared_code_examples_do_not_identify_personal_guidance(self):
        code = "from pathlib import PureWindowsPath"
        reference = ("helper.py", code + "\nprint(PureWindowsPath('.'))")
        instructions = MEMORY_RULE + "\n```python\n" + code + "\n```"
        self.probe(message("developer", code), sources=[("AGENTS.md", instructions)], references=[reference])


if __name__ == "__main__":
    unittest.main()
