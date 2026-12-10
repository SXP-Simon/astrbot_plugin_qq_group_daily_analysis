import type { IncrementalBatchItem } from "@/entities/plugin-data/model/types";

// 公开演示使用虚构参与者；列表、批次与存档共用内容，避免入口之间只有空壳。
export const demoDiscussions = [
  {
    topics: [
      {
        topic: "插件升级后的排查记录",
        detail:
          "小林整理了升级前后的配置差异，小夏用最小配置复现了超时。大家先检查服务商连通性，再缩小到图片渲染阶段，最终通过复用本地字体完成报告。",
        contributors: ["示例小林", "示例小夏"],
        contributor_ids: ["demo-lin", "demo-xia"],
      },
      {
        topic: "增量分析与消息去重",
        detail:
          "讨论跨批次的消息边界：保留游标与消息编号，重启后从已确认的位置继续读取。群友补充了乱序消息和重复回调的测试样例。",
        contributors: ["示例阿舟", "示例小林"],
        contributor_ids: ["demo-zhou", "demo-lin"],
      },
      {
        topic: "周末开源共学",
        detail:
          "约定周六下午一起读插件源码，每人挑一个可以复现的小问题，记录环境、操作步骤和结果，结束后分享修复过程。",
        contributors: ["示例小夏"],
        contributor_ids: ["demo-xia"],
      },
    ],
    chat_quality_review: {
      title: "从复现到解决的技术交流",
      subtitle: "经验分享有上下文，讨论能落到具体行动",
      summary:
        "开发问题占主要篇幅，提问者提供了环境和日志，回答者给出了可验证的步骤。少量闲聊调节了节奏，结论和待办都比较清楚。",
      dimensions: [
        { name: "信息价值", percentage: 86, comment: "包含复现步骤、配置差异与排查结论。" },
        { name: "交流参与", percentage: 78, comment: "多位群友参与补充，不是单向问答。" },
        { name: "讨论氛围", percentage: 92, comment: "意见不同的时候仍围绕问题交流。" },
      ],
    },
    golden_quotes: [
      {
        content: "先把问题复现出来，修复就有了方向。",
        sender: "示例小林",
        reason: "概括了这次排查最有效的方法。",
        user_id: "demo-lin",
      },
      {
        content: "游标记住的是进度，不是对消息顺序的承诺。",
        sender: "示例阿舟",
        reason: "提醒增量处理仍需考虑乱序与重复。",
        user_id: "demo-zhou",
      },
    ],
  },
  {
    topics: [
      {
        topic: "长文档检索的切分实验",
        detail:
          "比较按段落和固定长度切分的检索结果，发现表格标题和正文分离后会丢失上下文。下一轮实验保留章节标题，并记录每个样本的召回情况。",
        contributors: ["示例小夏", "示例阿舟"],
        contributor_ids: ["demo-xia", "demo-zhou"],
      },
      {
        topic: "模型响应与缓存成本",
        detail:
          "大家对比输入、输出和缓存命中的计费记录，约定同时记录延迟与质量，避免只看单次 Token 数。长提示词复用带来的收益会单独统计。",
        contributors: ["示例小林"],
        contributor_ids: ["demo-lin"],
      },
      {
        topic: "论文阅读分享",
        detail:
          "选择两篇与检索评估相关的公开论文。分享时先说明任务、数据和评价指标，再讨论哪些结论能用于当前项目。",
        contributors: ["示例阿舟"],
        contributor_ids: ["demo-zhou"],
      },
    ],
    chat_quality_review: {
      title: "有实验依据的模型讨论",
      subtitle: "用样本和指标支撑判断",
      summary:
        "群友主动区分实验观察与推测，给出了下一步验证方案。部分术语较密集，后续会补充入门说明。",
      dimensions: [
        { name: "信息价值", percentage: 90, comment: "提出了可重复的对比实验。" },
        { name: "交流参与", percentage: 72, comment: "以几位有实践经验的群友为主。" },
        { name: "讨论氛围", percentage: 88, comment: "认可不同方案各有适用范围。" },
      ],
    },
    golden_quotes: [
      {
        content: "先说清楚我们在测什么，再比较谁的分数高。",
        sender: "示例小夏",
        reason: "强调实验目标和指标必须一致。",
        user_id: "demo-xia",
      },
    ],
  },
  {
    topics: [
      {
        topic: "告警聚合与值班交接",
        detail:
          "把同一服务的重复告警按时间窗口聚合，交接记录同时保留首次异常、影响范围、恢复时间和待确认项。演练环境中的噪声告警单独标记。",
        contributors: ["示例阿舟", "示例小林"],
        contributor_ids: ["demo-zhou", "demo-lin"],
      },
      {
        topic: "发布回滚演练",
        detail:
          "发布前检查健康探针和配置兼容性，演练失败后回滚到上一版本。大家记录了数据库迁移与应用回滚的边界，避免把两者视为同一个操作。",
        contributors: ["示例小夏"],
        contributor_ids: ["demo-xia"],
      },
      {
        topic: "监控面板整理",
        detail:
          "将延迟、错误率和吞吐量放在一起观察，删除重复曲线；原始日志仍保留链接，便于从异常时间点追溯请求。",
        contributors: ["示例阿舟"],
        contributor_ids: ["demo-zhou"],
      },
    ],
    chat_quality_review: {
      title: "有结论的协作交接",
      subtitle: "故障记录与后续行动对应",
      summary:
        "讨论围绕演练与值班流程展开，结论带有负责人和验证方式。重复告警的原因仍需进一步确认。",
      dimensions: [
        { name: "信息价值", percentage: 88, comment: "影响范围与处理过程都可追溯。" },
        { name: "交流参与", percentage: 82, comment: "开发和运维视角都有覆盖。" },
        { name: "讨论氛围", percentage: 90, comment: "以复盘和改进为目的。" },
      ],
    },
    golden_quotes: [
      {
        content: "告警少了不代表问题少了，要看重要的告警有没有被看见。",
        sender: "示例阿舟",
        reason: "指出降噪需要结合漏报情况评估。",
        user_id: "demo-zhou",
      },
    ],
  },
] satisfies Pick<IncrementalBatchItem, "topics" | "chat_quality_review" | "golden_quotes">[];
