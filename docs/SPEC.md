# 高校选修补退候补首屏的请求和发布契约

## find-electives 请求字段

| 字段 | 类型 | 样例 |
|---|---|---|
| `faculty` | 业务范围编码 | `applied-sciences` |
| `subject` | 稳定业务主体编码 | `preview-operator` |
| `text` | 查询原文，最多 1000 字符 | `design` |
| `at` | 含时区偏移的时间，仅值班回放使用 | `2030-06-05T14:00:00Z` |
| `request_id` | 当期幂等键，可选 | `desk-preview` |
| `limit` | 1 到 30 条 | `3` |

`facts` 接受下表字段，数字必须有限，时间统一转为 UTC。`!` 或 `-` 可在单独的检索词前表示排除。普通查询的业务时点由服务器确定。

| 业务字段 | 类型 | 示例 |
|---|---|---|
| `credits_left` | `number` | `4` |
| `earned` | `tokens` | `["VIS-101"]` |
| `busy_bands` | `tokens` | `["fri-p4"]` |
| `disciplines` | `tokens` | `["visual-research", "service-design"]` |
| `discipline_cap` | `number` | `1` |

## 状态与生效

`publication` 唯一标记一张变更单，`expected_cursor` 是发单时查询到的记录游标。`changes` 包含 `put` 和 `delete` 操作。`seminar` 是主记录类型，属性明细可查看 `sample_data/seminar-opening.json`。`alias` 指向主记录，`signal` 保存上游观测，`block` 保存独立运行禁用。一个变更单内同一记录只接受一次。非法普通录入按行隔离，破损停用命令使整张变更单回滚。

发布和代际切换串行提交。`generation` 表示被读到的目录，`cursor` 表示最近成功的目录写操作。切换旧代际时当前停用登记仍然生效。`valid_from` 包含起始时点，`valid_until` 到达即失效。读取方先锁定一个发布视图，再沿检索、资质判断、结果编排及回执写入传递版本。

## 结果

正常动作 `offer-elective-slate` 会返回 `add_drop_slate` 及入选来源。无法自动裁决时返回 `open-adviser-review`，`reasons` 按业务拒绝原因汇总。回执绑定主体、即时授权组和发布游标，重试相同幂等键可凭回执复现当期决策。`as_of` 为决策时点，`decision_window` 列明复核截止时点。授权变化、运行禁用生效或回执到期后，重新查询需要使用新的幂等键。

### 首屏排序与临期保底

入选资格先于排序：已截止（`add_drop_closed`）或无余位（`no_open_seats`）的课不进入候选，课表冲突、先修不达标、学分不足和运行停用同样剔除。排序在合格候选内分两条互不挤占的通道：

- **临期保底**：距截止不足 30 分钟的课中，截止最早者锁定首屏第一个交接位（`selection.deadline_reserved`），并计入同领域上限。
- **常规相关**：其余名额按相关性（BM25/领域融合分）由高到低补齐，直到补满 `limit`。
- 同领域入选数不得超过学生的 `discipline_cap`，同一上课时段（`meeting_band`）不重复。保底课与最相关的常规课因此同时保留在首屏，不会因先锁临期课而挤掉高相关课。
- 距截止不足 20 分钟的入选课列入 `selection.urgent_handover`，其交接指令为 `confirm-before-adviser-review`，须优先交接；边界按严格小于判定。

### 交接窗口与回执有效期

`decision_window.valid_by_choice` 给出每个候选各自的签收截止（取 20 分钟复核期、发布生效窗口和补选截止三者最早者）。某候选窗口过期后，仅该候选的签收被拒绝（`handover_outside_current_proof_window`）；回执仍可读取，原回执中的其他有效课程仍可查询并签收。`earliest_recheck_at` 仅作最早复核时点提示，不再使整张回执作废；授权变化或运行停用（safety epoch）仍会使回执整体失效。

值班签收可调用 `POST /seminar/receipts/{identity}/shortlist-section?scope=applied-sciences`，请求体为 `{"choice":"候选标识"}`。调用者须具备当期回执的主体和授权组。服务保存首次签收时间、回执版本及业务证据。
