from enum import StrEnum


class Role(StrEnum):
    OPERATOR = 'operator'
    REVIEWER = 'reviewer'
    VIEWER = 'viewer'


class Status(StrEnum):
    QUEUED = 'queued'
    RUNNING = 'running'
    COMPLETE = 'complete'
    FAILED = 'failed'


class SealStatus(StrEnum):
    PENDING = 'pending'          # 已登记，等待清理
    CLEARING = 'clearing'        # 正在逐副本清理（中断后仍可续跑）
    SEALED = 'sealed'            # 库内正文副本已全部清完
    FAILED = 'failed'            # 续跑校验持续失败，等待人工核对
