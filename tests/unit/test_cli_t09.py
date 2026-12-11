"""t09: CLI flags for the text stage, web form fields and their validation."""
import pytest

from acoustic_sync.cli import main, parser
from acoustic_sync.config import Config

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from acoustic_sync.web.app import create_app
from acoustic_sync.web.jobs import JobManager


def parse(argv):
    return parser().parse_args(argv)


def test_run_defaults_match_the_web_form():
    args = parse(["run", "--input_dir", ".", "--output_xml", "out.xml"])
    assert args.min_similarity == 0.8          # R-032 / Q6
    assert args.acoustic_fallback is False     # R-031 / Q1, A-9: fallback off
    assert args.asr_mode == "faster-whisper"  # A-9: text stage enabled by default
    assert args.asr_model == "small" and args.asr_device == "cpu"
    assert args.asr_language == "auto"
    assert args.cache_enabled is True and args.cache_dir is None and args.cache_limit_bytes is None


def test_new_flags_override_defaults():
    args = parse(["run", "--input_dir", ".", "--output_xml", "out.xml",
                  "--asr-mode", "off", "--asr-model", "large", "--asr-device", "cuda",
                  "--asr-language", "ru", "--min-similarity", "0.5",
                  "--acoustic-fallback", "--no-cache",
                  "--cache-dir", "/tmp/cache", "--cache-limit-bytes", "0"])
    assert args.asr_mode == "off"
    assert (args.asr_model, args.asr_device, args.asr_language) == ("large", "cuda", "ru")
    assert args.min_similarity == 0.5
    assert args.acoustic_fallback is True
    assert args.cache_enabled is False and str(args.cache_dir) == "/tmp/cache"
    assert args.cache_limit_bytes == 0


def test_underscore_alias_parses_identically():
    dashed = parse(["run", "--input_dir", ".", "--output_xml", "o.xml",
                    "--min-similarity", "0.6", "--acoustic-fallback"])
    underscored = parse(["run", "--input_dir", ".", "--output_xml", "o.xml",
                         "--min_similarity", "0.6", "--acoustic_fallback"])
    assert dashed.min_similarity == underscored.min_similarity == 0.6
    assert dashed.acoustic_fallback is underscored.acoustic_fallback is True


def test_invalid_asr_mode_is_rejected():
    with pytest.raises(SystemExit):
        parse(["run", "--input_dir", ".", "--output_xml", "o.xml", "--asr-mode", "gpt4"])


def test_existing_flags_keep_working():
    args = parse(["run", "--input_dir", ".", "--output_xml", "o.xml",
                  "--confidence-threshold", "50", "--workers", "3", "--min-overlap", "2"])
    assert (args.confidence_threshold, args.workers, args.min_overlap) == (50.0, 3, 2.0)


def test_config_rejects_invalid_new_values():
    with pytest.raises(ValueError):
        Config(min_similarity=1.5)
    with pytest.raises(ValueError):
        Config(min_similarity=-0.1)
    with pytest.raises(ValueError):
        Config(acoustic_fallback="yes")
    with pytest.raises(ValueError):
        Config(asr_mode="off-by-default")
    config = Config(min_similarity=0.8)  # boundary values are accepted
    assert config.acoustic_fallback is False


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(JobManager, "_schedule", lambda self: None)
    app = create_app(tmp_path / "state")
    with TestClient(app, base_url="http://127.0.0.1:8765") as value:
        yield value


def headers(client):
    return {"X-Session-Token": client.get("/api/session").json()["token"], "Origin": "http://127.0.0.1:8765"}


def request_values(tmp_path):
    source = tmp_path / "input"
    source.mkdir(exist_ok=True)
    return {"input_dir": str(source), "output_xml": str(tmp_path / "export" / "timeline.xml"),
            "fps": "25", "confidence_threshold": 70, "workers": 2}


def test_form_contains_fallback_checkbox_and_similarity_field(client):
    response = client.get("/")
    assert response.status_code == 200
    text = response.text
    assert 'name="acoustic_fallback"' in text and 'type="checkbox"' in text
    assert 'name="min_similarity"' in text and 'value="0.8"' in text
    assert 'step="0.01"' in text and 'min="0"' in text and 'max="1"' in text


def test_api_defaults_and_explicit_new_fields(client, tmp_path):
    values = request_values(tmp_path)
    response = client.post("/api/jobs", json=values, headers=headers(client))
    assert response.status_code == 201
    job = response.json()
    assert job["acoustic_fallback"] is False and job["min_similarity"] == 0.8
    values.update(acoustic_fallback=True, min_similarity=0.5,
                  output_xml=str(tmp_path / "export2" / "timeline.xml"))
    response = client.post("/api/jobs", json=values, headers=headers(client))
    assert response.status_code == 201
    job = response.json()
    assert job["acoustic_fallback"] is True and job["min_similarity"] == 0.5


@pytest.mark.parametrize("bad", [1.5, -0.1, "abc"])
def test_api_rejects_invalid_min_similarity(client, tmp_path, bad):
    values = request_values(tmp_path)
    values["min_similarity"] = bad
    response = client.post("/api/jobs", json=values, headers=headers(client))
    assert response.status_code == 422


def test_cli_main_passes_flags_into_config(tmp_path, monkeypatch):
    captured = {}

    def fake_run(input_dir, output_xml, config, cancel, width=None, height=None, transcriber=None):
        captured["config"] = config
        return {"status": "completed", "elapsed_seconds": 0.0}

    monkeypatch.setattr("acoustic_sync.pipeline.run", fake_run)
    monkeypatch.setattr("shutil.which", lambda tool: f"/usr/bin/{tool}")
    source = tmp_path / "input"
    source.mkdir()
    base = ["run", "--input_dir", str(source), "--output_xml", str(tmp_path / "out.xml")]
    assert main(base) == 0
    config = captured["config"]
    assert (config.asr_mode, config.min_similarity, config.acoustic_fallback) == ("faster-whisper", 0.8, False)
    assert main(base + ["--asr-mode", "off", "--min-similarity", "0.4", "--acoustic-fallback",
                        "--no-cache", "--cache-limit-bytes", "1024"]) == 0
    config = captured["config"]
    assert (config.asr_mode, config.min_similarity, config.acoustic_fallback) == ("off", 0.4, True)
    assert config.cache_enabled is False and config.cache_limit_bytes == 1024