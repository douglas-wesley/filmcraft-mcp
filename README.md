# MCP Orchestrator for FilmCraft (ArtCraft) & Filmora Interchange

Architecture and practical implementation of a Python **MCP (Model Context Protocol) Orchestrator** (`mcp>=2.3.0`) that automates project creation, timeline assembly, precision cuts, captions, effects, visual previews, and video rendering using the **FilmCraft** engine (part of the **ArtCraft** suite installed locally via Flatpak), with timeline interchange exports (`FCP 7 XML` and `OpenTimelineIO`) for finishing edits in **Wondershare Filmora** or other NLEs.

---

## 1. System Architecture

```mermaid
flowchart TD
    LLM["AI Agent / MCP Client (Antigravity, Claude, Codex)"]
    MCP["Python MCP Server (server.py — FilmCraftOrchestrator)"]
    DRV["Python Driver (filmcraft_client.py — Ticks & Flatpak Guard)"]
    CLI["filmcraft-cli (Flatpak ai.storyteller.filmcraft)"]
    HEADLESS["Headless Mode (.fcproj in workspace/)"]
    BRIDGE["Live Bridge Mode (TCP 127.0.0.1:PORT + Hex Token)"]
    GUI["FilmCraft GUI (ArtCraft Desktop)"]
    OUT["Output Artifacts (.mp4, .png, .xml FCP7, .otio)"]
    FILMORA["Wondershare Filmora / Premiere / DaVinci"]

    LLM <-->|"JSON-RPC stdio (MCP Tools)"| MCP
    MCP --> DRV
    DRV -->|"JSONL batch / inspect / render / export"| CLI
    CLI -->|"--project / --save-as"| HEADLESS
    CLI -->|"--bridge (real-time)"| BRIDGE
    BRIDGE <--> GUI
    HEADLESS --> OUT
    GUI --> OUT
    OUT -->|"Import Timeline XML / MP4 Media"| FILMORA
```

### Role of Each Layer
1. **`server.py` (`FilmCraftOrchestrator`)**: Semantic layer for the LLM agent. Translates high-level editing intents (assembling a clip plan, cutting intervals by seconds, adding captions, exporting) into deterministic command sequences.
2. **`filmcraft_client.py` (`FilmCraftClient`)**: Technical driver encapsulating:
   - Calls to `flatpak run --command=filmcraft-cli ai.storyteller.filmcraft` in **Headless** mode (`--project` / `--save` / `--save-as`) or **Live Bridge** mode (`--bridge` + `FILMCRAFT_CONTROL_TOKEN`).
   - **Flatpak Sandbox Guard**: FilmCraft's Flatpak mounts `home`, `/media`, `/run/media`, and `/mnt`, but **cannot see the host `/tmp`**. The driver validates paths and centralizes projects and renders inside `workspace/`.
   - **Exact Tick Conversion**: Converts seconds to FilmCraft's integer timebase (`254_016_000_000` ticks/second) and enriches `inspect` JSON payloads with `*_seconds` fields.
3. **ArtCraft (FilmCraft) & Wondershare Filmora Bridge**:
   - **ArtCraft / FilmCraft**: Natively driven via **650+ engine commands** in Rust (with native Undo/Redo history, GPU compositor, and H.264/AAC encoders).
   - **Wondershare Filmora**: Does not expose an open native API/MCP; therefore, the orchestrator automates heavy editing and cuts in FilmCraft and exports **FCP 7 XML (`.xml`)**, **FCPXML (`.fcpxml`)**, **OpenTimelineIO (`.otio`)**, **EDL (`.edl`)**, or **H.264 MP4** for optional finishing in Filmora.

---

## 2. Time Math & Drift-Free Cutting Algorithm

- **Exact Ticks**: FilmCraft uses `254_016_000_000` ticks per second (`TICKS_PER_SECOND = 254_016_000_000`), an exact common multiple of 23.976, 24, 25, 29.97, 30, 50, 59.94, and 60 fps.
- **Reverse-Order Cutting (`auto_cut_intervals`)**:
  When removing multiple `[start_sec, end_sec]` intervals in `ripple_extract` mode, cutting from start to end would shift later timestamps to the left. To prevent timestamp drift, the orchestrator **sorts intervals in descending order of `start_sec`** before running:
  1. `markers.markIn` (`target="program"`, `seconds=start_sec`)
  2. `markers.markOut` (`target="program"`, `seconds=end_sec`)
  3. `sequence.extract` (removes the range and closes the gap automatically) or `sequence.lift` (leaves an empty gap)
  4. `markers.clearInOut` at the end so future exports are not constrained.

