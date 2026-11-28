"""封存登记、可续跑清理与晚出证据防护的端到端测试（SQLite 内存库）。"""

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from src.constants.workflow import SealStatus, Status
from src.models.tables import cases, evidence, runs, seal_records
from src.services import sealing, workflow
from src.services.domain import SEAL_SAMPLE, solve


def full_pipeline(conn_engine, payload):
    """登记案例 -> 入队 -> worker 认领执行 -> 落证据，返回 (case, run, evidence_row)。"""
    case = workflow.make_case("封存档", payload, "operator")
    workflow.enqueue(case["id"], "operator")
    run_id, token, case_payload = workflow.claim()
    result = solve(case_payload, conn_engine)
    workflow.finish(run_id, token, result=result)
    with conn_engine.connect() as conn:
        ev = conn.execute(select(evidence).where(evidence.c.run_id == run_id)).mappings().one()
    return case, dict(run_id=run_id), dict(ev)


def test_register_then_seal_clears_all_case_and_evidence_copies(engine):
    payload = SEAL_SAMPLE["case_payload"]
    secret = SEAL_SAMPLE["case_payload"]["versions"][0]["recipe"]
    case, run, ev = full_pipeline(engine, payload)

    seal = sealing.register_seal("GL-W05", 22, "授权到期", "operator")
    assert seal["status"] == SealStatus.PENDING
    assert seal["total_copies"] >= 2  # 案例输入 + 预检证据各一份
    assert seal["reason"] == "授权到期"

    sealing.process_pending_seals()
    with engine.connect() as conn:
        done = conn.execute(select(seal_records).where(
            seal_records.c.id == seal["id"])).mappings().one()
        case_payload = conn.execute(select(cases.c.payload).where(
            cases.c.id == case["id"])).scalar_one()
        report = conn.execute(select(evidence.c.report).where(
            evidence.c.id == ev["id"])).scalar_one()
        all_text = str(case_payload) + str(report)
    assert done["status"] == SealStatus.SEALED
    assert done["cleared_copies"] == done["total_copies"]
    assert secret not in all_text
    # 封存版版次与封存状态仍显示。
    sealed_version = next(v for v in case_payload["versions"] if v["commit_seq"] == 22)
    assert sealed_version["sealed"] is True
    assert sealed_version["recipe"] == ""
    # 同文其他版照常可读。
    assert case_payload["versions"][1]["recipe"] == payload["versions"][1]["recipe"]


def test_cleanup_is_resumable_across_batches(engine, monkeypatch):
    payload = SEAL_SAMPLE["case_payload"]
    full_pipeline(engine, payload)
    # 再造两份含该版的案例，凑出多个副本。
    workflow.make_case("副本2", payload, "operator")
    workflow.make_case("副本3", payload, "operator")
    seal = sealing.register_seal("GL-W05", 22, "授权到期", "operator")

    monkeypatch.setattr(sealing, "BATCH_LIMIT", 1)
    iterations = 0
    saw_clearing_progress = False
    previous_cleared = 0
    while True:
        sealing.process_pending_seals()
        iterations += 1
        with engine.connect() as conn:
            row = conn.execute(select(seal_records).where(
                seal_records.c.id == seal["id"])).mappings().one()
        if row.status == SealStatus.SEALED:
            break
        assert row.status == SealStatus.CLEARING
        # 续跑过程中已清数单调推进、且不会超过总数。
        assert row.cleared_copies >= previous_cleared
        assert row.cleared_copies < row.total_copies
        if row.cleared_copies > previous_cleared:
            saw_clearing_progress = True
        previous_cleared = row.cleared_copies
        assert iterations < 20
    # 多轮续跑后全库终检通过，且确实经历过「清理中」的中间态。
    assert saw_clearing_progress
    assert row.cleared_copies == row.total_copies
    assert row.sealed_at is not None and row.last_error is None


