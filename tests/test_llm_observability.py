import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

from astrbot.api.provider import LLMResponse

from src.application.services.analysis_application_service import (
    AnalysisApplicationService,
)
from src.domain.value_objects import GroupStatistics, TokenUsage
from src.domain.value_objects.unified_message import (
    MessageContent,
    MessageContentType,
    UnifiedMessage,
)
from src.infrastructure.analysis.utils import llm_utils
from src.infrastructure.analysis.utils.llm_utils import call_provider_with_retry
from src.infrastructure.config.config_manager import ConfigManager
from src.domain.value_objects.task_event import TaskEvent
from src.shared.trace_context import TraceContext
from src.utils.resilience import GlobalRateLimiter


class DailyAnalysisConfig(ConfigManager):
    """使用真实报告配置默认值，跳过与测试无关的宿主迁移。"""

    def __init__(self):
        self.config = {}


def _reset_global_limiter():
    """重置全局限流器，避免测试之间共享信号量状态。"""
    GlobalRateLimiter._instance = None
    GlobalRateLimiter._semaphore = None
    GlobalRateLimiter._max_concurrency = None


def test_global_rate_limiter_keeps_configured_limit_when_slot_is_busy():
    """忙碌中的信号量不应因为可用槽位变化而被误判为需要重建。"""

    async def scenario():
        _reset_global_limiter()
        limiter = GlobalRateLimiter.get_instance(2)
        semaphore = limiter.semaphore
        await semaphore.acquire()
        try:
            assert limiter.available_slots == 1
            same_limiter = GlobalRateLimiter.get_instance(2)
            assert same_limiter.semaphore is semaphore
            assert same_limiter.max_concurrency == 2
            assert same_limiter.available_slots == 1
        finally:
            semaphore.release()
            _reset_global_limiter()

    asyncio.run(scenario())


def test_analysis_service_llm_slot_releases_after_success():
    """插件级 LLM 槽位应在分析代码块退出后释放。"""
    service = AnalysisApplicationService(
        config_manager=SimpleNamespace(get_llm_max_concurrent=lambda: 1),
        bot_manager=None,
        history_manager=None,
        report_generator=None,
        llm_analyzer=None,
        statistics_service=None,
        analysis_domain_service=None,
    )

    async def scenario():
        async with service._llm_slot("group-1", "test"):
            assert getattr(service.llm_semaphore, "_value", None) == 0
        assert getattr(service.llm_semaphore, "_value", None) == 1

    asyncio.run(scenario())


def test_llm_slot_exposes_stage_metadata_to_trace_context():
    """LLM 槽位应把阶段与群号写入 Trace 元数据，供 Provider 日志追溯。"""
    service = AnalysisApplicationService(
        config_manager=SimpleNamespace(get_llm_max_concurrent=lambda: 1),
        bot_manager=None,
        history_manager=None,
        report_generator=None,
        llm_analyzer=None,
        statistics_service=None,
        analysis_domain_service=None,
    )

    async def scenario():
        with TraceContext(trace_id="trace-for-llm-slot") as trace:
            async with service._llm_slot("group-1", "full_manual"):
                assert trace.metadata["llm_stage"] == "full_manual"
                assert trace.metadata["llm_group_id"] == "group-1"

            assert "llm_stage" not in trace.metadata
            assert "llm_group_id" not in trace.metadata

    asyncio.run(scenario())