---

## 3. Exposed MCP Tools

| MCP Tool | Purpose |
|---|---|
| `create_video_project` | Creates `.fcproj`, imports demo scenes or local media, and initializes a sequence (`1920x1080`, `24fps`, etc.). |
| `inspect_project_state` | Lists bins, media `item_id`s, tracks, and timeline clips with timestamps in ticks and seconds. |
| `import_media_assets` | Imports new local files (`.mp4`, `.mov`, `.wav`, `.png`, etc.) or demo scenes into an existing project. |
| `assemble_timeline` | Places multiple clips onto the timeline with `sourceIn`, `duration`, and optional `cross_dissolve` transitions. |
| `auto_cut_intervals` | Applies `ripple_extract` / `lift` cuts across intervals (reverse order) and `timeline.razor` splits. |
| `add_captions_and_effects` | Creates a caption track (`captions.newTrack`), adds timed captions (`captions.add`), and applies effects (`effects.apply` / `effects.setParam`). |
| `export_video_and_interchange` | Exports H.264 MP4 video, renders a PNG frame preview, and exports XML/FCPXML/OTIO/EDL for Filmora/other NLEs. |
| `execute_raw_commands` | Executes any list of native `{id, params}` FilmCraft engine commands. |
| `search_engine_commands` | Dynamically searches the 650+ available commands in `filmcraft-cli`. |
| `get_live_bridge_instructions` | Generates a 64-char hex token and instructions to connect the orchestrator to a live FilmCraft GUI window. |

---

## 4. Getting Started

### Prerequisites & Installation
* **FilmCraft (ArtCraft)** installed via Flatpak (`ai.storyteller.filmcraft`).
* **Python 3.10+** with a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Step 1: Run the End-to-End Demo Pipeline (`demo_pipeline.py`)
Run the sample pipeline using your virtual environment's Python:

```bash
python demo_pipeline.py
```

The script executes the full workflow:
1. Creates `workspace/aula_automacao.fcproj` with 3 demo scenes (`OceanSunset`, `CityNight`, `Aurora`).
2. Assembles a 9-second timeline (`3s + 4s + 2s`).
3. Removes `2.0s–3.5s` via `ripple_extract` and applies a `razor` cut at `4.5s` (resulting duration: `7.5s`).
4. Inserts 3 timed captions on track `C1`.
5. Exports `workspace/preview_corte.png`, `workspace/timeline_intercambio.xml`, `workspace/timeline_intercambio.otio`, and `workspace/video_final.mp4`.

### Step 2: Register the Orchestrator in Your MCP Client (`mcp_config.json`)
To let an AI agent drive the editor via natural language, add this block to your MCP client's `mcp_config.json` (e.g., `~/.gemini/config/mcp_config.json`) under `"mcpServers"`:

```json
    "FilmCraftOrchestrator": {
      "command": "/path/to/your/.venv/bin/python",
      "args": [
        "/path/to/filmcraft-mcp/server.py"
      ]
    }
```

### Step 3: Connect in Live Bridge Mode (Optional — Watch Edits Live on Screen)
If you want to watch the agent cut and assemble the timeline live inside FilmCraft's desktop window:
1. Call `get_live_bridge_instructions` (or generate a 64-character hex token).
2. Launch the FilmCraft GUI with the control server enabled:
   ```bash
   FILMCRAFT_CONTROL_TOKEN="<your_64_hex_token>" flatpak run ai.storyteller.filmcraft --control 9876 --empty
   ```
3. Set `env` in `mcp_config.json` (or export in your shell) with `FILMCRAFT_BRIDGE="127.0.0.1:9876"` and `FILMCRAFT_CONTROL_TOKEN="<your_64_hex_token>"`.

### Step 4: Open the Timeline in Wondershare Filmora (and Performance Tip)
1. After running the pipeline, open `workspace/timeline_intercambio.xml` (FCP 7 XML) in Filmora / DaVinci / Premiere, or import the rendered `workspace/video_final.mp4` directly.
2. **Tip for long videos:** if software H.264 rendering in FilmCraft is slow on your machine, pass `output_video_name=None` to `export_video_and_interchange` to generate only `.png` previews and the `.xml`/`.otio` interchange file in seconds, then finish rendering with hardware acceleration in your preferred editor.
3. To work with your own local videos, pass absolute paths inside your home directory or mounted drives (`$HOME`, `/media`, `/run/media`, or `/mnt`) to the `media_paths` parameter of `create_video_project` or `import_media_assets`.
