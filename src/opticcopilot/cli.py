"""CLI entry point for OpticCopilot."""

from __future__ import annotations

import argparse
import sys

from opticcopilot.core.logging_config import setup_logging
from opticcopilot.tools.helpers import create_tool_router
from opticcopilot.zemax.env_detection import detect_zemax_environment
from opticcopilot.zemax.exceptions import ZemaxConnectionError
from opticcopilot.zemax.helpers import get_zemax_connection

__version__ = "0.1.0"


def main(argv: list[str] | None = None) -> int:
    """Main CLI entry point."""
    parser = _build_parser()

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1

    setup_logging("development")

    try:
        return args.func(args, parser)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    except ZemaxConnectionError as exc:
        print(f"Connection error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _build_parser() -> argparse.ArgumentParser:
    """Build and return the argument parser."""
    parser = argparse.ArgumentParser(
        prog="opticcopilot",
        description="AI copilot for optical design with Zemax integration",
    )
    parser.add_argument(
        "--version",
        action="version",
        version="%(prog)s " + __version__,
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    _add_version_command(subparsers)
    _add_check_env_command(subparsers)
    _add_connect_command(subparsers)
    _add_design_command(subparsers)
    _add_analyze_command(subparsers)
    _add_optimize_command(subparsers)
    _add_report_command(subparsers)
    _add_learn_command(subparsers)

    return parser


def _add_version_command(subparsers: argparse._SubParsersAction) -> None:
    """Add version subcommand."""
    p = subparsers.add_parser("version", help="Print version string")
    p.set_defaults(func=_handle_version)


def _add_check_env_command(subparsers: argparse._SubParsersAction) -> None:
    """Add check-env subcommand."""
    p = subparsers.add_parser("check-env", help="Run environment detection")
    p.set_defaults(func=_handle_check_env)


def _add_connect_command(subparsers: argparse._SubParsersAction) -> None:
    """Add connect subcommand."""
    import os as _os
    env_mode = _os.environ.get("OPTICCOPILOT_ZEMAX__MODE", "standalone")
    p = subparsers.add_parser("connect", help="Smoke-test Zemax connection")
    p.add_argument(
        "--mode",
        default=env_mode,
        choices=["standalone", "interactive"],
        help=f"Connection mode (default: {env_mode}, from OPTICCOPILOT_ZEMAX__MODE env)",
    )
    p.set_defaults(func=_handle_connect)


def _add_design_command(subparsers: argparse._SubParsersAction) -> None:
    """Add autonomous design subcommand."""
    p = subparsers.add_parser("design", help="Run one-sentence autonomous lens design")
    p.add_argument(
        "requirements",
        help="Natural-language optical design request",
    )
    p.add_argument(
        "--max-iterations",
        type=int,
        default=1,
        help="Maximum optimization loop iterations (default: 1)",
    )
    p.set_defaults(func=_handle_design)


def _add_analyze_command(subparsers: argparse._SubParsersAction) -> None:
    """Add analyze subcommand."""
    p = subparsers.add_parser("analyze", help="Run optical analysis")
    p.add_argument(
        "--type",
        required=True,
        choices=["mtf", "spot"],
        help="Analysis type",
    )
    p.add_argument(
        "--system",
        required=True,
        help="Path to optical system file (.zmx)",
    )
    p.set_defaults(func=_handle_analyze)


def _add_optimize_command(subparsers: argparse._SubParsersAction) -> None:
    """Add optimize subcommand."""
    p = subparsers.add_parser("optimize", help="Optimize optical system")
    p.add_argument(
        "--system",
        required=True,
        help="Path to optical system file (.zmx)",
    )
    p.add_argument(
        "--template",
        required=True,
        help="Optimization template name",
    )
    p.add_argument(
        "--cycles",
        type=int,
        default=100,
        help="Number of optimization cycles (default: 100)",
    )
    p.set_defaults(func=_handle_optimize)


def _add_report_command(subparsers: argparse._SubParsersAction) -> None:
    """Add report subcommand."""
    p = subparsers.add_parser("report", help="Generate optical system report")
    p.add_argument(
        "--system",
        required=True,
        help="Path to optical system file (.zmx)",
    )
    p.set_defaults(func=_handle_report)


def _handle_version(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle version command."""
    print(__version__)
    return 0


def _handle_check_env(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle check-env command."""
    env = detect_zemax_environment()

    print("Zemax Environment Detection")
    print("-" * 40)
    print(f"  Installed:     {env.zemax_installed}")
    print(f"  DLL Path:      {env.dll_path or 'N/A'}")
    print(f"  Samples Dir:   {env.samples_dir or 'N/A'}")
    print(f"  Glasscat Dir:  {env.glasscat_dir or 'N/A'}")
    print(f"  Pythonnet:     {env.pythonnet_version or 'N/A'}")
    print(f"  .NET Version:  {env.dotnet_version or 'N/A'}")
    print(f"  License:       {env.license_status}")
    print(f"  API Compatible:{env.api_compatible}")
    print("-" * 40)

    return 0


def _handle_connect(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle connect command."""
    mode = args.mode
    # If user explicitly passed --mode, use it. Otherwise try settings.
    if mode == "standalone":
        try:
            from opticcopilot.config import get_settings
            settings = get_settings()
            mode = settings.zemax.mode
        except Exception:
            pass

    try:
        conn = get_zemax_connection()
        conn.connect(mode=mode)
        print(f"Successfully connected to Zemax (mode: {mode})")
        return 0
    except ImportError as exc:
        print(f"Zemax connection not available: {exc}", file=sys.stderr)
        return 1
    except ZemaxConnectionError as exc:
        print(f"Connection failed: {exc}", file=sys.stderr)
        return 1
    except NotImplementedError as exc:
        print(f"Not implemented: {exc}", file=sys.stderr)
        return 1


def _handle_design(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle autonomous design command."""
    from opticcopilot.agents.chief_designer import ChiefDesigner

    designer = ChiefDesigner(max_iterations=args.max_iterations)
    result = designer.design(args.requirements)
    data = result.to_dict()

    if result.clarification_required:
        print("Design paused: clarification required")
        print(result.clarification_question)
        for option in result.clarification_options:
            print(f"- {option.get('label')}: {option.get('rationale')}")
        return 2

    if not result.success:
        print("Design failed", file=sys.stderr)
        for line in result.reasoning_trace[-8:]:
            print(f"- {line}", file=sys.stderr)
        return 1

    design_data = data.get("design", {})
    performance = data.get("performance", {})
    print("Design complete")
    print(f"  Lens form: {design_data.get('lens_form')}")
    print(f"  ZMX:       {design_data.get('zmx_path')}")
    print(f"  Report:    {design_data.get('report_path')}")
    print(f"  Merit:     {performance.get('zemax_merit_value')}")
    print(f"  Avg MTF:   {performance.get('average_mtf')}")
    print(f"  Avg Spot:  {performance.get('average_rms_spot')}")
    return 0


def _handle_analyze(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle analyze command."""
    tool_router = create_tool_router()

    try:
        result = tool_router.execute(
            "analyze_lens",
            system_id=args.system,
            analysis_types=[args.type],
        )
        if not result.success:
            error_msg = (
                result.error.get("message", "Unknown error")
                if result.error
                else "Unknown error"
            )
            print(f"Analysis failed: {error_msg}", file=sys.stderr)
            return 1

        if args.type == "mtf":
            mtf_result = result.data.get("results", {}).get("mtf", {})
            avg_mtf = getattr(mtf_result, "average_mtf", None)
            if avg_mtf is None and isinstance(mtf_result, dict):
                avg_mtf = mtf_result.get("average_mtf")
            if avg_mtf is None and isinstance(mtf_result, dict):
                avg_mtf = _average_last_mtf_values(mtf_result)
            if avg_mtf is None:
                print("Analysis failed: MTF result did not contain computable data", file=sys.stderr)
                return 1
            print(f"MTF Analysis: average MTF at Nyquist = {avg_mtf}")
        elif args.type == "spot":
            spot_result = result.data.get("results", {}).get("spot", {})
            rms_radius = getattr(spot_result, "rms_radius", None)
            if rms_radius is None and isinstance(spot_result, dict):
                rms_radius = spot_result.get("rms_radius")
            if not rms_radius:
                print("Analysis failed: Spot result did not contain RMS radius data", file=sys.stderr)
                return 1
            print(f"Spot Analysis: RMS radius = {rms_radius}")

        return 0
    except Exception as exc:
        print(f"Analysis failed: {exc}", file=sys.stderr)
        return 1


def _average_last_mtf_values(mtf_result: dict) -> float | None:
    """Compute average terminal MTF value from real series data."""
    mtf_values = mtf_result.get("mtf_values", {})
    if not isinstance(mtf_values, dict):
        return None
    samples: list[float] = []
    for values in mtf_values.values():
        if not isinstance(values, (list, tuple)) or not values:
            continue
        try:
            samples.append(float(values[-1]))
        except (TypeError, ValueError):
            continue
    if not samples:
        return None
    return sum(samples) / len(samples)


def _handle_optimize(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle optimize command."""
    tool_router = create_tool_router()

    try:
        result = tool_router.execute(
            "optimize_lens",
            system_id=args.system,
            template_name=args.template,
            cycles=str(args.cycles),
        )
        if not result.success:
            error_msg = (
                result.error.get("message", "Unknown error")
                if result.error
                else "Unknown error"
            )
            print(f"Optimization failed: {error_msg}", file=sys.stderr)
            return 1

        data = result.data
        before = data.get("before")
        after = data.get("after")
        improved = data.get("improved", False)
        print("Optimization complete:")
        print(
            f"  Initial merit: {before:.6f}"
            if isinstance(before, (int, float))
            else f"  Initial merit: {before}"
        )
        print(
            f"  Final merit:   {after:.6f}"
            if isinstance(after, (int, float))
            else f"  Final merit:   {after}"
        )
        print(f"  Improved:      {improved}")

        return 0
    except Exception as exc:
        print(f"Optimization failed: {exc}", file=sys.stderr)
        return 1



def _add_learn_command(subparsers: argparse._SubParsersAction) -> None:
    """Add learn subcommand."""
    p = subparsers.add_parser("learn", help="Ingest Zemax knowledge (Samples, Glasscat, ZOS-API)")
    p.add_argument("--samples", help="Path to Zemax Samples directory")
    p.add_argument("--glasscat", help="Path to Zemax Glasscat directory")
    p.add_argument("--output", default="data/learned", help="Output directory")
    p.set_defaults(func=_handle_learn)


def _handle_learn(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle learn command."""
    from opticcopilot.knowledge.zemax_learner import run_full_ingestion

    results = run_full_ingestion(
        samples_dir=args.samples,
        glasscat_dir=args.glasscat,
        output_dir=args.output,
    )
    return 0 if results else 1


def _handle_report(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Handle report command."""
    tool_router = create_tool_router()

    try:
        result = tool_router.execute(
            "generate_report",
            system_id=args.system,
            output_path=f"{args.system}_report.md",
        )
        if not result.success:
            error_msg = (
                result.error.get("message", "Unknown error")
                if result.error
                else "Unknown error"
            )
            print(f"Report generation failed: {error_msg}", file=sys.stderr)
            return 1

        print(f"Report generated: {args.system}_report.md")
        return 0
    except Exception as exc:
        print(f"Report generation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
