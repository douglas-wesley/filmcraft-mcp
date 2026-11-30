"""Demonstracao pratica end-to-end do Orquestrador MCP para FilmCraft (ArtCraft) e Filmora."""

from __future__ import annotations

from pathlib import Path

from server import (
    add_captions_and_effects,
    assemble_timeline,
    auto_cut_intervals,
    client,
    create_video_project,
    export_video_and_interchange,
)


def main() -> None:
    project_name = "aula_automacao"
    print("=== 1. Criando projeto FilmCraft e importando cenas ===")
    project_info = create_video_project(
        project_name=project_name,
        sequence_name="Edicao Automatizada",
        width=1920,
        height=1080,
        fps=24.0,
        demo_scenes=["OceanSunset", "CityNight", "Aurora"],
    )
    project_path = project_info["project_path"]
    media_items = [
        item for item in project_info["media_items"] if item.get("type") == "Movie"
    ]
    print(f"Projeto criado: {project_path}")
    for item in media_items:
        print(
            f"  - Item ID {item['item_id']}: {item['name']} "
            f"({item['duration_seconds']:.2f}s)"
        )

    if len(media_items) < 3:
        raise RuntimeError(f"Esperados 3 itens de video, obtidos: {media_items}")

    print("\n=== 2. Montando 3 clipes na timeline (total: 9.0s) ===")
    clips_plan = [
        {
            "item_id": media_items[0]["item_id"],
            "track": "V1",
            "timeline_start_sec": 0.0,
            "source_in_sec": 1.0,
            "duration_sec": 3.0,
        },
        {
            "item_id": media_items[1]["item_id"],
            "track": "V1",
            "timeline_start_sec": 3.0,
            "source_in_sec": 1.0,
            "duration_sec": 4.0,
        },
        {
            "item_id": media_items[2]["item_id"],
            "track": "V1",
            "timeline_start_sec": 7.0,
            "source_in_sec": 1.0,
            "duration_sec": 2.0,
        },
    ]
    assembled = assemble_timeline(
        project_name_or_path=project_path,
        clips_plan=clips_plan,
        add_cross_dissolve=False,
    )
    print(
        "Duracao inicial da sequencia: "
        f"{assembled['sequence_summary']['duration_seconds']:.2f}s"
    )

    print("\n=== 3. Executando cortes automatizados (ripple extract 2.0s-3.5s + razor 4.5s) ===")
    cut_report = auto_cut_intervals(
        project_name_or_path=project_path,
        remove_ranges=[{"start_sec": 2.0, "end_sec": 3.5}],
        razor_points_sec=[4.5],
        mode="ripple_extract",
        track="V1",
    )
    print(
        f"Cortes aplicados: {cut_report['cuts_applied']} | "
        f"Nova duracao: {cut_report['new_duration_seconds']:.2f}s"
    )

    print("\n=== 4. Adicionando legendas em portugues na trilha C1 ===")
    caption_report = add_captions_and_effects(
        project_name_or_path=project_path,
        caption_track_name="Legendas PT-BR",
        captions=[
            {
                "text": "Cena 1: Abertura automatizada via MCP",
                "seconds": 0.2,
                "duration_sec": 1.8,
            },
            {
                "text": "Cena 2: Corte ripple aplicado com precisao",
                "seconds": 2.2,
                "duration_sec": 2.3,
            },
            {
                "text": "Cena 3: Pronto para FilmCraft e Filmora (XML)",
                "seconds": 4.7,
                "duration_sec": 2.5,
            },
        ],
    )
    print(f"Comandos de legenda executados: {caption_report['commands_executed']}")

    print("\n=== 5. Exportando preview PNG, intercambio XML/OTIO e MP4 final ===")
    xml_report = export_video_and_interchange(
        project_name_or_path=project_path,
        output_video_name="video_final.mp4",
        interchange_format="xml",
        preview_frame_sec=2.5,
        scale=0.5,
        interchange_output_name="timeline_intercambio.xml",
        preview_output_name="preview_corte.png",
    )

    otio_path = client.resolve_output_path("timeline_intercambio.otio")
    client.run_batch(
        [
            {
                "id": "file.exportInterchange",
                "params": {"format": "otio", "path": str(otio_path)},
            }
        ],
        project_path=project_path,
    )

    generated_files = [
        Path(project_path),
        Path(xml_report["preview"]["path"]),
        Path(xml_report["interchange"]["path"]),
        otio_path,
        Path(xml_report["video"]["path"]),
    ]

    print("\n=== Relatorio Final de Artefatos Gerados ===")
    for file_path in generated_files:
        size = file_path.stat().st_size if file_path.exists() else 0
        print(f"  - {file_path} ({size:,} bytes)")
        if size == 0:
            raise RuntimeError(f"Arquivo esperado esta vazio ou ausente: {file_path}")


if __name__ == "__main__":
    main()
