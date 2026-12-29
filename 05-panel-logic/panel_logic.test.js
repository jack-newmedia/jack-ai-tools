'use strict';

const assert = require('node:assert/strict');
const {
  judgeStatus, judgeDataState, successRate, recentFinished, activeCount,
} = require('./panel_logic');

// 用固定的 UTC 日界线构造样例；测试过程不读取系统时钟。
const DAY = Date.UTC(2026, 0, 2);
const NOW = DAY + 12 * 60 * 60_000;
const cases = [];
function test(name, check) {
  cases.push({ name, check });
}

function running(started_at) {
  return { status: 'running', started_at, finished_at: null };
}

function done(status, started_at = NOW - 1000, finished_at = NOW) {
  return { status, started_at, finished_at };
}

const snapshot = {
  fetchOk: true, hasData: true, snapshotAt: NOW, now: NOW, everLoaded: true,
};

const atLimit = running(NOW - 1_800_000);
const tooOld = running(NOW - 1_800_001);

test('正好30分钟仍进行中', () => {
  assert.deepEqual(judgeStatus([atLimit], NOW), {
    state: 'running', label: '进行中 1', runningCount: 1, timeoutCount: 0,
    anomalyCount: 0, lastCallAt: atLimit.started_at,
  });
  assert.equal(activeCount([atLimit], NOW), 1);
});

test('30分钟多1毫秒只算超时', () => {
  assert.deepEqual(judgeStatus([tooOld], NOW), {
    state: 'timeout', label: '超时待核对', runningCount: 0, timeoutCount: 1,
    anomalyCount: 0, lastCallAt: tooOld.started_at,
  });
  assert.equal(activeCount([tooOld], NOW), 0);
});

test('同卡各1条只亮1条，超时单列', () => {
  const calls = [tooOld, atLimit];
  const result = judgeStatus(calls, NOW);
  assert.equal(result.state, 'running');
  assert.equal(result.label, '进行中 1');
  assert.equal(result.runningCount, 1);
  assert.equal(result.timeoutCount, 1);
  assert.equal(activeCount(calls, NOW), 1);
});

test('刚开始与窗口下界同时有效', () => {
  const result = judgeStatus([running(NOW), atLimit], NOW);
  assert.equal(result.label, '进行中 2');
  assert.equal(result.lastCallAt, NOW);
});

test('从未登记', () => {
  assert.deepEqual(judgeStatus([], NOW), {
    state: 'never', label: '未登记', runningCount: 0, timeoutCount: 0,
    anomalyCount: 0, lastCallAt: null,
  });
});

test('空闲按最近开始时间，不按完成时间或数组顺序', () => {
  const calls = [done('failed', NOW - 20, NOW - 10), done('success', NOW - 100, NOW)];
  const card = judgeStatus(calls, NOW);
  assert.equal(card.state, 'idle');
  assert.equal(card.label, '空闲');
  assert.equal(card.lastCallAt, NOW - 20);
});

test('未来1毫秒不给活跃灯，也不盖掉上次有效时间', () => {
  const calls = [running(NOW + 1), done('success')];
  const card = judgeStatus(calls, NOW);
  assert.equal(card.state, 'unknown');
  assert.equal(card.anomalyCount, 1);
  assert.equal(card.lastCallAt, NOW - 1000);
  assert.equal(activeCount(calls, NOW), 0);
});

test('无效时间不被隐式转为有效开始时间或超时', () => {
  const calls = [NaN, null, undefined, String(NOW), Infinity, NOW - 0.5].map(running);
  const card = judgeStatus(calls, NOW);
  assert.equal(card.state, 'unknown');
  assert.equal(card.runningCount, 0);
  assert.equal(card.timeoutCount, 0);
  assert.equal(card.lastCallAt, null);
  assert.equal(card.anomalyCount, calls.length);
  assert.equal(activeCount(calls, NOW), 0);
});

test('有效、超时、异常各自计数', () => {
  const card = judgeStatus([atLimit, tooOld, running(null)], NOW);
  assert.equal(card.state, 'running');
  assert.deepEqual([card.runningCount, card.timeoutCount, card.anomalyCount], [1, 1, 1]);
});

test('首次读取失败绝不显示0', () => {
  const result = judgeDataState({ ...snapshot, fetchOk: false, hasData: false,
    everLoaded: false, snapshotAt: null });
  assert.equal(result.state, 'error');
  assert.match(result.label, /读取失败/);
  assert.doesNotMatch(result.label, /0/);
});

test('首次读取成功且有数据', () => {
  assert.equal(judgeDataState({ ...snapshot, everLoaded: false }).state, 'ok');
});

test('成功读到今日真零', () => {
  const result = judgeDataState({ ...snapshot, hasData: false });
  assert.equal(result.state, 'empty');
  assert.match(result.label, /今日登记 0/);
});

test('上次成功仅1秒，本次刷新失败仍停灯并显示上次时间', () => {
  const result = judgeDataState({ ...snapshot, fetchOk: false, snapshotAt: NOW - 1000 });
  assert.equal(result.state, 'stale');
  assert.match(result.label, /状态未知.*上次快照.*2026-01-02 11:59:59 UTC/);
});