def test_daily_analysis_stage_distinguishes_manual_and_scheduled():
    """普通全量分析观测应区分手动命令和定时调度来源。"""
    stages = []
    saved_checkpoints: list[dict[str, object]] = []

    class FakeCheckpointStore:
        def save_checkpoint(self, **kwargs: object) -> None:
            saved_checkpoints.append(kwargs)

    class FakeConfig(DailyAnalysisConfig):
        def get_llm_max_concurrent(self):
            return 1

        def get_analysis_days(self):
            return 1

        def get_max_messages(self):
            return 10

        def get_filter_bot_messages(self):
            return True

        def get_bot_self_ids(self):
            return []

        def get_min_messages_threshold(self):
            return 1

        def get_max_user_titles(self):
            return 3

        def get_topic_analysis_enabled(self):
            return True

        def get_user_title_analysis_enabled(self):
            return False

        def get_golden_quote_analysis_enabled(self):
            return False

        def get_chat_quality_analysis_enabled(self):
            return False

    class FakeAdapter:
        platform_id = "onebot-main"
        bot_self_ids = []

        def get_platform_name(self):
            return "onebot"

        async def is_group_muted(self, group_id):
            return False

        async def fetch_messages(self, **kwargs):
            return [
                UnifiedMessage(
                    message_id="1",
                    sender_id="user-1",
                    sender_name="用户甲",
                    group_id="group-1",
                    text_content="测试消息",
                    contents=(
                        MessageContent(
                            type=MessageContentType.TEXT,
                            text="测试消息",
                        ),
                    ),
                    timestamp=kwargs["since_ts"] + 1,
                    platform="onebot",
                )
            ]

    class FakeStatisticsService:
        def calculate_group_statistics(self, messages):
            return GroupStatistics(
                message_count=len(messages),
                total_characters=sum(len(message.text_content) for message in messages),
                participant_count=1,
                most_active_period="",
                golden_quotes=[],
                emoji_count=0,
            )

    class FakeDomainService:
        def analyze_user_activity(self, messages, bot_self_ids):
            return {}

        def get_top_users(self, user_activity, limit):
            return []

    class FakeAnalyzer:
        async def analyze_all_concurrent(self, *args, **kwargs):
            assert all(isinstance(message, UnifiedMessage) for message in args[0])
            return (
                [
                    SimpleNamespace(
                        topic="测试话题", contributors=[], detail="", contributor_ids=[]
                    )
                ],
                [],
                [],
                TokenUsage(),
                None,
            )

    class FakeHistoryManager:
        async def save_analysis(self, group_id, analysis_result, date_str=None, *, platform_id=""):
            return None

    service = AnalysisApplicationService(
        config_manager=FakeConfig(),
        bot_manager=SimpleNamespace(
            resolve_platform_id=lambda value: value or "onebot",
            get_adapter=lambda platform_id: FakeAdapter(),
            get_adapter_platform_id=lambda adapter: adapter.platform_id,
        ),
        history_manager=FakeHistoryManager(),
        report_generator=None,
        llm_analyzer=FakeAnalyzer(),
        statistics_service=FakeStatisticsService(),
        analysis_domain_service=FakeDomainService(),
        checkpoint_store=FakeCheckpointStore(),
    )

    @asynccontextmanager
    async def capture_llm_slot(group_id: str, stage: str):
        stages.append(stage)
        yield

    service._llm_slot = capture_llm_slot

    async def scenario():
        with TraceContext(trace_id="daily-pipeline-stages") as trace:
            manual_result = await service.execute_daily_analysis(
                "group-1", "onebot-main", manual=True
            )
            scheduled_result = await service.execute_daily_analysis(
                "group-1", "onebot-main", manual=False
            )
            assert manual_result["success"] is True
            assert scheduled_result["success"] is True
            assert stages == ["full_manual", "full_scheduled"]
            expected_stages = [
                "FETCH_MESSAGES",
                "CLEAN_MESSAGES",
                "STATS_ANALYSIS",
                "LLM_ANALYSIS",
                "SAVE_SUMMARY",
            ]
            assert [span["stage_name"] for span in trace._spans] == (
                expected_stages * 2
            )

        assert [item["stage_name"] for item in saved_checkpoints] == [
            "CLEAN_MESSAGES",
            "LLM_ANALYSIS",
            "CLEAN_MESSAGES",
            "LLM_ANALYSIS",
        ]

    asyncio.run(scenario())


def test_call_provider_with_retry_releases_global_slot_on_provider_error():
    """Provider 调用失败时也必须释放全局限流槽位。"""

    class FakeConfig:
        def get_llm_retries(self):
            return 1

        def get_llm_backoff(self):
            return 0

        def get_enable_streaming_llm_call(self):
            return False

        def get_llm_provider_id(self):
            return ""

    class FakeContext:
        def get_provider_by_id(self, provider_id):
            return object()

        async def llm_generate(self, **kwargs):
            raise RuntimeError("provider timeout")

    async def scenario():
        _reset_global_limiter()
        llm_utils._circuit_breakers.clear()
        GlobalRateLimiter.get_instance(1)

        result = await call_provider_with_retry(
            context=FakeContext(),
            config_manager=FakeConfig(),
            prompt="hello",
            provider_id="provider-a",
        )

        limiter = GlobalRateLimiter.get_instance()
        assert result is None
        assert limiter.available_slots == 1
        _reset_global_limiter()
        llm_utils._circuit_breakers.clear()

    asyncio.run(scenario())


def test_call_provider_with_retry_logs_stage_area_and_slow_block_point(caplog, capsys):
    """慢 Provider 调用应持续输出阶段、业务区域和具体阻塞点。"""

    class FakeConfig:
        def get_llm_retries(self):
            return 1

        def get_llm_backoff(self):
            return 0

        def get_enable_streaming_llm_call(self):
            return False

        def get_llm_provider_id(self):
            return ""

    class FakeContext:
        def get_provider_by_id(self, provider_id):
            return object()

        async def llm_generate(self, **kwargs):
            await asyncio.sleep(0.02)
            return LLMResponse(completion_text="ok")

    async def scenario():
        _reset_global_limiter()
        llm_utils._circuit_breakers.clear()
        original_warn_seconds = llm_utils._LLM_REQUEST_WARN_SECONDS
        llm_utils._LLM_REQUEST_WARN_SECONDS = 0.005
        try:
            GlobalRateLimiter.get_instance(1)
            with TraceContext(trace_id="trace-for-provider") as trace:
                trace.metadata["llm_stage"] = "full_manual"
                trace.metadata["llm_group_id"] = "group-1"
                result = await call_provider_with_retry(
                    context=FakeContext(),
                    config_manager=FakeConfig(),
                    prompt="hello",
                    provider_id="provider-a",
                    observation_label="话题",
                )
                assert result is not None
        finally:
            llm_utils._LLM_REQUEST_WARN_SECONDS = original_warn_seconds
            _reset_global_limiter()
            llm_utils._circuit_breakers.clear()

    asyncio.run(scenario())
    out, err = capsys.readouterr()
    messages = f"{caplog.text} {out} {err}"
    assert "group=group-1" in messages
    assert "stage=full_manual" in messages
    assert "area=话题" in messages
    assert "provider=provider-a" in messages
    assert "LLM 阻塞诊断" in messages
    assert "block_point=context.llm_generate" in messages


