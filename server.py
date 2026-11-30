"""MCP Orchestrator Server for FilmCraft (ArtCraft) and NLE Interchange (Filmora)."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from filmcraft_client import FilmCraftClient, FilmCraftError

mcp = MCPServer("FilmCraftOrchestrator")
client = FilmCraftClient()


def _flatten_project_items(root: dict[str, Any], bin_name: str = "Root") -> list[dict[str, Any]]:
    """Collect all media/sequence items recursively from the project tree."""
    items: list[dict[str, Any]] = []
    for child in root.get("children", []):
        if "children" in child:
            items.extend(_flatten_project_items(child, bin_name=child.get("name", bin_name)))
        elif "item" in child:
            items.append(
                {
                    "item_id": child["item"],
                    "name": child.get("name"),
                    "type": child.get("type"),
                    "bin": bin_name,
                    "duration": child.get("duration"),
                    "duration_seconds": child.get("duration_seconds"),
                }
            )
    return items


def _build_import_commands(
    demo_scenes: list[str] | None,
    media_paths: list[str] | None,
) -> list[dict[str, Any]]:
    """Create FilmCraft import commands for demo scenes and validated local files."""
    commands: list[dict[str, Any]] = []
    for scene in demo_scenes or []:
        commands.append({"id": "file.importDemoFootage", "params": {"scene": scene}})

    if media_paths:
        validated_paths: list[str] = []
        for raw_path in media_paths:
            path_obj = client._validate_flatpak_accessible(Path(raw_path))
            if not path_obj.exists():
                raise FileNotFoundError(f"Media file not found: {path_obj}")
            validated_paths.append(str(path_obj))
        commands.append({"id": "file.import", "params": {"paths": validated_paths}})
    return commands


def _summarize_sequence(seq: dict[str, Any] | None) -> dict[str, Any] | None:
    """Summarize sequence tracks, clips, and captions for agent consumption."""
    if not seq:
        return None

    def _summarize_tracks(tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        summary: list[dict[str, Any]] = []
        for track in tracks:
            clips = [
                {
                    "clip_id": item.get("clip"),
                    "item_id": item.get("item"),
                    "name": item.get("name"),
                    "start_seconds": item.get("start_seconds"),
                    "end_seconds": item.get("end_seconds"),
                    "duration_seconds": item.get("duration_seconds"),
                    "source_in_seconds": item.get("sourceIn_seconds"),
                    "source_out_seconds": item.get("sourceOut_seconds"),
                    "link": item.get("link"),
                }
                for item in track.get("items", [])
            ]
            summary.append(
                {
                    "track_id": track.get("id"),
                    "name": track.get("name"),
                    "enabled": track.get("enabled"),
                    "locked": track.get("locked"),
                    "clips": clips,
                }
            )
        return summary

    return {
        "sequence_id": seq.get("id"),
        "name": seq.get("name"),
        "duration": seq.get("duration"),
        "duration_seconds": seq.get("duration_seconds"),
        "duration_frames": seq.get("durationFrames"),
        "playhead_seconds": seq.get("playhead_seconds"),
        "settings": seq.get("settings"),
        "video_tracks": _summarize_tracks(seq.get("video", [])),
        "audio_tracks": _summarize_tracks(seq.get("audio", [])),
    }


@mcp.tool()
def create_video_project(
    project_name: str,
    sequence_name: str = "Main Edit",
    width: int = 1920,
    height: int = 1080,
    fps: float = 24.0,
    demo_scenes: list[str] | None = None,
    media_paths: list[str] | None = None,
) -> dict[str, Any]:
    """
    Cria um novo projeto FilmCraft (.fcproj), importa mídias e cria a sequência inicial.
    `demo_scenes` aceita: OceanSunset, Aurora, CityNight, Dunes, Plasma, Forest.
    """
    proj_path = client.resolve_project_path(project_name)
    commands: list[dict[str, Any]] = [
        {"id": "file.newProject", "params": {"name": Path(project_name).stem}},
        *_build_import_commands(demo_scenes, media_paths),
        {
            "id": "file.newSequence",
            "params": {
                "name": sequence_name,
                "width": width,
                "height": height,
                "fps": fps,
            },
        },
    ]

    # Always write a fresh project file via save_as without loading stale state.
    results = client.run_batch(commands, project_path=None, save_as=proj_path)
    state = inspect_project_state(str(proj_path))
    return {
        "project_path": str(proj_path),
        "commands_executed": len(results),
        "batch_results": results,
        **state,
    }


@mcp.tool()
def inspect_project_state(project_name_or_path: str) -> dict[str, Any]:
    """
    Inspeciona a árvore de mídia do projeto e o estado detalhado da timeline ativa
    (IDs de itens, clipes, tracks e durações em ticks e segundos).
    """
    proj_path = client.resolve_project_path(project_name_or_path)
    raw = client.inspect(target="both", project_path=proj_path)
    project_data = raw.get("project") or {}
    sequence_data = raw.get("sequence")
    return {
        "project_path": str(proj_path),
        "project_name": project_data.get("name"),
        "active_sequence_id": project_data.get("activeSequence"),
        "media_items": _flatten_project_items(project_data.get("root", {})),
        "sequence_summary": _summarize_sequence(sequence_data),
    }


@mcp.tool()
def import_media_assets(
    project_name_or_path: str,
    media_paths: list[str] | None = None,
    demo_scenes: list[str] | None = None,
) -> dict[str, Any]:
    """
    Importa arquivos locais (vídeo/áudio/imagem) ou cenas demo para um projeto existente.
    """
    proj_path = client.resolve_project_path(project_name_or_path)
    commands = _build_import_commands(demo_scenes, media_paths)
    if not commands:
        return {"project_path": str(proj_path), "imported": [], "media_items": []}

    results = client.run_batch(commands, project_path=proj_path)
    state = inspect_project_state(str(proj_path))
    return {
        "project_path": str(proj_path),
        "batch_results": results,
        "media_items": state["media_items"],
    }


@mcp.tool()
def assemble_timeline(
    project_name_or_path: str,
    clips_plan: list[dict[str, Any]],
    add_cross_dissolve: bool = False,
    transition_frames: int = 12,
) -> dict[str, Any]:
    """
    Posiciona clipes na timeline a partir de um plano declarativo.
    Cada item em `clips_plan` aceita: item_id (int), track (str='V1'),
    timeline_start_sec (float), source_in_sec (float=0.0), duration_sec (float?), insert (bool=False).
    """
    proj_path = client.resolve_project_path(project_name_or_path)
    place_commands: list[dict[str, Any]] = []
    for entry in clips_plan:
        params: dict[str, Any] = {
            "item": int(entry["item_id"]),
            "track": entry.get("track", "V1"),
            "seconds": float(entry.get("timeline_start_sec", 0.0)),
            "sourceIn": {"seconds": float(entry.get("source_in_sec", 0.0))},
            "insert": bool(entry.get("insert", False)),
        }
        if entry.get("duration_sec") is not None:
            params["duration"] = {"seconds": float(entry["duration_sec"])}
        if entry.get("audio_track") is not None:
            params["audioTrack"] = entry["audio_track"]
        if entry.get("video") is not None:
            params["video"] = bool(entry["video"])
        if entry.get("audio") is not None:
            params["audio"] = bool(entry["audio"])
        place_commands.append({"id": "timeline.place", "params": params})

    place_results = client.run_batch(place_commands, project_path=proj_path)

    transition_results: list[dict[str, Any]] = []
    if add_cross_dissolve and len(place_results) > 1:
        placed_video_clips: list[int] = []
        for res in place_results:
            clips = res.get("result", {}).get("clips", [])
            if clips:
                placed_video_clips.append(int(clips[0]))

        transition_commands = [
            {
                "id": "sequence.applyVideoTransition",
                "params": {
                    "clip": clip_id,
                    "effect": "cross_dissolve",
                    "frames": int(transition_frames),
                    "edge": "in",
                    "align": "start",
                },
            }
            for clip_id in placed_video_clips[1:]
        ]
        if transition_commands:
            transition_results = client.run_batch(
                transition_commands, project_path=proj_path
            )

    state = inspect_project_state(str(proj_path))
    return {
        "project_path": str(proj_path),
        "placed_results": place_results,
        "transition_results": transition_results,
        "sequence_summary": state["sequence_summary"],
    }


@mcp.tool()
def auto_cut_intervals(
    project_name_or_path: str,
    remove_ranges: list[dict[str, float]] | None = None,
    razor_points_sec: list[float] | None = None,
    mode: str = "ripple_extract",
    track: str = "V1",
) -> dict[str, Any]:
    """
    Automatiza cortes e remoções de trechos na timeline sem deslocamento de índices.
    `remove_ranges` (ex: [{'start_sec': 2.0, 'end_sec': 3.5}]) é ordenado do fim para o início.
    `mode` pode ser 'ripple_extract' (fecha buracos) ou 'lift' (mantém espaço vazio).
    """
    if mode not in ("ripple_extract", "lift"):
        raise ValueError("`mode` must be 'ripple_extract' or 'lift'.")

    proj_path = client.resolve_project_path(project_name_or_path)
    commands: list[dict[str, Any]] = []

    if remove_ranges:
        sorted_ranges = sorted(
            remove_ranges,
            key=lambda item: float(item["start_sec"]),
            reverse=True,
        )
        extract_cmd = "sequence.extract" if mode == "ripple_extract" else "sequence.lift"
        for rng in sorted_ranges:
            start_sec = float(rng["start_sec"])
            end_sec = float(rng["end_sec"])
            if end_sec <= start_sec:
                raise ValueError(
                    f"Invalid cut range: end_sec ({end_sec}) must be > start_sec ({start_sec})."
                )
            commands.append(
                {
                    "id": "markers.markIn",
                    "params": {"seconds": start_sec, "target": "program"},
                }
            )
            commands.append(
                {
                    "id": "markers.markOut",
                    "params": {"seconds": end_sec, "target": "program"},
                }
            )
            commands.append({"id": extract_cmd, "params": {}})
        commands.append({"id": "markers.clearInOut", "params": {"target": "program"}})

    if razor_points_sec:
        for sec in sorted((float(s) for s in razor_points_sec), reverse=True):
            commands.append(
                {
                    "id": "timeline.razor",
                    "params": {
                        "time": client.seconds_to_ticks(sec),
                        "track": track,
                    },
                }
            )

    if not commands:
        state = inspect_project_state(str(proj_path))
        return {
            "project_path": str(proj_path),
            "cuts_applied": 0,
            "sequence_summary": state["sequence_summary"],
        }

    results = client.run_batch(commands, project_path=proj_path)
    state = inspect_project_state(str(proj_path))
    seq_summary = state["sequence_summary"] or {}
    return {
        "project_path": str(proj_path),
        "mode": mode,
        "cuts_applied": len(remove_ranges or []) + len(razor_points_sec or []),
        "new_duration_seconds": seq_summary.get("duration_seconds"),
        "batch_results": results,
        "sequence_summary": seq_summary,
    }


@mcp.tool()
def add_captions_and_effects(
    project_name_or_path: str,
    captions: list[dict[str, Any]] | None = None,
    effects: list[dict[str, Any]] | None = None,
    caption_track_name: str = "Subtitles PT-BR",
) -> dict[str, Any]:
    """
    Cria trilha de legendas se necessário, adiciona legendas temporizadas e aplica efeitos em clipes.
    """
    proj_path = client.resolve_project_path(project_name_or_path)
    commands: list[dict[str, Any]] = []

    if captions:
        existing = client.run_batch(
            [{"id": "captions.list", "params": {}}], project_path=proj_path
        )
        tracks = existing[0].get("result", {}).get("tracks", []) if existing else []
        if not tracks:
            commands.append(
                {
                    "id": "captions.newTrack",
                    "params": {
                        "format": "Subtitle",
                        "name": caption_track_name,
                        "language": "pt-BR",
                    },
                }
            )
        for cap in captions:
            commands.append(
                {
                    "id": "captions.add",
                    "params": {
                        "track": cap.get("track", "C1"),
                        "text": str(cap["text"]),
                        "seconds": float(cap.get("seconds", cap.get("start_sec", 0.0))),
                        "durationSeconds": float(
                            cap.get("duration_sec", cap.get("durationSeconds", 3.0))
                        ),
                    },
                }
            )

    for eff in effects or []:
        clips = [int(eff["clip_id"])] if "clip_id" in eff else [int(c) for c in eff["clips"]]
        commands.append(
            {
                "id": "effects.apply",
                "params": {"clips": clips, "effect": eff["effect"]},
            }
        )
        for param_name, param_val in (eff.get("params") or {}).items():
            for cid in clips:
                commands.append(
                    {
                        "id": "effects.setParam",
                        "params": {
                            "clip": cid,
                            "effect": eff["effect"],
                            "param": param_name,
                            "value": param_val,
                        },
                    }
                )

    results = client.run_batch(commands, project_path=proj_path) if commands else []
    return {
        "project_path": str(proj_path),
        "commands_executed": len(results),
        "batch_results": results,
    }


@mcp.tool()
def export_video_and_interchange(
    project_name_or_path: str,
    output_video_name: str | None = "output.mp4",
    interchange_format: str | None = "xml",
    preview_frame_sec: float | None = 1.0,
    scale: float = 0.5,
    interchange_output_name: str | None = None,
    preview_output_name: str | None = None,
) -> dict[str, Any]:
    """
    Exporta o vídeo final (H.264 MP4), renderiza frame PNG de preview e gera arquivo
    de intercâmbio (xml FCP7 compatível com Filmora/Premiere/DaVinci, fcpxml, otio, edl).
    """
    proj_path = client.resolve_project_path(project_name_or_path)
    report: dict[str, Any] = {"project_path": str(proj_path)}

    if output_video_name:
        report["video"] = client.export_media(
            proj_path, output_video_name, format_name="h264", scale=scale
        )

    if preview_frame_sec is not None:
        png_name = preview_output_name or f"{proj_path.stem}_preview.png"
        report["preview"] = client.render_frame(
            proj_path, float(preview_frame_sec), png_name, scale=scale
        )

    if interchange_format:
        ext = interchange_format.lower().lstrip(".")
        interchange_name = interchange_output_name or f"{proj_path.stem}_interchange.{ext}"
        interchange_path = client.resolve_output_path(interchange_name)
        res = client.run_batch(
            [
                {
                    "id": "file.exportInterchange",
                    "params": {"format": ext, "path": str(interchange_path)},
                }
            ],
            project_path=proj_path,
        )
        report["interchange"] = {
            "format": ext,
            "path": str(interchange_path),
            "size_bytes": interchange_path.stat().st_size if interchange_path.exists() else 0,
            "details": res[0].get("result") if res else {},
        }

    return report


@mcp.tool()
def execute_raw_commands(
    project_name_or_path: str,
    commands: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Executa diretamente uma lista de comandos nativos `{id, params}` do motor FilmCraft.
    """
    proj_path = client.resolve_project_path(project_name_or_path)
    results = client.run_batch(commands, project_path=proj_path)
    return {
        "project_path": str(proj_path),
        "commands_executed": len(results),
        "results": results,
    }


