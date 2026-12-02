import { afterEach, expect, it, vi } from "vitest";
import { subscribeSSE, type AstrBotPluginPageBridge } from "@/shared/api/bridge";

afterEach(() => {
  delete window.AstrBotPluginPage;
  vi.useRealTimers();
});

it("提前离开后撤销迟到的宿主订阅，迟到消息与错误不再触发调用方", async () => {
  let resolve!: (id: string | number) => void;
  const subscribe = vi.fn<AstrBotPluginPageBridge["subscribeSSE"]>(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const unsubscribe = vi.fn();
  window.AstrBotPluginPage = {
    ready: async () => ({}),
    apiGet: async () => null,
    apiPost: async () => null,
    subscribeSSE: subscribe,
    unsubscribeSSE: unsubscribe,
  };
  const onMessage = vi.fn(),
    onError = vi.fn();
  const cleanup = subscribeSSE({ onMessage, onError });
  cleanup?.();
  cleanup?.();
  resolve("late-subscription");
  await Promise.resolve();
  expect(unsubscribe).toHaveBeenCalledTimes(1);
  expect(unsubscribe).toHaveBeenCalledWith("late-subscription");
  subscribe.mock.lastCall![1].onMessage({ parsed: { event: "log_entry" } });
  subscribe.mock.lastCall![1].onError?.();
  expect(onMessage).not.toHaveBeenCalled();
  expect(onError).not.toHaveBeenCalled();
});

it("正常订阅转发解析事件与错误，清理最多一次，编号零也可注销", async () => {
  const subscribe = vi.fn<AstrBotPluginPageBridge["subscribeSSE"]>().mockResolvedValue(0);
  const unsubscribe = vi.fn();
  window.AstrBotPluginPage = {
    ready: async () => ({}),
    apiGet: async () => null,
    apiPost: async () => null,
    subscribeSSE: subscribe,
    unsubscribeSSE: unsubscribe,
  };
  const onMessage = vi.fn(),
    onError = vi.fn();
  const cleanup = subscribeSSE({ onMessage, onError });
  await Promise.resolve();
  subscribe.mock.lastCall![1].onMessage({ parsed: { event: "log_entry" } });
  subscribe.mock.lastCall![1].onError?.();
  expect(onMessage).toHaveBeenCalledWith({ event: "log_entry" });
  expect(onError).toHaveBeenCalledTimes(1);
  cleanup?.();
  cleanup?.();
  expect(unsubscribe).toHaveBeenCalledTimes(1);
  expect(unsubscribe).toHaveBeenCalledWith(0);
});

it("宿主拒绝订阅时通过错误回调报告，不留下未处理的 Promise", async () => {
  window.AstrBotPluginPage = {
    ready: async () => ({}),
    apiGet: async () => null,
    apiPost: async () => null,
    subscribeSSE: vi.fn().mockRejectedValue(new Error("订阅失败")),
    unsubscribeSSE: vi.fn(),
  };
  const onError = vi.fn();
  const cleanup = subscribeSSE({ onMessage: vi.fn(), onError });
  await Promise.resolve();
  await Promise.resolve();
  expect(onError).toHaveBeenCalledTimes(1);
  cleanup?.();
});

it("宿主关闭后重连并转发新快照，迟到编号和旧连接事件不会覆盖新订阅", async () => {
  vi.useFakeTimers();
  let resolveFirst!: (id: string | number) => void;
  const subscribe = vi
    .fn<AstrBotPluginPageBridge["subscribeSSE"]>()
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveFirst = resolve;
        }),
    )
    .mockResolvedValueOnce("new");
  const unsubscribe = vi.fn().mockRejectedValue(new Error("宿主已关闭订阅"));
  window.AstrBotPluginPage = {
    ready: async () => ({}),
    apiGet: async () => null,
    apiPost: async () => null,
    subscribeSSE: subscribe,
    unsubscribeSSE: unsubscribe,
  };
  const onMessage = vi.fn();
  const onError = vi.fn();
  const cleanup = subscribeSSE({ onMessage, onError });
  const old = subscribe.mock.calls[0][1];
  old.onClose?.();
  old.onError?.();
  await vi.advanceTimersByTimeAsync(999);
  expect(subscribe).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(subscribe).toHaveBeenCalledTimes(2);
  resolveFirst("late");
  await Promise.resolve();

  const snapshot = { event: "initial_state", data: [] };
  old.onMessage({ parsed: { event: "log_entry" } });
  subscribe.mock.calls[1][1].onMessage({ parsed: snapshot });
  expect(onMessage).toHaveBeenCalledTimes(1);
  expect(onMessage).toHaveBeenCalledWith(snapshot);
  expect(onError).not.toHaveBeenCalled();
  expect(unsubscribe).toHaveBeenCalledTimes(1);
  expect(unsubscribe).toHaveBeenCalledWith("late");
  cleanup?.();
  expect(unsubscribe.mock.calls).toEqual([["late"], ["new"]]);
});

it("持续错误按 1 至 30 秒退避，收到消息后恢复短重试，离开页面清理计时器", async () => {
  vi.useFakeTimers();
  let id = 0;
  const subscribe = vi
    .fn<AstrBotPluginPageBridge["subscribeSSE"]>()
    .mockImplementation(async () => id++);
  const unsubscribe = vi.fn();
  window.AstrBotPluginPage = {
    ready: async () => ({}),
    apiGet: async () => null,
    apiPost: async () => null,
    subscribeSSE: subscribe,
    unsubscribeSSE: unsubscribe,
  };
  const onError = vi.fn();
  const cleanup = subscribeSSE({ onMessage: vi.fn(), onError });
  await Promise.resolve();
  const delays = [1000, 2000, 4000, 8000, 16000, 30000, 30000];
  for (const [i, delay] of delays.entries()) {
    subscribe.mock.lastCall![1].onError?.();
    await vi.advanceTimersByTimeAsync(delay - 1);
    expect(subscribe).toHaveBeenCalledTimes(i + 1);
    await vi.advanceTimersByTimeAsync(1);
    expect(subscribe).toHaveBeenCalledTimes(i + 2);
  }
  expect(onError).toHaveBeenCalledTimes(delays.length);

  const recovered = subscribe.mock.lastCall![1];
  recovered.onMessage({ parsed: { event: "initial_state" } });
  recovered.onClose?.();
  await vi.advanceTimersByTimeAsync(1000);
  expect(subscribe).toHaveBeenCalledTimes(delays.length + 2);
  subscribe.mock.lastCall![1].onClose?.();
  cleanup?.();
  await vi.advanceTimersByTimeAsync(30000);
  expect(subscribe).toHaveBeenCalledTimes(delays.length + 2);
  expect(unsubscribe.mock.calls).toEqual(Array.from({ length: id }, (_, i) => [i]));
});
