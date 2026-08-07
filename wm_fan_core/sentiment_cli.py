"""CLI-Helfer fuer robuste Sentiment-Batches ausserhalb von Streamlit."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from .sentiment import score_match_texts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("output_csv", type=Path)
    args = parser.parse_args()

    frame = pd.read_csv(args.input_csv, keep_default_na=False)
    required = ["reaction_id", "text", "home_aliases", "away_aliases", "winner_side"]
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise ValueError(f"Missing columns: {missing}")

    winner_sides = [
        None if not str(value).strip() else str(value)
        for value in frame["winner_side"].tolist()
    ]
    scored = score_match_texts(
        frame["text"].astype(str).tolist(),
        frame["home_aliases"].astype(str).tolist(),
        frame["away_aliases"].astype(str).tolist(),
        winner_sides,
    )
    scored.insert(0, "reaction_id", frame["reaction_id"].astype(str).tolist())
    scored.to_csv(args.output_csv, index=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
