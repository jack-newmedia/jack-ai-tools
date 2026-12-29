# 干活实况面板状态逻辑

给状态面板（"谁在干活 / 谁空闲 / 今天调用了几次 / 成功率多少"）用的 5 个纯函数，零依赖，Node.js 14 及以上或浏览器里都能跑（CommonJS 导出，浏览器里用打包工具引入即可）。

它解决的是面板最容易造假的几个判定：

- 一条 `running` 记录挂了 2 小时，面板还显示"进行中"（假忙）；
- 数据读取失败时显示"今日登记 0"（把故障伪装成真零）；
- 成功率把进行中的也算进分母，或者 0 条记录显示 0%；
- 快照刷新停了，状态灯还亮着旧状态。

所有函数只根据传入的数据算，不读系统时钟、不发请求；时间全部用**毫秒时间戳**（`Date.now()` 那种数字）传入，方便测试和复现。

## 先跑测试确认可用

在项目目录运行：

```sh
node panel_logic.test.js
```

全部通过时输出：

```text
PASS 27/27
```

## 怎么用

```js
const { judgeStatus, judgeDataState, successRate, recentFinished, activeCount } =
  require('./panel_logic.js');

const now = Date.now();

// 某个成员的全部调用记录（字段见下）
const calls = [
  { status: 'running', started_at: now - 60_000, finished_at: null },
  { status: 'success', started_at: now - 300_000, finished_at: now - 290_000 },
];

judgeStatus(calls, now);
// { state: 'running', label: '进行中 1', runningCount: 1,
//   timeoutCount: 0, anomalyCount: 0, lastCallAt: <最近一次开始时刻> }

successRate(calls, now, now - 86_400_000); // 第三个参数是"今天零点"的毫秒时间戳
// { label: '100% · 1/1 · 样本少', success: 1, finished: 1, rate: 100 }

recentFinished(calls, now);
// { success: 1, failed: 0 }  —— 近 5 分钟内结束的条数
```

## 输入格式

每条调用记录是一个对象，只看这三个字段（多余字段忽略）：

| 字段 | 含义 | 格式与约束 |
| --- | --- | --- |
| `status` | 状态 | 字符串：`running`（进行中）、`success`（成功）、`failed`（失败）；其他值不计入任何统计 |
| `started_at` | 开始时刻 | 毫秒时间戳（整数），如 `Date.now()` 的返回值；`null`、空串、字符串数字都不算有效时间 |
| `finished_at` | 结束时刻 | 毫秒时间戳；`running` 时填 `null` 或不填 |

注意和 `04-panel-review` 的区别：那个工具的 JSON 用带时区的 ISO 时间字符串；这个函数库用毫秒时间戳，因为面板前端拿到的通常就是数字。从接口拿到 ISO 字符串时，先 `Date.parse(str)` 转成毫秒再传入。

## 5 个函数

### `judgeStatus(calls, now)` —— 单个成员的状态灯

传入该成员的**全部**记录（不要只传今天的，跨天在途也要算）和当前毫秒时间戳。返回 `{ state, label, runningCount, timeoutCount, anomalyCount, lastCallAt }`，判定优先级：

| state | label 示例 | 什么时候 |
| --- | --- | --- |
| `running` | 进行中 2 | 有 `running` 且开始不超过 30 分钟（恰好 30 分钟仍算进行中） |
| `timeout` | 超时待核对 | 没有正常进行中，但有 `running` 超过 30 分钟没收尾 |
| `unknown` | 状态未知 · 登记时间异常 | 有 `running` 记录时间非法或晚于 `now`，不能断言空闲 |
| `idle` | 空闲 | 有历史记录、当前无在途；`lastCallAt` 是最近一次开始时刻，可显示"上次 14:32" |
| `never` | 未登记 | 一条记录都没有（和"空闲"分开显示，别让人以为它干过活） |

### `judgeDataState({ fetchOk, hasData, snapshotAt, now, everLoaded })` —— 数据本身可不可信

面板每次刷新后调用，决定要不要停掉状态灯、显示什么提示：

| state | label 示例 | 什么时候 |
| --- | --- | --- |
| `error` | 读取失败 | 从没成功加载过且这次也失败 |
| `stale` | 状态未知 · 上次快照 2026-01-01 07:00:00 UTC | 刷新失败、快照时间非法，或快照超过 60 秒没更新——此时应停灯，不要继续显示旧状态 |
| `ok` | 读取正常 | 刷新成功且有数据 |
| `empty` | 今日登记 0 | 刷新成功但确实一条都没有——这是**真零**，和读取失败严格区分 |

参数：`fetchOk` 这次请求成没成，`hasData` 有没有数据，`snapshotAt` 这份数据的生成时刻（毫秒），`now` 当前时刻，`everLoaded` 历史上成功加载过没有。

### `successRate(calls, now, dayStart)` —— 今日成功率

只统计 `dayStart`（今天零点毫秒时间戳）到 `now` 之间**已结束**（`success`/`failed`）的记录，进行中的不进分母。返回 `{ label, success, finished, rate }`：

- 一条已结束都没有：`label` 是 `—`，`rate` 是 `null`（不要显示 0%，那是造假）；
- 已结束 1–9 条：label 带"样本少"，如 `100% · 1/1 · 样本少`；
- 10 条及以上：如 `92.3% · 12/13`，保留分子分母，百分比最多一位小数。

### `recentFinished(calls, now)` —— 近 5 分钟结束数

返回 `{ success, failed }`，统计 `finished_at` 在最近 5 分钟内（不含恰好 5 分钟前那一刻，含 `now`）结束的条数。面板上显示"近 5 分钟完成 3"能证明系统是活的，不是挂着旧数据。

### `activeCount(allCalls, now)` —— 全局正在调用数

传入所有成员的记录合并数组，返回正常进行中（`running` 且不超过 30 分钟）的总条数；超时和时间异常的不算"正在调用"。

## 换成自己的数据

1. 你的接口返回什么格式都行，在前端把每条记录映射成 `{ status, started_at, finished_at }` 三个字段，时间转毫秒时间戳。
2. 状态灯渲染：`judgeStatus` 的 `state` 决定灯的颜色，`label` 直接显示；`idle` 时用 `lastCallAt` 拼"上次 HH:MM"。
3. 每次刷新先过 `judgeDataState`：返回 `stale`/`error` 时把灯置灰并显示 label，不要沿用上一次的状态。
4. 阈值想改（进行中上限 30 分钟、快照过期 60 秒、近 5 分钟窗口）：在 `panel_logic.js` 顶部改 `RUN_LIMIT`、`SNAPSHOT_LIMIT`、`RECENT_WINDOW` 三个常量，改完跑 `node panel_logic.test.js`，边界用例会告诉你有没有改坏。
