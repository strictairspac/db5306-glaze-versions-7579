import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

os.environ.setdefault('AUTH_KEY', 'test-secret-key')
os.environ.setdefault('REDIS_URL', 'redis://localhost:6379/0')
os.environ.setdefault('ARTIFACTS_DIR', '/tmp/workflow-test-artifacts')

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

# 先导入所有按值绑定 engine/cache 的模块，随后统一替换为测试替身，
# 避免测试模块以不同顺序触发导入后持有真实数据库连接。
from src.config import settings  # noqa: E402
from src.models import tables  # noqa: E402
from src.services import domain, sealing, workflow  # noqa: E402
from src import worker  # noqa: E402

BOUND_MODULES = (settings, workflow, sealing, worker)


@pytest.fixture()
def engine():
    # 每个测试使用独立的单连接内存 SQLite；StaticPool 保证同一连接复用。
    eng = create_engine(
        'sqlite://',
        connect_args={'check_same_thread': False},
        poolclass=StaticPool,
    )
    tables.schema.create_all(eng)
    fake_cache = MagicMock()
    for module in BOUND_MODULES:
        module.engine = eng
        module.cache = fake_cache
    yield eng
    eng.dispose()
