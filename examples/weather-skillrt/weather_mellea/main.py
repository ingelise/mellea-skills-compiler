"""CLI entry point for the weather skill."""

import argparse
import sys

from .pipeline import run_pipeline


def _run_fixture(fixture_id: str) -> int:
    from .fixtures import ALL_FIXTURES

    for factory in ALL_FIXTURES:
        inputs, fid, description = factory()
        if fid == fixture_id:
            print(f"# {fid}: {description}", file=sys.stderr)
            print(run_pipeline(**inputs).model_dump_json(indent=2))
            return 0
    print(f"Unknown fixture: {fixture_id}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="weather-mellea", description="Weather via wttr.in")
    parser.add_argument("--query", "-q", help="Natural-language weather request")
    parser.add_argument(
        "--format",
        dest="output_format",
        default="default",
        help="Output format: default, oneliner or json",
    )
    parser.add_argument("--fixture", help="Run a bundled fixture by id")
    parser.add_argument("--list-fixtures", action="store_true", help="List fixture ids")
    args = parser.parse_args(argv)

    if args.list_fixtures:
        from .fixtures import ALL_FIXTURES

        for factory in ALL_FIXTURES:
            _, fid, description = factory()
            print(f"{fid}: {description}")
        return 0
    if args.fixture:
        return _run_fixture(args.fixture)
    if not args.query:
        parser.error("--query is required (or use --fixture / --list-fixtures)")

    result = run_pipeline(user_query=args.query, output_format=args.output_format)
    print(result.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
