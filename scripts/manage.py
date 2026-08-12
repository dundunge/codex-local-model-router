#!/usr/bin/env python3
"""Install, verify, or safely uninstall Codex Local Model Router runtime files."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_SOURCE = REPO_ROOT / "router-skill" / "game-model-router"
TEMPLATE_SOURCE = REPO_ROOT / "agent-templates"
AGENT_NAMES = (
    "game-grok.toml",
    "game-deepseek.toml",
    "game-antigravity-gemini.toml",
    "game-antigravity-opus.toml",
)


class ManageError(RuntimeError):
    pass


def codex_home(value: str | None) -> Path:
    raw = value or os.environ.get("CODEX_HOME")
    return Path(raw).expanduser().resolve() if raw else (Path.home() / ".codex").resolve()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def receipt_path(home: Path) -> Path:
    return home / ".codex-local-model-router" / "install-receipt.json"


def file_inventory(root: Path) -> dict[str, str]:
    return {
        str(path.resolve()): sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }


def render_agent(template: Path, router_script: Path) -> str:
    escaped = str(router_script.resolve()).replace("\\", "/")
    return template.read_text(encoding="utf-8").replace("{{ROUTER_SCRIPT}}", escaped)


def install(home: Path, force: bool) -> dict:
    skill_target = home / "skills" / "game-model-router"
    agents_target = home / "agents"
    receipt = receipt_path(home)
    managed = [skill_target, *(agents_target / name for name in AGENT_NAMES)]
    conflicts = [str(path) for path in managed if path.exists()]
    if conflicts and not force:
        raise ManageError("Managed paths already exist; rerun with --force after reviewing them: " + ", ".join(conflicts))

    home.mkdir(parents=True, exist_ok=True)
    if skill_target.exists():
        shutil.rmtree(skill_target)
    shutil.copytree(SKILL_SOURCE, skill_target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    agents_target.mkdir(parents=True, exist_ok=True)
    router_script = skill_target / "scripts" / "game_model_router.py"
    for name in AGENT_NAMES:
        template = TEMPLATE_SOURCE / f"{name}.in"
        (agents_target / name).write_text(render_agent(template, router_script), encoding="utf-8", newline="\n")

    inventory = file_inventory(skill_target)
    for name in AGENT_NAMES:
        path = agents_target / name
        inventory[str(path.resolve())] = sha256(path)
    payload = {
        "schema_version": 1,
        "repository": "https://github.com/dundunge/codex-local-model-router",
        "version": "0.1.0",
        "codex_home": str(home),
        "skill": str(skill_target),
        "agents": [str((agents_target / name).resolve()) for name in AGENT_NAMES],
        "files": inventory,
    }
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"ok": True, "installed": len(inventory), "receipt": str(receipt)}


def verify(home: Path) -> dict:
    receipt = receipt_path(home)
    if not receipt.is_file():
        raise ManageError(f"Installation receipt not found: {receipt}")
    payload = json.loads(receipt.read_text(encoding="utf-8"))
    missing: list[str] = []
    changed: list[str] = []
    for raw_path, expected in payload.get("files", {}).items():
        path = Path(raw_path)
        if not path.is_file():
            missing.append(raw_path)
        elif sha256(path) != expected:
            changed.append(raw_path)
    return {"ok": not missing and not changed, "missing": missing, "changed": changed, "receipt": str(receipt)}


def uninstall(home: Path) -> dict:
    receipt = receipt_path(home)
    if not receipt.is_file():
        raise ManageError(f"Installation receipt not found: {receipt}")
    payload = json.loads(receipt.read_text(encoding="utf-8"))
    removed: list[str] = []
    preserved: list[str] = []
    for raw_path, expected in sorted(payload.get("files", {}).items(), reverse=True):
        path = Path(raw_path)
        if not path.exists():
            continue
        if not path.is_file() or sha256(path) != expected:
            preserved.append(raw_path)
            continue
        path.unlink()
        removed.append(raw_path)
    for root in [Path(payload.get("skill", ""))]:
        if root.is_dir():
            for directory in sorted((p for p in root.rglob("*") if p.is_dir()), reverse=True):
                try:
                    directory.rmdir()
                except OSError:
                    pass
            try:
                root.rmdir()
            except OSError:
                pass
    if not preserved and receipt.exists():
        receipt.unlink()
        try:
            receipt.parent.rmdir()
        except OSError:
            pass
    return {"ok": not preserved, "removed": removed, "preserved_modified": preserved}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("install", "verify", "uninstall"))
    parser.add_argument("--codex-home")
    parser.add_argument("--force", action="store_true", help="Replace existing managed runtime files during install")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        home = codex_home(args.codex_home)
        result = install(home, args.force) if args.command == "install" else verify(home) if args.command == "verify" else uninstall(home)
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else result)
        return 0 if result.get("ok") else 2
    except (ManageError, OSError, json.JSONDecodeError) as exc:
        result = {"ok": False, "error": str(exc)}
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else str(exc), file=sys.stdout if args.json else sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
