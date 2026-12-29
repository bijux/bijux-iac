"""Small offline-only CLI with machine-readable, non-overlapping exit states."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from scripts.consumer.comparison import compare
from scripts.consumer.contracts import digest, load, tool_identity, validate_profile, validate_snapshot


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def main(argv=None):
    report = {'schema_version': 1, 'tool': None, 'repository': None, 'profile': None, 'inputs': {}}
    try:
        parser = Parser(prog="bijux-iac")
        commands = parser.add_subparsers(dest="command", required=True)
        commands.add_parser("version")
        validate = commands.add_parser("validate")
        validate.add_argument("--profile", type=Path, required=True)
        comparison = commands.add_parser("compare")
        comparison.add_argument("--profile", type=Path, required=True)
        comparison.add_argument("--snapshot", type=Path, required=True)
        comparison.add_argument("--revision", required=True)
        comparison.add_argument("--at", required=True)
        args = parser.parse_args(argv)
        tool = tool_identity()
        report["tool"] = tool
        if args.command == "version":
            report, status = tool, 0
        else:
            profile, profile_hash = load(args.profile)
            report['inputs']['profile_sha256'] = profile_hash
            validate_profile(profile)
            report.update(repository=profile['repository'], profile=profile['name'])
            if args.command == "validate":
                report["status"], status = "valid", 0
            else:
                digest(args.revision, 40)
                snapshot, snapshot_hash = load(args.snapshot)
                report["inputs"]["snapshot_sha256"] = snapshot_hash
                validate_snapshot(snapshot, profile, profile_hash)
                result, differences, unavailable, status = compare(profile, snapshot, args.revision, args.at)
                report.update(status=result, differences=differences, unavailable=unavailable,
                              requested_revision=args.revision, compared_at=args.at)
        print(json.dumps(report, sort_keys=True))
        return status
    except (ValueError, OSError, UnicodeError, RecursionError) as error:
        report.update(status="invalid", error=str(error))
        print(json.dumps(report, sort_keys=True), file=sys.stderr)
        return 64


if __name__ == "__main__":
    raise SystemExit(main())
