# 混凝土试块养护台 · cc-conccure-lab

其他垂类 · 混凝土试块养护台（从零新建，禁同皮换骨）。

- 端口：**14200**
- 栈：sanic
- 导航壳：right / 主题 slate
- 主链：试块浇筑 → 拆模编号 → 标养入池 → 同条件养护 → 抗压破型 → 强度评定 → 龄期台账 → 报告签发
- 登录：`dispatcher` / `conccure`；`observer` / `conccure`
- 禁同骨：入窑/釉系/适航/测厚/溶样/扣留匣
- 15 切口：`题库/conccure_15切口规划_20261204.md`

```powershell
cd claude-workspace/scripts
python _smoke_lab_access.py --dir ..\cc-conccure-lab --keep-up
```

## 池位指派 · 占用主行 + 占用图边同事务双写

调度把试块指到池位，写口必须在同一事务（`BEGIN IMMEDIATE`）里写占用主行 `pool_slot` 与占用图边 `slot_edge`；
**图边空则占用不正式**，图边写入失败整笔回滚，禁止只插占用主行。同池位唯一约束 + 写锁串行化，并发双指派只准一条正式占用。

- 表：`pool_slot`（占用主行，`pool_slot UNIQUE`）、`slot_edge`（占用图边，正式边部分唯一索引）、
  `shadow_slot_ticket`（旁路影子票）、`slot_reject`（拒因账）。
- 甲路径 `POST /api/pools/assign`：正式双写；缺图边整笔回滚，拒因落 `slot_reject`，入池详情 `GET /api/pools/occupancy/{slot}` 可查。
- 乙路径 `POST /api/pools/shadow`：指派意图进旁路账册，影子票 + 影子图边两轨双写，正式主行/正式图边零改；
  `.../promote` 升正后同条件改读占用图集合，`.../sink` 把无图占用沉只读归档。
- 三处同拒无图占用：入池列表 `GET /api/pools/occupancy`、占用图附页 `GET /api/gate/occupancy`、
  同条件待办 `GET /api/fields/pending`；占用徽 `GET /api/gate/badge/{slot}` 图边未落不亮。
- 同条件写入带 `pool_slot` 时必须挂正式图边，否则 400（禁止 fields 把无图占用刷成可升正假绿）。
- 账实对账 `GET /api/gate/reconcile`：主行与正式图边跨表联查，列出单边差异。
- 测试：`pytest tests/test_cure_slot_alpha.py tests/test_cure_slot_beta.py tests/test_cure_slot_race.py`。

