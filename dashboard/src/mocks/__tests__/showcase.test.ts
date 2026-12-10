import { expect, it } from "vitest";
import { mockHandlers } from "@/mocks/handlers";
import { mockActiveTasks } from "@/mocks/data/tasks";
import { mockIncrementalSessions } from "@/mocks/data/pluginData";
import { managedRecordMockHandlers } from "@/mocks/data/managedRecords";

it("首屏保留完整分析，渲染边界样例仍可搜索", () => {
  const first = mockHandlers["GET traces"]({ limit: 10 }).data.items;
  const standard = first.find((item) => item.trace_id === "trace-20260926-001");
  expect(first[0]).toBe(standard);
  expect(standard?.context_metrics?.cleaned_message_count).toBeGreaterThan(0);
  expect(standard?.token_usage?.total_tokens).toBeGreaterThan(0);
  expect(standard?.report_files?.length).toBeGreaterThan(0);
  expect(first.filter((item) => item.group_id.startsWith("typst-demo"))).toHaveLength(1);
  expect(mockHandlers["GET traces"]({ search: "Typst", limit: 100 }).data.total).toBeGreaterThan(
    10,
  );
});

it("每个运行任务入口都有阶段详情，未完成分析不伪造报告或最终用量", () => {
  for (const task of mockActiveTasks) {
    const trace = mockHandlers["GET traces/:traceId"]({ traceId: task.task_id }).data!;
    expect(trace.group_id).toBe(task.group_id);
    expect(trace.status).toBe("running");
    expect(trace.spans?.length).toBeGreaterThan(0);
    expect(
      trace.spans?.some(
        (span) => span.stage_name === task.current_stage && span.status === "running",
      ),
    ).toBe(true);
    expect(trace.spans?.every((span) => span.started_at <= Date.now() / 1000)).toBe(true);
    if ("report_files" in trace) expect(trace.report_files ?? []).toHaveLength(0);
    if (task.current_stage === "FETCH_MESSAGES" || task.current_stage === "LLM_ANALYSIS") {
      expect(trace).not.toHaveProperty("token_usage");
    }
  }
});

it("常用群聊最新批次包含话题、评价和金句，编辑与导出内容和详情一致", () => {
  expect(mockIncrementalSessions.size).toBeGreaterThanOrEqual(6);
  for (const [key, session] of mockIncrementalSessions) {
    const [platform_id, group_id] = JSON.parse(key) as [string, string];
    const first = mockHandlers["GET data/incremental/batches"]({ platform_id, group_id }).data!
      .batches[0];
    expect(first).toBeDefined();
    expect(first.topics?.length).toBeGreaterThanOrEqual(3);
    expect(first.golden_quotes?.length).toBeGreaterThan(0);
    expect(first.chat_quality_review).toMatchObject({ dimensions: expect.any(Array) });
    expect(first.token_usage?.total_tokens).toBe(
      (first.token_usage?.prompt_tokens ?? 0) + (first.token_usage?.completion_tokens ?? 0),
    );
    expect(first.group_id).toBe(session.group_id);
    const record = managedRecordMockHandlers["GET plugin-data/records/detail"]({
      kind: "batch",
      platform_id,
      group_id,
      batch_id: first.batch_id,
    });
    expect(record.data?.data).toEqual(first);
  }
});
