from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from src.config.settings import IS_MYSQL, engine
from src.constants.workflow import Role
from src.models.tables import audit, cases, evidence, runs, schema, seal_records, users
from src.services.domain import SEAL_SAMPLE, SPEC
from src.services import sealing
from src.services.security import hash_password
from src.utils.time import utc_time


def keep_existing(conn, table, key, values):
    if IS_MYSQL:
        statement = mysql_insert(table).values(**values).on_duplicate_key_update(id=table.c.id)
    else:
        statement = postgres_insert(table).values(**values).on_conflict_do_nothing(index_elements=[key])
    conn.execute(statement)


def seed_seal_demo(conn):
    """登记一个外购釉方封存版并立即完成可续跑清理，供页面展示进度与终态。"""
    formula_id = SEAL_SAMPLE["formula_id"]
    commit_seq = SEAL_SAMPLE["commit_seq"]
    existing = conn.execute(select(seal_records.c.id).where(
        seal_records.c.formula_id == formula_id,
        seal_records.c.commit_seq == commit_seq)).scalar_one_or_none()
    if existing is not None:
        return existing
    keep_existing(conn, cases, 'slug', {
        'slug': 'seal-demo', 'title': SEAL_SAMPLE["case_title"],
        'payload': SEAL_SAMPLE["case_payload"], 'author': 'demo',
        'created_at': utc_time()})
    seal_id = conn.execute(seal_records.insert().values(
        formula_id=formula_id, commit_seq=commit_seq, status='pending',
        reason=SEAL_SAMPLE["reason"], total_copies=0, cleared_copies=0,
        registered_by='demo', registered_at=utc_time())).inserted_primary_key[0]
    conn.execute(audit.insert().values(actor='demo', action='register_seal',
                                       reference=str(seal_id), created_at=utc_time()))
    return seal_id


def seed():
    with engine.begin() as conn:
        for role in Role:
            keep_existing(conn, users, 'username', {'username': role.value, 'role': role.value,
                'password_hash': hash_password('Demo-Walkthrough-2026')})
        keep_existing(conn, cases, 'slug', {'slug': 'demo', 'title': SPEC['name'],
            'payload': SPEC['sample'], 'author': 'demo', 'created_at': utc_time()})
        seal_id = seed_seal_demo(conn)
        counts = {table.name: conn.execute(select(func.count()).select_from(table)).scalar_one()
                  for table in (users, cases, runs, evidence, audit, seal_records)}
    # 封存清理在登记事务之外按可续跑批次执行，复用生产同一套逻辑。
    sealing.process_seal(seal_id)
    return counts


if __name__ == '__main__':
    schema.create_all(engine)
    print(seed())
