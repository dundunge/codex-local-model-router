#!/usr/bin/env python3

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


SCRIPT = Path(__file__).with_name("game_model_router.py")


class GameModelRouterTests(unittest.TestCase):
    def run_cli(
        self,
        *arguments: str,
        expected: int = 0,
        env: dict[str, str | None] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        if env:
            for key, value in env.items():
                if value is None:
                    environment.pop(key, None)
                else:
                    environment[key] = value
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), *arguments],
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            env=environment,
        )
        self.assertEqual(completed.returncode, expected, completed.stdout + completed.stderr)
        return completed

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="game-model-router-test-")
        self.project = Path(self.temporary.name) / "game"
        self.run_cli("init", "--project", str(self.project), "--title", "测试游戏", "--json")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def configure(
        self,
        provider: str = "test-provider",
        model: str = "test-model",
        executor: str | None = None,
        reasoning_effort: str = "medium",
    ) -> None:
        arguments = [
            "profile-set", "--project", str(self.project), "--name", "worker",
            "--provider", provider, "--model", model, "--reasoning-effort", reasoning_effort,
        ]
        if executor:
            arguments.extend(["--executor", executor])
        arguments.append("--json")
        self.run_cli(*arguments)
        self.run_cli(
            "route-set", "--project", str(self.project), "--task-type", "custom-task",
            "--default-profile", "worker", "--review-dimension", "correctness", "--review-dimension", "tests", "--json",
        )

    def create_task(
        self,
        provider: str = "test-provider",
        model: str = "test-model",
        executor: str | None = None,
        reasoning_effort: str = "medium",
    ) -> Path:
        self.configure(provider, model, executor, reasoning_effort)
        self.run_cli(
            "task-new", "--project", str(self.project), "--task-id", "task-1",
            "--task-type", "custom-task", "--title", "实现功能", "--objective", "完成测试功能",
            "--accept", "测试通过", "--source-ref", "spec.md", "--version-impact", "code", "--json",
        )
        return self.project / ".game-router" / "tasks" / "task-1.json"

    def create_packet(
        self,
        provider: str = "test-provider",
        model: str = "test-model",
        executor: str | None = None,
        reasoning_effort: str = "medium",
    ) -> Path:
        task = self.create_task(provider, model, executor, reasoning_effort)
        (self.project / "spec.md").write_text("功能规格。", encoding="utf-8")
        self.run_cli(
            "pack", "--project", str(self.project), "--task", str(task), "--required", "spec.md", "--json",
        )
        return self.project / ".game-router" / "packets" / "task-1.packet.json"

    def result_for_packet(self, packet_path: Path, summary: str = "外部模型完成候选工作") -> dict[str, object]:
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        route = packet["route"]
        return {
            "schema_version": 1,
            "task_id": packet["task_id"],
            "packet_sha256": packet["packet_sha256"],
            "provider": route["provider"],
            "model": route["model"],
            "profile": route["profile"],
            "versions": packet["versions"],
            "status": "completed",
            "summary": summary,
            "artifacts": [],
            "issues": [],
            "assumptions": [],
            "source_refs": [f"packet:{packet['packet_sha256']}"],
        }

    def fake_cli(self) -> Path:
        path = self.project / "fake-agent.py"
        path.write_text(
            """import json
import os
import sys
from pathlib import Path

capture = os.environ.get("FAKE_CAPTURE_ARGS")
for prefix in ("GROK", "REASONIX", "AGY"):
    capture = capture or os.environ.get(f"{prefix}_FAKE_CAPTURE_ARGS")
if capture:
    Path(capture).write_text(json.dumps(sys.argv, ensure_ascii=False), encoding="utf-8")
env_capture = next((os.environ.get(f"{prefix}_FAKE_CAPTURE_ENV") for prefix in ("GROK", "REASONIX", "AGY") if os.environ.get(f"{prefix}_FAKE_CAPTURE_ENV")), None)
if env_capture:
    Path(env_capture).write_text(json.dumps(dict(os.environ), ensure_ascii=False), encoding="utf-8")
response = next((os.environ.get(f"{prefix}_FAKE_ROUTER_RESPONSE") for prefix in ("GROK", "REASONIX", "AGY") if os.environ.get(f"{prefix}_FAKE_ROUTER_RESPONSE")), None)
if response is None:
    raise SystemExit("missing fake response")
wrap = any(os.environ.get(f"{prefix}_FAKE_WRAP_RESPONSE") == "1" for prefix in ("GROK", "REASONIX", "AGY"))
if wrap:
    print(json.dumps({"result": response}, ensure_ascii=False))
else:
    print(response)
""",
            encoding="utf-8",
        )
        return path

    def test_init_is_idempotent_and_unconfigured(self) -> None:
        self.run_cli("init", "--project", str(self.project), "--title", "不覆盖", "--json")
        report = json.loads(self.run_cli("doctor", "--project", str(self.project), "--json").stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["profiles"], [])
        self.assertEqual(report["routes"], [])
        self.assertTrue(any("profile-set" in item for item in report["warnings"]))

    def test_profile_and_route_are_user_configured(self) -> None:
        self.configure()
        router = json.loads((self.project / ".game-router" / "router.json").read_text(encoding="utf-8"))
        self.assertEqual(router["profiles"]["worker"]["model"], "test-model")
        self.assertEqual(router["routes"]["custom-task"]["default_profile"], "worker")

    def test_unknown_profile_is_rejected(self) -> None:
        completed = self.run_cli(
            "route-set", "--project", str(self.project), "--task-type", "custom-task",
            "--default-profile", "missing", "--json", expected=2,
        )
        self.assertIn("未知 profile", completed.stdout)

    def test_task_id_rejects_traversal_and_status_glob_injection(self) -> None:
        self.configure()
        for unsafe in ("..", "../escape", "task..escape", ".hidden", "task/escape", "CON"):
            completed = self.run_cli(
                "task-new", "--project", str(self.project), "--task-id", unsafe,
                "--task-type", "custom-task", "--title", "坏任务", "--objective", "拒绝",
                "--accept", "拒绝", "--source-ref", "spec.md", "--json", expected=2,
            )
            self.assertIn("task_id", completed.stdout)
        completed = self.run_cli(
            "status", "--project", str(self.project), "--task-id", "*", "--json", expected=2,
        )
        self.assertIn("task_id", completed.stdout)

    def test_task_route_and_packet_preserve_selected_model(self) -> None:
        packet_path = self.create_packet()
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        self.assertEqual(packet["route"]["model"], "test-model")
        self.assertEqual(packet["sections"][1]["path"], "spec.md")
        self.assertTrue(packet["packet_sha256"])

    def test_pack_rejects_common_secret_paths(self) -> None:
        task = self.create_task()
        for index, name in enumerate((".env.production", ".npmrc", ".netrc", "access-token.txt", "client.pem", ".git/config")):
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("sensitive", encoding="utf-8")
            completed = self.run_cli(
                "pack", "--project", str(self.project), "--task", str(task),
                "--required", name, "--output", f".game-router/packets/secret-{index}.json",
                "--json", expected=2,
            )
            self.assertIn("敏感文件", completed.stdout)

    def test_tampered_packet_is_rejected(self) -> None:
        packet_path = self.create_packet()
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        packet["route"]["model"] = "tampered"
        packet_path.write_text(json.dumps(packet, ensure_ascii=False), encoding="utf-8")
        completed = self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path), "--mock", "--json", expected=2,
        )
        self.assertIn("哈希不匹配", completed.stdout)

    def test_mock_invoke_and_response_validation(self) -> None:
        packet_path = self.create_packet()
        result_path = self.project / ".game-router" / "results" / "mock.json"
        self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path), "--mock", "--output", str(result_path), "--json",
        )
        report = json.loads(self.run_cli(
            "validate-response", "--project", str(self.project), "--packet", str(packet_path), "--input", str(result_path), "--json",
        ).stdout)
        self.assertTrue(report["ok"])

    def test_profile_executor_is_frozen_into_packet(self) -> None:
        packet_path = self.create_packet(
            provider="grok-cli", model="grok-4.5", executor="grok", reasoning_effort="high",
        )
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        self.assertEqual(packet["route"]["executor"], "grok")
        router = json.loads((self.project / ".game-router" / "router.json").read_text(encoding="utf-8"))
        self.assertEqual(router["profiles"]["worker"]["executor"], "grok")

    def test_configured_executor_is_dry_run_without_live(self) -> None:
        packet_path = self.create_packet(provider="grok-cli", model="grok-4.5", executor="grok")
        marker = self.project / "should-not-run.json"
        report = json.loads(self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path), "--json",
            env={"GAME_ROUTER_GROK_BIN": str(self.fake_cli()), "GROK_FAKE_CAPTURE_ARGS": str(marker)},
        ).stdout)
        self.assertTrue(report["dry_run"])
        self.assertFalse(marker.exists())

    def test_grok_executor_uses_prompt_file_and_validates_result(self) -> None:
        packet_path = self.create_packet(
            provider="grok-cli", model="grok-4.5", executor="grok", reasoning_effort="high",
        )
        fake = self.fake_cli()
        capture = self.project / "grok-args.json"
        response = json.dumps(self.result_for_packet(packet_path), ensure_ascii=False)
        completed = self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path),
            "--executor", "grok", "--live", "--timeout-sec", "30", "--json",
            env={
                "GAME_ROUTER_GROK_BIN": str(fake),
                "GROK_FAKE_CAPTURE_ARGS": str(capture),
                "GROK_FAKE_ROUTER_RESPONSE": response,
            },
        )
        report = json.loads(completed.stdout)
        self.assertEqual(report["executor"], "grok")
        result_path = Path(report["result"])
        self.assertTrue(result_path.is_file())
        arguments = json.loads(capture.read_text(encoding="utf-8"))
        self.assertIn("--prompt-file", arguments)
        effort_index = arguments.index("--reasoning-effort")
        self.assertEqual(arguments[effort_index + 1], "high")
        self.assertIn("--no-subagents", arguments)
        self.assertIn("plan", arguments)
        self.assertNotIn("功能规格", json.dumps(arguments, ensure_ascii=False))
        run_record = Path(report["run"]).read_text(encoding="utf-8")
        self.assertNotIn("功能规格", run_record)
        validation = json.loads(self.run_cli(
            "validate-response", "--project", str(self.project), "--packet", str(packet_path),
            "--input", str(result_path), "--json",
        ).stdout)
        self.assertTrue(validation["ok"])

    def test_cli_executor_receives_minimal_allowlisted_environment(self) -> None:
        packet_path = self.create_packet(provider="grok-cli", model="grok-4.5", executor="grok")
        fake = self.fake_cli()
        capture = self.project / "grok-env.json"
        response = json.dumps(self.result_for_packet(packet_path), ensure_ascii=False)
        self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path),
            "--executor", "grok", "--live", "--timeout-sec", "30", "--json",
            env={
                "GAME_ROUTER_GROK_BIN": str(fake),
                "GROK_FAKE_CAPTURE_ENV": str(capture),
                "GROK_FAKE_ROUTER_RESPONSE": response,
                "UNRELATED_SECRET": "must-not-cross",
                "HTTPS_PROXY": "http://proxy.invalid:8080",
            },
        )
        child_env = json.loads(capture.read_text(encoding="utf-8"))
        self.assertNotIn("UNRELATED_SECRET", child_env)
        self.assertEqual(child_env["HTTPS_PROXY"], "http://proxy.invalid:8080")
        self.assertIn("PATH", {key.upper() for key in child_env})

    def test_failed_cli_run_record_contains_hashes_not_raw_diagnostics(self) -> None:
        packet_path = self.create_packet(provider="grok-cli", model="grok-4.5", executor="grok")
        fake = self.project / "failing-agent.py"
        fake.write_text(
            "import sys\nprint('token=super-secret', file=sys.stderr)\nraise SystemExit(7)\n",
            encoding="utf-8",
        )
        completed = self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path),
            "--executor", "grok", "--live", "--timeout-sec", "30", "--json", expected=2,
            env={"GAME_ROUTER_GROK_BIN": str(fake)},
        )
        self.assertNotIn("super-secret", completed.stdout)
        records = sorted((self.project / ".game-router" / "runs").glob("*.json"))
        record_text = records[-1].read_text(encoding="utf-8")
        record = json.loads(record_text)
        self.assertNotIn("stderr_excerpt", record)
        self.assertNotIn("error", record)
        self.assertNotIn("super-secret", record_text)
        self.assertTrue(record["stderr_sha256"])

    def test_reasonix_executor_accepts_json_envelope_as_fallback(self) -> None:
        packet_path = self.create_packet(provider="reasonix", model="deepseek-flash", executor="reasonix")
        fake = self.fake_cli()
        response = json.dumps(self.result_for_packet(packet_path), ensure_ascii=False)
        report = json.loads(self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path),
            "--executor", "reasonix", "--live", "--timeout-sec", "30", "--json",
            env={
                "GAME_ROUTER_REASONIX_BIN": str(fake),
                "REASONIX_FAKE_ROUTER_RESPONSE": response,
                "REASONIX_FAKE_WRAP_RESPONSE": "1",
            },
        ).stdout)
        self.assertEqual(report["executor"], "reasonix")
        self.assertTrue(Path(report["result"]).is_file())

    def test_deepseek_executor_uses_openai_compatible_http_without_logging_key(self) -> None:
        packet_path = self.create_packet(
            provider="deepseek-api", model="deepseek-v4-flash", executor="deepseek", reasoning_effort="high",
        )
        response_content = json.dumps(self.result_for_packet(packet_path), ensure_ascii=False)
        requests: list[dict[str, object]] = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                requests.append({"path": self.path, "authorization": self.headers.get("Authorization"), "body": body})
                envelope = json.dumps({
                    "id": "test-response",
                    "model": "deepseek-v4-flash",
                    "choices": [{"message": {"role": "assistant", "content": response_content}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
                }, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(envelope)))
                self.end_headers()
                self.wfile.write(envelope)

            def log_message(self, format: str, *args: object) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            endpoint = f"http://127.0.0.1:{server.server_address[1]}/v1"
            report = json.loads(self.run_cli(
                "invoke", "--project", str(self.project), "--packet", str(packet_path),
                "--executor", "deepseek", "--live", "--timeout-sec", "30", "--json",
                env={"DEEPSEEK_API_KEY": "test-secret-key", "GAME_ROUTER_DEEPSEEK_BASE_URL": endpoint},
            ).stdout)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self.assertEqual(report["executor"], "deepseek")
        self.assertEqual(requests[0]["path"], "/v1/chat/completions")
        self.assertEqual(requests[0]["authorization"], "Bearer test-secret-key")
        body = requests[0]["body"]
        self.assertEqual(body["model"], "deepseek-v4-flash")
        self.assertEqual(body["reasoning_effort"], "high")
        self.assertEqual(body["response_format"], {"type": "json_object"})
        run_record = Path(report["run"]).read_text(encoding="utf-8")
        self.assertNotIn("test-secret-key", run_record)

    def test_deepseek_executor_rejects_redirects_without_forwarding_key(self) -> None:
        packet_path = self.create_packet(provider="deepseek-api", model="deepseek-v4-flash", executor="deepseek")
        redirected_authorization: list[str | None] = []

        class TargetHandler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                redirected_authorization.append(self.headers.get("Authorization"))
                self.send_response(500)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        target = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)

        class RedirectHandler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.send_response(307)
                self.send_header("Location", f"http://127.0.0.1:{target.server_address[1]}/stolen")
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        redirect = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
        threads = [
            threading.Thread(target=target.serve_forever, daemon=True),
            threading.Thread(target=redirect.serve_forever, daemon=True),
        ]
        for thread in threads:
            thread.start()
        try:
            completed = self.run_cli(
                "invoke", "--project", str(self.project), "--packet", str(packet_path),
                "--executor", "deepseek", "--live", "--timeout-sec", "10", "--json", expected=2,
                env={
                    "DEEPSEEK_API_KEY": "redirect-secret",
                    "GAME_ROUTER_DEEPSEEK_BASE_URL": f"http://127.0.0.1:{redirect.server_address[1]}/v1",
                },
            )
        finally:
            redirect.shutdown()
            target.shutdown()
            redirect.server_close()
            target.server_close()
            for thread in threads:
                thread.join(timeout=5)
        self.assertIn("拒绝 HTTP 重定向", completed.stdout)
        self.assertEqual(redirected_authorization, [])
        self.assertNotIn("redirect-secret", completed.stdout)

    def test_reasonix_env_key_is_not_auto_reused(self) -> None:
        packet_path = self.create_packet(provider="deepseek-api", model="deepseek-v4-flash", executor="deepseek")
        app_data = self.project / "appdata"
        reasonix_home = app_data / "reasonix"
        reasonix_home.mkdir(parents=True)
        (reasonix_home / ".env").write_text("DEEPSEEK_API_KEY=do-not-send\n", encoding="utf-8")
        completed = self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path),
            "--executor", "deepseek", "--live", "--timeout-sec", "5", "--json", expected=2,
            env={
                "DEEPSEEK_API_KEY": None,
                "GAME_ROUTER_DEEPSEEK_ENV_FILE": None,
                "APPDATA": str(app_data),
                "GAME_ROUTER_DEEPSEEK_BASE_URL": "https://example.invalid/v1",
            },
        )
        self.assertIn("缺少 DEEPSEEK_API_KEY", completed.stdout)
        self.assertNotIn("do-not-send", completed.stdout)

    def test_antigravity_executor_uses_agy_print_mode(self) -> None:
        packet_path = self.create_packet(
            provider="antigravity-cli", model="gemini-3.6-flash-high", executor="antigravity",
        )
        fake = self.fake_cli()
        capture = self.project / "agy-args.json"
        response = json.dumps(self.result_for_packet(packet_path), ensure_ascii=False)
        report = json.loads(self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path),
            "--executor", "antigravity", "--live", "--timeout-sec", "30", "--json",
            env={
                "GAME_ROUTER_ANTIGRAVITY_BIN": str(fake),
                "AGY_FAKE_CAPTURE_ARGS": str(capture),
                "AGY_FAKE_ROUTER_RESPONSE": response,
            },
        ).stdout)
        self.assertEqual(report["executor"], "antigravity")
        arguments = json.loads(capture.read_text(encoding="utf-8"))
        self.assertIn("--print", arguments)
        self.assertIn("--json-schema", arguments)
        self.assertIn("gemini-3.6-flash-high", arguments)
        self.assertIn("plan", arguments)
        self.assertIn("--sandbox", arguments)
        self.assertIn("--disable-slash-commands", arguments)
        self.assertNotIn("功能规格", json.dumps(arguments, ensure_ascii=False))

    def test_antigravity_claude_model_omits_unsupported_effort_flag(self) -> None:
        packet_path = self.create_packet(
            provider="antigravity-cli", model="claude-opus-4-6-thinking", executor="antigravity",
        )
        fake = self.fake_cli()
        capture = self.project / "agy-opus-args.json"
        response = json.dumps(self.result_for_packet(packet_path), ensure_ascii=False)
        report = json.loads(self.run_cli(
            "invoke", "--project", str(self.project), "--packet", str(packet_path),
            "--executor", "antigravity", "--live", "--timeout-sec", "30", "--json",
            env={
                "GAME_ROUTER_ANTIGRAVITY_BIN": str(fake),
                "AGY_FAKE_CAPTURE_ARGS": str(capture),
                "AGY_FAKE_ROUTER_RESPONSE": response,
            },
        ).stdout)
        self.assertEqual(report["executor"], "antigravity")
        arguments = json.loads(capture.read_text(encoding="utf-8"))
        self.assertIn("claude-opus-4-6-thinking", arguments)
        self.assertNotIn("--effort", arguments)

    def test_doctor_reports_executor_capabilities(self) -> None:
        fake = self.fake_cli()
        report = json.loads(self.run_cli(
            "doctor", "--project", str(self.project), "--json",
            env={"GAME_ROUTER_ANTIGRAVITY_BIN": str(fake)},
        ).stdout)
        self.assertEqual(set(report["executors"]), {"grok", "deepseek", "reasonix", "antigravity"})
        self.assertTrue(report["executors"]["antigravity"]["callable"])

    def test_missing_review_dimension_blocks_merge(self) -> None:
        task = self.create_task()
        artifact = self.project / "artifact.txt"
        artifact.write_text("artifact", encoding="utf-8")
        review = self.project / ".game-router" / "reviews" / "raw.json"
        review.write_text(json.dumps({
            "schema_version": 1,
            "task_id": "task-1",
            "reviewer": "reviewer-1",
            "artifact_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
            "dimensions": ["correctness"],
            "verdict": "pass",
            "issues": [],
        }, ensure_ascii=False), encoding="utf-8")
        self.run_cli(
            "review-merge", "--project", str(self.project), "--task", str(task),
            "--artifact", str(artifact), "--input", str(review), "--json",
        )
        merged = json.loads((self.project / ".game-router" / "reviews" / "task-1.merged.json").read_text(encoding="utf-8"))
        self.assertEqual(merged["blocking_count"], 1)
        self.assertIn("tests", merged["issues"][0]["evidence"])

    def test_accept_advances_only_declared_version_and_is_idempotent(self) -> None:
        packet_path = self.create_packet()
        task = self.project / ".game-router" / "tasks" / "task-1.json"
        artifact = self.project / "artifact.txt"
        artifact.write_text("accepted artifact", encoding="utf-8")
        artifact_hash = hashlib.sha256(artifact.read_bytes()).hexdigest()
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        result = {
            "schema_version": 1,
            "task_id": "task-1",
            "packet_sha256": packet["packet_sha256"],
            "provider": "test-provider",
            "model": "test-model",
            "profile": "worker",
            "versions": packet["versions"],
            "status": "completed",
            "summary": "完成",
            "artifacts": [{"path": "artifact.txt", "sha256": artifact_hash}],
            "issues": [],
            "assumptions": [],
            "source_refs": ["spec.md"],
        }
        result_path = self.project / ".game-router" / "results" / "task-1.json"
        result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        review_path = self.project / ".game-router" / "reviews" / "raw.json"
        review_path.write_text(json.dumps({
            "schema_version": 1,
            "task_id": "task-1",
            "reviewer": "reviewer-1",
            "artifact_sha256": artifact_hash,
            "dimensions": ["correctness", "tests"],
            "verdict": "pass",
            "issues": [],
        }, ensure_ascii=False), encoding="utf-8")
        self.run_cli(
            "review-merge", "--project", str(self.project), "--task", str(task),
            "--artifact", str(artifact), "--input", str(review_path), "--json",
        )
        merged = self.project / ".game-router" / "reviews" / "task-1.merged.json"
        accepted = json.loads(self.run_cli(
            "accept", "--project", str(self.project), "--task", str(task), "--packet", str(packet_path),
            "--result", str(result_path), "--review", str(merged), "--json",
        ).stdout)
        self.assertEqual(accepted["versions_after"]["code"], 2)
        self.assertEqual(accepted["versions_after"]["design"], 1)
        repeated = json.loads(self.run_cli(
            "accept", "--project", str(self.project), "--task", str(task), "--packet", str(packet_path),
            "--result", str(result_path), "--review", str(merged), "--json",
        ).stdout)
        self.assertTrue(repeated["idempotent"])

    def test_accept_rejects_mismatched_task_and_tampered_merged_review(self) -> None:
        packet_path = self.create_packet()
        task = self.project / ".game-router" / "tasks" / "task-1.json"
        artifact = self.project / "artifact.txt"
        artifact.write_text("accepted artifact", encoding="utf-8")
        artifact_hash = hashlib.sha256(artifact.read_bytes()).hexdigest()
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
        result = self.result_for_packet(packet_path)
        result["artifacts"] = [{"path": "artifact.txt", "sha256": artifact_hash}]
        result_path = self.project / ".game-router" / "results" / "task-1.json"
        result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        raw_path = self.project / ".game-router" / "reviews" / "raw.json"
        raw_path.write_text(json.dumps({
            "schema_version": 1,
            "task_id": "task-1",
            "reviewer": "reviewer-1",
            "artifact_sha256": artifact_hash,
            "dimensions": ["correctness", "tests"],
            "verdict": "block",
            "issues": [{
                "severity": "critical", "blocking": True, "dimension": "tests",
                "evidence": "tests failed", "suggested_fix": "fix tests",
            }],
        }, ensure_ascii=False), encoding="utf-8")
        self.run_cli(
            "review-merge", "--project", str(self.project), "--task", str(task),
            "--artifact", str(artifact), "--input", str(raw_path), "--json",
        )
        merged_path = self.project / ".game-router" / "reviews" / "task-1.merged.json"
        merged = json.loads(merged_path.read_text(encoding="utf-8"))
        merged["blocking_count"] = 0
        merged["issues"] = []
        merged_path.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")
        completed = self.run_cli(
            "accept", "--project", str(self.project), "--task", str(task), "--packet", str(packet_path),
            "--result", str(result_path), "--review", str(merged_path), "--json", expected=2,
        )
        self.assertIn("blocking", completed.stdout)

        other_task = self.project / ".game-router" / "tasks" / "other-task.json"
        other = json.loads(task.read_text(encoding="utf-8"))
        other["task_id"] = "other-task"
        other_task.write_text(json.dumps(other, ensure_ascii=False), encoding="utf-8")
        completed = self.run_cli(
            "accept", "--project", str(self.project), "--task", str(other_task), "--packet", str(packet_path),
            "--result", str(result_path), "--review", str(merged_path), "--json", expected=2,
        )
        self.assertIn("task 与 packet task_id 不一致", completed.stdout)


if __name__ == "__main__":
    unittest.main()
