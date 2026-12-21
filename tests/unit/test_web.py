"""Local UI security and job lifecycle tests without an external service."""
import json
from html.parser import HTMLParser
from pathlib import Path
import re
import time
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from acoustic_sync.config import DEFAULT_MIN_SUPPORT, MIN_SUPPORT_MAX, MIN_SUPPORT_MIN
from acoustic_sync.web.app import STATIC, create_app
from acoustic_sync.web.jobs import JobManager
import acoustic_sync.web.jobs as jobs_module


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(JobManager, "_schedule", lambda self: None)
    app = create_app(tmp_path / "state")
    with TestClient(app, base_url="http://127.0.0.1:8765") as value:
        yield value


def headers(client):
    return {"X-Session-Token": client.get("/api/session").json()["token"], "Origin": "http://127.0.0.1:8765"}


def request_values(tmp_path):
    source = tmp_path/"input"
    source.mkdir(exist_ok=True)
    return {"input_dir":str(source),"output_xml":str(tmp_path/"export"/"timeline.xml"),
            "fps":"30000/1001","confidence_threshold":70,"workers":2,"min_support":8}


EXPECTED_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
THRESHOLD_HINT = ("Acceptance score from 0 to 100 (default 70). Verified matches scoring below this "
                  "threshold are rejected. Lower values accept weaker evidence and need more manual "
                  "review; the support, overlap and ambiguity gates still apply.")
MIN_SUPPORT_HINT = ("Whole number from 4 to 100000 (default 8). Support is the number of agreeing anchor "
                    "positions (audio landmarks) behind a candidate offset. Candidates with fewer "
                    "supporting anchor positions than this threshold skip local verification and cannot "
                    "be accepted. Raise it to be stricter, at the risk of skipping quiet, noisy or short "
                    "recordings; lower it to check more candidates for weaker matches, with a risk of "
                    "false matches and longer runs.")


class _HtmlTags(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
            "param", "source", "track", "wbr"}

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self._open = []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        entry = {"tag": tag, "attrs": dict(attrs), "text": ""}
        self.tags.append(entry)
        if tag not in self.VOID:
            self._open.append(entry)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID and self._open and self._open[-1]["tag"] == tag:
            self._open.pop()

    def handle_endtag(self, tag):
        for index in range(len(self._open) - 1, -1, -1):
            if self._open[index]["tag"] == tag:
                del self._open[index:]
                return

    def handle_data(self, data):
        for entry in self._open:
            entry["text"] += data


def parse_tags(text):
    return _HtmlTags(text).tags


def tag_by_id(tags, identifier):
    matches = [tag for tag in tags if tag["attrs"].get("id") == identifier]
    assert len(matches) == 1, f"expected exactly one #{identifier}, found {len(matches)}"
    return matches[0]


def normalized(text):
    return " ".join(text.split())


def test_local_ui_and_required_security_headers(client):
    response = client.get("/")
    assert response.status_code == 200
    assert 'charset="utf-8"' in response.text
    assert THRESHOLD_HINT in response.text
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["Content-Security-Policy"] == EXPECTED_CSP
    assert response.headers["Cache-Control"] == "no-store"


def test_ui_min_support_field_hints_novalidate_and_script_order(client):
    response = client.get("/")
    assert response.status_code == 200
    html = response.text
    tags = parse_tags(html)

    root = next(tag for tag in tags if tag["tag"] == "html")
    assert root["attrs"].get("lang") == "en"

    forms = [tag for tag in tags if tag["tag"] == "form" and tag["attrs"].get("id") == "job-form"]
    assert len(forms) == 1
    assert "novalidate" in forms[0]["attrs"]

    confidence = tag_by_id(tags, "threshold")
    assert confidence["attrs"].get("name") == "confidence_threshold"
    assert confidence["attrs"].get("aria-describedby") == "threshold-hint"

    support = tag_by_id(tags, "min-support")
    assert support["tag"] == "input"
    attrs = support["attrs"]
    assert attrs.get("name") == "min_support"
    assert attrs.get("type") == "number"
    assert attrs.get("min") == str(MIN_SUPPORT_MIN)
    assert attrs.get("max") == str(MIN_SUPPORT_MAX)
    assert attrs.get("step") == "1"
    assert attrs.get("value") == str(DEFAULT_MIN_SUPPORT)
    assert "required" in attrs
    assert attrs.get("aria-describedby") == "min-support-hint"
    assert "hidden" not in attrs and "title" not in attrs
    assert attrs.get("min") == "4" and attrs.get("max") == "100000" and attrs.get("value") == "8"

    labels = [tag for tag in tags if tag["tag"] == "label" and tag["attrs"].get("for") == "min-support"]
    assert len(labels) == 1
    assert normalized(labels[0]["text"]) == "Min support"
    confidence_labels = [tag for tag in tags if tag["tag"] == "label" and tag["attrs"].get("for") == "threshold"]
    assert len(confidence_labels) == 1
    assert normalized(confidence_labels[0]["text"]) == "Confidence"

    for identifier, expected in (("threshold-hint", THRESHOLD_HINT), ("min-support-hint", MIN_SUPPORT_HINT)):
        hint = tag_by_id(tags, identifier)
        assert hint["tag"] in {"span", "p"}
        assert "hint" in (hint["attrs"].get("class") or "").split()
        assert "hidden" not in hint["attrs"] and "title" not in hint["attrs"]
        assert normalized(hint["text"]) == normalized(expected)

    ids = [tag["attrs"]["id"] for tag in tags if "id" in tag["attrs"]]
    assert len(ids) == len(set(ids))

    scripts = [tag for tag in tags if tag["tag"] == "script"]
    assert [script["attrs"].get("src") for script in scripts] == ["/static/settings.js", "/static/app.js"]
    assert all("defer" in script["attrs"] for script in scripts)
    assert all(script["text"].strip() == "" for script in scripts)
    assert "eval(" not in html and "new Function" not in html


