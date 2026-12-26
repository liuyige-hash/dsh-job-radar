# 岗位雷达 · Job Radar

一个 DeepSeek Harness（DSH）智能体预设：你描述工作需求（城市、身份、专业、岗位类型），它检索**当前仍能报名**的岗位，逐个打开公告原文核实，按适配度排名，输出岗位总表与逐岗分析。

> Find jobs still open to applications, verify the original notices, and get a ranked fit report. Job Radar is an agent preset for DeepSeek Harness.

源代码仓库：<https://github.com/liuyige-hash/dsh-job-radar>

## 安装

需要 DSH `^0.3.0-rc.4`（在 `0.3.0-rc.4` 上验证）。

在 DSH 的 **Plugins** 页面安装 `dsh-job-radar`，或者用命令行（把 `web` 换成你启动的 profile）：

```sh
dsh plugin --profile web add dsh-job-radar
```

插件自带 `job-radar` 技能和打分脚本，**不需要手工复制技能文件**。安装后 Plugins 页面会出现两条记录：

- `job-radar`：Host 插件，注册 `/job` 命令和随包技能；
- `preset-job-radar`：新建会话时可选的「岗位雷达」预设。

如果它们显示为已安装但未启用，在 Plugins 页面打开对应开关，或重启 DSH。

## 使用

- **预设方式**：新建会话 → 在智能体/预设选择器里选「岗位雷达」→ 直接说需求。
- **命令方式**：在任意已有会话输入 `/job 你的需求`，不需要新建会话。例如：

  ```text
  /job 2026 届计算机硕士，想在杭州找事业单位或国企的技术岗，接受编外
  ```

  `/job` 不带需求也可以：它会先用 `ask_user_question` 问清城市、身份与学历专业、岗位类型，再开始。

它会先补齐缺失信息（最多问 3 个问题），再检索、核实、打分，最后给出：

1. 结论：最值得报的 2–3 个岗位；
2. 岗位总表：排名 / 岗位 / 单位 / 地点 / 内容 / 要求 / 适配度 / 结论 / 截止 / 剩余 / 报名地址 / 报名方式；
3. 逐岗适配度分析：匹配点、缺口、风险、分项得分、报名信息、建议动作；
4. 数据可信度：核实方式、待核实项、被排除的岗位；
5. 下一步：按截止时间排的动作清单。

## 工作方式

| 部件 | 作用 |
|---|---|
| `cordis.patch.yml` | 智能体预设：persona（身份、硬规则、适配度模型、输出结构）+ 工具清单（web、shell、skill、ask_user、todo、present） |
| `skills/job-radar/SKILL.md` | 检索来源与检索词、核实清单、打分锚点、`jobs.json` 格式、质量门、常见坑 |
| `skills/job-radar/scripts/rank_jobs.py` | 校验字段、算时间分、加权总分、硬性不符封顶 40、排序、生成 Markdown 报告 |
| `index.js` | 注册 `/job` 命令，并把随包技能注册进 DSH 的技能目录 |

分离的原因：persona 保证「即使技能没加载也能按规则干活」，技能承载会频繁调整的流程细节，脚本保证排名是算出来的、可复算，而不是模型的印象分。

## 适配度模型

| 维度 | 权重 | 说明 |
|---|---|---|
| 硬性门槛 hard | 30 | 学历、专业、年限、证书、年龄、政治面貌、户籍；pass/unknown/fail 三态 |
| 岗位内容 content | 25 | 日常工作与能力、意愿的重合度 |
| 技能匹配 skills | 20 | 具体技能、工具、项目经验 |
| 平台与发展 platform | 8 | 单位性质、编制与稳定性、成长路径 |
| 竞争与可得性 access | 5 | 招录人数、门槛、热度 |
| 地域与通勤 location | 5 | 城市、通勤、异地成本 |
| 时间可行性 timing | 7 | 由脚本按剩余天数自动算 |

总分 = Σ 权重 × 分数 ÷ 5，范围 0–100；硬性门槛 `fail` 时封顶 40。`access` 等没有公告数据支持的分项是估计，会标明依据与不确定项。

改权重要同时改两处：`skills/job-radar/scripts/rank_jobs.py` 的 `DIMENSIONS` 和 `cordis.patch.yml` 里 persona 的权重表，否则提示词和脚本会打架。

## 手工跑打分器

只需要 Python 3 标准库（DSH 的 `load_workspace_dependencies` 工具会提供可用的 Python）。

```powershell
python skills\job-radar\scripts\rank_jobs.py --input jobs.json --out 岗位清单.md
python skills\job-radar\scripts\rank_jobs.py --input jobs.json --json    # 结构化排名
python skills\job-radar\scripts\rank_jobs.py --input jobs.json --check   # 只校验
```

仓库里有一份合成样例，可以离线试跑：

```powershell
python skills\job-radar\scripts\rank_jobs.py --input skills\job-radar\examples\jobs.sample.json --today 2026-12-04 --check
```

## 数据与权限

- 会联网检索并打开公开招聘公告；请求会发给你配置的搜索、抓取服务及对应网站。
- 生成的 `jobs.json`、岗位清单写在当前工作区的目录里，由你决定是否保留或分享。
- 打分脚本只读输入 JSON 并写出报告，不访问网络。
- **不会**登录招聘系统、替你报名、投递简历或支付费用；最终资格以招考单位审核为准。

## 已知限制

- **前端渲染的站点读不到正文**：国聘、部分人才网和高校就业网的详情页正文靠 JS 渲染，`web_fetch` 只能拿到标题。这类来源只能标记「部分核实」或换 gov.cn 等静态页。
- **岗位数据不持久**：截止日期每天在变，报告只对生成当天有效；要定期跑，别缓存结果。
- **竞争度是估计**：除非公告给了报名人数，`access` 分是经验判断，报告里不要把它说成事实。
- **不代替官方资格审核**：户籍、年龄、专业目录归类这类判定以招考单位为准。
- **不保证信息完整**：检索结果受搜索引擎覆盖、网站可访问性和公告更新时间影响；报名前请以官方公告原文为准。

## 开发

```powershell
# 在本目录做链接安装（开发时）
dsh plugin --profile web add .

# 只验证脚本
python skills\job-radar\scripts\rank_jobs.py --input skills\job-radar\examples\jobs.sample.json --today 2026-12-04 --check
```

`index.js` 会在 Host 侧注册 `/job` 命令，并把 `skills/job-radar/SKILL.md` 作为一个随包（bundled）技能注册到 `ctx.skills`；技能的资源相对路径指向包内的 `skills/job-radar/`，因此安装 npm 包后脚本与示例也可用。

## License

[MIT](./LICENSE)
