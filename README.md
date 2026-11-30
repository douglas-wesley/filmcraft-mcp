# Orquestrador MCP para FilmCraft (ArtCraft) & Intercâmbio com Filmora

Arquitetura e implementação prática de um **Orquestrador MCP (Model Context Protocol)** em Python (`mcp==2.3.0`) capaz de automatizar criação de projetos, montagem de timeline, cortes precisos, legendas, efeitos, preview visual e renderização de vídeos usando o motor do **FilmCraft** (suíte **ArtCraft** instalada localmente via Flatpak), com exportação de intercâmbio (`FCP 7 XML` e `OpenTimelineIO`) para abrir e finalizar timelines no **Wondershare Filmora** ou outros editores.

---

## 1. Arquitetura do Sistema

```mermaid
flowchart TD
    LLM["Agente de IA / Cliente MCP (Antigravity, Claude, Codex)"]
    MCP["Servidor MCP Python (server.py — FilmCraftOrchestrator)"]
    DRV["Driver Python (filmcraft_client.py — Ticks & Flatpak Guard)"]
    CLI["filmcraft-cli (Flatpak ai.storyteller.filmcraft)"]
    HEADLESS["Modo Headless (.fcproj em workspace/)"]
    BRIDGE["Modo Live Bridge (TCP 127.0.0.1:PORT + Token Hex)"]
    GUI["FilmCraft GUI (ArtCraft Desktop)"]
    OUT["Artefatos Finais (.mp4, .png, .xml FCP7, .otio)"]
    FILMORA["Wondershare Filmora / Premiere / DaVinci"]

    LLM <-->|"JSON-RPC stdio (Tools MCP)"| MCP
    MCP --> DRV
    DRV -->|"JSONL batch / inspect / render / export"| CLI
    CLI -->|"--project / --save-as"| HEADLESS
    CLI -->|"--bridge (tempo real)"| BRIDGE
    BRIDGE <--> GUI
    HEADLESS --> OUT
    GUI --> OUT
    OUT -->|"Importar Timeline XML / Mídia MP4"| FILMORA
```

### Papel de cada camada
1. **`server.py` (`FilmCraftOrchestrator`)**: Camada semântica para o agente LLM. Traduz intenções de alto nível (montar plano de clipes, cortar trechos por intervalo de segundos, legendar, exportar) em sequências determinísticas de comandos.
2. **`filmcraft_client.py` (`FilmCraftClient`)**: Driver técnico que encapsula:
   - Chamadas `flatpak run --command=filmcraft-cli ai.storyteller.filmcraft` em modo **Headless** (`--project` / `--save` / `--save-as`) ou **Live Bridge** (`--bridge` + `FILMCRAFT_CONTROL_TOKEN`).
   - **Guarda de Sandbox do Flatpak**: O Flatpak do FilmCraft monta `home`, `/media`, `/run/media` e `/mnt`, mas **não enxerga o `/tmp` do host**. O driver valida caminhos e centraliza projetos e renders em `workspace/`.
   - **Conversão Exata de Ticks**: Converte segundos para a base inteira do FilmCraft (`254_016_000_000` ticks/segundo) e enriquece o JSON de inspeção com campos `*_seconds`.
3. **Ponte com ArtCraft (FilmCraft) e Wondershare Filmora**:
   - **ArtCraft / FilmCraft**: Controlado nativamente pelos **650+ comandos** do motor em Rust (com histórico de `Undo/Redo`, compositor GPU e encoders H.264/AAC nativos).
   - **Wondershare Filmora**: Não possui API/MCP nativa aberta; por isso o orquestrador automatiza a edição pesada/cortes no FilmCraft e exporta **FCP 7 XML (`.xml`)**, **FCPXML (`.fcpxml`)**, **OpenTimelineIO (`.otio`)**, **EDL (`.edl`)** ou **H.264 MP4** para acabamento opcional no Filmora.

---

## 2. Matemática de Tempo e Algoritmo de Corte Sem Deslocamento

- **Ticks exatos**: O FilmCraft usa `254_016_000_000` ticks por segundo (`TICKS_PER_SECOND = 254_016_000_000`), múltiplo comum exato de 23.976, 24, 25, 29.97, 30, 50, 59.94 e 60 fps.
- **Corte em Ordem Reversa (`auto_cut_intervals`)**:
  Ao remover múltiplos intervalos `[start_sec, end_sec]` no modo `ripple_extract`, cortar do início para o fim deslocaria os timestamps seguintes para a esquerda. Por isso, o orquestrador **ordena os intervalos em ordem decrescente de `start_sec`** antes de executar:
  1. `markers.markIn` (`target="program"`, `seconds=start_sec`)
  2. `markers.markOut` (`target="program"`, `seconds=end_sec`)
  3. `sequence.extract` (remove o trecho e fecha o espaço automaticamente) ou `sequence.lift` (deixa o espaço vazio)
  4. `markers.clearInOut` ao final para não restringir exportações futuras.

