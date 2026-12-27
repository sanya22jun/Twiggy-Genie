import os
import tempfile

import pytest

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")

from app import auth, db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _db():
    db.init_db()


@pytest.fixture
def make_user():
    def make(**profile):
        uid = auth.create_user({"city": "Bengaluru", "diet": "nonveg", **profile})
        return auth.get_user(uid)
    return make