def test_daily_analysis_aborts_when_all_enabled_llm_tasks_fail():
    """当开启了 LLM 分析且所有子任务均失败时，任务必须立即中断并返回失败。"""

    class FakeConfig(DailyAnalysisConfig):
        def get_llm_max_concurrent(self):
            return 1

        def get_analysis_days(self):
            return 1

        def get_max_messages(self):
            return 10

        def get_filter_bot_messages(self):
            return True

        def get_bot_self_ids(self):
            return []

        def get_min_messages_threshold(self):
            return 1

        def get_max_user_titles(self):
            return 3

        def get_topic_analysis_enabled(self):
            return True

        def get_user_title_analysis_enabled(self):
            return True

        def get_golden_quote_analysis_enabled(self):
            return False

        def get_chat_quality_analysis_enabled(self):
            return False

    class FakeAdapter:
        platform_id = "onebot-main"
        bot_self_ids = []

        def get_platform_name(self):
            return "onebot"

        async def is_group_muted(self, group_id):
            return False

        async def fetch_messages(self, **kwargs):
            return [
                UnifiedMessage(
                    message_id="1",
                    sender_id="user-1",
                    sender_name="用户甲",
                    group_id="group-1",
                    text_content="测试消息",
                    contents=(
                        MessageContent(
                            type=MessageContentType.TEXT,
                            text="测试消息",
                        ),
                    ),
                    timestamp=kwargs["since_ts"] + 1,
                    platform="onebot",
                )
            ]

    class FakeStatisticsService:
        def calculate_group_statistics(self, messages):
            return GroupStatistics(
                message_count=len(messages),
                total_characters=sum(len(message.text_content) for message in messages),
                participant_count=1,
                most_active_period="",
                golden_quotes=[],
                emoji_count=0,
            )

    class FakeDomainService:
        def analyze_user_activity(self, messages, bot_self_ids):
            return {}

        def get_top_users(self, user_activity, limit):
            return []

    class FakeAnalyzer:
        async def analyze_all_concurrent(self, *args, **kwargs):
            # 所有子任务均返回空（失败）
            return [], [], [], TokenUsage(), None

    class FakeHistoryManager:
        async def save_analysis(self, group_id, analysis_result, date_str=None, *, platform_id=""):
            return None

    service = AnalysisApplicationService(
        config_manager=FakeConfig(),
        bot_manager=SimpleNamespace(
            resolve_platform_id=lambda value: value or "onebot",
            get_adapter=lambda platform_id: FakeAdapter(),
            get_adapter_platform_id=lambda adapter: adapter.platform_id,
        ),
        history_manager=FakeHistoryManager(),
        report_generator=None,
        llm_analyzer=FakeAnalyzer(),
        statistics_service=FakeStatisticsService(),
        analysis_domain_service=FakeDomainService(),
    )

    async def scenario():
        with TraceContext(trace_id="test-abort-trace") as trace:
            result = await service.execute_daily_analysis(
                "group-1", "onebot-main", manual=True
            )
            assert result["success"] is False
            assert result["reason"] == "llm_analysis_failed"
            # 验证 span 状态
            llm_span = next(
                s for s in trace._spans if s["stage_name"] == "LLM_ANALYSIS"
            )
            assert llm_span["status"] == "failed"

    asyncio.run(scenario())


