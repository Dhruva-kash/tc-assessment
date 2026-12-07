"""Command line: ``python -m tc_assessment scan ...``"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path

from .config import LiveConfig, ScanConfig
from .report.exporter import export
from .scan import run_scan


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tc_assessment", description="Read-only Teamcenter configuration assessment")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="scan and write the assessment reports")
    s.add_argument("--model-dir", type=Path, default=os.environ.get("TC_MODEL_DIR"),
                   help="deployed model directory (TC_DATA/model); env TC_MODEL_DIR")
    s.add_argument("--bmide-project", type=Path, action="append", default=[],
                   help="BMIDE project directory to compare against the deployed model (repeatable)")
    s.add_argument("--output", type=Path, default=Path("output"))
    s.add_argument("--locale", default="en_US")
    s.add_argument("--environment-name", default=os.environ.get("TC_ENVIRONMENT_NAME"))
    s.add_argument("--custom-template", action="append", default=[], help="force template classification: custom")
    s.add_argument("--standard-template", action="append", default=[], help="force template classification: standard")
    s.add_argument("--live", action="store_true", help="cross-check against a running server (needs TC_USERNAME/TC_PASSWORD)")
    s.add_argument("--tc-url", default=None, help="web tier base URL, e.g. http://host:8080/tc (env TC_URL)")
    s.add_argument("--no-naming-patterns", action="store_true", help="live: skip getNRPatternsWithCounters")
    s.add_argument("--no-revision-selection-rules", action="store_true", help="live: skip getRevisionRules")
    s.add_argument("-v", "--verbose", action="count", default=0)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING - 10 * min(args.verbose, 2),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    live = LiveConfig.from_env(base_url=args.tc_url.rstrip("/") if args.tc_url else None)
    live.enabled = args.live
    live.naming_patterns = not args.no_naming_patterns
    live.revision_selection_rules = not args.no_revision_selection_rules
    cfg = ScanConfig(
        model_dir=Path(args.model_dir) if args.model_dir else None,
        bmide_projects=args.bmide_project, output_dir=args.output, locale=args.locale,
        environment_name=args.environment_name, custom_templates=set(args.custom_template),
        standard_templates=set(args.standard_template), live=live,
    )
    cancel = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: cancel.set())
    report = run_scan(cfg, cancel)
    result = export(report, cfg.output_dir)
    a = report["assessment"]
    print(f"overall status: {a['status']['overall']} (complete={a['status']['complete']})")
    for k, v in a["summary"].items():
        print(f"  {k:45s} {'null' if v is None else v}")
    print(f"errors: {len(a['validation']['errors'])}  warnings: {len(a['validation']['warnings'])}  "
          f"schema valid: {not result['schema_errors']}")
    for k, pth in result["paths"].items():
        print(f"  wrote {pth}")
    if result["schema_errors"]:
        return 3
    return 0 if a["status"]["overall"] == "completed" else (2 if a["status"]["overall"] == "failed" else 1)


if __name__ == "__main__":
    sys.exit(main())