def test_static_settings_js_allowlist_and_unchanged_security_headers(client):
    response = client.get("/static/settings.js")
    assert response.status_code == 200
    assert "AcousticSyncSettings" in response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Content-Security-Policy"] == EXPECTED_CSP
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["X-Frame-Options"] == "DENY"
    for name in ("app.js", "style.css"):
        assert client.get(f"/static/{name}").status_code == 200
    for name in ("jobs.py", "index.html", "server.py", "unknown.js", "%2e%2e/app.py", "..%2Fapp.py"):
        assert client.get(f"/static/{name}").status_code == 404


def test_app_js_uses_settings_module_without_duplicate_logic():
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "AcousticSyncSettings" in source
    for name in ("fieldsFromForm", "convertNumericFields", "restoreSettings", "saveSettings", "validateForm"):
        assert name + "(" in source
        assert not re.search(rf"function\s+{name}\s*\(", source)
    assert "localStorage.setItem" not in source
    assert "acoustic-sync.settings" not in source
    assert "acoustic-sync.fps" in source
    assert "restoreSettings(form, storage)" in source
    assert "saveSettings(form, storage" in source
    assert re.search(r"try\s*\{[^}]*localStorage[^}]*\}\s*catch", source)
    assert "new FormData" not in source
    assert "min_support" not in source


def test_app_js_validation_blocks_post_and_reports_to_form_error():
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    submit = source.index('addEventListener("submit"')
    prevent = source.index("event.preventDefault()", submit)
    clear = source.index('error("form-error", null)', prevent)
    validate = source.index("validateForm(event.target)", clear)
    report = source.index('error("form-error", message)', validate)
    blocked = source.index("return;", report)
    post = source.index('api("/api/jobs", {method: "POST"', submit)
    convert = source.index("convertNumericFields(", validate)
    fields = source.index("fieldsFromForm(", convert)
    trim = source.index(".trim()", fields)
    assert submit < prevent < clear < validate < report < blocked < convert < fields < trim < post


def test_js_files_have_no_min_support_defaults_or_bounds():
    for name in ("app.js", "settings.js"):
        source = (STATIC / name).read_text(encoding="utf-8")
        assert "eval(" not in source and "new Function" not in source
        for lineno, line in enumerate(source.splitlines(), 1):
            lowered = line.lower()
            if "min_support" not in lowered and "min-support" not in lowered:
                continue
            assert not re.search(r"(?<![\w.])(4|8|100000)(?![\w.])", line), f"{name}:{lineno}: {line}"
            assert not re.search(r"(\|\||\?\?)\s*8\b", line), f"{name}:{lineno}: {line}"


@pytest.mark.parametrize("extra", [{"Host":"attacker.example"}, {"Host":"127.0.0.1:1234"},
                                    {"Origin":"https://evil.example"}, {"Sec-Fetch-Site":"cross-site"}])
def test_rejects_foreign_hosts_origins_and_ports(client, extra):
    assert client.get("/api/jobs", headers=extra).status_code == 403


def test_modifications_require_session_token(client, tmp_path):
    values = request_values(tmp_path)
    assert client.post("/api/jobs", json=values).status_code == 403
    auth = headers(client)
    response = client.post("/api/jobs", json=values, headers=auth)
    assert response.status_code == 201
    assert response.json()["fps"] == "30000/1001"
    assert response.json()["status"] == "queued"
    assert client.post("/api/jobs", json=values, headers=auth).status_code == 409


