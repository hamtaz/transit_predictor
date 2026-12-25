import argparse
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from model.train import fit, prepare, report

OUTPUT = Path("docs/results/model_v1.md")


def main():
    parser = argparse.ArgumentParser(prog="model")
    parser.add_argument(
        "--rebuild-history",
        action="store_true",
        help="empty hist_trip and hist_line and compute them again",
    )
    args = parser.parse_args()
    load_dotenv()
    train, valid, test = prepare(os.environ["DATABASE_URL"], args.rebuild_history)
    print(f"rows: {len(train):,} train, {len(valid):,} valid, {len(test):,} test")
    model, seconds = fit(train, valid)
    model_dir = Path(os.environ.get("MODEL_DIR", "data/models"))
    model_dir.mkdir(parents=True, exist_ok=True)
    model.save_model(model_dir / "model_v1.txt")
    text = report(model, seconds, train, valid, test, date.today())
    print(text)
    OUTPUT.write_text(text, encoding="ascii")


if __name__ == "__main__":
    main()
