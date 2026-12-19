import pytest

from src.infrastructure.platform.adapters.telegram_message_converter import (
    TelegramMessageConverter,
)


def test_looks_like_markdown_report_detects_bold_and_headers():
    assert TelegramMessageConverter.looks_like_markdown_report("# 🎯 每日报告") is True
    assert TelegramMessageConverter.looks_like_markdown_report("## 📊 基础统计") is True
    assert TelegramMessageConverter.looks_like_markdown_report("包含 **加粗文本**") is True
    assert TelegramMessageConverter.looks_like_markdown_report("普通通知：任务已完成") is False
    assert (
        TelegramMessageConverter.looks_like_markdown_report(
            "C:/data/report_12345.png"
        )
        is False
    )


def test_escape_html_escapes_special_characters():
    raw = "<a> & <b> 'test' \"quote\""
    escaped = TelegramMessageConverter.escape_html(raw)
    assert "&amp;" in escaped
    assert "&lt;a&gt;" in escaped
    assert "&lt;b&gt;" in escaped
    assert "<" not in escaped
    assert ">" not in escaped


def test_to_telegram_html_converts_markdown_elements():
    md = """# 🎯 群聊日常分析报告
📅 2026年09月26日

## 📊 基础统计
- **消息总数**：100
- **参与人数**：10

## 🏆 群友称号
- **Alice** · INTJ
  > 活跃发言积极参与

## 💬 群圣经
- **1. "今天天气真好"** — Bob
  > 每日金句
"""
    html = TelegramMessageConverter.to_telegram_html(md)

    assert "<b>🎯 群聊日常分析报告</b>" in html
    assert "<b>📊 基础统计</b>\n" in html
    assert "• <b>消息总数</b>：100" in html
    assert "• <b>参与人数</b>：10" in html
    assert "<blockquote>活跃发言积极参与</blockquote>" in html
    assert "<b>1. &quot;今天天气真好&quot;</b> — Bob" in html or "<b>1. \"今天天气真好\"</b> — Bob" in html
    assert "<blockquote>每日金句</blockquote>" in html


def test_to_telegram_html_preserves_inline_code_without_interpreting_markdown():
    md = "这是代码 `**not_bold**` 和变量 `foo <bar>` 以及 **外部加粗**"
    html = TelegramMessageConverter.to_telegram_html(md)

    assert "<code>**not_bold**</code>" in html
    assert "<code>foo &lt;bar&gt;</code>" in html
    assert "<b>外部加粗</b>" in html


def test_strip_markdown_preserves_code_contents_and_removes_bold():
    md = "这是 `**literal**` 和 **加粗文字**"
    stripped = TelegramMessageConverter.strip_markdown(md)

    assert stripped == "这是 **literal** 和 加粗文字"


def test_format_forward_nodes_to_text_single_source_and_multi_source():
    # 单一来源节点（同名）不应产生重复的 [分析报告] 前缀
    single_source_nodes = [
        {"data": {"name": "分析报告", "content": "# 报告标题\n第一段"}},
        {"data": {"name": "分析报告", "content": "第二段内容"}},
    ]
    formatted_single = TelegramMessageConverter.format_forward_nodes_to_text(
        single_source_nodes
    )
    assert "[分析报告]" not in formatted_single
    assert "# 报告标题\n第一段\n\n第二段内容" == formatted_single

    # 多来源节点应保留各自来源标注
    multi_source_nodes = [
        {"data": {"name": "Alice", "content": "Alice 的发言"}},
        {"data": {"name": "Bob", "content": "Bob 的发言"}},
    ]
    formatted_multi = TelegramMessageConverter.format_forward_nodes_to_text(
        multi_source_nodes
    )
    assert "**[Alice]**\nAlice 的发言" in formatted_multi
    assert "**[Bob]**\nBob 的发言" in formatted_multi


def test_history_list_without_plugin_envelope_is_skipped_without_error():
    """宿主允许裸列表，不能把它当成插件写入的群消息字典读取。"""
    from types import SimpleNamespace
    from unittest.mock import patch

    from src.infrastructure.platform.adapters import telegram_message_converter

    record = SimpleNamespace(content=[{"type": "plain", "text": "非插件记录"}])
    with patch.object(telegram_message_converter, "logger") as logger:
        assert TelegramMessageConverter.to_unified_message(record, "group") is None
    logger.debug.assert_not_called()


def test_to_unified_message_prefers_content_message_id():
    """验证 to_unified_message 优先读取 content 中持久化的真实 Telegram 消息 ID。"""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    record = SimpleNamespace(
        id=999,
        sender_id="TG_USER_1",
        sender_name="Alice",
        created_at=datetime.fromtimestamp(1710000000, timezone.utc),
        content={
            "type": "user",
            "message": [{"type": "plain", "text": "Hello TG"}],
            "message_id": "REAL_TG_MSG_12345",
        },
    )

    msg = TelegramMessageConverter.to_unified_message(record, group_id="-100123")
    assert msg is not None
    assert msg.message_id == "REAL_TG_MSG_12345"
    assert msg.sender_id == "TG_USER_1"
    assert msg.text_content == "Hello TG"


def test_to_unified_message_falls_back_to_record_id_for_legacy_records():
    """验证未包含原生 message_id 的旧版历史记录平滑回退至 record.id。"""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    legacy_record = SimpleNamespace(
        id=888,
        sender_id="TG_USER_2",
        sender_name="Bob",
        created_at=datetime.fromtimestamp(1710000000, timezone.utc),
        content={
            "type": "user",
            "message": [{"type": "plain", "text": "Old message"}],
        },
    )

    msg = TelegramMessageConverter.to_unified_message(legacy_record, group_id="-100123")
    assert msg is not None
    assert msg.message_id == "888"
