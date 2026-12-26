/**
 * Host half of the Job Radar bundle.
 *
 * Two jobs:
 * 1. The preset (see `cordis.patch.yml`) composes the persona and tool set.
 * 2. This module registers `/job`, so any session — with or without the
 *    preset — can start a run without creating a new session first.
 */
import { randomUUID } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

export const name = 'job-radar'
export const inject = ['commands', 'skills']

const SKILL_DIR = fileURLToPath(new URL('./skills/job-radar/', import.meta.url))
const SKILL_FILE = fileURLToPath(new URL('./skills/job-radar/SKILL.md', import.meta.url))

/**
 * Read the bundled skill from the package so installing the bundle is enough:
 * users no longer have to copy it into their user skills directory first.
 */
function readBundledSkill() {
  const raw = readFileSync(SKILL_FILE, 'utf8')
  const frontmatter = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/u.exec(raw)
  if (!frontmatter) throw new Error('job-radar: skills/job-radar/SKILL.md has no YAML frontmatter')

  const field = (key) => {
    const match = new RegExp(`^${key}:[ \\t]*(.+)$`, 'mu').exec(frontmatter[1])
    return match?.[1]?.trim()
  }
  const description = field('description')
  if (!description) throw new Error('job-radar: bundled skill has no description')

  const whenToUse = field('whenToUse')
  return {
    name: 'job-radar',
    description,
    ...(whenToUse ? { whenToUse } : {}),
    source: 'bundled',
    resourceBase: { kind: 'directory', path: SKILL_DIR },
    content: raw.slice(frontmatter[0].length).trim(),
  }
}

const WITH_INPUT = [
  '使用 job-radar 技能完成一次岗位检索与排序。',
  '',
  '用户需求：{{NEED}}',
  '',
  '按技能手册执行：先判断信息是否够用（城市、身份、岗位类型缺两项以上，用 ask_user_question 一次问清，最多 3 题）；' +
    '再检索、逐个打开公告原文核实、把结果写成 jobs.json、运行 scripts/rank_jobs.py；' +
    '最后按固定结构输出结论、岗位总表（含岗位名称/内容/要求/报名地址/报名方式/期限/适配度排名）、逐岗适配度分析、数据可信度和下一步。',
  '',
  '硬规则：只报今天仍未截止的岗位；没打开原文的字段一律写「待核实」，不要补全；没核实的岗位只进「未核实参考」，不进主榜。',
].join('\n')

const WITHOUT_INPUT = [
  '用户执行了 /job 命令，但没有写具体需求。',
  '',
  '先用 ask_user_question 一次问清三件事（每题给选项）：想在哪个城市、什么身份和学历专业、想报哪类岗位（事业单位编制 / 编外合同制 / 国企 / 企业）。',
  '拿到答案后，加载 job-radar 技能，按手册执行：检索 → 核实公告原文 → 写 jobs.json → 运行 scripts/rank_jobs.py → 输出岗位总表与逐岗适配度分析。',
  '',
  '硬规则：只报今天仍未截止的岗位；没打开原文的字段一律写「待核实」；没核实的岗位只进「未核实参考」，不进主榜。',
].join('\n')

/**
 * Register `/job [需求]` for every composed human-command adapter.
 * The handler steers a user message into the receiving agent, so the command
 * itself never becomes model history — only the instructions it submits do.
 *
 * @param {import('@deepseek-ai/cordis').Context} ctx
 */
export function apply(ctx) {
  const handler = ({ agent, rawInput }) => {
    const need = String(rawInput ?? '').trim()
    const prompt = need ? WITH_INPUT.replace('{{NEED}}', need) : WITHOUT_INPUT
    agent.steer({
      id: randomUUID(),
      role: 'user',
      content: [{ type: 'text', text: prompt }],
      source: { kind: 'user' },
    })
    return {
      kind: 'success',
      text: need
        ? '岗位雷达启动：检索 → 核实公告原文 → 适配度打分 → 岗位总表与逐岗分析。'
        : '岗位雷达启动：先问三个问题，再检索和打分。',
    }
  }

  ctx.effect(function* () {
    yield ctx.commands.register({
      name: 'job',
      description: '按工作需求检索当前可报岗位，按适配度排名并逐岗分析',
      input: { hint: '城市 身份 学历专业 岗位类型（也可只写一句话）' },
      handler,
    })
    yield ctx.skills.register(readBundledSkill())
  }, 'job-radar /job command and bundled skill')
}