def test_folder_picker_requires_token_and_filters_files(client, tmp_path):
    (tmp_path / "Footage").mkdir()
    (tmp_path / "timeline.xml").write_text("<xmeml/>")
    (tmp_path / "recording.wav").write_bytes(b"audio")
    values = {"path": str(tmp_path)}
    assert client.post("/api/filesystem/browse", json=values).status_code == 403
    auth = headers(client)
    response = client.post("/api/filesystem/browse", json=values, headers=auth)
    assert response.status_code == 200
    entries = response.json()["entries"]
    assert "Footage" in [entry["name"] for entry in entries]
    assert all(entry["kind"] == "directory" for entry in entries)
    values["show_xml"] = True
    entries = client.post("/api/filesystem/browse", json=values, headers=auth).json()["entries"]
    assert [entry["name"] for entry in entries if entry["kind"] == "file"] == ["timeline.xml"]


def test_folder_picker_roots_and_initial_missing_path(client, tmp_path):
    auth = headers(client)
    roots = client.post("/api/filesystem/browse", json={}, headers=auth).json()
    assert roots["path"] is None
    assert roots["entries"]
    assert all(Path(entry["path"]).is_absolute() for entry in roots["entries"])
    missing = tmp_path / "new-export" / "timeline.xml"
    values = {"path": str(missing), "initial": True}
    response = client.post("/api/filesystem/browse", json=values, headers=auth)
    assert response.json()["path"] == str(tmp_path.resolve())
    assert not missing.parent.exists()
    values["initial"] = False
    assert client.post("/api/filesystem/browse", json=values, headers=auth).status_code == 404
    assert client.post("/api/filesystem/browse", json={"path": "relative"}, headers=auth).status_code == 422


@pytest.mark.parametrize("fps", ["0", "nan", "1/0", "29.5", "300", True])
def test_invalid_frame_rates_rejected_at_api(client, tmp_path, fps):
    values = request_values(tmp_path)
    values["fps"] = fps
    assert client.post("/api/jobs", json=values, headers=headers(client)).status_code == 422


def test_queue_cancel_and_not_found(client, tmp_path):
    auth = headers(client)
    job = client.post("/api/jobs", json=request_values(tmp_path), headers=auth).json()
    response = client.post(f"/api/jobs/{job['id']}/cancel", headers=auth)
    assert response.json()["status"] == "cancelled"
    assert (client.app.state.manager.root/job["id"]/"cancel").exists()
    assert client.get("/api/jobs/absent").status_code == 404


def test_artifacts_are_an_allowlist(client, tmp_path):
    job = client.post("/api/jobs", json=request_values(tmp_path), headers=headers(client)).json()
    manager = client.app.state.manager
    directory = manager.root/job["id"]/"artifacts"
    directory.mkdir()
    (directory/"timeline.xml").write_text("<xmeml/>")
    manager.jobs[job["id"]].update(status="completed", artifacts=["timeline.xml"])
    assert client.get(f"/api/jobs/{job['id']}/artifacts/timeline.xml").text == "<xmeml/>"
    assert client.get(f"/api/jobs/{job['id']}/artifacts/status.json").status_code == 404
    assert client.get("/static/jobs.py").status_code == 404


def test_restart_marks_unfinished_job_interrupted(tmp_path, monkeypatch):
    monkeypatch.setattr(JobManager, "_schedule", lambda self: None)
    manager = JobManager(tmp_path/"state")
    job = manager.submit(request_values(tmp_path))
    restarted = JobManager(manager.root)
    restarted.start()
    try:
        assert restarted.snapshot(job["id"])["status"] == "interrupted"
    finally:
        restarted.stop()


def test_queue_capacity_is_bounded(tmp_path):
    manager = JobManager(tmp_path/"state", capacity=1)
    values = request_values(tmp_path)
    manager.submit(values)
    values["output_xml"] = str(tmp_path/"another"/"timeline.xml")
    with pytest.raises(OverflowError):
        manager.submit(values)


@pytest.mark.parametrize("returncode,status", [(0,"completed"),(2,"partial"),(1,"failed"),(130,"cancelled")])
def test_subprocess_exit_codes_and_download_collection(tmp_path, monkeypatch, returncode, status):
    manager = JobManager(tmp_path/"state")
    values = request_values(tmp_path)
    submitted = manager.submit(values)
    job = manager.jobs[submitted["id"]]
    job.update(status="running", started_at=time.time()-1)
    class Process:
        def __init__(self, args, **kwargs):
            self.returncode = returncode
            assert args[args.index("--fps")+1] == "30000/1001"
            Path(values["output_xml"]).write_text("<xmeml/>")
        def poll(self):
            return self.returncode
    monkeypatch.setattr(jobs_module.subprocess, "Popen", Process)
    manager._run(job)
    assert job["status"] == status
    assert "timeline.xml" in job["artifacts"]
    assert "run.log" in job["artifacts"]