---

## 3. Ferramentas Expostas pelo Servidor MCP

| Tool MCP | Função |
|---|---|
| `create_video_project` | Cria `.fcproj`, importa cenas demo ou mídias locais e inicializa sequência (`1920x1080`, `24fps`, etc.). |
| `inspect_project_state` | Lista bins, `item_id` das mídias, tracks e clipes na timeline com tempos em ticks e segundos. |
| `import_media_assets` | Importa novos arquivos locais (`.mp4`, `.mov`, `.wav`, `.png`...) ou cenas demo para o projeto. |
| `assemble_timeline` | Posiciona múltiplos clipes na timeline com `sourceIn`, `duration` e transição opcional `cross_dissolve`. |
| `auto_cut_intervals` | Aplica cortes `ripple_extract` / `lift` em intervalos (ordem reversa) e cortes `timeline.razor`. |
| `add_captions_and_effects` | Cria trilha de legendas (`captions.newTrack`), adiciona legendas (`captions.add`) e aplica efeitos (`effects.apply` / `effects.setParam`). |
| `export_video_and_interchange` | Exporta MP4 H.264, gera preview PNG de um frame e exporta XML/FCPXML/OTIO/EDL para Filmora/outros NLEs. |
| `execute_raw_commands` | Executa qualquer comando JSON `{id, params}` do motor FilmCraft. |
| `search_engine_commands` | Pesquisa dinamicamente os 650+ comandos disponíveis no `filmcraft-cli`. |
| `get_live_bridge_instructions` | Gera token hex de 64 chars e instruções para conectar o orquestrador à GUI ao vivo. |

---

## 4. Passo a Passo Prático

### Pré-requisitos e Instalação
* **FilmCraft (ArtCraft)** instalado via Flatpak (`ai.storyteller.filmcraft`).
* **Python 3.10+** com ambiente virtual:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Passo 1: Rodar o Pipeline Prático de Demonstração (`demo_pipeline.py`)
Execute o pipeline de exemplo com o Python do seu ambiente virtual:

```bash
python demo_pipeline.py
```

O script executa o ciclo completo:
1. Cria `workspace/aula_automacao.fcproj` com 3 cenas (`OceanSunset`, `CityNight`, `Aurora`).
2. Monta 9 segundos de timeline (`3s + 4s + 2s`).
3. Remove `2.0s–3.5s` via `ripple_extract` e aplica um corte `razor` em `4.5s` (resultado: `7.5s`).
4. Insere 3 legendas em português na trilha `C1`.
5. Exporta `workspace/preview_corte.png`, `workspace/timeline_intercambio.xml`, `workspace/timeline_intercambio.otio` e `workspace/video_final.mp4`.

### Passo 2: Registrar o Orquestrador no Cliente MCP (`mcp_config.json`)
Para permitir que o agente controle o editor por linguagem natural via MCP, adicione o bloco abaixo no `mcp_config.json` do seu cliente MCP (ex.: `~/.gemini/config/mcp_config.json`) dentro de `"mcpServers"`:

```json
    "FilmCraftOrchestrator": {
      "command": "/caminho/para/seu/.venv/bin/python",
      "args": [
        "/caminho/para/filmcraft-mcp/server.py"
      ]
    }
```

### Passo 3: Conectar ao Modo Live Bridge (Opcional — Ver a Edição Acontecer na Tela)
Se quiser assistir o agente cortando e montando a timeline ao vivo na janela do FilmCraft:
1. Chame a tool `get_live_bridge_instructions` (ou gere um token hex de 64 caracteres).
2. Inicie a interface do FilmCraft com o servidor de controle ativo:
   ```bash
   FILMCRAFT_CONTROL_TOKEN="<seu_token_64_hex>" flatpak run ai.storyteller.filmcraft --control 9876 --empty
   ```
3. Configure `env` no `mcp_config.json` (ou exporte no shell) com `FILMCRAFT_BRIDGE="127.0.0.1:9876"` e `FILMCRAFT_CONTROL_TOKEN="<seu_token_64_hex>"`.

### Passo 4: Levar a Timeline para o Wondershare Filmora (e Dica de Performance)
1. Após rodar o pipeline, abra `workspace/timeline_intercambio.xml` (FCP 7 XML) no Filmora / DaVinci / Premiere ou importe diretamente o corte renderizado `workspace/video_final.mp4`.
2. **Dica para vídeos longos:** se a renderização em software no FilmCraft estiver lenta no seu PC, passe `output_video_name=None` em `export_video_and_interchange` para gerar apenas os previews `.png` e o arquivo de intercâmbio `.xml`/`.otio` em segundos, e finalize a renderização usando aceleração de hardware no seu editor de preferência.
3. Para trabalhar com seus próprios vídeos do disco, passe os caminhos absolutos dentro da sua pasta pessoal (`$HOME`, `/media`, `/run/media` ou `/mnt`) no parâmetro `media_paths` de `create_video_project` ou `import_media_assets`.
