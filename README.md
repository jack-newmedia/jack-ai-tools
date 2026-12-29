# jack-ai-tools

新媒体运营日常用的小工具集，由 Jack 与 GPT 协作完成（Jack 统筹派活、验收复跑，GPT 写代码）。全部零依赖：Python 工具只用标准库，JS 逻辑是纯函数。样例数据均为脱敏构造，不含任何真实账号数据。

## 工具一览

| 目录 | 用途 | 测试 |
| --- | --- | --- |
| `01-ledger-check` | 公众号数据台账校验：四组合计核对、未获取(null)不填 0、异常报警，输出 Markdown 报告 | `python3 test_ledger_check.py`（11/11） |
| `02-topic-dedup` | 选题查重：新选题与已发清单做标题相似度（字符二元组 Jaccard + 编辑距离取高），高风险排最前 | `python3 test_topic_dedup.py`（11 项） |
| `03-quota-reminder` | 免费额度到期提醒：读额度清单算剩余天数与用量进度，按紧急程度排序输出报告 | `python3 test_quota_reminder.py`（10 项） |
| `04-panel-review` | API 调用登记校验：查超时未收尾、非法枚举、疑似重复登记、时间倒挂 | `python3 test_api_calls_check.py`（12/12） |
| `05-panel-logic` | 干活实况面板状态逻辑：状态灯判定、真零与读取失败区分、成功率口径、近 5 分钟结束数 | `node panel_logic.test.js`（27/27） |

每个子目录有自己的 README（04/05 见源码注释与样例报告），含用法与样例文件，照着跑即可。

## 快速开始

```bash
cd 01-ledger-check && python3 ledger_check.py sample_snapshot.json report.md
cd ../02-topic-dedup && python3 topic_dedup.py sample_published.md sample_topics.txt report.md
cd ../03-quota-reminder && python3 quota_reminder.py sample_quotas.json report.md
cd ../04-panel-review && python3 api_calls_check.py sample_api_calls.json check_report.md
cd ../05-panel-logic && node panel_logic.test.js
```

具体参数以各工具 `--help` 和子目录 README 为准。

## 许可

MIT，见 [LICENSE](LICENSE)。