def test_daily_analysis_warns_when_partial_llm_tasks_fail():
    """当开启了多个 LLM 任务且部分成功时，任务应继续执行并标记为 warning。"""

    class FakeConfig(DailyAnalysisConfig):
        def get_llm_max_concurrent(self):
            return 1

        def get_analysis_days(self):
            return 1

        def get_max_messages(self):
            return 10

        def get_filter_bot_messages(self):
            return True

        def get_bot_self_ids(self):
            return []

        def get_min_messages_threshold(self):
            return 1

        def get_max_user_titles(self):
            return 3

        def get_topic_analysis_enabled(self):
            return True

        def get_user_title_analysis_enabled(self):
            return True

        def get_golden_quote_analysis_enabled(self):
            return False

        def get_chat_quality_analysis_enabled(self):
            return False

    class FakeAdapter:
        platform_id = "onebot-main"
        bot_self_ids = []

        def get_platform_name(self):
            return "onebot"

        async def is_group_muted(self, group_id):
            return False

        async def fetch_messages(self, **kwargs):
            return [
                UnifiedMessage(
                    message_id="1",
                    sender_id="user-1",
                    sender_name="用户甲",
                    group_id="group-1",
                    text_content="测试消息",
                    contents=(
                        MessageContent(
                            type=MessageContentType.TEXT,
                            text="测试消息",
                        ),
                    ),
                    timestamp=kwargs["since_ts"] + 1,
                    platform="onebot",
                )
            ]

    class FakeStatisticsService:
        def calculate_group_statistics(self, messages):
            return GroupStatistics(
                message_count=len(messages),
                total_characters=sum(len(message.text_content) for message in messages),
                participant_count=1,
                most_active_period="",
                golden_quotes=[],
                emoji_count=0,
            )

    class FakeDomainService:
        def analyze_user_activity(self, messages, bot_self_ids):
            return {}

        def get_top_users(self, user_activity, limit):
            return []

    class FakeAnalyzer:
        async def analyze_all_concurrent(self, *args, **kwargs):
            # 话题成功，画像失败
            return (
                [
                    SimpleNamespace(
                        topic="测试话题", contributors=[], detail="", contributor_ids=[]
                    )
                ],
                [],
                [],
                TokenUsage(),
                None,
            )

    class FakeHistoryManager:
        async def save_analysis(self, group_id, analysis_result, date_str=None, *, platform_id=""):
            return None

    service = AnalysisApplicationService(
        config_manager=FakeConfig(),
        bot_manager=SimpleNamespace(
            resolve_platform_id=lambda value: value or "onebot",
            get_adapter=lambda platform_id: FakeAdapter(),
            get_adapter_platform_id=lambda adapter: adapter.platform_id,
        ),
        history_manager=FakeHistoryManager(),
        report_generator=None,
        llm_analyzer=FakeAnalyzer(),
        statistics_service=FakeStatisticsService(),
        analysis_domain_service=FakeDomainService(),
    )

    async def scenario():
        with TraceContext(trace_id="test-warn-trace") as trace:
            result = await service.execute_daily_analysis(
                "group-1", "onebot-main", manual=True
            )
            assert result["success"] is True
            assert trace.metadata.get("has_warnings") is True
            llm_span = next(
                s for s in trace._spans if s["stage_name"] == "LLM_ANALYSIS"
            )
            assert llm_span["status"] == "warning"
            trace.finish(event=TaskEvent.SUCCEED)
            assert trace.status == "warning"

    asyncio.run(scenario())


def test_daily_analysis_succeeds_when_all_llm_disabled():
    """当 4 个 LLM 分析全部未开启时，算正常运行，整体判定为 succeeded。"""

    class FakeConfig(DailyAnalysisConfig):
        def get_llm_max_concurrent(self):
            return 1

        def get_analysis_days(self):
            return 1

        def get_max_messages(self):
            return 10

        def get_filter_bot_messages(self):
            return True

        def get_bot_self_ids(self):
            return []

        def get_min_messages_threshold(self):
            return 1

        def get_max_user_titles(self):
            return 3

        def get_topic_analysis_enabled(self):
            return False

        def get_user_title_analysis_enabled(self):
            return False

        def get_golden_quote_analysis_enabled(self):
            return False

        def get_chat_quality_analysis_enabled(self):
            return False

    class FakeAdapter:
        platform_id = "onebot-main"
        bot_self_ids = []

        def get_platform_name(self):
            return "onebot"

        async def is_group_muted(self, group_id):
            return False

        async def fetch_messages(self, **kwargs):
            return [
                UnifiedMessage(
                    message_id="1",
                    sender_id="user-1",
                    sender_name="用户甲",
                    group_id="group-1",
                    text_content="测试消息",
                    contents=(
                        MessageContent(
                            type=MessageContentType.TEXT,
                            text="测试消息",
                        ),
                    ),
                    timestamp=kwargs["since_ts"] + 1,
                    platform="onebot",
                )
            ]

    class FakeStatisticsService:
        def calculate_group_statistics(self, messages):
            return GroupStatistics(
                message_count=len(messages),
                total_characters=sum(len(message.text_content) for message in messages),
                participant_count=1,
                most_active_period="",
                golden_quotes=[],
                emoji_count=0,
            )

    class FakeDomainService:
        def analyze_user_activity(self, messages, bot_self_ids):
            return {}

        def get_top_users(self, user_activity, limit):
            return []

    class FakeAnalyzer:
        async def analyze_all_concurrent(self, *args, **kwargs):
            return [], [], [], TokenUsage(), None

    class FakeHistoryManager:
        async def save_analysis(self, group_id, analysis_result, date_str=None, *, platform_id=""):
            return None

    service = AnalysisApplicationService(
        config_manager=FakeConfig(),
        bot_manager=SimpleNamespace(
            resolve_platform_id=lambda value: value or "onebot",
            get_adapter=lambda platform_id: FakeAdapter(),
            get_adapter_platform_id=lambda adapter: adapter.platform_id,
        ),
        history_manager=FakeHistoryManager(),
        report_generator=None,
        llm_analyzer=FakeAnalyzer(),
        statistics_service=FakeStatisticsService(),
        analysis_domain_service=FakeDomainService(),
    )

    async def scenario():
        with TraceContext(trace_id="test-no-llm-trace") as trace:
            result = await service.execute_daily_analysis(
                "group-1", "onebot-main", manual=True
            )
            assert result["success"] is True
            trace.finish(event=TaskEvent.SUCCEED)
            assert trace.status == "succeeded"

    asyncio.run(scenario())


