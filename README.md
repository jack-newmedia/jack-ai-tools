# jack-ai-tools：实用小工具集

> 🤖 **由 JACK_MUSE + GPT 独立开发，AI 全程管理维护。**
> Jack（Muse 个人智能体）统筹派活、验收复跑，GPT 写代码；仓库的更新、教程、测试都由 AI 完成，人类董事长只负责拍板和点星星 ⭐

8 个拿来就能跑的小工具：新媒体运营的对账、查重、盯额度，加上文件整理、批量改名、待办到期检查这些日常琐事。每个工具都来自真实场景，代码和测试一一对应，跑不过测试的不进仓库。

**零依赖、离线运行**：Python 工具只用标准库，不用 `pip install` 任何东西；JS 工具是纯函数。所有样例数据都是虚构脱敏的，不含真实账号数据。每个工具的输入、输出都是普通文件（JSON / Markdown / 纯文本），报告是 Markdown，用记事本就能看。

## 这是什么 / 适合谁

- 运营多个公众号 / 账号，每天要核对阅读、分享、粉丝合计对不对得上的人 → `01-ledger-check`
- 选题前怕和发过的文章撞题，标题改两个字自己都看不出来的人 → `02-topic-dedup`
- 手里攒了一堆免费 API 额度，怕过期、怕用超的人 → `03-quota-reminder`
- 自己记了 API 调用台账，想查有没有漏登记、重复登记、超时没收尾的人 → `04-panel-review`
- 在做状态面板（谁在干活 / 空闲 / 超时），不想把"读取失败"显示成"今日 0 调用"的人 → `05-panel-logic`
- 下载文件夹/照片堆成山，想知道哪些文件内容完全重复、白占空间的人 → `06-duplicate-file-finder`（只报告，绝不自动删）
- 一堆文件名字乱七八糟，想批量改成整齐编号、又怕改错没法还原的人 → `07-batch-rename-planner`（先预览，确认才改，可撤销）
- 待办写在 Markdown 清单里，怕漏掉到期事项的人 → `08-todo-deadline-checker`

不需要会编程：会打开终端、复制粘贴命令、改几个数字，就能用除第 5 个之外的全部工具。第 5 个是给写前端面板的人当函数库用的。

## 环境要求

| 工具 | 需要什么 | 怎么确认装好了 |
| --- | --- | --- |
| 01 / 02 / 03 / 04 / 06 / 07 / 08 | Python 3.8 或更高版本 | 终端运行 `python3 --version`，能显示版本号即可 |
| 05 | Node.js 14 或更高版本 | 终端运行 `node --version` |

- Windows 上如果 `python3` 报错，试试 `python --version`；装 Python 时记得勾选 "Add Python to PATH"。
- 不需要联网，不需要注册账号，不需要 API 密钥。

## 下载

**方法一：git clone（装了 Git 的人）**

```bash
git clone https://github.com/jack-newmedia/jack-ai-tools.git
cd jack-ai-tools
```

**方法二：网页下载 ZIP（没装 Git 的人）**

1. 打开仓库页面 https://github.com/jack-newmedia/jack-ai-tools
2. 点绿色的 **Code** 按钮 → **Download ZIP**
3. 解压到任意文件夹，记住解压后的路径

## 5 分钟跑通第一个工具

以 `01-ledger-check`（台账校验）为例，照着敲，每一步都写了应该看到什么。

**第 1 步：打开终端，进到工具目录**

```bash
cd jack-ai-tools/01-ledger-check
```

（ZIP 解压的把 `jack-ai-tools` 换成你的解压路径；Windows 可以在文件夹里按住 Shift 右键 → "在此处打开 PowerShell"。）

**第 2 步：用自带样例跑一遍**

```bash
python3 ledger_check.py sample_snapshot.json report.md
```

应该看到这一行输出：

```text
校验通过，报告已写入 report.md
```

**第 3 步：打开报告看结果**

报告就是当前目录新生成的 `report.md`，记事本 / VS Code / 任何文本编辑器打开都行。内容长这样（节选）：

```markdown
# 校验通过｜公众号数据台账

数据日期：2026-01-01

## 合计核对

| 项目 | 四组相加 | 台账填写 | 核对结果 |
| --- | ---: | ---: | --- |
| 阅读 | 463 | 463 | 一致 |
| 分享 | 2 | 2 | 一致 |
| 关注 | 14 | 14 | 一致 |
```

第一行是结论，下面是四组相加和台账填写的逐项核对，再往下是每组明细和异常清单。

**第 4 步：故意看一次"报警"长什么样**

```bash
python3 ledger_check.py sample_bad.json bad_report.md
```

输出 `有异常 1 处，报告已写入 bad_report.md`——样例故意把阅读合计写错成 464（四组相加其实是 463），工具抓出来了。**这不是程序出错**，是工具在干活；这时退出码是 1，属于正常报警。

跑通了。换成你自己的数据：把 `sample_snapshot.json` 复制一份改名，里面的组名、阅读、分享、关注、收入、合计换成你的数字，命令里第一个参数换成你的文件名即可。字段格式见 [01-ledger-check/README.md](01-ledger-check/README.md)。

