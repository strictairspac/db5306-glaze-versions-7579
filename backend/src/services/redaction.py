"""外购釉方按版次封存销毁的正文红化。

封存登记后，库内可能保存正文的副本只有两处：
1. 业务案例 ``business_cases.payload`` 里录入的配方版本（``versions[].recipe``）；
2. 预检证据 ``business_evidence.report`` 里逐版本、逐读取行携带的釉料配方。

案例输入使用英文键（formula_id/commit_seq/recipe/sealed），证据报告使用中文键，
本模块对两套键名都做兼容。只依据「配方编号 + 提交序号」定位封存版，绝不把正文写入
封存登记表，避免登记表自身成为新的正文副本。红化幂等，清理中断后可安全续跑。
"""

# 案例输入（英文键）与证据报告（中文键）的字段对应。
ID_KEYS = ("formula_id", "配方编号")
# 版本行用 commit_seq/提交序号；读取行用命中提交序号标识所命中的版次。
SEQ_KEYS = ("commit_seq", "提交序号", "命中提交序号")
RECIPE_KEYS = ("recipe", "釉料配方")
VERSIONS_KEYS = ("versions",)
SECTIONS_KEYS = ("sections",)
ROWS_KEYS = ("rows",)
SEALED_MARK = "已封存"


def _pick(row: dict, keys: tuple[str, ...], default=None):
    for key in keys:
        if key in row:
            return row[key]
    return default


def _is_sealed_row(row: dict, sealed: set[tuple[str, int]]) -> bool:
    formula_id = _pick(row, ID_KEYS)
    commit_seq = _pick(row, SEQ_KEYS)
    if formula_id is None or commit_seq is None:
        return False
    try:
        return (formula_id, int(commit_seq)) in sealed
    except (TypeError, ValueError):
        return False


def _has_plaintext(row: dict) -> bool:
    recipe = _pick(row, RECIPE_KEYS)
    return isinstance(recipe, str) and bool(recipe.strip())


def _mark_sealed(row: dict) -> None:
    # 优先沿用该行已有的键名，保证案例仍用英文键、报告仍用中文键。
    if "sealed" in row or not any(k in row for k in ("封存状态",)):
        row["sealed"] = True
    if "封存状态" in row:
        row["封存状态"] = SEALED_MARK


def redact_case_payload(payload: dict, sealed: set[tuple[str, int]]) -> tuple[dict, int]:
    """红化案例输入中的封存版正文，返回（新 payload，本次红化的版本行数）。

    封存版仍保留在版本数组里（版次、操作、封存状态可见），仅把正文清空并打上封存标记，
    同文的其他版照常保留正文。
    """
    if not isinstance(payload, dict):
        return payload, 0
    versions = _pick(payload, VERSIONS_KEYS)
    if not isinstance(versions, list):
        return payload, 0
    changed = 0
    new_versions = []
    for row in versions:
        if isinstance(row, dict) and _is_sealed_row(row, sealed):
            new_row = dict(row)
            if _has_plaintext(new_row):
                changed += 1
            new_row["recipe"] = ""
            _mark_sealed(new_row)
            new_versions.append(new_row)
        else:
            new_versions.append(row)
    new_payload = dict(payload)
    new_payload["versions"] = new_versions
    return new_payload, changed


def _redact_report_row(row: dict, sealed: set[tuple[str, int]]) -> tuple[dict, bool]:
    if not (isinstance(row, dict) and _is_sealed_row(row, sealed)):
        return row, False
    new_row = dict(row)
    touched = _has_plaintext(new_row)
    # 报告行统一使用中文键。
    new_row["釉料配方"] = None
    if "封存状态" in new_row:
        new_row["封存状态"] = SEALED_MARK
    # 读取行的判定从「可见」改为「已封存」，避免清空正文后仍显示可见，
    # 与「该版只显示版次和封存状态」的口径保持一致。
    if "判定" in new_row:
        new_row["判定"] = SEALED_MARK
    return new_row, touched


def redact_report(report: dict, sealed: set[tuple[str, int]]) -> tuple[dict, int]:
    """红化预检证据报告中的封存版正文，返回（新报告，本次红化的数据行数）。

    覆盖「配方读取与回收后复核」的读取行和「逐版本留存依据」的版本行。报告结构、版次
    和封存状态保持不变；已签证据的校验码独立保留，仍可凭原码检索。
    """
    if not isinstance(report, dict):
        return report, 0
    sections = _pick(report, SECTIONS_KEYS)
    if not isinstance(sections, list):
        return report, 0
    changed = 0
    new_sections = []
    for section in sections:
        if not isinstance(section, dict) or not isinstance(_pick(section, ROWS_KEYS), list):
            new_sections.append(section)
            continue
        new_rows = []
        for row in section["rows"]:
            new_row, touched = _redact_report_row(row, sealed)
            changed += int(touched)
            new_rows.append(new_row)
        new_section = dict(section)
        new_section["rows"] = new_rows
        new_sections.append(new_section)
    new_report = dict(report)
    new_report["sections"] = new_sections
    return new_report, changed


def payload_contains_plaintext(payload: dict, sealed: set[tuple[str, int]]) -> bool:
    """全库校验用：案例输入里是否仍有封存版正文残留。"""
    if not isinstance(payload, dict):
        return False
    versions = _pick(payload, VERSIONS_KEYS)
    if not isinstance(versions, list):
        return False
    for row in versions:
        if isinstance(row, dict) and _is_sealed_row(row, sealed) and _has_plaintext(row):
            return True
    return False


def report_contains_plaintext(report: dict, sealed: set[tuple[str, int]]) -> bool:
    """全库校验用：证据报告里是否仍有封存版正文残留。"""
    if not isinstance(report, dict):
        return False
    sections = _pick(report, SECTIONS_KEYS)
    if not isinstance(sections, list):
        return False
    for section in sections:
        if not isinstance(section, dict) or not isinstance(_pick(section, ROWS_KEYS), list):
            continue
        for row in section["rows"]:
            if isinstance(row, dict) and _is_sealed_row(row, sealed) and _has_plaintext(row):
                return True
    return False
