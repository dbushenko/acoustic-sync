#!/usr/bin/env python3
"""Generate the deterministic E-2 reference benchmark set (R-024, R-025).

Run from the repository checkout:
    .venv/bin/python scripts/generate_benchmark_e2.py --seed 42 --sources 20 --output benchmark-e2

The same seed always produces byte-identical WAV files and ground_truth.json
(see tests/fixtures/benchmark_e2.py for the offset convention).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.fixtures.benchmark_e2 import generate  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Generate the E-2 benchmark set")
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument("--sources", type=int, default=20)
    parser.add_argument("--group-size", type=int, default=3,
                        help="members per variant group; leftovers become independent sources")
    parser.add_argument("--min-minutes", type=float, default=5.0)
    parser.add_argument("--max-minutes", type=float, default=30.0)
    parser.add_argument("--sample-rate", type=int, default=22050, choices=(11025, 22050))
    parser.add_argument("--max-offset-seconds", type=int, default=45)
    parser.add_argument("--output", type=Path, default=Path("benchmark-e2"))
    args = parser.parse_args()

    truth = generate(args.output, seed=args.seed, num_sources=args.sources,
                     min_minutes=args.min_minutes, max_minutes=args.max_minutes,
                     sample_rate=args.sample_rate, group_size=args.group_size,
                     max_offset_seconds=args.max_offset_seconds)
    total_minutes = sum(s["duration_seconds"] for s in truth["sources"]) / 60.0
    groups = len({s["group"] for s in truth["sources"]})
    print(f"E-2 set written to {args.output.resolve()}")
    print(f"sources={truth['num_sources']} groups={groups} "
          f"expected_offsets={len(truth['expected_offsets'])} "
          f"total_minutes={total_minutes:.1f} seed={truth['seed']}")
    print(f"ground truth: {args.output / 'ground_truth.json'}")
    print(f"manifest:     {args.output / 'manifest.json'}")


if __name__ == "__main__":
    main()
