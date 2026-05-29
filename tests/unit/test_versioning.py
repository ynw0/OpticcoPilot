"""Tests for the versioning module."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from opticcopilot.core.versioning import (
    list_snapshots,
    restore_snapshot,
    save_snapshot,
)


@pytest.fixture
def temp_versions_dir(tmp_path: Path) -> Path:
    """Create a temporary versions directory and patch the data/versions path."""
    versions_root = tmp_path / "versions"
    versions_root.mkdir()
    original_cwd = os.getcwd()
    os.chdir(tmp_path)
    yield versions_root
    os.chdir(original_cwd)


@pytest.fixture(autouse=True)
def setup_test_environment(temp_versions_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure all tests use the temporary versions directory."""
    pass


class TestSaveSnapshot:
    """Tests for save_snapshot function."""

    def test_save_snapshot_creates_directory_and_file(self, tmp_path: Path) -> None:
        """Test that save_snapshot creates the versioned file."""
        source = tmp_path / "test.zmx"
        source.write_text("ZEMX data")

        os.chdir(tmp_path)
        result = save_snapshot("sys1", source)

        assert result.success is True
        snapshot_path = Path(result.data)
        assert snapshot_path.exists()
        assert snapshot_path.suffix == ".zmx"
        assert snapshot_path.read_text() == "ZEMX data"

    def test_save_snapshot_saves_metadata(self, tmp_path: Path) -> None:
        """Test that metadata is saved alongside the snapshot."""
        source = tmp_path / "test.zmx"
        source.write_text("ZEMX data")
        metadata = {"user": "test", "notes": "test snapshot"}

        os.chdir(tmp_path)
        result = save_snapshot("sys1", source, metadata=metadata)

        assert result.success is True
        snapshot_path = Path(result.data)
        metadata_path = snapshot_path.with_suffix(".json")
        assert metadata_path.exists()

        saved_metadata = json.loads(metadata_path.read_text())
        assert saved_metadata == metadata

    def test_save_snapshot_missing_source_file(self, tmp_path: Path) -> None:
        """Test that missing source file returns failure."""
        os.chdir(tmp_path)
        result = save_snapshot("sys1", tmp_path / "nonexistent.zmx")

        assert result.success is False
        assert result.error is not None
        assert "not found" in result.error["message"]

    def test_save_snapshot_empty_system_id(self, tmp_path: Path) -> None:
        """Test that empty system_id creates proper directory structure."""
        source = tmp_path / "test.zmx"
        source.write_text("ZEMX data")

        os.chdir(tmp_path)
        result = save_snapshot("", source)

        assert result.success is True
        snapshot_path = Path(result.data)
        assert "versions" in snapshot_path.parts

    def test_save_snapshot_multiple_snapshots_different_timestamps(
        self, tmp_path: Path
    ) -> None:
        """Test that multiple snapshots get different timestamps."""
        source = tmp_path / "test.zmx"
        source.write_text("ZEMX data")

        os.chdir(tmp_path)
        result1 = save_snapshot("sys1", source)
        result2 = save_snapshot("sys1", source)

        assert result1.success is True
        assert result2.success is True
        assert result1.data != result2.data


class TestListSnapshots:
    """Tests for list_snapshots function."""

    def test_list_snapshots_empty_system(self, tmp_path: Path) -> None:
        """Test listing snapshots for a system with no snapshots."""
        os.chdir(tmp_path)
        result = list_snapshots("nonexistent_system")

        assert result.success is True
        assert result.data == []

    def test_list_snapshots_returns_sorted_list(self, tmp_path: Path) -> None:
        """Test that snapshots are sorted by timestamp (oldest first)."""
        source = tmp_path / "test.zmx"
        source.write_text("ZEMX data")

        os.chdir(tmp_path)
        save_result1 = save_snapshot("sys1", source)
        save_result2 = save_snapshot("sys1", source)
        save_result3 = save_snapshot("sys1", source)

        assert save_result1.success
        assert save_result2.success
        assert save_result3.success

        result = list_snapshots("sys1")

        assert result.success is True
        snapshots = result.data
        assert len(snapshots) == 3
        timestamps = [ts for ts, _ in snapshots]
        assert timestamps == sorted(timestamps)

    def test_list_snapshots_returns_correct_format(self, tmp_path: Path) -> None:
        """Test that each snapshot tuple contains timestamp and path."""
        source = tmp_path / "test.zmx"
        source.write_text("ZEMX data")

        os.chdir(tmp_path)
        save_result = save_snapshot("sys1", source)
        assert save_result.success is True

        result = list_snapshots("sys1")

        assert result.success is True
        snapshots = result.data
        assert len(snapshots) == 1
        timestamp, path = snapshots[0]
        assert isinstance(timestamp, str)
        assert isinstance(path, str)
        assert Path(path).exists()


