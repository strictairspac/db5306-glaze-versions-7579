"""外购釉方版次封存登记与可续跑的正文清理。

清理流程分两阶段，全部以小事务按批提交，任何一步中断后都能从登记册的计数续跑：

1. 红化阶段：扫描案例输入和预检证据，按「配方编号 + 提交序号」定位封存版，
   逐副本清除正文并持久化已清理计数。
2. 校验阶段：红化计数追平副本总数后，对全库做一次终检，确认没有任何封存版
   正文残留，才把登记置为「已封存」。终检失败保留进度并记录原因，下轮续跑。

封存登记表不保存正文；同一配方同一版次只能登记一次。
"""

from fastapi import HTTPException
from sqlalchemy import select

from src.config.settings import engine
from src.constants.workflow import SealStatus
from src.models.tables import audit, cases, evidence, runs, seal_records
from src.services import redaction
from src.utils.time import utc_time

# 每个工作循环内单条封存记录最多处理的副本数，保证长任务可中断、可续跑。
BATCH_LIMIT = 25


def _audit(conn, actor, action, reference):
    conn.execute(audit.insert().values(actor=actor, action=action,
                                       reference=str(reference), created_at=utc_time()))


def list_seals():
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(
            select(seal_records).order_by(seal_records.c.id.desc()).limit(200)).mappings()]


def active_seal_index(conn) -> set[tuple[str, int]]:
    """当前所有封存版（含清理中与已封存）的定位集合。"""
    rows = conn.execute(select(seal_records.c.formula_id, seal_records.c.commit_seq).where(
        seal_records.c.status.in_([SealStatus.PENDING, SealStatus.CLEARING, SealStatus.SEALED]))
    ).all()
    return {(row.formula_id, row.commit_seq) for row in rows}


def _count_copies(conn, formula_id: str, commit_seq: int) -> int:
    """统计库内仍含该版正文的副本数（案例输入 + 预检证据各算一份）。

    已红化的行只保留版次与封存状态、不再有正文，不计为待清理副本，
    因此终态的已清数与总数自然对齐。
    """
    total = 0
    target = {(formula_id, commit_seq)}
    for case in conn.execute(select(cases.c.id, cases.c.payload)).mappings():
        if redaction.payload_contains_plaintext(case.payload, target):
            total += 1
    for ev in conn.execute(select(evidence.c.id, evidence.c.report)).mappings():
        if redaction.report_contains_plaintext(ev.report, target):
            total += 1
    return total


def register_seal(formula_id: str, commit_seq: int, reason: str, actor: str) -> dict:
    formula_id = formula_id.strip()
    reason = reason.strip()
    if not formula_id:
        raise HTTPException(422, "配方编号不能为空")
    if type(commit_seq) is not int or not 0 <= commit_seq <= 2**53 - 1:
        raise HTTPException(422, "提交序号须为 0 至 2^53-1 的整数")
    if not reason:
        raise HTTPException(422, "封存依据（到期说明）不能为空")
    with engine.begin() as conn:
        duplicate = conn.execute(select(seal_records).where(
            seal_records.c.formula_id == formula_id,
            seal_records.c.commit_seq == commit_seq)).mappings().first()
        if duplicate is not None:
            raise HTTPException(409, "该配方版次已登记封存，不能重复登记")
        total = _count_copies(conn, formula_id, commit_seq)
        seal_id = conn.execute(seal_records.insert().values(
            formula_id=formula_id, commit_seq=commit_seq, status=SealStatus.PENDING,
            reason=reason, total_copies=total, cleared_copies=0, registered_by=actor,
            registered_at=utc_time(), last_error=None)).inserted_primary_key[0]
        _audit(conn, actor, 'register_seal', seal_id)
        return _get(conn, seal_id)


def _get(conn, seal_id: int) -> dict:
    row = conn.execute(select(seal_records).where(seal_records.c.id == seal_id)).mappings().first()
    if row is None:
        raise HTTPException(404, "找不到该封存记录")
    return dict(row)


def _redact_one_seal(conn, seal: dict) -> int:
    """在一个事务内处理至多 BATCH_LIMIT 个副本，返回本次实际清除正文的副本数。"""
    formula_id = seal["formula_id"]
    commit_seq = seal["commit_seq"]
    index = {(formula_id, commit_seq)}
    budget = BATCH_LIMIT
    cleared_now = 0

    case_rows = conn.execute(select(cases).order_by(cases.c.id)).mappings().all()
    for case in case_rows:
        if budget <= 0:
            break
        new_payload, changed = redaction.redact_case_payload(case.payload, index)
        if changed or redaction.payload_contains_plaintext(case.payload, index):
            conn.execute(cases.update().where(cases.c.id == case.id).values(payload=new_payload))
            if changed:
                cleared_now += changed
                budget -= 1

    if budget > 0:
        evidence_rows = conn.execute(select(evidence).order_by(evidence.c.id)).mappings().all()
        for ev in evidence_rows:
            if budget <= 0:
                break
            new_report, changed = redaction.redact_report(ev.report, index)
            if changed or redaction.report_contains_plaintext(ev.report, index):
                # 已签证据只改正文，校验码列原样保留，仍凭原码可查。
                conn.execute(evidence.update().where(evidence.c.id == ev.id).values(report=new_report))
                if changed:
                    cleared_now += changed
                    budget -= 1
    return cleared_now


