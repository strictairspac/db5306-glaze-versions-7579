from sqlalchemy import (JSON, BigInteger, Column, ForeignKey, Integer, MetaData,
                        String, Table, Text, UniqueConstraint)

schema = MetaData()
users = Table('accounts', schema,
    Column('id', Integer, primary_key=True),
    Column('username', String(40), nullable=False, unique=True),
    Column('password_hash', String(200), nullable=False),
    Column('role', String(20), nullable=False))
cases = Table('business_cases', schema,
    Column('id', Integer, primary_key=True),
    Column('slug', String(64), nullable=False, unique=True),
    Column('title', String(120), nullable=False),
    Column('payload', JSON, nullable=False),
    Column('author', String(40), nullable=False),
    Column('created_at', String(32), nullable=False))
runs = Table('business_runs', schema,
    Column('id', Integer, primary_key=True),
    Column('case_id', ForeignKey('business_cases.id'), nullable=False, index=True),
    Column('status', String(20), nullable=False, index=True),
    Column('owner', String(40), nullable=False),
    Column('attempt_token', String(36)),
    Column('started_at', String(32)),
    Column('finished_at', String(32)),
    Column('created_at', String(32), nullable=False),
    Column('error', Text))
evidence = Table('business_evidence', schema,
    Column('id', Integer, primary_key=True),
    Column('run_id', ForeignKey('business_runs.id'), nullable=False, unique=True),
    Column('report', JSON, nullable=False),
    Column('digest', String(64), nullable=False),
    Column('reviewer', String(40)),
    Column('review_note', String(500)),
    Column('reviewed_at', String(32)))
# 外购釉方按版次封存销毁登记表。只记录定位信息与清理进度，绝不保存被封存的正文，
# 以免登记表自身成为库内的又一份正文副本。
seal_records = Table('archive_seal_records', schema,
    Column('id', Integer, primary_key=True),
    Column('formula_id', String(64), nullable=False),
    # 版次以提交序号标识，口径与配方台账一致，覆盖 0 到 2^53-1。
    Column('commit_seq', BigInteger, nullable=False),
    Column('status', String(20), nullable=False, index=True),
    Column('reason', String(500), nullable=False),
    Column('total_copies', Integer, nullable=False, server_default='0'),
    Column('cleared_copies', Integer, nullable=False, server_default='0'),
    Column('registered_by', String(40), nullable=False),
    Column('registered_at', String(32), nullable=False),
    Column('sealed_at', String(32)),
    Column('last_error', Text),
    UniqueConstraint('formula_id', 'commit_seq', name='uq_archive_seal_version'))
audit = Table('audit_events', schema,
    Column('id', Integer, primary_key=True),
    Column('actor', String(40), nullable=False),
    Column('action', String(32), nullable=False),
    Column('reference', String(50), nullable=False),
    Column('created_at', String(32), nullable=False))
