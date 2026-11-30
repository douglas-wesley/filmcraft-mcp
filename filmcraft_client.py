"""Python driver/client for FilmCraft (ArtCraft) via filmcraft-cli (Flatpak)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any


TICKS_PER_SECOND = 254_016_000_000
DEFAULT_WORKSPACE = Path(
    os.environ.get("FILMCRAFT_WORKSPACE", Path(__file__).resolve().parent / "workspace")
)
FLATPAK_APP_ID = "ai.storyteller.filmcraft"

_TICK_FIELDS = ("duration", "start", "end", "sourceIn", "sourceOut", "playhead", "in", "out")


class FilmCraftError(RuntimeError):
    """Raised when a filmcraft-cli invocation or engine command fails."""

    def __init__(
        self,
        message: str,
        *,
        returncode: int = 1,
        stdout: str = "",
        stderr: str = "",
        results: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.results = results or []


def _enrich_ticks(node: Any) -> Any:
    """Recursively attach `*_seconds` sibling keys for tick-based integers."""
    if isinstance(node, list):
        return [_enrich_ticks(item) for item in node]
    if isinstance(node, dict):
        enriched: dict[str, Any] = {}
        for key, value in node.items():
            enriched[key] = _enrich_ticks(value)
            if key in _TICK_FIELDS and isinstance(value, int) and not isinstance(value, bool):
                enriched[f"{key}_seconds"] = round(value / TICKS_PER_SECOND, 6)
        return enriched
    return node


def _extract_first_json(raw: str) -> Any:
    """Decode the first JSON value from mixed CLI stdout."""
    start_idx = min(
        (idx for idx in (raw.find("{"), raw.find("[")) if idx != -1),
        default=-1,
    )
    if start_idx == -1:
        return None
    decoder = json.JSONDecoder()
    obj, _ = decoder.raw_decode(raw[start_idx:])
    return obj


class FilmCraftClient:
    """Wrapper over `flatpak run --command=filmcraft-cli ai.storyteller.filmcraft`."""

    TICKS_PER_SECOND = TICKS_PER_SECOND
    DEFAULT_WORKSPACE = DEFAULT_WORKSPACE

    def __init__(
        self,
        workspace: str | Path | None = None,
        bridge_addr: str | None = None,
        control_token: str | None = None,
    ) -> None:
        self.workspace = Path(workspace) if workspace else DEFAULT_WORKSPACE
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.bridge_addr = (
            bridge_addr if bridge_addr is not None else os.environ.get("FILMCRAFT_BRIDGE")
        )
        self.control_token = (
            control_token
            if control_token is not None
            else os.environ.get("FILMCRAFT_CONTROL_TOKEN")
        )

    @staticmethod
    def seconds_to_ticks(seconds: float) -> int:
        """Convert seconds to FilmCraft exact integer ticks."""
        return int(round(seconds * TICKS_PER_SECOND))

    @staticmethod
    def ticks_to_seconds(ticks: int) -> float:
        """Convert FilmCraft integer ticks to seconds."""
        return ticks / TICKS_PER_SECOND

    def _validate_flatpak_accessible(self, path: Path) -> Path:
        """Warn early if a path sits outside Flatpak-mounted host directories."""
        resolved = path.expanduser().resolve()
        allowed_roots = (
            Path.home().resolve(),
            Path("/media"),
            Path("/run/media"),
            Path("/mnt"),
        )
        if not any(
            resolved == root or root in resolved.parents for root in allowed_roots
        ):
            raise ValueError(
                f"Path '{resolved}' is outside Flatpak-accessible directories "
                f"({', '.join(str(r) for r in allowed_roots)}). Avoid /tmp and store files "
                f"inside '{self.workspace}'."
            )
        return resolved

    def resolve_project_path(self, project_name_or_path: str | Path) -> Path:
        """Resolve a project name or path inside workspace unless already rooted."""
        candidate = Path(project_name_or_path).expanduser()
        if not candidate.is_absolute():
            if candidate.suffix != ".fcproj":
                candidate = candidate.with_suffix(".fcproj")
            candidate = self.workspace / candidate
        return self._validate_flatpak_accessible(candidate)

    def resolve_output_path(self, output_name_or_path: str | Path) -> Path:
        """Resolve an output artifact path inside workspace unless already rooted."""
        candidate = Path(output_name_or_path).expanduser()
        if not candidate.is_absolute():
            candidate = self.workspace / candidate
        validated = self._validate_flatpak_accessible(candidate)
        validated.parent.mkdir(parents=True, exist_ok=True)
        return validated

    def _context_flags(
        self,
        *,
        project_path: str | Path | None = None,
        save: bool = False,
        save_as: str | Path | None = None,
        use_demo: bool = False,
    ) -> list[str]:
        """Build `--bridge`, `--demo`, or `--project`/`--save`/`--save-as` CLI flags."""
        if self.bridge_addr:
            return ["--bridge", self.bridge_addr]
        if use_demo:
            flags = ["--demo"]
            if save_as:
                flags.extend(["--save-as", str(self.resolve_project_path(save_as))])
            return flags

        flags = []
        if project_path is not None:
            proj = self.resolve_project_path(project_path)
            if proj.exists():
                flags.extend(["--project", str(proj)])
                if save_as:
                    flags.extend(["--save-as", str(self.resolve_project_path(save_as))])
                elif save:
                    flags.append("--save")
            else:
                target = self.resolve_project_path(save_as) if save_as else proj
                target.parent.mkdir(parents=True, exist_ok=True)
                flags.extend(["--save-as", str(target)])
        elif save_as is not None:
            target = self.resolve_project_path(save_as)
            target.parent.mkdir(parents=True, exist_ok=True)
            flags.extend(["--save-as", str(target)])
        return flags

    def run_cli(
        self, args: list[str], stdin_text: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Execute `filmcraft-cli` inside Flatpak and return the completed process."""
        cmd = ["flatpak", "run", "--command=filmcraft-cli"]
        env = os.environ.copy()
        if self.control_token:
            env["FILMCRAFT_CONTROL_TOKEN"] = self.control_token
            cmd.append(f"--env=FILMCRAFT_CONTROL_TOKEN={self.control_token}")
        cmd.append(FLATPAK_APP_ID)
        cmd.extend(args)

        return subprocess.run(
            cmd,
            input=stdin_text,
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )

    def run_batch(
        self,
        commands: list[dict[str, Any]],
        project_path: str | Path | None = None,
        save_as: str | Path | None = None,
        use_demo: bool = False,
        keep_going: bool = False,
    ) -> list[dict[str, Any]]:
        """Execute a list of `{id, params}` engine commands via JSONL `run -`."""
        if not commands:
            return []

        jsonl_lines = [
            json.dumps(
                {"id": step["id"], "params": step.get("params") or {}},
                ensure_ascii=False,
            )
            for step in commands
        ]
        stdin_payload = "\n".join(jsonl_lines) + "\n"

        flags = self._context_flags(
            project_path=project_path,
            save=True,
            save_as=save_as,
            use_demo=use_demo,
        )
        if keep_going:
            flags.append("--keep-going")
        flags.extend(["run", "-"])

        proc = self.run_cli(flags, stdin_text=stdin_payload)

        results: list[dict[str, Any]] = []
        for line in proc.stdout.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                results.append(json.loads(stripped))
            except json.JSONDecodeError:
                results.append({"raw": stripped})

        failed_steps = [r for r in results if isinstance(r, dict) and r.get("ok") is False]
        if proc.returncode != 0 or failed_steps:
            detail = (
                "; ".join(
                    f"line {r.get('line', '?')} ({r.get('id', '?')}): {r.get('error', r)}"
                    for r in failed_steps
                )
                or proc.stderr.strip()
                or proc.stdout.strip()
                or f"exit code {proc.returncode}"
            )
            raise FilmCraftError(
                f"FilmCraft batch failed: {detail}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
                results=results,
            )

        return results

    def inspect(
        self,
        target: str = "both",
        project_path: str | Path | None = None,
        use_demo: bool = False,
    ) -> dict[str, Any]:
        """Inspect project tree, active sequence, or both, with seconds attached."""
        flags = self._context_flags(
            project_path=project_path,
            save=False,
            use_demo=use_demo and project_path is None,
        )
        flags.append("inspect")
        if target in ("project", "sequence"):
            flags.append(target)

        proc = self.run_cli(flags)
        if proc.returncode != 0:
            raise FilmCraftError(
                f"FilmCraft inspect failed: {proc.stderr.strip() or proc.stdout.strip()}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        parsed = _extract_first_json(proc.stdout)
        if parsed is None:
            raise FilmCraftError(
                f"Unexpected non-JSON inspect output: {proc.stdout}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        return _enrich_ticks(parsed)

    def render_frame(
        self,
        project_path: str | Path | None,
        seconds: float,
        out_png: str | Path,
        scale: float = 0.5,
        allow_offline: bool = True,
    ) -> dict[str, Any]:
        """Render a single timeline frame at `seconds` into a PNG file."""
        out_path = self.resolve_output_path(out_png)
        flags = self._context_flags(
            project_path=project_path,
            use_demo=project_path is None and not self.bridge_addr,
        )
        flags.extend(
            [
                "render",
                "--seconds",
                str(seconds),
                "--out",
                str(out_path),
                "--scale",
                str(scale),
            ]
        )
        if allow_offline:
            flags.append("--allow-offline")

        proc = self.run_cli(flags)
        if proc.returncode != 0:
            raise FilmCraftError(
                f"FilmCraft render failed: {proc.stderr.strip() or proc.stdout.strip()}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        return {
            "path": str(out_path),
            "seconds": seconds,
            "scale": scale,
            "size_bytes": out_path.stat().st_size if out_path.exists() else 0,
            "message": proc.stdout.strip(),
        }

    def export_media(
        self,
        project_path: str | Path | None,
        out_path: str | Path,
        format_name: str = "h264",
        scale: float = 0.5,
        start_sec: float | None = None,
        end_sec: float | None = None,
        allow_offline: bool = True,
    ) -> dict[str, Any]:
        """Export the active sequence to video/audio using `filmcraft-cli export`."""
        resolved_out = self.resolve_output_path(out_path)
        flags = self._context_flags(
            project_path=project_path,
            use_demo=project_path is None and not self.bridge_addr,
        )
        flags.extend(
            [
                "export",
                str(resolved_out),
                "--format",
                format_name,
                "--scale",
                str(scale),
            ]
        )
        if start_sec is not None and end_sec is not None:
            flags.extend(["--start", str(start_sec), "--end", str(end_sec)])
        if allow_offline:
            flags.append("--allow-offline")

        proc = self.run_cli(flags)
        if proc.returncode != 0:
            raise FilmCraftError(
                f"FilmCraft export failed: {proc.stderr.strip() or proc.stdout.strip()}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        parsed = _extract_first_json(proc.stdout) or {}
        if isinstance(parsed, dict):
            parsed["size_bytes"] = resolved_out.stat().st_size if resolved_out.exists() else 0
            parsed["path"] = str(resolved_out)
        return parsed

    def list_commands(self, filter_text: str = "") -> list[dict[str, Any]]:
        """Return available FilmCraft engine commands as JSON records."""
        args = ["commands"]
        if filter_text:
            args.append(filter_text)
        args.append("--json")

        proc = self.run_cli(args)
        if proc.returncode != 0:
            raise FilmCraftError(
                f"FilmCraft commands listing failed: {proc.stderr.strip()}",
                returncode=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        parsed = _extract_first_json(proc.stdout)
        return parsed if isinstance(parsed, list) else []
