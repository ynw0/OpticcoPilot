"""Project management route behavior."""

from __future__ import annotations

from opticcopilot.api.routes import projects


def test_delete_project_removes_managed_zmx_file_and_metadata(monkeypatch, tmp_path) -> None:
    outputs = tmp_path / "outputs"
    meta_dir = tmp_path / "projects"
    outputs.mkdir()
    meta_dir.mkdir()
    lens = outputs / "sample.zmx"
    lens.write_text("SURF 0\nSURF 1\n", encoding="utf-8")
    (meta_dir / "sample.json").write_text('{"id":"sample","name":"sample"}', encoding="utf-8")

    monkeypatch.setattr(projects, "DEFAULT_OUTPUTS_DIR", outputs)
    monkeypatch.setattr(projects, "PROJECTS_META_DIR", meta_dir)
    monkeypatch.delenv("OPTICCOPILOT_PROJECT_DIRS", raising=False)

    result = projects.delete_project("sample")

    assert result["ok"] is True
    assert result["file_deleted"] is True
    assert not lens.exists()
    assert not (meta_dir / "sample.json").exists()


def test_delete_project_rejects_file_outside_managed_dirs(monkeypatch, tmp_path) -> None:
    outputs = tmp_path / "outputs"
    meta_dir = tmp_path / "projects"
    external = tmp_path / "external"
    outputs.mkdir()
    meta_dir.mkdir()
    external.mkdir()
    lens = external / "sample.zmx"
    lens.write_text("SURF 0\n", encoding="utf-8")

    monkeypatch.setattr(projects, "DEFAULT_OUTPUTS_DIR", outputs)
    monkeypatch.setattr(projects, "PROJECTS_META_DIR", meta_dir)
    monkeypatch.setattr(projects, "_scan_lens_files", lambda: {"sample": lens})

    result = projects.delete_project("sample")

    assert result["ok"] is False
    assert result["error"]["code"] == "delete_forbidden"
    assert lens.exists()
