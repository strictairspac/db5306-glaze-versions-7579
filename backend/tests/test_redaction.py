"""红化纯函数：只清封存版正文，同文其他版与版次信息保留，且幂等。"""

from src.services import redaction

SEALED = {("GL-W05", 22)}


def case_payload():
    return {
        "head_seq": 90,
        "versions": [
            {"formula_id": "GL-W05", "commit_seq": 22, "operation": "写入",
             "recipe": "机密正文 22"},
            {"formula_id": "GL-W05", "commit_seq": 44, "operation": "写入",
             "recipe": "可读正文 44"},
            {"formula_id": "GL-OTHER", "commit_seq": 7, "operation": "写入",
             "recipe": "别的配方正文"},
        ],
    }


def test_redact_case_clears_only_sealed_version():
    payload, changed = redaction.redact_case_payload(case_payload(), SEALED)
    assert changed == 1
    versions = payload["versions"]
    assert versions[0]["recipe"] == ""
    assert versions[0]["sealed"] is True
    # 同文其他版照常可读。
    assert versions[1]["recipe"] == "可读正文 44"
    assert "sealed" not in versions[1]
    # 别的配方不受影响。
    assert versions[2]["recipe"] == "别的配方正文"


def test_redact_case_is_idempotent():
    once, changed_once = redaction.redact_case_payload(case_payload(), SEALED)
    twice, changed_twice = redaction.redact_case_payload(once, SEALED)
    assert changed_once == 1
    assert changed_twice == 0
    assert once == twice


def test_payload_plaintext_detection():
    payload = case_payload()
    assert redaction.payload_contains_plaintext(payload, SEALED) is True
    redacted, _ = redaction.redact_case_payload(payload, SEALED)
    assert redaction.payload_contains_plaintext(redacted, SEALED) is False


def test_redact_report_covers_read_and_version_rows():
    report = {
        "summary": "x",
        "sections": [
            {"title": "配方读取与回收后复核", "rows": [
                {"配方编号": "GL-W05", "提交序号": 22, "釉料配方": "机密正文 22",
                 "封存状态": "在档"},
                {"配方编号": "GL-W05", "提交序号": 44, "釉料配方": "可读正文 44"},
            ]},
            {"title": "逐版本留存依据", "rows": [
                {"配方编号": "GL-W05", "提交序号": 22, "釉料配方": "机密正文 22"},
            ]},
            {"title": "其他小节", "rows": [
                {"配方编号": "GL-W05", "提交序号": 44, "釉料配方": "可读正文 44"},
            ]},
        ],
    }
    new_report, changed = redaction.redact_report(report, SEALED)
    assert changed == 2
    read_rows = new_report["sections"][0]["rows"]
    assert read_rows[0]["釉料配方"] is None
    assert read_rows[0]["封存状态"] == "已封存"
    assert read_rows[1]["釉料配方"] == "可读正文 44"
    assert new_report["sections"][1]["rows"][0]["釉料配方"] is None
    assert redaction.report_contains_plaintext(new_report, SEALED) is False
    # 原报告不被原地修改。
    assert report["sections"][0]["rows"][0]["釉料配方"] == "机密正文 22"


def test_redact_report_idempotent():
    report = {"sections": [{"rows": [
        {"配方编号": "GL-W05", "提交序号": 22, "釉料配方": "机密正文 22"}]}]}
    once, n1 = redaction.redact_report(report, SEALED)
    twice, n2 = redaction.redact_report(once, SEALED)
    assert n1 == 1 and n2 == 0
    assert once == twice


def test_redact_report_read_rows_use_hit_sequence_key():
    # 读取行以「命中提交序号」标识版次，封存版正文也必须被清掉。
    report = {"sections": [
        {"title": "配方读取与回收后复核", "rows": [
            {"配方编号": "GL-W05", "读取水位": 22, "判定": "可见",
             "命中提交序号": 22, "封存状态": "在档", "釉料配方": "机密正文 22"},
            {"配方编号": "GL-W05", "读取水位": 50, "判定": "可见",
             "命中提交序号": 44, "封存状态": "在档", "釉料配方": "可读正文 44"},
        ]},
        {"title": "逐版本留存依据", "rows": [
            {"配方编号": "GL-W05", "提交序号": 22, "釉料配方": "机密正文 22"},
        ]},
    ]}
    new_report, changed = redaction.redact_report(report, SEALED)
    read_rows = new_report["sections"][0]["rows"]
    assert changed == 2
    assert read_rows[0]["釉料配方"] is None
    assert read_rows[0]["封存状态"] == "已封存"
    assert read_rows[0]["判定"] == "已封存"
    assert read_rows[1]["判定"] == "可见"
    assert read_rows[1]["釉料配方"] == "可读正文 44"
    assert redaction.report_contains_plaintext(new_report, SEALED) is False
