"""封存版次的领域回放：命中封存版认该版，不回退、不当撤版。"""

import pytest

from src.services.domain import solve, validate
from src.services.glaze_history import (
    collectible_prefix_size,
    parse_ledger,
    version_at,
)


def sealed_ledger():
    return {
        "head_seq": 90,
        "snapshots": [
            {"snapshot_id": "低水位", "read_seq": 22},
            {"snapshot_id": "高水位", "read_seq": 50},
        ],
        "versions": [
            {"formula_id": "GL-W05", "commit_seq": 22, "operation": "写入",
             "recipe": "", "sealed": True},
            {"formula_id": "GL-W05", "commit_seq": 44, "operation": "写入",
             "recipe": "霁蓝釉 44 版正文"},
            {"formula_id": "GL-W05", "commit_seq": 68, "operation": "写入",
             "recipe": "霁蓝釉 68 版正文"},
        ],
    }


def test_parse_sealed_version_has_no_recipe_but_keeps_revision():
    ledger = parse_ledger(sealed_ledger())
    chain = ledger.chains["GL-W05"]
    assert chain[0].sealed is True
    assert chain[0].recipe is None
    assert chain[0].commit_seq == 22


def test_sealed_write_with_recipe_rejected():
    bad = sealed_ledger()
    bad["versions"][0]["recipe"] = "泄漏的正文"
    with pytest.raises(ValueError):
        validate(bad)


def test_read_at_sealed_revision_hits_sealed_not_previous_or_deleted():
    ledger = parse_ledger(sealed_ledger())
    chain = ledger.chains["GL-W05"]
    hit = version_at(chain, 22)
    assert hit.commit_seq == 22
    assert hit.sealed is True
    # 封存版没有正文，但状态必须区别于撤版（删除）。
    report = solve(sealed_ledger(), engine=None)
    read_rows = [s for s in report["sections"] if "读取" in s["title"]][0]["rows"]
    at22 = next(r for r in read_rows if r["读取水位"] == 22 and r["读取类型"] == "活跃快照")
    assert at22["判定"] == "已封存"
    assert at22["命中提交序号"] == 22
    assert at22["封存状态"] == "已封存"
    assert at22["釉料配方"] is None


def test_read_above_sealed_uses_later_revision():
    ledger = parse_ledger(sealed_ledger())
    chain = ledger.chains["GL-W05"]
    hit = version_at(chain, 50)
    assert hit.commit_seq == 44
    assert hit.sealed is False
    assert hit.recipe == "霁蓝釉 44 版正文"


def test_collectible_prefix_keeps_sealed_boundary_revision():
    ledger = parse_ledger(sealed_ledger())
    chain = ledger.chains["GL-W05"]
    # 低水位 22 命中封存写入版：该版保留，之前没有历史，故可回收 0 条。
    assert collectible_prefix_size(chain, 22) == 0


def test_solve_metrics_count_sealed_revisions():
    report = solve(sealed_ledger(), engine=None)
    metrics = report["metrics"]
    assert metrics["封存版次数"] == 1
    assert metrics["封存配方数"] == 1
    # 同文其他版照常可见。
    assert metrics["当前可见配方数"] == 1
    version_rows = [s for s in report["sections"] if "逐版本" in s["title"]][0]["rows"]
    sealed_row = next(r for r in version_rows if r["提交序号"] == 22)
    assert sealed_row["封存状态"] == "已封存"
    assert sealed_row["版本操作"] == "写入"
    normal_row = next(r for r in version_rows if r["提交序号"] == 44)
    assert normal_row["封存状态"] == "在档"
    assert normal_row["釉料配方"] == "霁蓝釉 44 版正文"


def test_delete_still_distinct_from_sealed():
    payload = {
        "head_seq": 90,
        "snapshots": [{"snapshot_id": "s1", "read_seq": 30}],
        "versions": [
            {"formula_id": "GL-X", "commit_seq": 10, "operation": "删除", "recipe": ""},
        ],
    }
    report = solve(payload, engine=None)
    read_rows = [s for s in report["sections"] if "读取" in s["title"]][0]["rows"]
    assert read_rows[0]["判定"] == "已删除"
    assert read_rows[0]["封存状态"] == "在档"
