import {
  CheckpointsListResponse,
  IncrementalBatchesResponse,
  PluginDataOverview,
} from "@/entities/plugin-data/model/types";
import { demoDiscussions } from "./demoContent";

export const mockPluginDataOverview: PluginDataOverview = {
  avatars: { count: 82, size_bytes: 3120000 },
  custom_templates: { count: 3, size_bytes: 2518900 },
  config_files: { count: 6, size_bytes: 620000 },
  config_backups: { count: 3, size_bytes: 19794 },
  reports: { count: 18, size_bytes: 14420000 },
  temp_files: { count: 8, size_bytes: 2400000 },
};

const incrementalNow = Math.floor(Date.now() / 1000);

export const mockIncrementalBatches: IncrementalBatchesResponse = {
  total: 27,
  page: 1,
  page_size: 20,
  group_id: "123456789",
  cursor: {
    timestamp: incrementalNow - 86400,
    group_id: "123456789",
    last_analyzed_timestamp: incrementalNow - 86400,
    last_message_timestamp: incrementalNow - 3660,
    tracked_message_ids_count: 2450,
  },
  batches: Array.from({ length: 27 }, (_, index) => {
    const offsets = [43200, 21600, 3600];
    const timestamp = incrementalNow - (offsets[index] ?? 45000 + (index - 3) * 600);
    const discussion = structuredClone(demoDiscussions[index % demoDiscussions.length]);
    return {
      group_id: "123456789",
      batch_id:
        index < 3
          ? `batch-20260926-${String(index + 1).padStart(2, "0")}`
          : `demo-batch-${String(index - 2).padStart(2, "0")}`,
      timestamp,
      created_at_iso: new Date(timestamp * 1000).toISOString(),
      messages_count: [420, 650, 470][index] ?? 30 + index,
      characters_count: [6850, 11200, 8900][index] ?? 1500 + index * 60,
      ...discussion,
      topics_count: discussion.topics.length,
      golden_quotes_count: discussion.golden_quotes.length,
      last_message_timestamp: timestamp - 60,
      token_usage: {
        prompt_tokens: 2800 + index * 40,
        completion_tokens: 800 + index * 10,
        total_tokens: 3600 + index * 50,
      },
    };
  }),
};

export const mockCheckpoints: CheckpointsListResponse = {
  total: 4,
  items: [
    {
      checkpoint_id: "chk-20260926-001",
      group_id: "123456789",
      date_str: "2026-09-26",
      stage_name: "LLM_ANALYSIS",
      trace_id: "trace-20260926-001",
      data_size_bytes: 5230,
      created_at: Math.floor((Date.now() - 3600000) / 1000),
      has_data: true,
    },
    {
      checkpoint_id: "chk-20260926-002-dense",
      group_id: "8899001122",
      date_str: "2026-09-26",
      stage_name: "COMIC_DRAWING",
      trace_id: "trace-20260926-002-dense",
      data_size_bytes: 84000,
      created_at: Math.floor((Date.now() - 7167500) / 1000),
      has_data: true,
    },
    {
      checkpoint_id: "chk-20260926-004-timeout",
      group_id: "987654321",
      date_str: "2026-09-26",
      stage_name: "LLM_ANALYSIS",
      trace_id: "trace-20260926-004-timeout",
      data_size_bytes: 3820,
      created_at: Math.floor((Date.now() - 1798800) / 1000),
      has_data: true,
    },
    {
      checkpoint_id: "chk-20260924-008",
      group_id: "123456789",
      date_str: "2026-09-24",
      stage_name: "RENDER_REPORT",
      trace_id: "trace-20260924-008-resumed",
      data_size_bytes: 4100,
      created_at: Math.floor((Date.now() - 259200000) / 1000),
      has_data: true,
    },
  ],
};

for (const item of [...mockCheckpoints.items]) {
  for (const stage of [
    "FETCH_MESSAGES",
    "CLEAN_MESSAGES",
    "STATS_ANALYSIS",
    "LLM_ANALYSIS",
    "RENDER_REPORT",
    "COMIC_DRAWING",
  ]) {
    if (stage === item.stage_name) continue;
    if (item.trace_id?.includes("timeout") && ["RENDER_REPORT", "COMIC_DRAWING"].includes(stage))
      continue;
    mockCheckpoints.items.push({
      ...item,
      checkpoint_id: `${item.checkpoint_id}-${stage}`,
      stage_name: stage,
    });
  }
}
mockCheckpoints.items.push({
  checkpoint_id: "demo-daily-checkpoint",
  group_id: "123456789",
  date_str: "2026-09-23",
  stage_name: "LLM_ANALYSIS",
  trace_id: "",
  data_size_bytes: 0,
  created_at: Math.floor(Date.now() / 1000) - 86400,
});
mockCheckpoints.items.push({
  checkpoint_id: "demo-platform-same-group-checkpoint",
  group_id: "123456789",
  date_str: "2026-11-06",
  stage_name: "LLM_ANALYSIS",
  trace_id: "trace-platform-same-group-example",
  data_size_bytes: 128,
  created_at: Math.floor(Date.now() / 1000) - 86400,
  has_data: true,
});
mockCheckpoints.total = mockCheckpoints.items.length;

// 与正式仓储一致，批次和游标按平台实例、群号分别保存。
export const mockIncrementalSessions = new Map<string, IncrementalBatchesResponse>([
  [JSON.stringify(["aiocqhttp", mockIncrementalBatches.group_id]), mockIncrementalBatches],
]);
for (const [platform, groupId, discussionIndex] of [
  ["aiocqhttp", "8899001122", 1],
  ["aiocqhttp", "987654321", 0],
  ["telegram", "-1001987654321", 2],
  ["discord", "1082739182374", 0],
  ["qq_official", "9988776655", 0],
] as const) {
  const batches = mockIncrementalBatches.batches.slice(0, 3).map((batch, index) => {
    const discussion = structuredClone(
      demoDiscussions[(discussionIndex + index) % demoDiscussions.length],
    );
    return {
      ...structuredClone(batch),
      ...discussion,
      group_id: groupId,
      batch_id: `${platform}-${groupId}-${index + 1}`,
      topics_count: discussion.topics.length,
      golden_quotes_count: discussion.golden_quotes.length,
    };
  });
  mockIncrementalSessions.set(JSON.stringify([platform, groupId]), {
    ...structuredClone(mockIncrementalBatches),
    group_id: groupId,
    platform_id: platform,
    total: batches.length,
    batches,
    cursor: {
      ...mockIncrementalBatches.cursor,
      group_id: groupId,
      tracked_message_ids_count: 1540,
    },
  });
}
export function incrementalMockSession(groupId: string, platformId: string) {
  const key = JSON.stringify([platformId, groupId]);
  let session = mockIncrementalSessions.get(key);
  if (!session) {
    session = {
      group_id: groupId,
      platform_id: platformId,
      total: 0,
      page: 1,
      page_size: 20,
      batches: [],
      cursor: {
        group_id: groupId,
        timestamp: 0,
        last_analyzed_timestamp: 0,
        last_message_timestamp: 0,
        tracked_message_ids_count: 0,
      },
    };
    mockIncrementalSessions.set(key, session);
  }
  return session;
}
