import json
import time
from datetime import timedelta

import lightgbm as lgb
import numpy as np
import pandas as pd
import psycopg

from evaluation.baselines import PERIODS
from model.features import CATEGORICAL, FIRST_WEEK, SPLIT, categories, training_weeks
from model.train import PARAMS, report
from model.tune import COLUMNS, FEATURE_SETS, Week, cache_weeks, load_array

FEATURES = FEATURE_SETS["both"]
CONFIG = PARAMS | {"num_leaves": 127, "learning_rate": 0.05, "min_data_in_leaf": 200}
VALIDATION_TREES = 1280  # best iteration when trained without the validation weeks
TREES = 1408  # 10% more, because the final training has more rows


def fit(trees=TREES):
    """Train on all training weeks with a fixed number of trees."""
    columns = [COLUMNS.index(n) for n in FEATURES]
    weeks = [Week(w, columns) for w in training_weeks()]
    label = np.concatenate([w.rows[:, 0] for w in weeks])
    started = time.perf_counter()
    data = lgb.Dataset(
        weeks, label, feature_name=FEATURES, categorical_feature=CATEGORICAL
    )
    model = lgb.train(CONFIG, data, num_boost_round=trees)
    return model, time.perf_counter() - started, len(label)


def load_weeks(url, as_of, last):
    """Rows from as_of to last, all with history as of as_of, with their week."""
    frames = []
    with psycopg.connect(url) as conn:
        known = categories(conn)
        for first in pd.date_range(as_of, last, freq="7D").date:
            week_end = min(first + timedelta(days=6), last)
            rows = load_array(conn, as_of, first, week_end, known)
            frames.append(pd.DataFrame(rows, columns=COLUMNS).assign(week=str(first)))
    return pd.concat(frames, ignore_index=True)


def save_categories(url, path):
    """The model stores lines and quays as positions in these lists."""
    with psycopg.connect(url) as conn:
        path.write_text(json.dumps(categories(conn)), encoding="utf-8")


def run_v2(url):
    """Train v2; return the model and a function that writes its test report."""
    cache_weeks(url)
    model, seconds, train_rows = fit()

    def write(run_date):
        test = load_weeks(url, SPLIT, PERIODS["test_end"])
        sets = [
            ("Training", FIRST_WEEK, PERIODS["train_end"], train_rows),
            ("Test", PERIODS["test_start"], PERIODS["test_end"], len(test)),
        ]
        training = (
            f"Training took {seconds / 60:.1f} minutes with a fixed {TREES:,} trees:"
            f" the best iteration on the validation weeks ({VALIDATION_TREES:,}) plus"
            f" 10%, because the final training includes those weeks."
        )
        return report("v2", model, test, sets, training, run_date)

    return model, write