@mcp.tool()
def search_engine_commands(query: str = "") -> list[dict[str, Any]]:
    """
    Descobre comandos disponíveis no motor do FilmCraft (650+ comandos) filtrados por texto.
    """
    return client.list_commands(filter_text=query)


@mcp.tool()
def get_live_bridge_instructions(port: int = 9876) -> dict[str, Any]:
    """
    Gera um token hex de 64 caracteres e retorna os comandos para conectar o
    Orquestrador MCP em tempo real à GUI aberta do FilmCraft (--control / --bridge).
    """
    token = secrets.token_hex(32)
    return {
        "port": port,
        "token": token,
        "launch_filmcraft_gui": (
            f"FILMCRAFT_CONTROL_TOKEN={token} "
            f"flatpak run ai.storyteller.filmcraft --control {port} --empty"
        ),
        "connect_orchestrator_env": {
            "FILMCRAFT_BRIDGE": f"127.0.0.1:{port}",
            "FILMCRAFT_CONTROL_TOKEN": token,
        },
        "test_cli_bridge": (
            f"FILMCRAFT_CONTROL_TOKEN={token} "
            f"flatpak run --command=filmcraft-cli ai.storyteller.filmcraft "
            f"--bridge 127.0.0.1:{port} inspect sequence"
        ),
    }


if __name__ == "__main__":
    mcp.run()