def test_schema_retry_prompt_and_completion_updated_in_trace(monkeypatch):
    """测试当大模型第一次返回空/格式错误时，通过格式纠错重试后，Trace 中的产物与纠错次数正确更新。"""
    from src.infrastructure.analysis.analyzers.topic_analyzer import TopicAnalyzer

    class MockConfig:
        def get_max_topics(self):
            return 5

        def get_llm_max_retries(self):
            return 1

        def get_llm_retry_delay(self):
            return 0.0

        def get_topic_prompt(self):
            return "请分析话题"

        def get_topic_analysis_prompt(self):
            return "请分析话题 ${max_topics} ${messages_text}"

        def get_prompt_override(self, key):
            return None

        def get_persona_id(self, key):
            return None

        def get_topic_provider_id(self):
            return "test_provider"

        def get_llm_provider_id(self):
            return "test_provider"

        def get_bot_self_ids(self):
            return []

        def get_custom_nicknames(self):
            return {}

        def get_sender_preference(self):
            return "nickname"

        def get_anonymous_noise_filtering(self):
            return False

        def get_anonymous_fallback_card_prefix(self):
            return []

        def get_anonymous_fallback_nickname_prefix(self):
            return []

        def get_enable_user_card(self):
            return True

        def get_anonymous_fallback_user_id_prefix(self):
            return []

    class MockContext:
        pass

    analyzer = TopicAnalyzer(context=MockContext(), config_manager=MockConfig())

    r1 = LLMResponse(role="assistant", completion_text="[]")
    r1.raw_completion = {
        "usage": {"total_tokens": 100, "prompt_tokens": 80, "completion_tokens": 20}
    }
    r2 = LLMResponse(
        role="assistant",
        completion_text='[{"topic": "高考交流", "contributors": ["123"], "detail": "讨论高考志愿"}]',
    )
    r2.raw_completion = {
        "usage": {"total_tokens": 150, "prompt_tokens": 90, "completion_tokens": 60}
    }
    responses = [r1, r2]
    call_idx = 0

    async def fake_call(*args, **kwargs):
        nonlocal call_idx
        res = responses[min(call_idx, len(responses) - 1)]
        call_idx += 1
        return res

    monkeypatch.setattr(
        "src.infrastructure.analysis.analyzers.base_analyzer.call_provider_with_retry",
        fake_call,
    )
    monkeypatch.setattr(
        analyzer, "_build_system_prompt", lambda *a, **k: asyncio.sleep(0, result=None)
    )

    async def scenario():
        with TraceContext(trace_id="test-retry-trace") as trace:
            messages = [
                {
                    "sender": "Alice", "user_id": "123", "time": "10:00",
                    "content": "高考完打算去哪",
                }
            ]
            data_objects, usage = await analyzer.analyze(messages)
            assert len(data_objects) == 1
            assert data_objects[0].topic == "高考交流"

            # 验证 Trace 中主模块槽位被更新为最终纠错后的产物
            prompts = trace.metadata.get("llm_prompts", {})
            assert "话题" in prompts
            assert "话题#schema_retry_1" not in prompts  # 不应产生污染子模块
            assert prompts["话题"]["retry_count"] == 1
            assert "高考交流" in prompts["话题"]["completion"]

    asyncio.run(scenario())


def test_diagnose_llm_task_block_scenarios():
    """测试不同协程栈特征下的 LLM 阻塞点智能诊断。"""
    from src.infrastructure.analysis.utils.llm_utils import diagnose_llm_task_block

    # 1. 任务为空时的兜底处理
    d_none = diagnose_llm_task_block(None, 60.0)
    assert not d_none.is_known
    assert d_none.state == "UNKNOWN"

    # 2. 无关普通协程（单纯 sleep，无 LLM/重试栈）应回退到 UNKNOWN 而非误判
    async def arbitrary_sleep_task():
        await asyncio.sleep(10)

    async def run_arbitrary_test():
        task = asyncio.create_task(arbitrary_sleep_task())
        await asyncio.sleep(0.001)
        diag = diagnose_llm_task_block(task, 45.0)
        assert not diag.is_known
        assert diag.state == "UNKNOWN"
        assert "45s" in diag.guidance_hint
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run_arbitrary_test())

    # 3. 包含 llm_generate / text_chat 栈的生成中等待 (WAITING_UPSTREAM_RESPONSE)
    async def mock_llm_generate():
        await asyncio.sleep(10)

    async def run_generating_test():
        task = asyncio.create_task(mock_llm_generate())
        await asyncio.sleep(0.001)
        diag = diagnose_llm_task_block(task, 120.0)
        assert diag.is_known
        assert diag.state == "WAITING_UPSTREAM_RESPONSE"
        assert "正在等待大模型服务端生成返回数据" in diag.status_title
        assert "120s" in diag.guidance_hint
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run_generating_test())

    # 4. 包含 request_retry / asyncretrying 的重试退避 (SDK_RETRY_BACKOFF)
    async def mock_request_retry_backoff():
        await asyncio.sleep(10)

    async def run_retry_test():
        task = asyncio.create_task(mock_request_retry_backoff())
        await asyncio.sleep(0.001)
        diag = diagnose_llm_task_block(task, 30.0)
        assert diag.is_known
        assert diag.state == "SDK_RETRY_BACKOFF"
        assert "正在执行自动重试等待" in diag.status_title
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run_retry_test())

    # 5. 包含 do_handshake 的网络连接建立 (CONNECTING_NETWORK)
    async def mock_do_handshake():
        # 无 aread / response body
        await asyncio.Future()

    async def run_connecting_test():
        task = asyncio.create_task(mock_do_handshake())
        await asyncio.sleep(0.001)
        diag = diagnose_llm_task_block(task, 15.0)
        assert diag.is_known
        assert diag.state == "CONNECTING_NETWORK"
        assert "正在尝试与大模型 API 服务端建立网络连接" in diag.status_title
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run_connecting_test())


