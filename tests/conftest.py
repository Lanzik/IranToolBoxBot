import sqlite3
from contextlib import closing

import pytest

from instabot.state import State


@pytest.fixture
def store():
    with closing(sqlite3.connect(":memory:")) as db:
        yield State(db)
