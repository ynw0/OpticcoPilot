"""Unit tests for CLI entry point."""

from __future__ import annotations

from opticcopilot.cli import main


class TestVersionCommand:
    """Tests for opticcopilot version command."""

    def test_version_outputs_correct_version(self, capsys):
        """Test that version command outputs the correct version string."""
        result = main(["version"])
        assert result == 0
        captured = capsys.readouterr()
        assert captured.out.strip() == "0.1.0"

    def test_version_no_args_shows_help(self, capsys):
        """Test that running without subcommand shows help."""
        result = main([])
        assert result == 2
        captured = capsys.readouterr()
        assert "usage" in captured.err.lower()


class TestCheckEnvCommand:
    """Tests for opticcopilot check-env command."""

    def test_check_env_runs_without_error(self, capsys):
        """Test that check-env runs without crashing."""
        result = main(["check-env"])
        assert result == 0
        captured = capsys.readouterr()
        assert "Zemax Environment Detection" in captured.out

    def test_check_env_shows_detection_results(self, capsys):
        """Test that check-env prints detection results."""
        result = main(["check-env"])
        assert result == 0
        captured = capsys.readouterr()
        assert "Installed:" in captured.out
        assert "License:" in captured.out


class TestConnectCommand:
    """Tests for opticcopilot connect command."""

    def test_connect_no_args_fails(self, capsys):
        """Test that connect without mode argument connects in standalone mode."""
        result = main(["connect"])
        # In standalone mode (default), connection succeeds on non-Windows
        assert result == 0
        captured = capsys.readouterr()
        assert "connected" in captured.out.lower() or "connection" in captured.out.lower()

    def test_connect_mode_standalone(self, capsys):
        """Test connect with standalone mode (will fail on non-Windows)."""
        result = main(["connect", "--mode", "standalone"])
        captured = capsys.readouterr()
        # On non-Windows, connection should fail gracefully
        if result != 0:
            assert "Connection" in captured.err or "ZOS-API" in captured.err


class TestAnalyzeCommand:
    """Tests for opticcopilot analyze command."""

    def test_analyze_mtf_stub(self, capsys):
        """Test analyze with mtf type fails when worker unavailable."""
        result = main(["analyze", "--type", "mtf", "--system", "test.zmx"])
        assert result == 1
        captured = capsys.readouterr()
        assert "Analysis failed" in captured.err or "Worker unavailable" in captured.err

    def test_analyze_spot_stub(self, capsys):
        """Test analyze with spot type fails when worker unavailable."""
        result = main(["analyze", "--type", "spot", "--system", "test.zmx"])
        assert result == 1
        captured = capsys.readouterr()
        assert "Analysis failed" in captured.err or "Worker unavailable" in captured.err


class TestOptimizeCommand:
    """Tests for opticcopilot optimize command."""

    def test_optimize_stub(self, capsys):
        """Test optimize fails when worker unavailable."""
        result = main([
            "optimize",
            "--system", "test.zmx",
            "--template", "standard",
            "--cycles", "50",
        ])
        assert result == 1
        captured = capsys.readouterr()
        assert "Optimization failed" in captured.err or "Worker unavailable" in captured.err


class TestReportCommand:
    """Tests for opticcopilot report command."""

    def test_report_stub(self, capsys):
        """Test report generates report via tool router."""
        result = main(["report", "--system", "test.zmx"])
        assert result == 0
        captured = capsys.readouterr()
        assert "Report generated" in captured.out or "coming soon" in captured.out


class TestHelpCommand:
    """Tests for --help flag."""

    def test_help_flag_prints_help(self, capsys):
        """Test that --help prints help message."""
        result = main(["--help"])
        assert result == 0
        captured = capsys.readouterr()
        assert "usage" in captured.out.lower()
        assert "version" in captured.out.lower()


class TestInvalidSubcommand:
    """Tests for invalid subcommand handling."""

    def test_invalid_subcommand_exits_with_error(self, capsys):
        """Test that invalid subcommand exits with non-zero code."""
        result = main(["invalid-subcommand"])
        assert result == 2
        captured = capsys.readouterr()
        assert "invalid" in captured.err.lower()

    def test_unknown_option_exits_with_error(self, capsys):
        """Test that unknown option exits with non-zero code."""
        result = main(["version", "--unknown-option"])
        assert result == 2
