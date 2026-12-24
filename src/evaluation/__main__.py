import os
from datetime import date
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from evaluation.baselines import evaluate, report

OUTPUT = Path("docs/results/baselines.md")


def main():
    load_dotenv()
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        text = report(evaluate(conn), date.today())
    print(text)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(text, encoding="ascii")


if __name__ == "__main__":
    main()
