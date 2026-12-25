import argparse
import os
import shutil
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from model.train import build_missing_history, run_v1
from model.tune import CACHE
from model.v2 import run_v2, save_categories


def main():
    parser = argparse.ArgumentParser(prog="model")
    parser.add_argument("--v1", action="store_true", help="train model v1 instead")
    parser.add_argument(
        "--rebuild-history",
        action="store_true",
        help="empty hist_trip and hist_line and compute them again",
    )
    args = parser.parse_args()
    load_dotenv()
    url = os.environ["DATABASE_URL"]
    version = "v1" if args.v1 else "v2"
    if args.rebuild_history and CACHE.exists():
        shutil.rmtree(CACHE)
    build_missing_history(url, args.rebuild_history)
    model, write_report = run_v1(url) if args.v1 else run_v2(url)
    model_dir = Path(os.environ.get("MODEL_DIR", "data/models"))
    model_dir.mkdir(parents=True, exist_ok=True)
    model.save_model(model_dir / f"model_{version}.txt")
    if not args.v1:
        save_categories(url, model_dir / "model_v2_categories.json")
    print(f"model {version} trained and saved, evaluating", flush=True)
    text = write_report(date.today())
    print(text)
    Path(f"docs/results/model_{version}.md").write_text(text, encoding="ascii")


if __name__ == "__main__":
    main()