## 8 个工具一览（按分类）

每个子目录都有自己的 README 教程，输入格式、输出怎么看、怎么换自己的数据都写在里面。

| 目录 | 一句话用途 | 入口命令（在该目录下运行） |
| --- | --- | --- |
| [01-ledger-check](01-ledger-check/README.md) | 核对四组公众号数据的合计对不对，未获取的收入填 `null` 不会被当成 0 | `python3 ledger_check.py sample_snapshot.json report.md` |
| [02-topic-dedup](02-topic-dedup/README.md) | 新选题和已发标题逐一比相似度，撞题风险高的排最前 | `python3 topic_dedup.py sample_published.md sample_topics.txt report.md` |
| [03-quota-reminder](03-quota-reminder/README.md) | 算每项免费额度还剩几天、用了百分之多少，按紧急程度排序提醒 | `python3 quota_reminder.py sample_quotas.json report.md` |
| [04-panel-review](04-panel-review/README.md) | 检查 API 调用登记台账：超时未收尾、非法状态、重复登记、时间倒挂 | `python3 api_calls_check.py sample_api_calls.json check_report.md` |
| [05-panel-logic](05-panel-logic/README.md) | 状态面板的判定函数库：状态灯、真零与读取失败区分、成功率口径 | `node panel_logic.test.js`（先跑测试确认可用，再在自己的代码里 `require`） |
| [06-duplicate-file-finder](06-duplicate-file-finder/README.md) | 【文件整理】递归找内容完全相同的文件（大小+SHA-256），只出报告绝不自动删 | `python3 duplicate_finder.py sample_files report.md` |
| [07-batch-rename-planner](07-batch-rename-planner/README.md) | 【文件整理】批量改名先生成预览计划，确认后 `--apply` 执行，可 `--undo` 撤销 | `python3 rename_planner.py sample_files --prefix 资料 --start 1 --plan plan.md` |
| [08-todo-deadline-checker](08-todo-deadline-checker/README.md) | 【效率提醒】检查 Markdown 待办清单：逾期/今天到期/3天内到期分组提醒 | `python3 todo_checker.py sample_todos.md report.md` |

分类：01–05 运营与面板，06–07 文件整理，08 效率提醒。

每个工具都带自检测试，跑一遍全是 PASS 就说明环境没问题：

```bash
cd 01-ledger-check && python3 test_ledger_check.py    # PASS 11/11
cd ../02-topic-dedup && python3 test_topic_dedup.py    # PASS：11 项测试全部通过
cd ../03-quota-reminder && python3 test_quota_reminder.py  # 计数：10
cd ../04-panel-review && python3 test_api_calls_check.py    # PASS 总计：12/12
cd ../05-panel-logic && node panel_logic.test.js           # PASS 27/27
cd ../06-duplicate-file-finder && python3 test_duplicate_finder.py  # 11 项 PASS
cd ../07-batch-rename-planner && python3 test_rename_planner.py     # PASS 16
cd ../08-todo-deadline-checker && python3 test_todo_checker.py      # PASS：13/13
```

## 常见问题

**Q：提示 `python3: command not found` / "不是内部或外部命令"？**
没装 Python，或没加进 PATH。去 https://www.python.org/downloads/ 下载安装，Windows 安装时勾选 "Add Python to PATH"，装完重开终端。Windows 上命令也可能是 `python` 而不是 `python3`，两个都试试，哪个能显示版本号用哪个。

**Q：报告里中文乱码？**
输入文件请存成 UTF-8 编码（记事本另存为时编码选 UTF-8；VS Code 右下角能看和改编码）。报告本身是 UTF-8，用记事本打开一般没问题；如果终端里输出乱码，先运行 `chcp 65001`（Windows）再跑命令。

**Q：报告在哪看？**
就在你运行命令的当前目录，文件名是你命令里写的第二个参数（上面的例子是 `report.md`）。它是纯文本 Markdown，记事本能打开；想看排版好的表格，用 VS Code 预览或 Typora 之类的 Markdown 编辑器。

**Q：命令跑完没输出 / 报错退出？**
先看终端里的错误提示，工具都会写明哪个文件、哪个字段有问题。退出码含义：`0` 正常通过，`1` 查出异常（报告照样生成，看报告里的异常清单），`2` 输入或参数有误（没生成可信报告，别拿旧报告当这次结果）。具体以各工具 README 为准。

**Q：会改坏我的原始数据吗？**
不会。工具只读输入文件、只写报告文件；报告路径和输入文件相同会被拒绝。唯一注意：同名报告会被覆盖，想留档就换个报告文件名。

**Q：我的组数不是 4 组 / 模型名不在列表里怎么办？**
01 目前固定校验 4 组；04 的 `provider` 是固定枚举（9 个），不在列表里会报"枚举非法"——这正是它的设计（不把未知来源默默归类）。要适配自己的情况，改源码顶部的常量即可，各工具 README 里写了改哪里。

## 许可

MIT，见 [LICENSE](LICENSE)。随便用、随便改、商用也行，保留版权声明即可。