def test_late_evidence_after_seal_cannot_carry_plaintext(engine):
    payload = SEAL_SAMPLE["case_payload"]
    secret = payload["versions"][0]["recipe"]
    sealing.register_seal("GL-W05", 22, "授权到期", "operator")
    sealing.process_pending_seals()

    # 封存之后才新建案例并执行预检（晚出证据）。
    case = workflow.make_case("封存后的新档案", payload, "operator")
    workflow.enqueue(case["id"], "operator")
    with engine.connect() as conn:
        stored = conn.execute(select(cases.c.payload).where(
            cases.c.id == case["id"])).scalar_one()
    assert secret not in str(stored)
    run_id, token, case_payload = workflow.claim()
    result = solve(case_payload, engine)
    # 即便 solve 输出里没有正文（输入已红化），finish 仍按登记册再防护一层。
    workflow.finish(run_id, token, result=result)
    with engine.connect() as conn:
        report = conn.execute(select(evidence.c.report).where(
            evidence.c.run_id == run_id)).scalar_one()
    assert secret not in str(report)


def test_signed_evidence_keeps_original_digest_and_is_lookupable(engine):
    payload = SEAL_SAMPLE["case_payload"]
    case, run, ev = full_pipeline(engine, payload)
    original_digest = ev["digest"]
    assert len(original_digest) == 64

    sealing.register_seal("GL-W05", 22, "授权到期", "operator")
    sealing.process_pending_seals()

    with engine.connect() as conn:
        after = conn.execute(select(evidence).where(
            evidence.c.id == ev["id"])).mappings().one()
    # 已签证据的校验码列保持原样。
    assert after["digest"] == original_digest
    found = sealing.find_evidence_by_digest(original_digest)
    assert found["id"] == ev["id"]
    # 大写或带空格也能查到。
    assert sealing.find_evidence_by_digest("  " + original_digest.upper())["id"] == ev["id"]
    with pytest.raises(HTTPException) as exc:
        sealing.find_evidence_by_digest("0" * 64)
    assert exc.value.status_code == 404


def test_duplicate_seal_registration_rejected(engine):
    sealing.register_seal("GL-W05", 22, "授权到期", "operator")
    with pytest.raises(HTTPException) as exc:
        sealing.register_seal("GL-W05", 22, "再次登记", "operator")
    assert exc.value.status_code == 409


def test_concurrent_precheck_runs_alongside_sealing(engine):
    payload = SEAL_SAMPLE["case_payload"]
    case = workflow.make_case("并发档案", payload, "operator")
    workflow.enqueue(case["id"], "operator")
    # 登记封存的同时，预检队列照跑：先登记（不立即清理），再认领执行。
    sealing.register_seal("GL-W05", 22, "授权到期", "operator")
    run_id, token, case_payload = workflow.claim()
    assert run_id is not None
    result = solve(case_payload, engine)
    workflow.finish(run_id, token, result=result)
    with engine.connect() as conn:
        final_run = conn.execute(select(runs).where(runs.c.id == run_id)).mappings().one()
    assert final_run["status"] == Status.COMPLETE
    # 随后清理把封存版正文带走，预检没有失败也没有阻塞封存。
    sealing.process_pending_seals()
    with engine.connect() as conn:
        seal = conn.execute(select(seal_records)).mappings().one()
    assert seal["status"] == SealStatus.SEALED


def test_other_versions_remain_readable_after_seal(engine):
    payload = SEAL_SAMPLE["case_payload"]
    full_pipeline(engine, payload)
    sealing.register_seal("GL-W05", 22, "授权到期", "operator")
    sealing.process_pending_seals()
    # 再做一次只含 44/68 版的读取，确认同文其他版正文仍在。
    fresh = workflow.make_case("其他版可读", payload, "operator")
    with engine.connect() as conn:
        stored = conn.execute(select(cases.c.payload).where(
            cases.c.id == fresh["id"])).scalar_one()
    recipes = {v["commit_seq"]: v["recipe"] for v in stored["versions"]}
    assert recipes[44] == payload["versions"][1]["recipe"]
    assert recipes[68] == payload["versions"][2]["recipe"]
    assert recipes[22] == ""
