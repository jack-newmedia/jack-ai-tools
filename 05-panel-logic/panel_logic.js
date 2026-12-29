'use strict';

const MINUTE = 60_000;
const RUN_LIMIT = 30 * MINUTE;
const SNAPSHOT_LIMIT = MINUTE;
const RECENT_WINDOW = 5 * MINUTE;

// 限定在 JS 可表示的日期范围；不把 null、空串等隐式转成 0。
function isTimestamp(value) {
  return Number.isSafeInteger(value) && Math.abs(value) <= 8_640_000_000_000_000;
}

function requireTime(value, name) {
  if (!isTimestamp(value)) throw new TypeError(`${name} 必须是毫秒时间戳`);
}

function isFinished(status) {
  return status === 'success' || status === 'failed';
}

// 在途不按日切分。恰好 30 分钟仍在有效窗口内。
function runningKind(call, now) {
  if (call.status !== 'running') return null;
  const start = call.started_at;
  if (!isTimestamp(start) || start > now) return 'anomaly';
  return now - start > RUN_LIMIT ? 'timeout' : 'running';
}

// 单张卡片传该成员的全部记录。异常在途单列，不占用进行中或超时数量。
function judgeStatus(calls, now) {
  requireTime(now, 'now');
  let runningCount = 0;
  let timeoutCount = 0;
  let anomalyCount = 0;
  let lastCallAt = null;

  for (const call of calls) {
    const kind = runningKind(call, now);
    if (kind === 'running') runningCount++;
    if (kind === 'timeout') timeoutCount++;
    if (kind === 'anomaly') anomalyCount++;

    const start = call.started_at;
    if (isTimestamp(start) && start <= now && (lastCallAt === null || start > lastCallAt)) {
      lastCallAt = start;
    }
  }

  const counts = { runningCount, timeoutCount, anomalyCount, lastCallAt };
  if (runningCount) return { state: 'running', label: `进行中 ${runningCount}`, ...counts };
  if (timeoutCount) return { state: 'timeout', label: '超时待核对', ...counts };
  // 有时间异常的在途记录时，即使有历史完成记录也不能断言空闲。
  if (anomalyCount) return { state: 'unknown', label: '状态未知 · 登记时间异常', ...counts };
  if (calls.length) return { state: 'idle', label: '空闲', ...counts };
  return { state: 'never', label: '未登记', ...counts };
}

// 固定使用 UTC，避免依赖运行环境的本地时区。只格式化传入的快照时间。
function staleSnapshot(snapshotAt, now) {
  const time = isTimestamp(snapshotAt) && snapshotAt <= now
    ? new Date(snapshotAt).toISOString().slice(0, 19).replace('T', ' ') + ' UTC'
    : '时间不可用';
  return { state: 'stale', label: `状态未知 · 上次快照 ${time}` };
}

function judgeDataState({ fetchOk, hasData, snapshotAt, now, everLoaded }) {
  requireTime(now, 'now');
  if (!fetchOk && !everLoaded) return { state: 'error', label: '读取失败' };

  // 即便还在 60 秒内，刷新失败也要立即停灯。时间不可核实时同样保守处理。
  if (!fetchOk || !isTimestamp(snapshotAt) || snapshotAt > now || now - snapshotAt > SNAPSHOT_LIMIT) {
    return staleSnapshot(snapshotAt, now);
  }
  return hasData
    ? { state: 'ok', label: '读取正常' }
    : { state: 'empty', label: '今日登记 0' };
}

function successRate(calls, now, dayStart) {
  requireTime(now, 'now');
  requireTime(dayStart, 'dayStart');
  let success = 0;
  let finished = 0;
  for (const { status, started_at: start } of calls) {
    if (!isFinished(status) || !isTimestamp(start) || start < dayStart || start > now) continue;
    finished++;
    if (status === 'success') success++;
  }

  if (!finished) return { label: '—', success, finished, rate: null };
  // rate 为百分数。先算千分数并取整，展示时最多一位小数。
  const rate = Math.round(success * 1000 / finished) / 10;
  const label = `${rate}% · ${success}/${finished}` + (finished < 10 ? ' · 样本少' : '');
  return { label, success, finished, rate };
}

function recentFinished(calls, now) {
  requireTime(now, 'now');
  const counts = { success: 0, failed: 0 };
  for (const { status, finished_at: end } of calls) {
    if (!isFinished(status) || !isTimestamp(end)) continue;
    if (end > now - RECENT_WINDOW && end <= now) counts[status]++;
  }
  return counts;
}

function activeCount(allCalls, now) {
  requireTime(now, 'now');
  let total = 0;
  for (const call of allCalls) {
    if (runningKind(call, now) === 'running') total++;
  }
  return total;
}

module.exports = { judgeStatus, judgeDataState, successRate, recentFinished, activeCount };
