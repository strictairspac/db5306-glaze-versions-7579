# 初始结构

`src/models/tables.py` 定义初始关系结构。API 启动时显式创建演示库的表；此版本只包含初始 schema。需要在已有部署升级表结构时，应单独引入版本化迁移。

## 封存销毁扩展（archive_seal_records）

新增 `archive_seal_records` 表，保存外购釉方按版次封存销毁的登记与清理进度：

- `formula_id` + `commit_seq` 唯一标识被封存的配方版次（`commit_seq` 用 BIGINT 覆盖到 2^53-1）。
- `status` 取值 `pending` / `clearing` / `sealed` / `failed`，枚举见 `src/constants/workflow.py` 的 `SealStatus`。
- `reason` 记录封存依据（到期说明）；`total_copies` / `cleared_copies` 是可续跑清理的副本计数。
- 该表只存定位信息与进度，不保存被封存的正文。

对已存在的部署，需要手动建表，例如：

```sql
CREATE TABLE archive_seal_records (
  id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  formula_id VARCHAR(64) NOT NULL,
  commit_seq BIGINT NOT NULL,
  status VARCHAR(20) NOT NULL,
  reason VARCHAR(500) NOT NULL,
  total_copies INT NOT NULL DEFAULT 0,
  cleared_copies INT NOT NULL DEFAULT 0,
  registered_by VARCHAR(40) NOT NULL,
  registered_at VARCHAR(32) NOT NULL,
  sealed_at VARCHAR(32) NULL,
  last_error TEXT NULL,
  CONSTRAINT uq_archive_seal_version UNIQUE (formula_id, commit_seq),
  INDEX ix_archive_seal_records_status (status)
) CHARACTER SET utf8mb4;
```
