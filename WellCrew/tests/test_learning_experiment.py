from pathlib import Path

from wellcrew.evaluation import learning_experiment as le


def test_memory_reduces_undo_rate(tmp_path):
    rows = []
    for user in le.make_users(3, seed=1):
        for memory in (True, False):
            rows += le.run_user(user, memory, weeks=5, workdir=Path(tmp_path))
    result = le.analyse(rows, weeks=5)
    last = result["weekly"][-1]
    assert last["undo_rate_acik"] < last["undo_rate_kapali"]
