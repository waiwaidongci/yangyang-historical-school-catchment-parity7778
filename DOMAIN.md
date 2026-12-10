# 旧学区界册历史地址查对

杨树社区档案柜台接收关于旧学区归属的查阅请求。界册按学年规定街道号段，招生册则按单双号列出学校。两个册子抄传时可能缺门牌或多划一段号，柜台需要给出查询结果及出处，并把确实漏配或重叠的号段交给档案员。

`stage-catchment-register` 接收 `bounds` 界册行及 `assignment` 学校归属行。`find-historical-catchment` 输入 `scope`、`street`、`day` 和 `number`。`check-catchment-parity-coverage` 将众多日期开闭窗口和门牌端点拆成不重叠的格子，按单双号分车道，计算已声明地址内被唯一学校覆盖的情况。报告包含对应日期、号段、来源行号与可能瑕疵。

在新库运行 `python3 -m service demo`，也可用 `fixtures/poplar-school-boundary.json` 单独录入。示例中 Basin Street 14 号在 1967 至 1968 学年界册之内却漏配学校。补齐区间后，程序重算覆盖，查阅结果取得归属及更正出处。`show-registered-address-ranges` 支持按日期浏览拆分后的号段。

## 待核户数公报

`record-verification-ticket` 接收查阅单号 `ticket`、`scope`、`street`、`number`、`day` 和可选 `received`、`period`、`school`。同日同址只算一户：后到的单号记为 `duplicate`，附 `duplicate_of` 指向先登记的 `ticket` 和 `duplicate_household` 原因，不再增加待核户数。学校按当前发布代里该地址的唯一归属填写，查不到归属则记 `unassigned`。校验失败的申请也按单号留存，`read-verification-ticket` 凭单号回读 `state` 为 `rejected` 及 `reason`。

`publish-pending-bulletin` 按 `scope` 和 `period`（如 `2026-08`）发布一期公报：`total` 是本期的待核户数，`district_total` 是全区累计户数，均照登不加工。街道表与学校表分别计算，每期只统计本期新归户，绝不累计，因此把历期公报拼起来也无法还原某街某校的一两户数字。一至两户的格子记为 `suppressed` 不印数字；若单靠本期总数就能反推出被隐去的格子，则再隐去最小的一格。整张表都无法安全发布时该表记 `withheld`，另一张表与两个总数仍照常发布。

晚到申请按 `day` 所在月份归入原期。若该期已发布，登记动作会顺带补刊 `supplement`，返回新的 `bulletin`、`revision` 与 `published`。`supplement-pending-bulletin` 可显式补刊，须带 `expected_revision`。补刊 `kind` 为 `supplement`，`total` 只含上次公报之后新到的户数，并附 `reprinted` 原样重印此前各期。`read-pending-bulletin` 按 `scope`、`period` 与可选 `revision` 回读公报。

## 边界与退化

- 半开学年日期窗口不跨年重复覆盖。
- 门牌区间端点含义与日期不同，首末合法门牌均纳入。
- 单双号并行检查，两个不同奇偶性的范围不会误判重叠。
- 单值地址与声明单双号不符时隔离该行。
- 学校行落在界册之外时标为超出登记，不能作肯定查询结果。
- 多所学校占同一号段时保留来源并返回冲突。
- 同学校多份相同证据仍只计一种归属。
- 同一报告必须在更正发布后重新计算才可结案。
- 同日同址的重复单号不增加待核户数，回读给出重复原因与原始单号。
- 公报中一至两户的格子不印数字；必要时整张街道表或学校表记 `withheld`。
- 各期公报只列本期新归户，历期拼接不能还原被隐去的格子。
- 晚到申请留在原期，安全时自动补刊，不安全时不改写已印数字。
