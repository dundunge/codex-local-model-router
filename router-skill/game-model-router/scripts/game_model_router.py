#!/usr/bin/env python3
"""Deterministic, auditable routing base for Codex project tasks."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


SKILL_DIR = Path(__file__).resolve().parents[1]
DEFAULT_ROUTER = SKILL_DIR / "assets" / "default-router.json"
RUNTIME_DIRS = (
    ".game-router/tasks",
    ".game-router/packets",
    ".game-router/results",
    ".game-router/reviews",
    ".game-router/checkpoints",
    ".game-router/runs",
    ".game-router/tmp",
)
VERSION_KEYS = ("design", "code", "content", "asset")
RISKS = ("low", "medium", "high", "critical")
MODES = ("economy", "balanced", "quality")
EXECUTORS = ("grok", "deepseek", "reasonix", "antigravity")
TASK_ID_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?")
WINDOWS_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{index}" for index in range(1, 10)),
    *(f"lpt{index}" for index in range(1, 10)),
}
SENSITIVE_NAMES = {
    ".env", ".npmrc", ".netrc", ".pypirc", ".gitconfig", ".git-credentials",
    "auth.json", "credentials.json", "secrets.json", "token", "tokens",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "known_hosts",
}
SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"}
COMMON_CLI_ENV_NAMES = {
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE",
    "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "USERNAME", "USERDOMAIN",
    "LANG", "LC_ALL", "LC_CTYPE", "TERM", "NO_COLOR",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS",
}
EXECUTOR_ENV_PREFIXES = {
    "grok": ("GROK_", "XAI_"),
    "reasonix": ("REASONIX_", "DEEPSEEK_"),
    "antigravity": ("ANTIGRAVITY_", "AGY_", "GOOGLE_", "GEMINI_", "ANTHROPIC_", "CLAUDE_"),
}
RESULT_SCHEMA = SKILL_DIR / "assets" / "schemas" / "result.schema.json"
EXECUTOR_ENV_VARS = {
    "grok": "GAME_ROUTER_GROK_BIN",
    "reasonix": "GAME_ROUTER_REASONIX_BIN",
    "antigravity": "GAME_ROUTER_ANTIGRAVITY_BIN",
}
EXECUTOR_COMMANDS = {
    "grok": ("grok", "grok.exe"),
    "reasonix": ("reasonix", "reasonix-cli", "reasonix-cli.exe"),
    "antigravity": ("agy", "agy.exe"),
}
PROVIDER_EXECUTORS = {
    "grok": "grok",
    "grok-cli": "grok",
    "deepseek": "deepseek",
    "deepseek-api": "deepseek",
    "reasonix": "reasonix",
    "antigravity": "antigravity",
    "antigravity-cli": "antigravity",
}
RESULT_REQUIRED_FIELDS = {
    "schema_version", "task_id", "packet_sha256", "provider", "model", "profile",
    "versions", "status", "summary", "artifacts", "issues", "assumptions", "source_refs",
}
DEEPSEEK_MODEL_ALIASES = {
    "deepseek-flash": "deepseek-v4-flash",
    "deepseek-pro": "deepseek-v4-pro",
}
ANTIGRAVITY_NO_EFFORT_PREFIXES = ("claude-",)


class RouterError(RuntimeError):
    pass


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex}")
    temporary.write_text(content, encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def atomic_json(path: Path, value: Any) -> None:
    atomic_write(path, json_text(value))


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise RouterError(f"缺少文件：{path}") from exc
    except json.JSONDecodeError as exc:
        raise RouterError(f"JSON 无效：{path}（{exc}）") from exc


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return path.read_text(encoding="utf-8", errors="replace")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def packet_digest(packet: dict[str, Any]) -> str:
    canonical = dict(packet)
    canonical.pop("packet_sha256", None)
    payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_bytes(payload.encode("utf-8"))


def project_root(value: str | Path, initialized: bool = True) -> Path:
    root = Path(value).expanduser().resolve()
    if initialized and not (root / ".game-router" / "state.json").is_file():
        raise RouterError(f"尚未初始化游戏路由：{root}")
    return root


def safe_path(project: Path, value: str | Path) -> tuple[Path, str]:
    path = Path(value)
    if not path.is_absolute():
        path = project / path
    resolved = path.resolve()
    try:
        relative = resolved.relative_to(project).as_posix()
    except ValueError as exc:
        raise RouterError(f"路径必须位于游戏项目内：{value}") from exc
    return resolved, relative


def is_safe_task_id(value: Any) -> bool:
    if not isinstance(value, str) or not TASK_ID_PATTERN.fullmatch(value) or ".." in value:
        return False
    return value.split(".", 1)[0].lower() not in WINDOWS_RESERVED_NAMES


def require_safe_task_id(value: Any) -> str:
    if not is_safe_task_id(value):
        raise RouterError("task_id 必须是 1..128 位安全标识：以字母或数字开头结尾，仅含字母、数字、点、下划线和连字符，且不得包含 '..'")
    return value


def reject_sensitive(relative: str) -> None:
    parts = [part.lower() for part in Path(relative).parts]
    name = parts[-1] if parts else ""
    token_name = re.search(r"(?:^|[._-])(?:api[_-]?key|private[_-]?key|access[_-]?token|refresh[_-]?token|tokens?)(?:[._-]|$)", name)
    git_config = ".git" in parts or ("git" in parts and name in {"config", "credentials"})
    sensitive = (
        any(part in SENSITIVE_NAMES or part.startswith(".env.") for part in parts)
        or any("secret" in part or "credential" in part for part in parts)
        or bool(token_name)
        or Path(name).suffix.lower() in SENSITIVE_SUFFIXES
        or git_config
    )
    if sensitive:
        raise RouterError(f"拒绝打包疑似敏感文件：{relative}")


def cli_environment(executor: str) -> dict[str, str]:
    prefixes = EXECUTOR_ENV_PREFIXES.get(executor, ())
    environment: dict[str, str] = {}
    for name, value in os.environ.items():
        upper = name.upper()
        if upper in COMMON_CLI_ENV_NAMES or any(upper.startswith(prefix) for prefix in prefixes):
            environment[name] = value
    return environment


def infer_executor(provider: str | None) -> str | None:
    return PROVIDER_EXECUTORS.get(str(provider or "").strip().lower())


def validate_executor(value: str | None) -> str | None:
    if value is None:
        return None
    executor = value.strip().lower()
    if executor not in EXECUTORS:
        raise RouterError("executor 必须是 grok、deepseek、reasonix 或 antigravity")
    return executor


def executor_candidates(executor: str) -> list[Path]:
    home = Path.home()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
    if executor == "deepseek":
        return []
    if executor == "grok":
        return [home / ".grok" / "bin" / "grok.exe"]
    if executor == "reasonix":
        return [local_app_data / "Reasonix" / "reasonix-cli.exe"]
    return [local_app_data / "agy" / "bin" / "agy.exe"]


def resolve_executor(executor: str) -> Path | None:
    if executor == "deepseek":
        return None
    override = os.environ.get(EXECUTOR_ENV_VARS[executor], "").strip()
    if override:
        expanded = Path(os.path.expandvars(override)).expanduser()
        if expanded.is_file():
            return expanded.resolve()
        discovered = shutil.which(override)
        if discovered:
            return Path(discovered).resolve()
        return None
    for command in EXECUTOR_COMMANDS[executor]:
        discovered = shutil.which(command)
        if discovered:
            return Path(discovered).resolve()
    for candidate in executor_candidates(executor):
        if candidate.is_file():
            return candidate.resolve()
    return None


def executable_prefix(path: Path) -> list[str]:
    if path.suffix.lower() == ".py":
        return [sys.executable, str(path)]
    return [str(path)]


def redact_diagnostic(value: str | bytes | None, limit: int = 1200) -> str:
    if value is None:
        return ""
    text = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value
    home = str(Path.home())
    if home:
        text = text.replace(home, "~")
    text = re.sub(
        r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|authorization|cookie|set-cookie)\b\s*[:=]\s*(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)",
        r"\1=<redacted>",
        text,
    )
    text = re.sub(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+", "Bearer <redacted>", text)
    text = re.sub(r"\beyJ[A-Za-z0-9_-]{16,}(?:\.[A-Za-z0-9_-]+){1,2}\b", "<redacted-jwt>", text)
    text = re.sub(r"-----BEGIN [^-]+-----[\s\S]*?-----END [^-]+-----", "<redacted-private-material>", text)
    text = re.sub(r"(?i)([?&](?:api[_-]?key|token|password|signature)=)[^&#\s]+", r"\1<redacted>", text)
    text = text.strip()
    return text[-limit:]


def find_result_payload(value: Any, depth: int = 0) -> dict[str, Any] | None:
    if depth > 8:
        return None
    if isinstance(value, dict):
        if RESULT_REQUIRED_FIELDS.issubset(value):
            return value
        for key in ("result", "response", "output", "final", "final_response", "content", "text", "message"):
            if key in value:
                found = find_result_payload(value[key], depth + 1)
                if found is not None:
                    return found
        for nested in value.values():
            found = find_result_payload(nested, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, list):
        for nested in reversed(value):
            found = find_result_payload(nested, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, str):
        return extract_result_payload(value, depth + 1)
    return None


def extract_result_payload(stdout: str, depth: int = 0) -> dict[str, Any] | None:
    if depth > 8:
        return None
    stripped = stdout.strip()
    if not stripped:
        return None
    candidates = [stripped]
    candidates.extend(match.group(1).strip() for match in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", stripped, re.IGNORECASE))
    decoder = json.JSONDecoder()
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            parsed = None
        if parsed is not None:
            found = find_result_payload(parsed, depth + 1)
            if found is not None:
                return found
        for index, character in enumerate(candidate):
            if character not in "[{":
                continue
            try:
                parsed, _ = decoder.raw_decode(candidate[index:])
            except json.JSONDecodeError:
                continue
            found = find_result_payload(parsed, depth + 1)
            if found is not None:
                return found
    return None


def build_worker_prompt(packet: dict[str, Any]) -> str:
    route = packet["route"]
    schema = read_json(RESULT_SCHEMA)
    identity = {
        "schema_version": 1,
        "task_id": packet["task_id"],
        "packet_sha256": packet["packet_sha256"],
        "provider": route["provider"],
        "model": route["model"],
        "profile": route["profile"],
        "versions": packet["versions"],
    }
    return (
        "You are a stateless external worker in an auditable game-development routing workflow.\n"
        "Use only the frozen task and source sections in the packet below. Do not inspect other files, "
        "spawn subagents, change credentials, or redefine scope and acceptance criteria.\n"
        "Return exactly one JSON object matching RESULT_SCHEMA. Do not wrap it in Markdown.\n"
        "Copy every identity field from REQUIRED_IDENTITY exactly. Set artifacts to [] because this isolated "
        "invocation cannot write trusted project artifacts. Put the useful answer, candidate implementation, "
        "analysis, or proposed patch in summary; record uncertainty in assumptions and blockers in issues.\n\n"
        f"REQUIRED_IDENTITY:\n{json.dumps(identity, ensure_ascii=False, indent=2)}\n\n"
        f"RESULT_SCHEMA:\n{json.dumps(schema, ensure_ascii=False, indent=2)}\n\n"
        f"PACKET:\n{json.dumps(packet, ensure_ascii=False, indent=2)}\n"
    )


def append_gitignore(project: Path) -> bool:
    path = project / ".gitignore"
    marker = "# game-model-router local runtime"
    block = f"{marker}\n.game-router/runs/\n.game-router/tmp/\n"
    current = read_text(path) if path.exists() else ""
    if marker in current:
        return False
    separator = "" if not current or current.endswith("\n") else "\n"
    atomic_write(path, current + separator + block)
    return True


def versions_from_state(state: dict[str, Any]) -> dict[str, int]:
    versions = state.get("versions", {})
    return {key: int(versions.get(f"{key}_version", 1)) for key in VERSION_KEYS}


def stored_versions(versions: dict[str, int]) -> dict[str, int]:
    return {f"{key}_version": int(versions[key]) for key in VERSION_KEYS}


def init_project(project_value: str | Path, title: str) -> dict[str, Any]:
    project = project_root(project_value, initialized=False)
    project.mkdir(parents=True, exist_ok=True)
    for directory in RUNTIME_DIRS:
        (project / directory).mkdir(parents=True, exist_ok=True)
    router_path = project / ".game-router" / "router.json"
    state_path = project / ".game-router" / "state.json"
    created: list[str] = []
    if not router_path.exists():
        atomic_write(router_path, read_text(DEFAULT_ROUTER))
        created.append(".game-router/router.json")
    if not state_path.exists():
        now = utc_now()
        state = {
            "schema_version": 1,
            "project_id": uuid.uuid4().hex,
            "title": title,
            "versions": stored_versions({key: 1 for key in VERSION_KEYS}),
            "accepted_tasks": [],
            "created_at": now,
            "updated_at": now,
        }
        atomic_json(state_path, state)
        created.append(".game-router/state.json")
    gitignore_changed = append_gitignore(project)
    return {"ok": True, "project": str(project), "created": created, "gitignore_changed": gitignore_changed}


def load_router(project: Path) -> dict[str, Any]:
    router = read_json(project / ".game-router" / "router.json")
    if not isinstance(router, dict) or router.get("schema_version") != 1:
        raise RouterError("router.json schema_version 必须为 1")
    profiles = router.get("profiles")
    routes = router.get("routes")
    if not isinstance(profiles, dict):
        raise RouterError("router.json 缺少 profiles")
    if not isinstance(routes, dict):
        raise RouterError("router.json 缺少 routes")
    for name, profile in profiles.items():
        if not isinstance(profile, dict) or not all(profile.get(key) for key in ("provider", "model", "reasoning_effort")):
            raise RouterError(f"profile 无效：{name}")
        try:
            validate_executor(profile.get("executor"))
        except RouterError as exc:
            raise RouterError(f"profile {name} 无效：{exc}") from exc
    for task_type, route in routes.items():
        if not isinstance(route, dict):
            raise RouterError(f"route 无效：{task_type}")
        for key in ("default_profile", "economy_profile", "quality_profile", "critical_profile"):
            if route.get(key) not in profiles:
                raise RouterError(f"route {task_type}.{key} 引用了未知 profile")
        if not isinstance(route.get("required_review_dimensions"), list):
            raise RouterError(f"route {task_type} 缺少 required_review_dimensions")
    return router


def profile_set(
    project_value: str | Path,
    name: str,
    provider: str,
    model: str,
    reasoning_effort: str,
    cost_tier: str | None,
    executor: str | None = None,
) -> dict[str, Any]:
    project = project_root(project_value)
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise RouterError("profile 名称只能包含字母、数字、点、下划线和连字符")
    router = load_router(project)
    profile = {"provider": provider, "model": model, "reasoning_effort": reasoning_effort}
    selected_executor = validate_executor(executor)
    if selected_executor:
        profile["executor"] = selected_executor
    if cost_tier:
        profile["cost_tier"] = cost_tier
    router["profiles"][name] = profile
    atomic_json(project / ".game-router" / "router.json", router)
    return {"ok": True, "profile": name, "config": profile}


def route_set(
    project_value: str | Path,
    task_type: str,
    default_profile: str,
    economy_profile: str | None,
    quality_profile: str | None,
    critical_profile: str | None,
    review_dimensions: list[str],
) -> dict[str, Any]:
    project = project_root(project_value)
    if not re.fullmatch(r"[A-Za-z0-9._-]+", task_type):
        raise RouterError("task_type 只能包含字母、数字、点、下划线和连字符")
    router = load_router(project)
    route = {
        "default_profile": default_profile,
        "economy_profile": economy_profile or default_profile,
        "quality_profile": quality_profile or default_profile,
        "critical_profile": critical_profile or default_profile,
        "required_review_dimensions": sorted(set(review_dimensions)),
    }
    unknown = sorted({route[key] for key in ("default_profile", "economy_profile", "quality_profile", "critical_profile")} - set(router["profiles"]))
    if unknown:
        raise RouterError("route 引用了未知 profile：" + "、".join(unknown))
    router["routes"][task_type] = route
    atomic_json(project / ".game-router" / "router.json", router)
    return {"ok": True, "task_type": task_type, "route": route}


def validate_task(task: Any, router: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(task, dict):
        return ["task 必须是 JSON object"]
    required = (
        "schema_version", "task_id", "task_type", "title", "objective", "scope", "constraints",
        "acceptance_criteria", "source_refs", "risk", "mode", "version_impacts", "status", "created_at",
    )
    for key in required:
        if key not in task:
            errors.append(f"缺少字段：{key}")
    if task.get("schema_version") != 1:
        errors.append("schema_version 必须为 1")
    if not is_safe_task_id(task.get("task_id")):
        errors.append("task_id 格式不安全")
    if task.get("task_type") not in router.get("routes", {}):
        errors.append("task_type 未配置路由")
    if task.get("risk") not in RISKS:
        errors.append("risk 无效")
    if task.get("mode") not in MODES:
        errors.append("mode 无效")
    if task.get("status") != "frozen":
        errors.append("task status 必须为 frozen")
    for key in ("acceptance_criteria", "source_refs"):
        if not isinstance(task.get(key), list) or not task.get(key):
            errors.append(f"{key} 必须是非空数组")
    impacts = task.get("version_impacts")
    if not isinstance(impacts, list) or any(item not in VERSION_KEYS for item in impacts):
        errors.append("version_impacts 无效")
    return errors


def task_new(
    project_value: str | Path,
    task_type: str,
    title: str,
    objective: str,
    acceptance: list[str],
    source_refs: list[str],
    scope: list[str],
    constraints: list[str],
    risk: str,
    mode: str,
    impacts: list[str],
    task_id: str | None,
) -> dict[str, Any]:
    project = project_root(project_value)
    router = load_router(project)
    identifier = task_id or f"task-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    require_safe_task_id(identifier)
    task = {
        "schema_version": 1,
        "task_id": identifier,
        "task_type": task_type,
        "title": title,
        "objective": objective,
        "scope": scope,
        "constraints": constraints,
        "acceptance_criteria": acceptance,
        "source_refs": source_refs,
        "risk": risk,
        "mode": mode,
        "version_impacts": impacts,
        "status": "frozen",
        "created_at": utc_now(),
    }
    errors = validate_task(task, router)
    if errors:
        raise RouterError("任务合同无效：" + "；".join(errors))
    output = project / ".game-router" / "tasks" / f"{identifier}.json"
    if output.exists():
        raise RouterError(f"任务已存在：{output}")
    atomic_json(output, task)
    return {"ok": True, "task": str(output), **task}


def load_task(project: Path, value: str | Path) -> tuple[Path, dict[str, Any]]:
    path, relative = safe_path(project, value)
    if not relative.startswith(".game-router/tasks/"):
        raise RouterError("任务合同必须位于 .game-router/tasks/")
    task = read_json(path)
    errors = validate_task(task, load_router(project))
    if errors:
        raise RouterError("任务合同无效：" + "；".join(errors))
    return path, task


def choose_route(router: dict[str, Any], task: dict[str, Any], override_profile: str | None = None) -> dict[str, Any]:
    route = router["routes"][task["task_type"]]
    if override_profile:
        profile_name = override_profile
        reason = "explicit-profile-override"
    elif task["risk"] == "critical":
        profile_name = route["critical_profile"]
        reason = "critical-risk-escalation"
    elif task["mode"] == "economy":
        profile_name = route["economy_profile"]
        reason = "economy-mode"
    elif task["mode"] == "quality":
        profile_name = route["quality_profile"]
        reason = "quality-mode"
    else:
        profile_name = route["default_profile"]
        reason = "balanced-default"
    if profile_name not in router["profiles"]:
        raise RouterError(f"未知 profile：{profile_name}")
    profile = router["profiles"][profile_name]
    return {
        "profile": profile_name,
        "provider": profile["provider"],
        "model": profile["model"],
        "reasoning_effort": profile["reasoning_effort"],
        "executor": profile.get("executor") or infer_executor(profile.get("provider")),
        "cost_tier": profile.get("cost_tier"),
        "reason": reason,
        "required_review_dimensions": route["required_review_dimensions"],
    }


def route_task(project_value: str | Path, task_value: str | Path, override_profile: str | None = None) -> dict[str, Any]:
    project = project_root(project_value)
    _, task = load_task(project, task_value)
    route = choose_route(load_router(project), task, override_profile)
    return {"ok": True, "task_id": task["task_id"], "task_type": task["task_type"], "risk": task["risk"], "mode": task["mode"], "route": route}


def expand_patterns(project: Path, patterns: list[str], required: bool) -> tuple[list[Path], list[str]]:
    found: list[Path] = []
    omitted: list[str] = []
    for pattern in patterns:
        pattern_path = Path(pattern)
        matches: list[Path]
        if pattern_path.is_absolute():
            matches = [pattern_path] if pattern_path.is_file() else []
        else:
            matches = [item for item in project.glob(pattern) if item.is_file()]
        if not matches:
            if required:
                raise RouterError(f"必需输入没有匹配文件：{pattern}")
            omitted.append(pattern)
            continue
        found.extend(matches)
    unique = sorted({item.resolve() for item in found}, key=lambda item: item.as_posix())
    return unique, omitted


def pack_task(
    project_value: str | Path,
    task_value: str | Path,
    required_patterns: list[str],
    optional_patterns: list[str],
    budget: int | None,
    override_profile: str | None,
    output: str | None,
) -> dict[str, Any]:
    project = project_root(project_value)
    task_path, task = load_task(project, task_value)
    router = load_router(project)
    route = choose_route(router, task, override_profile)
    limits = router.get("limits", {})
    character_budget = int(budget or limits.get("default_character_budget", 120000))
    maximum = int(limits.get("max_character_budget", 500000))
    if character_budget <= 0 or character_budget > maximum:
        raise RouterError(f"character_budget 必须在 1..{maximum} 之间")
    required_files, _ = expand_patterns(project, required_patterns, required=True)
    optional_files, omitted = expand_patterns(project, optional_patterns, required=False)
    sections: list[dict[str, Any]] = []
    used = 0
    ordered = [(task_path, True)] + [(item, True) for item in required_files if item != task_path] + [(item, False) for item in optional_files if item != task_path]
    for path, is_required in ordered:
        _, relative = safe_path(project, path)
        reject_sensitive(relative)
        content = read_text(path)
        if used + len(content) > character_budget:
            if is_required:
                raise RouterError(f"必需上下文超过字符预算：{relative}")
            omitted.append(relative)
            continue
        sections.append({"path": relative, "required": is_required, "sha256": sha256_file(path), "characters": len(content), "content": content})
        used += len(content)
    state = read_json(project / ".game-router" / "state.json")
    packet = {
        "schema_version": 1,
        "packet_id": uuid.uuid4().hex,
        "task_id": task["task_id"],
        "project_id": state["project_id"],
        "versions": versions_from_state(state),
        "task": task,
        "route": route,
        "sections": sections,
        "omitted_optional": sorted(set(omitted)),
        "character_budget": character_budget,
        "generated_at": utc_now(),
    }
    packet["packet_sha256"] = packet_digest(packet)
    destination = output or f".game-router/packets/{task['task_id']}.packet.json"
    output_path, relative = safe_path(project, destination)
    if not relative.startswith(".game-router/packets/"):
        raise RouterError("packet 只能写入 .game-router/packets/")
    atomic_json(output_path, packet)
    return {"ok": True, "packet": str(output_path), "task_id": task["task_id"], "route": route, "sections": len(sections), "characters": used, "omitted_optional": packet["omitted_optional"], "packet_sha256": packet["packet_sha256"]}


def load_packet(project: Path, value: str | Path) -> tuple[Path, dict[str, Any]]:
    path, relative = safe_path(project, value)
    if not relative.startswith(".game-router/packets/"):
        raise RouterError("packet 必须位于 .game-router/packets/")
    packet = read_json(path)
    if not isinstance(packet, dict) or packet.get("schema_version") != 1:
        raise RouterError("packet 无效")
    require_safe_task_id(packet.get("task_id"))
    task = packet.get("task")
    if not isinstance(task, dict) or task.get("task_id") != packet.get("task_id"):
        raise RouterError("packet task_id 与内嵌 task 不一致")
    if packet.get("packet_sha256") != packet_digest(packet):
        raise RouterError("packet 哈希不匹配")
    state = read_json(project / ".game-router" / "state.json")
    if packet.get("project_id") != state.get("project_id"):
        raise RouterError("packet 不属于当前项目")
    return path, packet


def mock_result(packet: dict[str, Any]) -> dict[str, Any]:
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
        "summary": "mock-only：路由与响应合同验证通过，不代表完成游戏任务。",
        "artifacts": [],
        "issues": [],
        "assumptions": ["mock-only"],
        "source_refs": [f"packet:{packet['packet_sha256']}"],
    }


def validate_response_payload(project: Path, packet: dict[str, Any], payload: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["result 必须是 JSON object"]
    required = ("schema_version", "task_id", "packet_sha256", "provider", "model", "profile", "versions", "status", "summary", "artifacts", "issues", "assumptions", "source_refs")
    for key in required:
        if key not in payload:
            errors.append(f"缺少字段：{key}")
    if payload.get("schema_version") != 1:
        errors.append("schema_version 必须为 1")
    if payload.get("task_id") != packet.get("task_id"):
        errors.append("task_id 与 packet 不一致")
    if payload.get("packet_sha256") != packet.get("packet_sha256"):
        errors.append("packet_sha256 不一致")
    for key in ("provider", "model", "profile"):
        if payload.get(key) != packet.get("route", {}).get(key):
            errors.append(f"{key} 与路由不一致")
    if payload.get("versions") != packet.get("versions"):
        errors.append("versions 与 packet 不一致，响应可能过期")
    if payload.get("status") not in {"completed", "needs_revision", "blocked"}:
        errors.append("status 无效")
    for key in ("artifacts", "issues", "assumptions", "source_refs"):
        if not isinstance(payload.get(key), list):
            errors.append(f"{key} 必须是数组")
    for index, artifact in enumerate(payload.get("artifacts", [])):
        if not isinstance(artifact, dict) or not artifact.get("path") or not artifact.get("sha256"):
            errors.append(f"artifacts[{index}] 字段不完整")
            continue
        try:
            path, relative = safe_path(project, artifact["path"])
        except RouterError as exc:
            errors.append(str(exc))
            continue
        if not path.is_file():
            errors.append(f"artifact 不存在：{relative}")
        elif sha256_file(path) != artifact["sha256"]:
            errors.append(f"artifact 哈希不匹配：{relative}")
    return errors


def write_run_record(project: Path, record: dict[str, Any]) -> Path:
    run_id = record.setdefault("run_id", uuid.uuid4().hex)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = project / ".game-router" / "runs" / f"{record['task_id']}.{record['executor']}.{stamp}.{run_id[:8]}.json"
    atomic_json(path, record)
    return path


def deepseek_endpoint() -> str:
    base = os.environ.get("GAME_ROUTER_DEEPSEEK_BASE_URL") or os.environ.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com"
    base = base.strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def redacted_endpoint(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    hostname = parsed.hostname or ""
    if parsed.port:
        hostname += f":{parsed.port}"
    path = parsed.path
    if path not in {"/chat/completions", "/v1/chat/completions"}:
        path = "/<redacted-path>/chat/completions" if path else ""
    return urllib.parse.urlunsplit((parsed.scheme, hostname, path, "", ""))


def read_dotenv_value(path: Path, key: str) -> str | None:
    try:
        content = path.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, OSError, UnicodeError):
        return None
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, separator, value = line.partition("=")
        if not separator or name.strip() != key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        return value or None
    return None


def resolve_deepseek_api_key() -> tuple[str | None, str | None]:
    environment_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if environment_key:
        return environment_key, "environment"
    override = os.environ.get("GAME_ROUTER_DEEPSEEK_ENV_FILE", "").strip()
    if override:
        value = read_dotenv_value(Path(os.path.expandvars(override)).expanduser(), "DEEPSEEK_API_KEY")
        return value, "configured-env-file" if value else None
    return None, None


def call_deepseek(prompt: str, route: dict[str, Any], timeout_sec: int) -> tuple[str, str, dict[str, Any]]:
    api_key, credential_source = resolve_deepseek_api_key()
    if not api_key:
        raise RouterError("deepseek executor 缺少 DEEPSEEK_API_KEY；也未在显式配置的 env file 中找到")
    model = DEEPSEEK_MODEL_ALIASES.get(route["model"], route["model"])
    try:
        max_tokens = int(os.environ.get("GAME_ROUTER_DEEPSEEK_MAX_TOKENS", "8192"))
    except ValueError as exc:
        raise RouterError("GAME_ROUTER_DEEPSEEK_MAX_TOKENS 必须是整数") from exc
    if max_tokens < 256 or max_tokens > 65536:
        raise RouterError("GAME_ROUTER_DEEPSEEK_MAX_TOKENS 必须在 256..65536 之间")
    body = json.dumps({
        "model": model,
        "reasoning_effort": route["reasoning_effort"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
        "response_format": {"type": "json_object"},
    }, ensure_ascii=False).encode("utf-8")
    endpoint = deepseek_endpoint()
    parsed_endpoint = urllib.parse.urlsplit(endpoint)
    if parsed_endpoint.scheme not in {"http", "https"} or not parsed_endpoint.hostname:
        raise RouterError("DeepSeek API endpoint 必须是有效的 HTTP(S) URL")
    if parsed_endpoint.scheme != "https" and parsed_endpoint.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise RouterError("DeepSeek API endpoint 必须使用 HTTPS（本地测试地址除外）")
    if credential_source == "reasonix-env-file" and parsed_endpoint.hostname.lower() != "api.deepseek.com":
        raise RouterError("从 Reasonix 复用的 DeepSeek key 只能发送到 api.deepseek.com；自定义 endpoint 请显式设置凭据")
    request = urllib.request.Request(
        endpoint,
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(NoRedirectHandler())
    try:
        with opener.open(request, timeout=timeout_sec) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if 300 <= exc.code < 400:
            raise RouterError(f"DeepSeek API 拒绝 HTTP 重定向（status={exc.code}）") from exc
        raise RouterError(f"DeepSeek API HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise RouterError("DeepSeek API 连接失败") from exc
    except TimeoutError as exc:
        raise RouterError(f"DeepSeek API 调用超过 {timeout_sec} 秒") from exc
    try:
        envelope = json.loads(raw)
        choice = envelope["choices"][0]
        message = choice.get("message", {})
        content = message.get("content") or choice.get("text")
    except (json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise RouterError("DeepSeek API 返回了无法识别的 OpenAI 兼容响应") from exc
    if not isinstance(content, str) or not content.strip():
        raise RouterError("DeepSeek API 响应缺少 choices[0].message.content")
    raw_usage = envelope.get("usage")
    usage = {
        str(key): value for key, value in raw_usage.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    } if isinstance(raw_usage, dict) else {}
    metadata = {"model": model, "usage": usage, "credential_source": credential_source}
    return content, raw, metadata


def build_cli_command(
    executor: str,
    executable: Path,
    workdir: Path,
    prompt_path: Path,
    route: dict[str, Any],
    timeout_sec: int,
) -> tuple[list[str], str | None, dict[str, Any]]:
    prefix = executable_prefix(executable)
    if executor == "grok":
        schema = json.dumps(read_json(RESULT_SCHEMA), ensure_ascii=False, separators=(",", ":"))
        arguments = [
            "--prompt-file", str(prompt_path),
            "--output-format", "json",
            "--json-schema", schema,
            "--cwd", str(workdir),
            "--model", route["model"],
            "--reasoning-effort", route["reasoning_effort"],
            "--max-turns", "1",
            "--no-subagents",
            "--permission-mode", "plan",
            "--disable-web-search",
            "--no-memory",
        ]
        summary = {
            "executable": executable.name,
            "arguments": [
                "--prompt-file", "<temporary-prompt>", "--output-format", "json",
                "--json-schema", "<result-schema>", "--cwd", "<isolated-workdir>",
                "--model", route["model"], "--reasoning-effort", route["reasoning_effort"],
                "--max-turns", "1", "--no-subagents", "--permission-mode", "plan",
                "--disable-web-search", "--no-memory",
            ],
        }
        return prefix + arguments, None, summary
    if executor == "antigravity":
        schema_path = workdir / "result.schema.json"
        schema_path.write_text(json_text(read_json(RESULT_SCHEMA)), encoding="utf-8", newline="\n")
        initial_prompt = (
            "Read prompt.md from the current isolated workspace and follow it exactly. "
            "Return only the JSON object required by the supplied schema. Do not inspect other paths or spawn subagents."
        )
        arguments = ["--model", route["model"]]
        summary_arguments = ["--model", route["model"]]
        if not str(route["model"]).startswith(ANTIGRAVITY_NO_EFFORT_PREFIXES):
            arguments.extend(["--effort", route["reasoning_effort"]])
            summary_arguments.extend(["--effort", route["reasoning_effort"]])
        arguments.extend([
            "--mode", "plan", "--add-dir", str(workdir),
            "--output-format", "json",
            "--json-schema", str(schema_path),
            "--print-timeout", f"{timeout_sec}s",
            "--sandbox",
            "--disable-slash-commands",
            "--log-file", str(workdir / "agy.log"),
            "--print", initial_prompt,
        ])
        summary_arguments.extend([
            "--mode", "plan", "--add-dir", "<isolated-workdir>",
            "--output-format", "json", "--json-schema", "<temporary-schema-file>",
            "--print-timeout", f"{timeout_sec}s", "--sandbox", "--disable-slash-commands",
            "--log-file", "<temporary-log-file>", "--print", "<read-isolated-prompt-file>",
        ])
        summary = {
            "executable": executable.name,
            "arguments": summary_arguments,
        }
        return prefix + arguments, None, summary
    arguments = [
        "run", "--print", "--output-format", "json",
        "--permission-mode", "plan",
        "--dir", str(workdir),
        "--max-steps", "1",
        "--model", route["model"],
        "--effort", route["reasoning_effort"],
    ]
    summary = {
        "executable": executable.name,
        "arguments": [
            "run", "--print", "--output-format", "json", "--permission-mode", "plan",
            "--dir", "<isolated-workdir>", "--max-steps", "1", "--model", route["model"],
            "--effort", route["reasoning_effort"],
        ],
        "stdin": "<temporary-prompt>",
    }
    return prefix + arguments, prompt_path.read_text(encoding="utf-8"), summary


def cli_response_metadata(executor: str, stdout: str) -> dict[str, Any]:
    if executor != "antigravity":
        return {}
    try:
        envelope = json.loads(stdout.lstrip("\ufeff"))
    except json.JSONDecodeError:
        return {}
    if not isinstance(envelope, dict):
        return {}
    metadata: dict[str, Any] = {}
    status = envelope.get("status")
    if isinstance(status, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,64}", status):
        metadata["status"] = status
    for key in ("duration_seconds", "num_turns"):
        value = envelope.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            metadata[key] = value
    usage = envelope.get("usage")
    if isinstance(usage, dict):
        metadata["usage"] = {
            str(key): value for key, value in usage.items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        }
    return metadata


def cli_response_failure(executor: str, stdout: str) -> str | None:
    if executor != "antigravity":
        return None
    try:
        envelope = json.loads(stdout.lstrip("\ufeff"))
    except json.JSONDecodeError:
        return None
    if not isinstance(envelope, dict):
        return None
    status = str(envelope.get("status") or "").upper()
    if not status or status in {"SUCCESS", "COMPLETED", "OK"}:
        return None
    safe_status = status if re.fullmatch(r"[A-Z0-9._-]{1,64}", status) else "FAILED"
    return f"agy status={safe_status}"


def invoke(
    project_value: str | Path,
    packet_value: str | Path,
    mock: bool,
    output: str | None,
    executor_value: str | None = None,
    timeout_sec: int = 600,
    live: bool = False,
) -> dict[str, Any]:
    project = project_root(project_value)
    _, packet = load_packet(project, packet_value)
    if mock:
        payload = mock_result(packet)
        destination = output or f".game-router/results/{packet['task_id']}.mock.json"
        path, relative = safe_path(project, destination)
        if not relative.startswith(".game-router/results/"):
            raise RouterError("result 只能写入 .game-router/results/")
        atomic_json(path, payload)
        return {"ok": True, "mock": True, "result": str(path), **payload}

    configured_executor = validate_executor(packet.get("route", {}).get("executor")) or infer_executor(packet.get("route", {}).get("provider"))
    selected_executor = validate_executor(executor_value) or configured_executor
    if executor_value and configured_executor and selected_executor != configured_executor:
        raise RouterError(f"显式 executor={selected_executor} 与 packet 路由 executor={configured_executor} 不一致")
    if selected_executor is None:
        return {
            "ok": True,
            "dry_run": True,
            "task_id": packet["task_id"],
            "route": packet["route"],
            "packet_sha256": packet["packet_sha256"],
            "next_step": "此 profile 未绑定本地 executor；可由 Codex/codex2api 处理，或显式配置受支持 executor",
        }
    if not live:
        return {
            "ok": True,
            "dry_run": True,
            "task_id": packet["task_id"],
            "route": packet["route"],
            "executor": selected_executor,
            "packet_sha256": packet["packet_sha256"],
            "next_step": "外部调用默认关闭；确认授权后使用 invoke --live",
        }
    if timeout_sec < 1 or timeout_sec > 3600:
        raise RouterError("timeout-sec 必须在 1..3600 之间")
    route = packet["route"]
    prompt = build_worker_prompt(packet)
    started_at = utc_now()
    started_clock = time.monotonic()
    stdout = ""
    stderr = ""
    exit_code: int | None = None
    command_summary: dict[str, Any] = {}
    api_metadata: dict[str, Any] = {}
    error_message: str | None = None
    timed_out = False
    payload: dict[str, Any] | None = None
    validation_errors: list[str] = []
    result_path: Path | None = None
    run_path: Path | None = None
    try:
        if selected_executor == "deepseek":
            command_summary = {
                "transport": "openai-compatible-http",
                "endpoint": redacted_endpoint(deepseek_endpoint()),
                "credential": "DEEPSEEK_API_KEY or supported env file",
                "model": DEEPSEEK_MODEL_ALIASES.get(route["model"], route["model"]),
            }
            content, stdout, api_metadata = call_deepseek(prompt, route, timeout_sec)
            payload = extract_result_payload(content)
        else:
            executable = resolve_executor(selected_executor)
            if executable is None:
                env_name = EXECUTOR_ENV_VARS[selected_executor]
                raise RouterError(f"未找到 {selected_executor} 可执行文件；可通过 {env_name} 指定")
            temporary_root = project / ".game-router" / "tmp"
            with tempfile.TemporaryDirectory(prefix=f"{packet['task_id']}-{selected_executor}-", dir=temporary_root) as temporary:
                workdir = Path(temporary)
                prompt_path = workdir / "prompt.md"
                prompt_path.write_text(prompt, encoding="utf-8", newline="\n")
                command, stdin_text, command_summary = build_cli_command(selected_executor, executable, workdir, prompt_path, route, timeout_sec)
                creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                try:
                    process_options: dict[str, Any] = {
                        "text": True,
                        "encoding": "utf-8",
                        "errors": "replace",
                        "capture_output": True,
                        "check": False,
                        "cwd": workdir,
                        "timeout": timeout_sec,
                        "creationflags": creation_flags,
                        "env": cli_environment(selected_executor),
                    }
                    if stdin_text is None:
                        process_options["stdin"] = subprocess.DEVNULL
                    else:
                        process_options["input"] = stdin_text
                    completed = subprocess.run(command, **process_options)
                except subprocess.TimeoutExpired as exc:
                    stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                    stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
                    timed_out = True
                    raise RouterError(f"{selected_executor} 调用超过 {timeout_sec} 秒") from exc
                stdout = completed.stdout
                stderr = completed.stderr
                exit_code = completed.returncode
                if completed.returncode != 0:
                    raise RouterError(f"{selected_executor} 退出码 {completed.returncode}；详见输出哈希")
                response_failure = cli_response_failure(selected_executor, completed.stdout)
                if response_failure:
                    raise RouterError(f"{selected_executor} 返回失败状态：{response_failure}")
                api_metadata = cli_response_metadata(selected_executor, completed.stdout)
                payload = extract_result_payload(completed.stdout)
        if payload is None:
            raise RouterError(f"{selected_executor} 未返回符合 Result 合同的 JSON object")
        validation_errors = validate_response_payload(project, packet, payload)
        if validation_errors:
            raise RouterError("外部响应未通过校验：" + "；".join(validation_errors))
        destination = output or f".game-router/results/{packet['task_id']}.{route['profile']}.{selected_executor}.json"
        result_path, relative = safe_path(project, destination)
        if not relative.startswith(".game-router/results/"):
            raise RouterError("result 只能写入 .game-router/results/")
        atomic_json(result_path, payload)
    except RouterError as exc:
        error_message = str(exc)
    except OSError as exc:
        error_message = "executor 本地 I/O 失败"
    finally:
        record = {
            "schema_version": 1,
            "task_id": packet["task_id"],
            "packet_sha256": packet["packet_sha256"],
            "executor": selected_executor,
            "route": {
                "profile": route["profile"],
                "provider": route["provider"],
                "model": route["model"],
                "reasoning_effort": route["reasoning_effort"],
            },
            "command": command_summary,
            "started_at": started_at,
            "finished_at": utc_now(),
            "duration_ms": round((time.monotonic() - started_clock) * 1000),
            "exit_code": exit_code,
            "timed_out": timed_out,
            "stdout_sha256": sha256_bytes(stdout.encode("utf-8")) if stdout else None,
            "stderr_sha256": sha256_bytes(stderr.encode("utf-8")) if stderr else None,
            "api_metadata": api_metadata,
            "validation_errors": ["result-contract-invalid"] if validation_errors else [],
            "result": str(result_path) if result_path else None,
            "error_code": (
                "timeout" if timed_out else
                "validation-failed" if validation_errors else
                "executor-failed" if error_message else None
            ),
        }
        run_path = write_run_record(project, record)
    if error_message:
        raise RouterError(f"{error_message}（run record: {run_path}）")
    assert payload is not None and result_path is not None and run_path is not None
    return {
        "ok": True,
        "executor": selected_executor,
        "result": str(result_path),
        "run": str(run_path),
        **payload,
    }


def validate_response(project_value: str | Path, packet_value: str | Path, input_value: str | Path) -> dict[str, Any]:
    project = project_root(project_value)
    _, packet = load_packet(project, packet_value)
    input_path, relative = safe_path(project, input_value)
    payload = read_json(input_path)
    errors = validate_response_payload(project, packet, payload)
    return {"ok": not errors, "input": relative, "errors": errors}


def review_merge(project_value: str | Path, task_value: str | Path, artifact_value: str | Path, inputs: list[str], output: str | None) -> dict[str, Any]:
    project = project_root(project_value)
    _, task = load_task(project, task_value)
    if not inputs:
        raise RouterError("review-merge 至少需要一个 --input")
    artifact_path, artifact_relative = safe_path(project, artifact_value)
    if not artifact_path.is_file():
        raise RouterError(f"artifact 不存在：{artifact_relative}")
    artifact_hash = sha256_file(artifact_path)
    required_dimensions = set(choose_route(load_router(project), task)["required_review_dimensions"])
    coverage: set[str] = set()
    issues: list[dict[str, Any]] = []
    sources: list[dict[str, str]] = []
    for value in inputs:
        path, relative = safe_path(project, value)
        review = read_json(path)
        if not isinstance(review, dict) or review.get("schema_version") != 1:
            raise RouterError(f"review 无效：{relative}")
        if review.get("task_id") != task["task_id"]:
            raise RouterError(f"review task_id 不匹配：{relative}")
        if review.get("artifact_sha256") != artifact_hash:
            raise RouterError(f"review artifact 哈希不匹配：{relative}")
        dimensions = review.get("dimensions")
        if not isinstance(dimensions, list):
            raise RouterError(f"review dimensions 必须是数组：{relative}")
        coverage.update(str(item) for item in dimensions)
        reviewer = str(review.get("reviewer") or Path(relative).stem)
        for item in review.get("issues", []):
            if not isinstance(item, dict) or not item.get("evidence"):
                continue
            severity = str(item.get("severity") or "medium").lower()
            blocking = bool(item.get("blocking")) or severity == "critical"
            issues.append({"dimension": item.get("dimension") or "review", "severity": severity, "blocking": blocking, "evidence": str(item["evidence"]), "suggested_fix": item.get("suggested_fix"), "reviewer": reviewer})
        if review.get("verdict") == "block" and not any(item["reviewer"] == reviewer and item["blocking"] for item in issues):
            issues.append({"dimension": "review", "severity": "critical", "blocking": True, "evidence": "reviewer verdict=block", "suggested_fix": "查看原始 review 并解决阻断原因", "reviewer": reviewer})
        sources.append({"path": relative, "sha256": sha256_file(path), "reviewer": reviewer})
    for dimension in sorted(required_dimensions - coverage):
        issues.append({"dimension": dimension, "severity": "critical", "blocking": True, "evidence": f"缺少必需审查维度：{dimension}", "suggested_fix": "补充独立审查并重新合并", "reviewer": "review-merge"})
    merged = {
        "schema_version": 1,
        "task_id": task["task_id"],
        "artifact": {"path": artifact_relative, "sha256": artifact_hash},
        "required_dimensions": sorted(required_dimensions),
        "coverage": sorted(coverage),
        "sources": sources,
        "issues": issues,
        "blocking_count": sum(1 for item in issues if item["blocking"]),
        "generated_at": utc_now(),
    }
    destination = output or f".game-router/reviews/{task['task_id']}.merged.json"
    output_path, relative = safe_path(project, destination)
    if not relative.startswith(".game-router/reviews/"):
        raise RouterError("merged review 只能写入 .game-router/reviews/")
    atomic_json(output_path, merged)
    return {"ok": True, "review": str(output_path), **merged}


def validate_merged_review(
    project: Path,
    task: dict[str, Any],
    review: Any,
    result_artifact_hashes: set[str],
) -> list[str]:
    errors: list[str] = []
    if not isinstance(review, dict) or review.get("schema_version") != 1:
        return ["merged review 无效"]
    if review.get("task_id") != task.get("task_id"):
        errors.append("merged review task_id 不匹配")
    artifact = review.get("artifact")
    if not isinstance(artifact, dict) or artifact.get("sha256") not in result_artifact_hashes:
        errors.append("merged review 未覆盖 result 中的 artifact")
    else:
        try:
            artifact_path, artifact_relative = safe_path(project, artifact.get("path", ""))
        except RouterError:
            errors.append("merged review artifact 路径无效")
        else:
            if not artifact_path.is_file() or sha256_file(artifact_path) != artifact.get("sha256"):
                errors.append(f"merged review artifact 已变化：{artifact_relative}")

    required = set(choose_route(load_router(project), task)["required_review_dimensions"])
    claimed_required = review.get("required_dimensions")
    if not isinstance(claimed_required, list) or set(map(str, claimed_required)) != required:
        errors.append("merged review required_dimensions 与当前路由不一致")
    sources = review.get("sources")
    coverage: set[str] = set()
    source_blocking = 0
    if not isinstance(sources, list) or not sources:
        errors.append("merged review 缺少可验证的原始 review sources")
    else:
        for index, source in enumerate(sources):
            if not isinstance(source, dict) or not source.get("path") or not source.get("sha256"):
                errors.append(f"merged review sources[{index}] 无效")
                continue
            try:
                source_path, source_relative = safe_path(project, source["path"])
            except RouterError:
                errors.append(f"merged review sources[{index}] 路径无效")
                continue
            if not source_path.is_file() or sha256_file(source_path) != source["sha256"]:
                errors.append(f"原始 review 证据已变化：{source_relative}")
                continue
            raw = read_json(source_path)
            if not isinstance(raw, dict) or raw.get("schema_version") != 1:
                errors.append(f"原始 review 无效：{source_relative}")
                continue
            if raw.get("task_id") != task.get("task_id"):
                errors.append(f"原始 review task_id 不匹配：{source_relative}")
            if not isinstance(artifact, dict) or raw.get("artifact_sha256") != artifact.get("sha256"):
                errors.append(f"原始 review artifact 哈希不匹配：{source_relative}")
            dimensions = raw.get("dimensions")
            if not isinstance(dimensions, list) or not all(isinstance(item, str) and item for item in dimensions):
                errors.append(f"原始 review dimensions 无效：{source_relative}")
            else:
                coverage.update(dimensions)
            issues = raw.get("issues")
            if not isinstance(issues, list):
                errors.append(f"原始 review issues 无效：{source_relative}")
                continue
            valid_blocking_issue = False
            for issue in issues:
                if not isinstance(issue, dict) or not str(issue.get("evidence") or "").strip():
                    errors.append(f"原始 review issue 缺少 evidence：{source_relative}")
                    continue
                if bool(issue.get("blocking")) or str(issue.get("severity") or "").lower() == "critical":
                    valid_blocking_issue = True
                    source_blocking += 1
            if raw.get("verdict") == "block" and not valid_blocking_issue:
                errors.append(f"原始 review verdict=block 但缺少 blocking evidence：{source_relative}")
                source_blocking += 1
    if coverage != set(map(str, review.get("coverage", []))) if isinstance(review.get("coverage"), list) else True:
        errors.append("merged review coverage 与原始 review 不一致")
    if required - coverage:
        errors.append("merged review 缺少必需审查维度：" + "、".join(sorted(required - coverage)))
    merged_issues = review.get("issues")
    if not isinstance(merged_issues, list):
        errors.append("merged review issues 无效")
    else:
        for issue in merged_issues:
            if not isinstance(issue, dict) or not str(issue.get("evidence") or "").strip():
                errors.append("merged review issue 缺少 evidence")
                continue
            if bool(issue.get("blocking")) or str(issue.get("severity") or "").lower() == "critical":
                source_blocking += 1
    if source_blocking:
        errors.append(f"仍有 {source_blocking} 个经证据验证的 blocking 审查问题")
    return errors


def accept_task(project_value: str | Path, task_value: str | Path, packet_value: str | Path, result_value: str | Path, review_value: str | Path) -> dict[str, Any]:
    project = project_root(project_value)
    task_path, task = load_task(project, task_value)
    packet_path, packet = load_packet(project, packet_value)
    if packet.get("task_id") != task.get("task_id") or packet.get("task", {}).get("task_id") != task.get("task_id"):
        raise RouterError("task 与 packet task_id 不一致")
    result_path, result_relative = safe_path(project, result_value)
    result = read_json(result_path)
    errors = validate_response_payload(project, packet, result)
    if errors:
        raise RouterError("result 未通过校验：" + "；".join(errors))
    if result.get("status") != "completed":
        raise RouterError("只有 status=completed 的 result 可以接受")
    if not result.get("artifacts"):
        raise RouterError("result 至少需要一个 artifact")
    review_path, review_relative = safe_path(project, review_value)
    review = read_json(review_path)
    artifact_hashes = {item["sha256"] for item in result["artifacts"]}
    review_errors = validate_merged_review(project, task, review, artifact_hashes)
    if review_errors:
        raise RouterError("merged review 未通过重新校验：" + "；".join(review_errors))
    checkpoint_path = project / ".game-router" / "checkpoints" / f"{task['task_id']}.accepted.json"
    evidence = {
        "task": {"path": task_path.relative_to(project).as_posix(), "sha256": sha256_file(task_path)},
        "packet": {"path": packet_path.relative_to(project).as_posix(), "sha256": sha256_file(packet_path)},
        "result": {"path": result_relative, "sha256": sha256_file(result_path)},
        "review": {"path": review_relative, "sha256": sha256_file(review_path)},
        "artifacts": result["artifacts"],
    }
    if checkpoint_path.exists():
        existing = read_json(checkpoint_path)
        if existing.get("evidence") == evidence:
            return {"ok": True, "idempotent": True, **existing}
        raise RouterError("accepted checkpoint 已存在但证据不同；请创建新任务")
    state_path = project / ".game-router" / "state.json"
    state = read_json(state_path)
    before = versions_from_state(state)
    if packet.get("versions") != before:
        raise RouterError("packet 版本已过期，请重新打包")
    after = dict(before)
    for domain in task["version_impacts"]:
        after[domain] += 1
    checkpoint = {
        "schema_version": 1,
        "task_id": task["task_id"],
        "status": "accepted",
        "versions_before": before,
        "versions_after": after,
        "evidence": evidence,
        "accepted_at": utc_now(),
    }
    atomic_json(checkpoint_path, checkpoint)
    state["versions"] = stored_versions(after)
    accepted = state.setdefault("accepted_tasks", [])
    if task["task_id"] not in accepted:
        accepted.append(task["task_id"])
    state["updated_at"] = utc_now()
    atomic_json(state_path, state)
    return {"ok": True, "idempotent": False, "checkpoint": str(checkpoint_path), **checkpoint}


def probe_cli(executor: str, executable: Path) -> tuple[bool, str]:
    command = executable_prefix(executable)
    command.extend(["models"] if executor in {"grok", "antigravity"} else ["doctor", "--json"])
    try:
        completed = subprocess.run(
            command,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
            timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env=cli_environment(executor),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, redact_diagnostic(str(exc))
    combined = (completed.stdout + "\n" + completed.stderr).strip()
    if completed.returncode != 0:
        return False, redact_diagnostic(combined) or f"exit={completed.returncode}"
    if executor == "grok":
        if "not authenticated" in combined.lower():
            return False, "installed but not authenticated"
        return True, "models command succeeded"
    if executor == "antigravity":
        if not completed.stdout.strip():
            return False, "models command returned no models"
        return True, "agy models command succeeded"
    try:
        payload = json.loads(completed.stdout)
        providers = payload.get("providers", [])
        ready = any(bool(item.get("key_present")) for item in providers if isinstance(item, dict))
        return ready, "provider credential detected" if ready else "no configured provider credential detected"
    except json.JSONDecodeError:
        return False, "doctor did not return JSON"


def executor_diagnostics(probe: bool) -> dict[str, Any]:
    reports: dict[str, Any] = {}
    for executor in EXECUTORS:
        if executor == "deepseek":
            deepseek_key, credential_source = resolve_deepseek_api_key()
            configured = bool(deepseek_key)
            reports[executor] = {
                "kind": "openai-compatible-api",
                "configured": configured,
                "callable": configured,
                "ready": None,
                "status": "configured-unverified" if configured else "missing-DEEPSEEK_API_KEY",
                "endpoint": redacted_endpoint(deepseek_endpoint()),
                "credential_source": credential_source,
            }
            continue
        executable = resolve_executor(executor)
        installed = executable is not None
        ready: bool | None = None
        detail = "installed; use --probe-executors for a non-paid readiness check" if installed else "executable not found"
        if installed and probe:
            ready, detail = probe_cli(executor, executable)
        reports[executor] = {
            "kind": "cli",
            "installed": installed,
            "callable": installed,
            "ready": ready,
            "status": "ready" if ready is True else ("not-ready" if ready is False else ("installed-unverified" if installed else "not-installed")),
            "executable": str(executable) if executable else None,
            "detail": detail,
        }
    return reports


def doctor(project_value: str | Path, probe_executors: bool = False) -> dict[str, Any]:
    project = project_root(project_value)
    errors: list[str] = []
    warnings: list[str] = []
    try:
        router = load_router(project)
    except RouterError as exc:
        router = {}
        errors.append(str(exc))
    try:
        state = read_json(project / ".game-router" / "state.json")
        versions = versions_from_state(state)
        if any(value < 1 for value in versions.values()):
            errors.append("版本号必须大于等于 1")
    except RouterError as exc:
        errors.append(str(exc))
    for directory in RUNTIME_DIRS:
        if not (project / directory).is_dir():
            errors.append(f"缺少目录：{directory}")
    if not (project / ".gitignore").is_file() or "# game-model-router local runtime" not in read_text(project / ".gitignore"):
        warnings.append(".gitignore 缺少本地运行目录规则")
    if not router.get("profiles"):
        warnings.append("尚未配置模型 profile；使用 profile-set 添加")
    if not router.get("routes"):
        warnings.append("尚未配置任务 route；使用 route-set 添加")
    executors = executor_diagnostics(probe_executors)
    configured_executors = {
        profile.get("executor") or infer_executor(profile.get("provider"))
        for profile in router.get("profiles", {}).values()
        if isinstance(profile, dict)
    }
    configured_executors.discard(None)
    for executor in sorted(configured_executors):
        report = executors[executor]
        if not report.get("callable"):
            warnings.append(f"executor {executor} 当前不可自动调用：{report['status']}")
        elif probe_executors and report.get("ready") is False:
            warnings.append(f"executor {executor} readiness probe 未通过：{report.get('detail') or report['status']}")
    return {
        "ok": not errors,
        "project": str(project),
        "profiles": sorted(router.get("profiles", {})),
        "routes": sorted(router.get("routes", {})),
        "executors": executors,
        "errors": errors,
        "warnings": warnings,
    }


def status(project_value: str | Path, task_id: str | None) -> dict[str, Any]:
    project = project_root(project_value)
    state = read_json(project / ".game-router" / "state.json")
    if not task_id:
        tasks = sorted(path.stem for path in (project / ".game-router" / "tasks").glob("*.json"))
        checkpoints = sorted(path.name.removesuffix(".accepted.json") for path in (project / ".game-router" / "checkpoints").glob("*.accepted.json"))
        return {"ok": True, "versions": versions_from_state(state), "tasks": tasks, "accepted_tasks": checkpoints}
    require_safe_task_id(task_id)
    checkpoint = project / ".game-router" / "checkpoints" / f"{task_id}.accepted.json"
    review = project / ".game-router" / "reviews" / f"{task_id}.merged.json"
    result = project / ".game-router" / "results" / f"{task_id}.json"
    result_candidates = sorted((project / ".game-router" / "results").glob(f"{task_id}*.json"))
    packet = project / ".game-router" / "packets" / f"{task_id}.packet.json"
    task = project / ".game-router" / "tasks" / f"{task_id}.json"
    if checkpoint.is_file():
        return {"ok": True, "task_id": task_id, "status": "accepted", "next_step": "none", "checkpoint": str(checkpoint)}
    if review.is_file():
        merged = read_json(review)
        return {"ok": not merged.get("blocking_count"), "task_id": task_id, "status": "reviewed", "next_step": "accept" if not merged.get("blocking_count") else "fix-and-review"}
    if result.is_file() or result_candidates:
        return {
            "ok": True,
            "task_id": task_id,
            "status": "result-ready",
            "next_step": "formal-integration-or-review-merge",
            "results": [str(path) for path in result_candidates],
        }
    if packet.is_file():
        return {"ok": True, "task_id": task_id, "status": "packed", "next_step": "invoke-or-external-worker"}
    if task.is_file():
        return {"ok": True, "task_id": task_id, "status": "contract-ready", "next_step": "pack"}
    return {"ok": False, "task_id": task_id, "status": "missing", "next_step": "task-new"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Standalone auditable model router for Codex projects")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init")
    init_parser.add_argument("--project", required=True)
    init_parser.add_argument("--title", required=True)
    init_parser.add_argument("--json", action="store_true")

    doctor_parser = subparsers.add_parser("doctor")
    doctor_parser.add_argument("--project", required=True)
    doctor_parser.add_argument("--probe-executors", action="store_true")
    doctor_parser.add_argument("--json", action="store_true")

    profile_parser = subparsers.add_parser("profile-set")
    profile_parser.add_argument("--project", required=True)
    profile_parser.add_argument("--name", required=True)
    profile_parser.add_argument("--provider", required=True)
    profile_parser.add_argument("--model", required=True)
    profile_parser.add_argument("--reasoning-effort", required=True)
    profile_parser.add_argument("--executor", choices=EXECUTORS)
    profile_parser.add_argument("--cost-tier")
    profile_parser.add_argument("--json", action="store_true")

    route_config_parser = subparsers.add_parser("route-set")
    route_config_parser.add_argument("--project", required=True)
    route_config_parser.add_argument("--task-type", required=True)
    route_config_parser.add_argument("--default-profile", required=True)
    route_config_parser.add_argument("--economy-profile")
    route_config_parser.add_argument("--quality-profile")
    route_config_parser.add_argument("--critical-profile")
    route_config_parser.add_argument("--review-dimension", action="append", default=[])
    route_config_parser.add_argument("--json", action="store_true")

    task_parser = subparsers.add_parser("task-new")
    task_parser.add_argument("--project", required=True)
    task_parser.add_argument("--task-id")
    task_parser.add_argument("--task-type", required=True)
    task_parser.add_argument("--title", required=True)
    task_parser.add_argument("--objective", required=True)
    task_parser.add_argument("--scope", action="append", default=[])
    task_parser.add_argument("--constraint", action="append", default=[])
    task_parser.add_argument("--accept", action="append", required=True)
    task_parser.add_argument("--source-ref", action="append", required=True)
    task_parser.add_argument("--risk", choices=RISKS, default="medium")
    task_parser.add_argument("--mode", choices=MODES, default="balanced")
    task_parser.add_argument("--version-impact", action="append", choices=VERSION_KEYS, default=[])
    task_parser.add_argument("--json", action="store_true")

    route_parser = subparsers.add_parser("route")
    route_parser.add_argument("--project", required=True)
    route_parser.add_argument("--task", required=True)
    route_parser.add_argument("--profile")
    route_parser.add_argument("--json", action="store_true")

    pack_parser = subparsers.add_parser("pack")
    pack_parser.add_argument("--project", required=True)
    pack_parser.add_argument("--task", required=True)
    pack_parser.add_argument("--required", action="append", default=[])
    pack_parser.add_argument("--include", action="append", default=[])
    pack_parser.add_argument("--character-budget", type=int)
    pack_parser.add_argument("--profile")
    pack_parser.add_argument("--output")
    pack_parser.add_argument("--json", action="store_true")

    invoke_parser = subparsers.add_parser("invoke")
    invoke_parser.add_argument("--project", required=True)
    invoke_parser.add_argument("--packet", required=True)
    invoke_parser.add_argument("--mock", action="store_true")
    invoke_parser.add_argument("--live", action="store_true")
    invoke_parser.add_argument("--executor", choices=EXECUTORS)
    invoke_parser.add_argument("--timeout-sec", type=int, default=600)
    invoke_parser.add_argument("--output")
    invoke_parser.add_argument("--json", action="store_true")

    validate_parser = subparsers.add_parser("validate-response")
    validate_parser.add_argument("--project", required=True)
    validate_parser.add_argument("--packet", required=True)
    validate_parser.add_argument("--input", required=True)
    validate_parser.add_argument("--json", action="store_true")

    review_parser = subparsers.add_parser("review-merge")
    review_parser.add_argument("--project", required=True)
    review_parser.add_argument("--task", required=True)
    review_parser.add_argument("--artifact", required=True)
    review_parser.add_argument("--input", action="append", required=True)
    review_parser.add_argument("--output")
    review_parser.add_argument("--json", action="store_true")

    accept_parser = subparsers.add_parser("accept")
    accept_parser.add_argument("--project", required=True)
    accept_parser.add_argument("--task", required=True)
    accept_parser.add_argument("--packet", required=True)
    accept_parser.add_argument("--result", required=True)
    accept_parser.add_argument("--review", required=True)
    accept_parser.add_argument("--json", action="store_true")

    status_parser = subparsers.add_parser("status")
    status_parser.add_argument("--project", required=True)
    status_parser.add_argument("--task-id")
    status_parser.add_argument("--json", action="store_true")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "init":
            result = init_project(args.project, args.title)
        elif args.command == "doctor":
            result = doctor(args.project, args.probe_executors)
        elif args.command == "profile-set":
            result = profile_set(args.project, args.name, args.provider, args.model, args.reasoning_effort, args.cost_tier, args.executor)
        elif args.command == "route-set":
            result = route_set(args.project, args.task_type, args.default_profile, args.economy_profile, args.quality_profile, args.critical_profile, args.review_dimension)
        elif args.command == "task-new":
            result = task_new(args.project, args.task_type, args.title, args.objective, args.accept, args.source_ref, args.scope, args.constraint, args.risk, args.mode, args.version_impact, args.task_id)
        elif args.command == "route":
            result = route_task(args.project, args.task, args.profile)
        elif args.command == "pack":
            result = pack_task(args.project, args.task, args.required, args.include, args.character_budget, args.profile, args.output)
        elif args.command == "invoke":
            result = invoke(args.project, args.packet, args.mock, args.output, args.executor, args.timeout_sec, args.live)
        elif args.command == "validate-response":
            result = validate_response(args.project, args.packet, args.input)
        elif args.command == "review-merge":
            result = review_merge(args.project, args.task, args.artifact, args.input, args.output)
        elif args.command == "accept":
            result = accept_task(args.project, args.task, args.packet, args.result, args.review)
        elif args.command == "status":
            result = status(args.project, args.task_id)
        else:
            raise RouterError(f"未知命令：{args.command}")
        print(json_text(result) if getattr(args, "json", False) else json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok", True) else 2
    except RouterError as exc:
        error = {"ok": False, "error": str(exc)}
        print(json_text(error) if getattr(args, "json", False) else str(exc), file=sys.stdout if getattr(args, "json", False) else sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