def _verify_clean(conn, seal: dict) -> bool:
    index = {(seal["formula_id"], seal["commit_seq"])}
    for case in conn.execute(select(cases.c.payload)).mappings():
        if redaction.payload_contains_plaintext(case.payload, index):
            return False
    for ev in conn.execute(select(evidence.c.report)).mappings():
        if redaction.report_contains_plaintext(ev.report, index):
            return False
    return True


def process_seal(seal_id: int) -> dict:
    """推进单条封存记录，可被重复调用以续跑，直到全库校验通过才置为已封存。"""
    with engine.begin() as conn:
        locked = conn.execute(select(seal_records).where(
            seal_records.c.id == seal_id).with_for_update(skip_locked=True)).mappings().first()
        if locked is None:
            return _get(conn, seal_id)
        seal = dict(locked)
        if seal["status"] == SealStatus.SEALED:
            return seal

        # 登记后新产生的含正文副本也纳入总数（正常情况下新建案例已先红化，
        # 这里只做兜底）。总数单调不减，已清数累计推进，完成时二者对齐。
        current_plaintext = _count_copies(conn, seal["formula_id"], seal["commit_seq"])
        total = max(seal["total_copies"], current_plaintext + seal["cleared_copies"])
        if seal["status"] != SealStatus.CLEARING:
            seal["status"] = SealStatus.CLEARING
            conn.execute(seal_records.update().where(seal_records.c.id == seal_id).values(
                status=SealStatus.CLEARING, total_copies=total, last_error=None))

        cleared_now = _redact_one_seal(conn, seal)
        cleared = min(total, seal["cleared_copies"] + cleared_now)
        clean = _verify_clean(conn, seal)
        if clean:
            # 全库已无该版正文：以实际清理量收口，强制计数对齐后标记完成。
            conn.execute(seal_records.update().where(seal_records.c.id == seal_id).values(
                status=SealStatus.SEALED, total_copies=max(total, cleared),
                cleared_copies=max(total, cleared),
                sealed_at=utc_time(), last_error=None))
            _audit(conn, 'worker', 'sealed', seal_id)
        else:
            conn.execute(seal_records.update().where(seal_records.c.id == seal_id).values(
                status=SealStatus.CLEARING, total_copies=total,
                cleared_copies=cleared,
                last_error="仍有正文副本未清理，等待下一轮续跑"))
        return _get(conn, seal_id)


def process_pending_seals() -> int:
    """工作循环调用：推进所有未完成的封存记录，返回处理的记录数。"""
    with engine.connect() as conn:
        pending = conn.execute(select(seal_records.c.id).where(
            seal_records.c.status.in_([SealStatus.PENDING, SealStatus.CLEARING]))
            .order_by(seal_records.c.id)).scalars().all()
    for seal_id in pending:
        process_seal(seal_id)
    return len(pending)


def redact_new_payload(payload: dict) -> dict:
    """新建案例时按登记册红化输入，避免封存版正文再次落库。"""
    with engine.connect() as conn:
        sealed = active_seal_index(conn)
    if not sealed:
        return payload
    new_payload, _ = redaction.redact_case_payload(payload, sealed)
    return new_payload


def redact_pending_report(report: dict) -> dict:
    """证据落库前按登记册再红化一次，保证晚出证据带不回封存版正文。"""
    with engine.connect() as conn:
        sealed = active_seal_index(conn)
    if not sealed:
        return report
    new_report, _ = redaction.redact_report(report, sealed)
    return new_report


def find_evidence_by_digest(digest: str) -> dict:
    """已签证据凭原校验码检索。封存只红化报告正文，校验码列保持不变。"""
    digest = digest.strip().lower()
    if not digest:
        raise HTTPException(422, "校验码不能为空")
    with engine.connect() as conn:
        row = conn.execute(select(evidence).where(evidence.c.digest == digest)).mappings().first()
        if row is None:
            raise HTTPException(404, "没有匹配该校验码的证据")
        result = dict(row)
        run = conn.execute(select(runs.c.case_id).where(runs.c.id == result["run_id"])).mappings().first()
        result["case_id"] = run.case_id if run else None
        return result