test('时间无效或来自未来时不将快照视为实时', () => {
  for (const snapshotAt of [null, NaN, NOW + 1]) {
    const result = judgeDataState({ ...snapshot, snapshotAt });
    assert.equal(result.state, 'stale');
    assert.match(result.label, /时间不可用/);
  }
});

test('快照正好60秒不过期', () => {
  const atBoundary = { ...snapshot, snapshotAt: NOW - 60_000 };
  assert.equal(judgeDataState(atBoundary).state, 'ok');
  assert.equal(judgeDataState({ ...atBoundary, hasData: false }).state, 'empty');
});

test('快照60秒多1毫秒变为stale，过期空快照也不能报真零', () => {
  for (const hasData of [true, false]) {
    const result = judgeDataState({ ...snapshot, hasData, snapshotAt: NOW - 60_001 });
    assert.equal(result.state, 'stale');
    assert.match(result.label, /状态未知.*上次快照.*11:58:59 UTC/);
    assert.doesNotMatch(result.label, /今日登记 0/);
  }
});

test('1/1 必须保留分数并标样本少', () => {
  assert.deepEqual(successRate([done('success')], NOW, DAY), {
    label: '100% · 1/1 · 样本少', success: 1, finished: 1, rate: 100,
  });
});

test('零条已结束显示破折号，不显示百分比', () => {
  const empty = { label: '—', success: 0, finished: 0, rate: null };
  assert.deepEqual(successRate([], NOW, DAY), empty);
  assert.deepEqual(successRate([atLimit, tooOld], NOW, DAY), empty);
});

test('9条仍标样本少，百分比保留一位小数', () => {
  const calls = [...Array(8).fill(done('success')), done('failed')];
  assert.deepEqual(successRate(calls, NOW, DAY), {
    label: '88.9% · 8/9 · 样本少', success: 8, finished: 9, rate: 88.9,
  });
});

test('10条不再标样本少，保留9/10', () => {
  const calls = [...Array(9).fill(done('success')), done('failed')];
  assert.deepEqual(successRate(calls, NOW, DAY), {
    label: '90% · 9/10', success: 9, finished: 10, rate: 90,
  });
});

test('进行中与超时不进分母，真实的0%不同于无样本', () => {
  assert.deepEqual(successRate([atLimit, tooOld, done('failed')], NOW, DAY), {
    label: '0% · 0/1 · 样本少', success: 0, finished: 1, rate: 0,
  });
});

test('今日开始区间含日界和当前时刻，不含未来或无效开始时间', () => {
  const calls = [done('success', DAY), done('failed', NOW),
    done('failed', NOW + 1, NOW + 2), done('success', null), done('success', String(NOW))];
  assert.deepEqual(successRate(calls, NOW, DAY), {
    label: '50% · 1/2 · 样本少', success: 1, finished: 2, rate: 50,
  });
});

test('跨日：今日分母按开始，在途不切日，近期按完成', () => {
  const now = DAY + 60_000;
  const calls = [running(DAY - 1), done('failed', DAY - 1, DAY + 10),
    done('success', DAY, now)];
  assert.equal(successRate(calls, now, DAY).label, '100% · 1/1 · 样本少');
  assert.equal(activeCount(calls, now), 1);
  assert.deepEqual(recentFinished(calls, now), { success: 1, failed: 1 });
});

test('顶部等于各卡有效在途之和，排除超时和异常', () => {
  const groups = [[running(NOW), atLimit], [tooOld, running(NOW + 1)],
    [running(NOW - 1), done('failed')], []];
  const sum = groups.reduce((n, calls) => n + judgeStatus(calls, NOW).runningCount, 0);
  assert.equal(sum, 3);
  assert.equal(activeCount(groups.flat(), NOW), sum);
});

test('近5分钟：左端点排除，往后1毫秒计入', () => {
  const start = NOW - 400_000;
  const calls = [done('failed', start, NOW - 300_000), done('success', start, NOW - 299_999)];
  assert.deepEqual(recentFinished(calls, NOW), { success: 1, failed: 0 });
});

test('近5分钟：右端点计入，未来1毫秒排除', () => {
  const calls = [done('failed'), done('success', NOW, NOW + 1)];
  assert.deepEqual(recentFinished(calls, NOW), { success: 0, failed: 1 });
});

test('忽略未结束及无效完成时间，短任务两次刷新之间完成也可见', () => {
  const calls = [{ ...running(NOW - 2000), finished_at: NOW },
    done('success', NOW - 1000, null), done('failed', NOW - 1000, String(NOW)),
    done('success', NOW - 20_000, NOW - 15_000)];
  assert.deepEqual(recentFinished(calls, NOW), { success: 1, failed: 0 });
});

// 失败后继续执行其余用例，便于一次看到所有失败边界。
let passed = 0;
for (const { name, check } of cases) {
  try {
    check();
    passed++;
  } catch (error) {
    console.error(`FAIL ${name}`, error);
  }
}
console.log(`PASS ${passed}/${cases.length}`);
if (passed !== cases.length) process.exitCode = 1;