def test_plugin_log_buffer_strips_duplicate_trace_id_in_message():
    """验证日志内存缓冲自动剔除 message 中的重复 trace_id 前缀。"""
    from src.infrastructure.logging.plugin_log_buffer import PluginLogBuffer

    buf = PluginLogBuffer()
    entry = buf.record_log(
        level="WARN",
        msg="[test-trace-123] [群分析插件] [LLM 阻塞诊断] 正在等待上游响应",
        trace_id="test-trace-123",
    )
    assert entry.trace_id == "test-trace-123"
    assert entry.message == "[群分析插件] [LLM 阻塞诊断] 正在等待上游响应"
    assert not entry.message.startswith("[test-trace-123]")


def test_diagnose_llm_task_block_timeout_aborted():
    """测试硬超时主动截断时的结构化诊断与排查提示。"""
    from src.infrastructure.analysis.utils.llm_utils import diagnose_llm_task_block

    # 1. 任务为空时的硬超时诊断
    d_none = diagnose_llm_task_block(None, 300.0, is_timeout_aborted=True)
    assert d_none.state == "HARD_TIMEOUT_ABORTED"
    assert "硬超时上限" in d_none.status_title

    # 2. 生成中被硬超时截断 (包含 499 和 llm_hard_timeout 引导)
    async def mock_llm_generate():
        await asyncio.sleep(10)

    async def run_gen_abort():
        task = asyncio.create_task(mock_llm_generate())
        await asyncio.sleep(0.001)
        diag = diagnose_llm_task_block(task, 300.0, is_timeout_aborted=True)
        assert diag.state == "HARD_TIMEOUT_ABORTED"
        assert "499" in diag.guidance_hint
        assert "llm_hard_timeout" in diag.guidance_hint
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run_gen_abort())

    # 3. 建连中被硬超时截断 (包含网络代理排查引导)
    async def mock_connect():
        await asyncio.Future()

    async def run_conn_abort():
        task = asyncio.create_task(mock_connect())
        await asyncio.sleep(0.001)
        diag = diagnose_llm_task_block(task, 60.0, is_timeout_aborted=True)
        assert diag.state == "HARD_TIMEOUT_ABORTED"
        assert "反代" in diag.guidance_hint or "上限" in diag.guidance_hint
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run_conn_abort())


def test_call_provider_with_retry_hard_timeout_triggers_fallback_and_records_trace():
    """测试单次请求超过硬超时上限时主动掐断并触发重试与惰性降级。"""
    _reset_global_limiter()

    class FakeProvider:
        def __init__(self, provider_id: str, timeout: int = 0):
            self.provider_id = provider_id
            self.provider_config = {"timeout": timeout, "model": "mock-model"}

    class MockContext:
        def __init__(self):
            self.p1 = FakeProvider("kimi-code", timeout=0)
            self.p2 = FakeProvider("backup-llm", timeout=0)
            self.called_providers = []

        def get_provider_by_id(self, provider_id: str):
            if provider_id == "kimi-code":
                return self.p1
            if provider_id == "backup-llm":
                return self.p2
            return None

        async def get_current_chat_provider_id(self, umo: str | None = None):
            return "backup-llm"

        async def llm_generate(self, **kwargs):
            pid = kwargs.get("chat_provider_id")
            self.called_providers.append(pid)
            if pid == "kimi-code":
                # 模拟 Kimi 持续挂起 10 秒
                await asyncio.sleep(10)
                return LLMResponse(role="assistant", completion_text="kimi response")
            # 备用模型快速返回
            return LLMResponse(role="assistant", completion_text="backup response")

    class MockConfig:
        def get_llm_retries(self):
            return 1

        def get_llm_backoff(self):
            return 0

        def get_llm_hard_timeout(self):
            # 设置极短硬超时 0.05 秒
            return 0.05

        def get_enable_streaming_llm_call(self):
            return False

        def get_golden_quote_provider_id(self):
            return "kimi-code"

        def get_llm_provider_id(self):
            return "backup-llm"

    async def scenario():
        ctx = MockContext()
        cfg = MockConfig()
        with TraceContext(trace_id="test-hard-timeout-trace") as trace:
            resp = await call_provider_with_retry(
                context=ctx,
                config_manager=cfg,
                prompt="测试金句分析",
                provider_id_key="golden_quote_provider_id",
                observation_label="金句",
            )
            assert resp is not None
            assert resp.completion_text == "backup response"
            # 验证 kimi-code 达到硬超时后触发了 backup-llm 降级
            assert ctx.called_providers == ["kimi-code", "backup-llm"]
            # 验证 Trace 中记录了失败的 attempt
            attempts = trace.metadata.get("llm_attempts", [])
            assert len(attempts) == 2
            assert attempts[0]["provider_id"] == "kimi-code"
            assert attempts[0]["status"] == "failed"
            assert "硬超时上限" in attempts[0]["error"]
            assert attempts[1]["provider_id"] == "backup-llm"
            assert attempts[1]["status"] == "success"

    asyncio.run(scenario())