@pytest.mark.parametrize("value", [3, 100001, 8.5, 8.0, True, False, "8", None, [8], {"value": 8}])
def test_invalid_min_support_rejected_without_job(client, tmp_path, value):
    auth = headers(client)
    values = request_values(tmp_path)
    values["min_support"] = value
    manager = client.app.state.manager
    assert client.post("/api/jobs", json=values, headers=auth).status_code == 422
    assert manager.jobs == {}
    assert list(manager.root.glob("*/status.json")) == []


@pytest.mark.parametrize("value,expected", [(None, 8), (4, 4), (8, 8), (100000, 100000)])
def test_min_support_default_and_bounds_are_saved(client, tmp_path, value, expected):
    auth = headers(client)
    values = request_values(tmp_path)
    values["output_xml"] = str(tmp_path / f"export-{value}" / "timeline.xml")
    if value is None:
        del values["min_support"]
    else:
        values["min_support"] = value
    response = client.post("/api/jobs", json=values, headers=auth)
    assert response.status_code == 201
    job = response.json()
    assert job["min_support"] == expected
    assert client.get(f"/api/jobs/{job['id']}").json()["min_support"] == expected
    listed = next(item for item in client.get("/api/jobs").json() if item["id"] == job["id"])
    assert listed["min_support"] == expected
    status = json.loads((client.app.state.manager.root / job["id"] / "status.json").read_text(encoding="utf-8"))
    assert status["min_support"] == expected


def test_submit_fills_missing_min_support_and_keeps_explicit(tmp_path):
    manager = JobManager(tmp_path / "state")
    values = request_values(tmp_path)
    values["min_support"] = 9
    assert manager.submit(values)["min_support"] == 9
    values["output_xml"] = str(tmp_path / "second" / "timeline.xml")
    values.pop("min_support")
    submitted = manager.submit(values)
    assert submitted["min_support"] == 8
    assert "min_support" not in values
    stored = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(manager.root.glob("*/status.json"))]
    assert sorted(item["min_support"] for item in stored) == [8, 9]


def test_run_command_carries_min_support(tmp_path, monkeypatch):
    manager = JobManager(tmp_path / "state")
    values = request_values(tmp_path)
    values["min_support"] = 9
    submitted = manager.submit(values)
    job = manager.jobs[submitted["id"]]
    job.update(status="running", started_at=time.time() - 1)
    captured = []

    class Process:
        def __init__(self, args, **kwargs):
            captured.append(args)
            self.returncode = 0

        def poll(self):
            return self.returncode

    monkeypatch.setattr(jobs_module.subprocess, "Popen", Process)
    manager._run(job)
    assert len(captured) == 1
    args = captured[0]
    assert args[args.index("--min-support") + 1] == "9"
    assert args[args.index("--workers") + 1] == "2"


def test_legacy_job_without_min_support_loads_and_runs_with_default(tmp_path, monkeypatch):
    monkeypatch.setattr(JobManager, "_schedule", lambda self: None)
    directory = tmp_path / "state" / "legacyjob"
    directory.mkdir(parents=True)
    legacy = {"id": "legacyjob", "input_dir": str(tmp_path / "input"),
              "output_xml": str(tmp_path / "export" / "timeline.xml"), "fps": "25",
              "confidence_threshold": 70, "workers": 2, "status": "completed",
              "created_at": time.time() - 10, "started_at": None, "finished_at": time.time(),
              "error": None, "returncode": 0, "artifacts": []}
    status_path = directory / "status.json"
    status_path.write_text(json.dumps(legacy), encoding="utf-8")
    original = status_path.read_text(encoding="utf-8")
    manager = JobManager(tmp_path / "state")
    manager.start()
    try:
        assert status_path.read_text(encoding="utf-8") == original
        snapshot = manager.snapshot("legacyjob")
        assert snapshot["id"] == "legacyjob"
        assert "min_support" not in snapshot
        captured = []

        class Process:
            def __init__(self, args, **kwargs):
                captured.append(args)
                self.returncode = 0

            def poll(self):
                return self.returncode

        monkeypatch.setattr(jobs_module.subprocess, "Popen", Process)
        job = manager.jobs["legacyjob"]
        job.update(status="running", started_at=time.time() - 1)
        manager._run(job)
        assert job["status"] == "completed"
        assert len(captured) == 1
        args = captured[0]
        assert args[args.index("--min-support") + 1] == "8"
    finally:
        manager.stop()
