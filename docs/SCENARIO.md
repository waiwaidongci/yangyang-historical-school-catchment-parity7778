# 历史校区界册的号段和单双号招生范围的操作演示

在工程根目录对新库运行 `python3 -m service --db state/demo.sqlite3 demo`。输出逐步列出结构化响应。使用 `python3 -m service actions` 获取其余操作，`check-catchment-parity-coverage` 是一个可单独调用的业务入口。按下表准备前置状态后，再执行该动作。

| 步骤 | 动作 | 核对字段或状态 |
| --- | --- | --- |
| 1 | `stage-catchment-register` | `accepted`、`rejected` |
| 2 | `source-rejections` | `rejected` |
| 3 | `publish-catchment-register` | `generation`、`applied` |
| 4 | `find-historical-catchment` | `outcome`、`scope`、`generation` |
| 5 | `check-catchment-parity-coverage` | `status`、`violations`、`generation` |
| 6 | `record-school-address-lookup` | `outcome` |
| 7 | `open-repair-case` | `created` |
| 8 | `resolve-repair-case` | HTTP 409 |
| 9 | `stage-catchment-register` | `accepted`、`rejected` |
| 10 | `publish-catchment-register` | `generation`、`applied` |
| 11 | `check-catchment-parity-coverage` | `status`、`violations`、`generation` |
| 12 | `find-historical-catchment` | `outcome`、`scope`、`generation` |
| 13 | `replay-reading-trace` | `changed`、`outcome` |
| 14 | `resolve-repair-case` | `status`、`report` |
| 15 | `review-reading-trace` | `review_sequence` |

## 待核户数公报演示

在已跑完上表、或另起一份 `stage-catchment-register` 之后，依次执行：

| 步骤 | 动作 | 核对字段或状态 |
| --- | --- | --- |
| A | `record-verification-ticket` | `state=registered`、`counted=true`、`household_number=1` |
| B | `record-verification-ticket`（同日同址新单号） | `state=duplicate`、`reason=duplicate_household`、`duplicate_of` |
| C | `read-verification-ticket` | `state`、`reason`、`period`、`street_publication` |
| D | `publish-pending-bulletin` | `total`、`district_total`、`street_table`、`school_table` |
| E | `record-verification-ticket`（`day` 属原期、`received` 晚到） | `late=true`、`supplement.published` |
| F | `supplement-pending-bulletin` | `revision`、`reprinted` 或 `no_new_households` |
| G | `read-pending-bulletin` | 最新一期或指定 `revision` |

步骤 B 的户数不增加；步骤 D 的 `total` 与 `district_total` 照登原始户数，街道表或学校表在只有一两户时以 `suppressed` 隐去数字，整表不能安全发布时为 `withheld`。步骤 E 的晚到单按 `day` 月份归原期，补刊的 `total` 只含上次公报之后新到的户数，`reprinted` 原样重印此前各期。
