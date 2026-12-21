"""CLI timeline-name option tests."""
import json
import xml.etree.ElementTree as ET

from acoustic_sync import cli


def test_parser_timeline_name_defaults_and_override():
    parsed = cli.parser().parse_args(["run", "--input_dir", "in", "--output_xml", "out.xml"])
    assert parsed.timeline_name == "Acoustic Sync"
    parsed = cli.parser().parse_args(["export", "--sync_map", "map.json", "--output_xml", "out.xml",
                                      "--timeline-name", "Custom"])
    assert parsed.timeline_name == "Custom"


def test_parser_matching_temp_in_memory_flag():
    parsed = cli.parser().parse_args(["run", "--input_dir", "in", "--output_xml", "out.xml"])
    assert parsed.matching_temp_in_memory is True
    parsed = cli.parser().parse_args(["run", "--input_dir", "in", "--output_xml", "out.xml",
                                      "--no-matching-temp-in-memory"])
    assert parsed.matching_temp_in_memory is False
    parsed = cli.parser().parse_args(["match", "--manifest", "m.json", "--sync_map", "s.json",
                                      "--no-matching-temp-in-memory"])
    assert parsed.matching_temp_in_memory is False


def test_run_command_forwards_matching_temp_in_memory(tmp_path, monkeypatch):
    import acoustic_sync.pipeline as pipeline
    captured = {}

    def fake_run(input_dir, output_xml, config, cancel=None, width=None, height=None,
                 timeline_name="Acoustic Sync"):
        captured["config"] = config
        return {"status": "completed", "elapsed_seconds": 0.0}

    monkeypatch.setattr(pipeline, "run", fake_run)
    monkeypatch.setattr(cli.shutil, "which", lambda name: "tool")
    code = cli.main(["run", "--input_dir", str(tmp_path), "--output_xml", str(tmp_path / "out.xml"),
                     "--no-matching-temp-in-memory"])
    assert code == 0
    assert captured["config"].matching_temp_in_memory is False


def test_export_command_uses_timeline_name(tmp_path):
    media = {
        "id": "cam", "file_path": "E:/footage/cam.mov", "relative_path": "cam.mov", "kind": "video",
        "duration_seconds": 4.0, "duration": "4",
        "video": {"index": 0, "width": 1920, "height": 1080, "frame_rate": "25",
                  "start_time": "0", "duration": "4"},
        "audio_streams": [{"index": 1, "channels": 2, "sample_rate": 48000, "depth": 16,
                           "start_time": "0", "duration": "4"}],
        "status": "ready",
    }
    sync_map = {"schema_version": "1.0", "sample_rate": 22050, "media": [media],
                "groups": [], "matches": [], "master_tracks": [], "aligned_clips": [],
                "unmatched_clips": [{"media_id": "cam", "file_path": media["file_path"],
                                     "confidence": 0, "reason": "no match"}]}
    map_path = tmp_path / "sync.json"
    map_path.write_text(json.dumps(sync_map), encoding="utf-8")
    output = tmp_path / "timeline.xml"
    name = "CLI Тест & <ok>"
    assert cli.main(["export", "--sync_map", str(map_path), "--output_xml", str(output),
                     "--timeline-name", name]) == 0
    assert ET.parse(output).getroot().findtext("sequence/name") == name


def test_run_command_forwards_timeline_name(tmp_path, monkeypatch):
    import acoustic_sync.pipeline as pipeline
    captured = {}

    def fake_run(input_dir, output_xml, config, cancel=None, width=None, height=None,
                 timeline_name="Acoustic Sync"):
        captured["timeline_name"] = timeline_name
        return {"status": "completed", "elapsed_seconds": 0.0}

    monkeypatch.setattr(pipeline, "run", fake_run)
    monkeypatch.setattr(cli.shutil, "which", lambda name: "tool")
    code = cli.main(["run", "--input_dir", str(tmp_path), "--output_xml", str(tmp_path / "out.xml"),
                     "--timeline-name", "CLI Timeline"])
    assert code == 0
    assert captured["timeline_name"] == "CLI Timeline"