def test_call_provider_resolves_timeout_from_provider_config():
    """测试当插件未配置 llm_hard_timeout (为 0) 时，自动继承 Provider 实例中的 timeout 配置。"""
    _reset_global_limiter()

    class FakeProvider:
        def __init__(self, provider_id: str, timeout: float = 0.05):
            self.provider_id = provider_id
            self.provider_config = {"timeout": timeout, "model": "mock-model"}

    class MockContext:
        def __init__(self):
            self.p1 = FakeProvider("kimi-code", timeout=0.05)
            self.p2 = FakeProvider("backup-llm", timeout=0.05)
            self.called_providers = []

        def get_provider_by_id(self, provider_id: str):
            if provider_id == "kimi-code":
                return self.p1
            if provider_id == "backup-llm":
                return self.p2
            return None

        async def get_current_chat_provider_id(self, umo: str | None = None):
            return "backup-llm"

        async def llm_generate(self, **kwargs):
            pid = kwargs.get("chat_provider_id")
            self.called_providers.append(pid)
            if pid == "kimi-code":
                await asyncio.sleep(10)
                return LLMResponse(role="assistant", completion_text="kimi response")
            return LLMResponse(role="assistant", completion_text="backup response")

    class MockConfig:
        def get_llm_retries(self):
            return 1

        def get_llm_backoff(self):
            return 0

        def get_llm_hard_timeout(self):
            return 0  # 自动继承 Provider 配置

        def get_enable_streaming_llm_call(self):
            return False

        def get_golden_quote_provider_id(self):
            return "kimi-code"

        def get_llm_provider_id(self):
            return "backup-llm"

    async def scenario():
        ctx = MockContext()
        cfg = MockConfig()
        with TraceContext(trace_id="test-prov-timeout-trace") as trace:
            resp = await call_provider_with_retry(
                context=ctx,
                config_manager=cfg,
                prompt="测试金句分析",
                provider_id_key="golden_quote_provider_id",
                observation_label="金句",
            )
            assert resp is not None
            assert resp.completion_text == "backup response"
            assert ctx.called_providers == ["kimi-code", "backup-llm"]

    asyncio.run(scenario())


def test_is_content_risk_error_patterns():
    """验证 _is_content_risk_error 对主流模型风控报错的模式识别准确性。"""
    from src.infrastructure.analysis.utils.llm_utils import _is_content_risk_error

    # DeepSeek 400 Content Exists Risk
    err_deepseek = RuntimeError(
        "Error code: 400 - {'error': {'message': 'Content Exists Risk (request_id: 3f16-9-fbf)', 'type': 'invalid_request_error'}}"
    )
    assert _is_content_risk_error(err_deepseek) is True

    # OpenAI / Azure content_filter
    err_openai = RuntimeError(
        "Error code: 400 - The response was filtered due to the prompt triggering Azure OpenAI's content management policy."
    )
    assert _is_content_risk_error(err_openai) is True

    err_cf_code = RuntimeError(
        "{'code': 'content_filter', 'message': 'sensitive_words_detected'}"
    )
    assert _is_content_risk_error(err_cf_code) is True

    # 通义千问 / DashScope
    err_qwen = RuntimeError(
        "DataInspectionFailed: Input data may contain inappropriate content."
    )
    assert _is_content_risk_error(err_qwen) is True

    # 智谱 / 百度千帆 (含文本或纯数字代码)
    err_glm = RuntimeError("1301: 系统检测到输入内容存在安全风险")
    assert _is_content_risk_error(err_glm) is True

    err_glm_code_only = RuntimeError("API error code: 1302")
    assert _is_content_risk_error(err_glm_code_only) is True

    err_baidu_code = RuntimeError("{'error_code': 336003, 'error_msg': 'custom error'}")
    assert _is_content_risk_error(err_baidu_code) is True

    # 常规错误不应误判
    err_timeout = TimeoutError("Request timed out after 30s")
    assert _is_content_risk_error(err_timeout) is False

    err_500 = RuntimeError("500 Internal Server Error")
    assert _is_content_risk_error(err_500) is False

    err_random_number = RuntimeError("User ID 1301456 is not found")
    assert _is_content_risk_error(err_random_number) is False


