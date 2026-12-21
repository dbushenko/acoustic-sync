"""CLI tests: --min-support parsing, propagation, error codes and manifest output."""
import importlib
import json
from pathlib import Path

import pytest

from acoustic_sync import cli
from acoustic_sync.config import DEFAULT_MIN_SUPPORT, MIN_SUPPORT_MAX, MIN_SUPPORT_MIN, Config

preprocess = importlib.import_module("acoustic_sync.extraction.preprocess")
probe_module = importlib.import_module("acoustic_sync.extraction.probe")
pipeline = importlib.import_module("acoustic_sync.pipeline")
engine = importlib.import_module("acoustic_sync.matching.engine")


def command_args(command, tmp_path, *extra):
    input_dir = tmp_path / "input"
    input_dir.mkdir(exist_ok=True)
    if command == "run":
        return ["run", "--input_dir", str(input_dir),
                "--output_xml", str(tmp_path / "out.xml"), *extra]
    if command == "extract":
        return ["extract", "--input_dir", str(input_dir),
                "--manifest", str(tmp_path / "manifest.json"), *extra]
    return ["match", "--manifest", str(tmp_path / "manifest.json"),
            "--sync_map", str(tmp_path / "sync.json"), *extra]


@pytest.mark.parametrize("command", ["run", "extract", "match"])
def test_min_support_default_equals_config_default(command, tmp_path):
    args = cli.parser().parse_args(command_args(command, tmp_path))
    assert args.min_support == Config().min_support == DEFAULT_MIN_SUPPORT


@pytest.mark.parametrize("command", ["run", "extract", "match"])
def test_help_shows_min_support_with_range_and_default(command, capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.parser().parse_args([command, "--help"])
    assert excinfo.value.code == 0
    output = capsys.readouterr().out
    assert "--min-support" in output
    assert f"{MIN_SUPPORT_MIN}\u2013{MIN_SUPPORT_MAX}" in output
    assert f"default {DEFAULT_MIN_SUPPORT}" in output


@pytest.mark.parametrize("command", ["run", "extract", "match"])
def test_other_cli_defaults_unchanged(command, tmp_path):
    args = cli.parser().parse_args(command_args(command, tmp_path))
    assert args.sample_rate == 22050
    assert args.confidence_threshold == 70
    assert args.workers == Config().workers
    assert args.timeout == 3600
    assert args.min_overlap == 1
    assert args.keep_temp is False
    assert args.verbose is False
    if command in ("run", "match"):
        assert args.fps == "25"
        assert args.fingerprint_cache_enabled is True


def install_stage_capture(monkeypatch):
    captured = {}

    def fake_run(input_dir, output_xml, config, cancel, width, height):
        captured["config"] = config
        return {"status": "complete", "elapsed_seconds": 0.0}

    def fake_extract(input_dir, manifest, config, cancel):
        captured["config"] = config
        return {"media": []}

    def fake_match(manifest, sync_map, config, cancel):
        captured["config"] = config
        return {"unmatched_clips": []}

    monkeypatch.setattr(pipeline, "run", fake_run)
    monkeypatch.setattr(preprocess, "extract", fake_extract)
    monkeypatch.setattr(engine, "match", fake_match)
    monkeypatch.setattr(cli.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    return captured


@pytest.mark.parametrize("command", ["run", "extract", "match"])
@pytest.mark.parametrize("value", [None, 9, MIN_SUPPORT_MIN, MIN_SUPPORT_MAX])
def test_min_support_reaches_config(command, value, tmp_path, monkeypatch):
    captured = install_stage_capture(monkeypatch)
    extra = [] if value is None else ["--min-support", str(value)]
    assert cli.main(command_args(command, tmp_path, *extra)) == 0
    expected = Config().min_support if value is None else value
    assert captured["config"].min_support == expected


@pytest.mark.parametrize("command", ["run", "extract", "match"])
@pytest.mark.parametrize("value", ["8.5", "abc"])
def test_non_integer_min_support_rejected_by_argparse(command, value, tmp_path):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(command_args(command, tmp_path, "--min-support", value))
    assert excinfo.value.code == 2


@pytest.mark.parametrize("command", ["run", "extract", "match"])
@pytest.mark.parametrize("value", [MIN_SUPPORT_MIN - 1, MIN_SUPPORT_MAX + 1])
def test_out_of_range_min_support_fails_before_processing(command, value, tmp_path,
                                                          monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "clip.wav").write_bytes(b"media")
    phases = []
    monkeypatch.setattr(pipeline, "run", lambda *args, **kwargs: phases.append("run"))
    monkeypatch.setattr(preprocess, "extract", lambda *args, **kwargs: phases.append("extract"))
    monkeypatch.setattr(engine, "match", lambda *args, **kwargs: phases.append("match"))
    monkeypatch.setattr(cli.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    before = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))
    code = cli.main(command_args(command, tmp_path, "--min-support", str(value)))
    after = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))
    error = capsys.readouterr().err
    assert code == 1
    assert phases == []
    assert after == before
    assert "min_support" in error
    assert str(MIN_SUPPORT_MIN) in error and str(MIN_SUPPORT_MAX) in error


def test_extract_cli_writes_min_support_to_manifest(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "clip.mov").write_bytes(b"media")
    streams = [
        {"index": 0, "codec_type": "video", "width": 1920, "height": 1080,
         "avg_frame_rate": "25/1", "r_frame_rate": "25/1", "duration": "8", "start_time": "10"},
        {"index": 1, "codec_type": "audio", "channels": 2, "sample_rate": "48000",
         "duration": "8", "start_time": "10.125"},
    ]
    monkeypatch.setattr(probe_module, "probe_json",
                        lambda *args: {"streams": streams, "format": {"duration": "8"}})

    def ffmpeg(args, cancel, timeout):
        Path(args[-1]).write_bytes(b"wav")
        return ""

    monkeypatch.setattr(preprocess, "run_process", ffmpeg)
    monkeypatch.setattr(cli.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    manifest = tmp_path / "manifest.json"
    code = cli.main(["extract", "--input_dir", str(input_dir), "--manifest", str(manifest),
                     "--min-support", "9", "--workers", "1"])
    assert code == 0
    saved = json.loads(manifest.read_text(encoding="utf-8"))
    assert saved["config"]["min_support"] == 9


def test_old_manifest_without_config_matches_with_current_config(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"media")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "schema_version": "1.0",
        "sample_rate": 22050,
        "input_dir": str(tmp_path),
        "temp_dir": str(tmp_path),
        "media": [{
            "id": "media-0", "file_path": str(source), "relative_path": "source.bin",
            "kind": "audio", "duration_seconds": 8, "duration": "8", "video": None,
            "status": "no_audio", "audio_streams": [],
        }],
    }), encoding="utf-8")
    sync_map = tmp_path / "sync.json"
    config = Config(workers=1, fingerprint_cache_enabled=False)
    result = engine.match(manifest, sync_map, config)
    assert result["config"]["min_support"] == Config().min_support == DEFAULT_MIN_SUPPORT
    saved = json.loads(sync_map.read_text(encoding="utf-8"))
    assert saved["config"]["min_support"] == 8
