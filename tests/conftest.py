import pytest

from shiftprobe.cli import DEMO
from shiftprobe.dataset import load
from shiftprobe.schema import Experiment
from shiftprobe.storage import Store


@pytest.fixture
def exp():
    return Experiment.model_validate_json(DEMO.read_text(encoding="utf-8"))


@pytest.fixture
def samples(exp):
    return load(DEMO.parent / exp.dataset)


@pytest.fixture
def db(tmp_path):
    with Store(tmp_path / "test.sqlite3") as store:
        yield store