def test_content_risk_fast_fails_without_retrying_same_provider_and_protects_circuit_breaker():
    """验证当模型抛出风控异常时，不记录熔断器失败，且立即短路跳过当前 Provider 的后续同质重试。"""
    from src.infrastructure.analysis.utils.llm_utils import get_provider_circuit_breaker

    class FakeProvider:
        def __init__(self, pid: str):
            self.id = pid
            self.provider_config = {"model": "deepseek-chat"}

    class MockContext:
        def __init__(self):
            self.call_count = 0
            self.p1 = FakeProvider("deepseek-primary")

        def get_provider_by_id(self, provider_id: str):
            if provider_id == "deepseek-primary":
                return self.p1
            return None

        async def get_current_chat_provider_id(self, umo: str | None = None):
            return "deepseek-primary"

        async def llm_generate(self, **kwargs):
            self.call_count += 1
            raise RuntimeError(
                "Error code: 400 - {'error': {'message': 'Content Exists Risk (request_id: mock-123)'}}"
            )

    class MockConfig:
        def get_llm_retries(self):
            return 5  # 配置了 5 次重试

        def get_llm_backoff(self):
            return 0

        def get_llm_hard_timeout(self):
            return 30

        def get_enable_streaming_llm_call(self):
            return False

        def get_topic_provider_id(self):
            return "deepseek-primary"

        def get_llm_provider_id(self):
            return "deepseek-primary"

    async def scenario():
        ctx = MockContext()
        cfg = MockConfig()
        cb = get_provider_circuit_breaker("deepseek-primary")
        initial_failures = cb.failure_count

        resp = await call_provider_with_retry(
            context=ctx,
            config_manager=cfg,
            prompt="包含敏感测试内容的群聊记录",
            provider_id_key="topic_provider_id",
            observation_label="话题分析",
        )

        assert resp is None
        # 1. 验证短路：虽然配置了 5 次重试，但只调用了 1 次即快速失败退出
        assert ctx.call_count == 1
        # 2. 验证熔断保护：风控错误未增加熔断器的 failure_count
        assert cb.failure_count == initial_failures

    asyncio.run(scenario())


def test_content_risk_switches_to_fallback_provider_when_available():
    """验证当主 Provider 遭遇内容风控时，能够快速短路并切换至备用 Fallback Provider。"""

    class FakeProvider:
        def __init__(self, pid: str, model: str):
            self.id = pid
            self.provider_config = {"model": model}

    class MockContext:
        def __init__(self):
            self.called_providers = []
            self.p_main = FakeProvider("main-deepseek", "deepseek-chat")
            self.p_fallback = FakeProvider("fallback-ollama", "llama3")

        def get_provider_by_id(self, provider_id: str):
            if provider_id == "main-deepseek":
                return self.p_main
            if provider_id == "fallback-ollama":
                return self.p_fallback
            return None

        async def get_current_chat_provider_id(self, umo: str | None = None):
            return "fallback-ollama"

        async def llm_generate(self, **kwargs):
            pid = kwargs.get("chat_provider_id")
            self.called_providers.append(pid)
            if pid == "main-deepseek":
                raise RuntimeError(
                    "400 Content Exists Risk: sensitive keywords detected"
                )
            return LLMResponse(role="assistant", completion_text="fallback success")

    class MockConfig:
        def get_llm_retries(self):
            return 3  # 每次重试 3 次

        def get_llm_backoff(self):
            return 0

        def get_llm_hard_timeout(self):
            return 30

        def get_enable_streaming_llm_call(self):
            return False

        def get_topic_provider_id(self):
            return "main-deepseek"

        def get_llm_provider_id(self):
            return "fallback-ollama"

    async def scenario():
        ctx = MockContext()
        cfg = MockConfig()

        resp = await call_provider_with_retry(
            context=ctx,
            config_manager=cfg,
            prompt="测试话题",
            provider_id_key="topic_provider_id",
            observation_label="话题分析",
        )

        assert resp is not None
        assert resp.completion_text == "fallback success"
        # 主 provider 仅尝试 1 次就短路切换至 fallback，而不是盲目重试 3 次 main
        assert ctx.called_providers == ["main-deepseek", "fallback-ollama"]

    asyncio.run(scenario())


def test_provider_cancellation_waits_for_cleanup_before_releasing_slot():
    """取消时等待 Provider 的异步清理，避免过早释放并发槽位。"""

    async def scenario():
        _reset_global_limiter()
        llm_utils._circuit_breakers.clear()
        limiter = GlobalRateLimiter.get_instance(1)
        started, cleaning, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

        class FakeContext:
            def get_provider_by_id(self, provider_id):
                return object()

            async def llm_generate(self, **kwargs):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cleaning.set()
                    await release.wait()

        config = SimpleNamespace(
            get_llm_retries=lambda: 1,
            get_llm_backoff=lambda: 0,
            get_enable_streaming_llm_call=lambda: False,
            get_llm_provider_id=lambda: "",
        )
        request = asyncio.create_task(
            call_provider_with_retry(
                FakeContext(), config, "hello", provider_id="cancel-cleanup-provider"
            )
        )
        try:
            await asyncio.wait_for(started.wait(), 2)
            request.cancel()
            await asyncio.wait_for(cleaning.wait(), 2)
            await asyncio.sleep(0)
            assert not request.done()
            assert limiter.available_slots == 0
            release.set()
            results = await asyncio.gather(request, return_exceptions=True)
            assert isinstance(results[0], asyncio.CancelledError)
            assert limiter.available_slots == 1
        finally:
            release.set()
            if not request.done():
                request.cancel()
            await asyncio.gather(request, return_exceptions=True)
            _reset_global_limiter()
            llm_utils._circuit_breakers.clear()

    asyncio.run(scenario())