class TestRestoreSnapshot:
    """Tests for restore_snapshot function."""

    def test_restore_snapshot_to_original_location(self, tmp_path: Path) -> None:
        """Test restoring a snapshot overwrites the snapshot file."""
        source = tmp_path / "original.zmx"
        source.write_text("original content")

        os.chdir(tmp_path)
        save_result = save_snapshot("sys1", source)
        assert save_result.success is True
        snapshot_path = Path(save_result.data)

        # Simulate original was modified
        modified = tmp_path / "original.zmx"
        modified.write_text("modified content")
        assert modified.read_text() == "modified content"

        # Restore
        result = restore_snapshot("sys1", Path(snapshot_path).stem, modified)

        assert result.success is True
        assert modified.read_text() == "original content"

    def test_restore_snapshot_to_custom_destination(self, tmp_path: Path) -> None:
        """Test restoring a snapshot to a custom destination path."""
        source = tmp_path / "original.zmx"
        source.write_text("original content")

        os.chdir(tmp_path)
        save_result = save_snapshot("sys1", source)
        assert save_result.success is True
        snapshot_path = Path(save_result.data)

        custom_dest = tmp_path / "restored" / "custom.zmx"

        result = restore_snapshot(
            "sys1", Path(snapshot_path).stem, destination_path=custom_dest
        )

        assert result.success is True
        assert custom_dest.exists()
        assert custom_dest.read_text() == "original content"

    def test_restore_snapshot_missing_system_id(self, tmp_path: Path) -> None:
        """Test restoring from non-existent system returns failure."""
        os.chdir(tmp_path)
        result = restore_snapshot("nonexistent", "20230101T120000000000")

        assert result.success is False
        assert result.error is not None
        assert "not found" in result.error["message"]

    def test_restore_snapshot_missing_timestamp(self, tmp_path: Path) -> None:
        """Test restoring non-existent timestamp returns failure."""
        source = tmp_path / "test.zmx"
        source.write_text("ZEMX data")

        os.chdir(tmp_path)
        save_result = save_snapshot("sys1", source)
        assert save_result.success is True

        result = restore_snapshot("sys1", "nonexistent_timestamp")

        assert result.success is False
        assert result.error is not None
        assert "not found" in result.error["message"]

    def test_restore_snapshot_creates_destination_directory(
        self, tmp_path: Path
    ) -> None:
        """Test that restore creates destination parent directories if needed."""
        source = tmp_path / "original.zmx"
        source.write_text("original content")

        os.chdir(tmp_path)
        save_result = save_snapshot("sys1", source)
        assert save_result.success is True
        snapshot_path = Path(save_result.data)

        nested_dest = tmp_path / "deeply" / "nested" / "path" / "restored.zmx"

        result = restore_snapshot(
            "sys1", Path(snapshot_path).stem, destination_path=nested_dest
        )

        assert result.success is True
        assert nested_dest.exists()
        assert nested_dest.read_text() == "original content"

    def test_restore_snapshot_overwrites_existing_destination(
        self, tmp_path: Path
    ) -> None:
        """Test that restore overwrites an existing destination file."""
        source = tmp_path / "original.zmx"
        source.write_text("original content")

        os.chdir(tmp_path)
        save_result = save_snapshot("sys1", source)
        assert save_result.success is True
        snapshot_path = Path(save_result.data)

        dest = tmp_path / "existing.zmx"
        dest.write_text("existing content")
        assert dest.read_text() == "existing content"

        result = restore_snapshot(
            "sys1", Path(snapshot_path).stem, destination_path=dest
        )

        assert result.success is True
        assert dest.read_text() == "original content"


class TestIntegration:
    """Integration tests for the versioning module."""

    def test_full_snapshot_workflow(self, tmp_path: Path) -> None:
        """Test the complete save-list-restore workflow."""
        # Create original file
        original = tmp_path / "lens.zmx"
        original.write_text("Lens v1 data")

        os.chdir(tmp_path)

        # Save snapshot 1
        result1 = save_snapshot("lens_system", original, {"version": 1})
        assert result1.success is True

        # Modify original
        original.write_text("Lens v2 data")

        # Save snapshot 2
        result2 = save_snapshot("lens_system", original, {"version": 2})
        assert result2.success is True

        # List snapshots
        list_result = list_snapshots("lens_system")
        assert list_result.success is True
        assert len(list_result.data) == 2

        # Restore first version
        v1_timestamp = list_result.data[0][0]
        restore_result = restore_snapshot(
            "lens_system", v1_timestamp, destination_path=original
        )
        assert restore_result.success is True
        assert original.read_text() == "Lens v1 data"

        # Verify metadata was saved
        snapshot_path = Path(result1.data)
        metadata_path = snapshot_path.with_suffix(".json")
        assert metadata_path.exists()
        metadata = json.loads(metadata_path.read_text())
        assert metadata["version"] == 1
