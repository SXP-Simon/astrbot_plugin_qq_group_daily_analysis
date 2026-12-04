import asyncio
from types import SimpleNamespace
import pytest
from src.application.services.analysis_serializer import AnalysisResultSerializer
from src.domain.value_objects import (
    SummaryTopic,
    UserTitle,
    GoldenQuote,
    GroupStatistics,
    ActivityVisualization,
)
from src.infrastructure.reporting.generators import ReportGenerator
from src.shared.constants import DEFAULT_ASSETS_CDN_URL, DEFAULT_CDN_HOST


class MockConfigManager:
    def __init__(self, template_name="scrapbook"):
        self.template_name = template_name

    def get_report_template(self):
        return self.template_name

    def get_max_topics(self):
        return 10

    def get_max_user_titles(self):
        return 10

    def get_max_golden_quotes(self):
        return 10

    def get_profile_display_mode(self):
        return "mbti"

    def get_profile_mapping_config(self):
        return {}

    def get_profile_image_opacity(self):
        return 0.12

    def get_profile_image_size_mode(self):
        return "contain"

    def get_t2i_font_source(self):
        return "local"

    def get_t2i_google_fonts_mirror(self):
        return ""

    def get_t2i_gstatic_mirror(self):
        return ""

    def get_t2i_atri_font_mirror(self):
        return "https://mirror.example.com"

    def get_t2i_cdn_base_url(self):
        return DEFAULT_CDN_HOST

    def get_template_assets_base_url(self):
        return DEFAULT_ASSETS_CDN_URL

    def get_t2i_max_concurrent(self):
        return 2

    def get_custom_report_template_dir(self, template_name: str | None = None):
        return None


async def fake_avatar(uid, ns=None):
    return None


@pytest.mark.asyncio
async def test_lark_references_in_rendered_report_sections(tmp_path):
    """用正式模板验证画像评语、话题、金句和群聊评价中的成员引用。"""
    generator = ReportGenerator(MockConfigManager(), tmp_path)
    uid = "ou_member"
    result = create_analysis_result()
    result["user_analysis"] = {uid: {"nickname": "小岚"}}
    result["topics"][0].detail = f"[{uid}] 提议周末去公园"
    title = result["user_titles"][0]
    title.user_id, title.reason = uid, f"与 [{uid}] 一起选路线"
    quote = result["statistics"].golden_quotes[0]
    quote.user_id, quote.content = uid, f"[{uid}] 的公园见闻"
    result["chat_quality_review"] = {
        "title": "讨论",
        "subtitle": "",
        "summary": f"[{uid}] 把集合地点说清楚了",
        "dimensions": [{"name": "日常", "percentage": 100, "comment": f"[{uid}] 发起讨论"}],
    }
    try:
        payload = await generator.prepare_render_data(
            result,
            template_theme="scrapbook",
            avatar_url_getter=fake_avatar,
            avatar_cache_namespace="demo",
            allow_alphanumeric_user_ids=True,
            rich_title_mentions=True,
        )
        for section in ("topics_html", "titles_html", "quotes_html", "chat_quality_html"):
            assert uid not in payload[section]
            assert "小岚" in payload[section]
        assert "user-capsule" in payload["titles_html"]
    finally:
        await generator.close()


@pytest.mark.asyncio
async def test_miku_rerenders_legacy_lark_reply_as_spoken_text(tmp_path):
    """历史快照中的回复标记不进入金句气泡，正文里的方括号保留。"""
    original = "@测试助手 这幅画怎么有三只手？[回复:收到]"
    message_id = "om_x" + "a" * 31
    parent_id = "om_" + "b" * 32
    data = AnalysisResultSerializer.deserialize({
        "statistics": {"golden_quotes": [{
            "sender": "群友甲", "reason": "问到了点子上",
            "content": f"[消息:{message_id}] [回复:{parent_id}] {original}",
        }]},
    })
    generator = ReportGenerator(MockConfigManager("HatsuneMiku"), tmp_path)
    try:
        payload = await generator.prepare_render_data(data, template_theme="HatsuneMiku")
        html = generator.html_templates.render_template(
            "image_template.html", template_theme="HatsuneMiku", **payload
        )
        assert "今日圣经" in html and original in html
        assert message_id not in html and parent_id not in html
    finally:
        await generator.close()


def create_analysis_result(empty=False):
    if empty:
        topics = []
        user_titles = []
        golden_quotes = []
    else:
        topics = [
            SummaryTopic(
                topic="测试话题1",
                contributors=["张三", "李四"],
                detail="这是测试话题详情",
            )
        ]
        user_titles = [
            UserTitle(
                user_id="123456",
                name="张三",
                title="水群之王",
                mbti="ENTP",
                reason="天天在水群",
            )
        ]
        golden_quotes = [
            GoldenQuote(
                user_id="123456", sender="张三", content="名言名句", reason="锐评测试"
            )
        ]

    statistics = GroupStatistics(
        message_count=100,
        participant_count=10,
        total_characters=5000,
        emoji_count=20,
        most_active_period="14:00-15:00",
        token_usage=SimpleNamespace(
            total_tokens=100, prompt_tokens=50, completion_tokens=50
        ),
        golden_quotes=golden_quotes,
    )

    return {
        "statistics": statistics,
        "topics": topics,
        "user_titles": user_titles,
        "user_analysis": {},
        "activity_visualization": ActivityVisualization(
            hourly_activity={i: 5 for i in range(24)}
        ),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "template_theme", ["scrapbook", "HatsuneMiku", "ATRI", "art_nouveau", "deepseek_maid"]
)
@pytest.mark.parametrize("template_file", ["image_template.html", "html_template.html"])
async def test_template_hides_empty_sections_when_no_content(
    tmp_path, template_theme, template_file
):
    config = MockConfigManager(template_theme)
    generator = ReportGenerator(config, tmp_path)
    try:
        analysis_result = create_analysis_result(empty=True)

        render_data = await generator.prepare_render_data(
            analysis_result,
            avatar_url_getter=fake_avatar,
            nickname_getter=lambda uid: "Nick",
            chart_template="activity_chart.html",
        )
        rendered_html = generator.html_templates.render_template(
            template_file,
            template_theme=template_theme,
            **render_data,
        )

        if template_theme == "HatsuneMiku":
            assert "话题总结" not in rendered_html
            assert "群友画像" not in rendered_html
            assert "今日圣经" not in rendered_html
            assert "群聊锐评" not in rendered_html
        elif template_theme == "ATRI":
            assert "高亮记忆碎片" not in rendered_html
            assert "神人名片颁发" not in rendered_html
            assert "亚托莉的宝藏瓶" not in rendered_html
            assert "亚托莉观测报告" not in rendered_html
        elif template_theme == "scrapbook":
            assert "今日话题 Topics" not in rendered_html
            assert "群友画像 Portraits" not in rendered_html
            assert "群贤毕至 Bible Quotes" not in rendered_html
            assert "群聊质量锐评" not in rendered_html
        elif template_theme == "art_nouveau":
            assert "核心热议话题" not in rendered_html
            assert "群友特质画像" not in rendered_html
            assert "精选金句回响" not in rendered_html
            assert "群聊氛围洞察" not in rendered_html
        elif template_theme == "deepseek_maid":
            assert "上下文还在，别急" not in rendered_html
            assert "今日鱼塘图鉴" not in rendered_html
            assert "今日名言收藏" not in rendered_html
            assert "铁盆防御 · 鱼塘锐评" not in rendered_html
    finally:
        await generator.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "template_theme", ["scrapbook", "HatsuneMiku", "ATRI", "art_nouveau", "deepseek_maid"]
)
@pytest.mark.parametrize("template_file", ["image_template.html", "html_template.html"])
async def test_template_shows_sections_when_content_present(
    tmp_path, template_theme, template_file
):
    config = MockConfigManager(template_theme)
    generator = ReportGenerator(config, tmp_path)
    try:
        analysis_result = create_analysis_result(empty=False)

        render_data = await generator.prepare_render_data(
            analysis_result,
            avatar_url_getter=fake_avatar,
            nickname_getter=lambda uid: "Nick",
            chart_template="activity_chart.html",
        )
        rendered_html = generator.html_templates.render_template(
            template_file,
            template_theme=template_theme,
            **render_data,
        )

        if template_theme == "HatsuneMiku":
            assert "话题总结" in rendered_html
            assert "群友画像" in rendered_html
            assert "今日圣经" in rendered_html
            assert "测试话题1" in rendered_html
            assert "水群之王" in rendered_html
            assert "名言名句" in rendered_html
        elif template_theme == "ATRI":
            assert "高亮记忆碎片" in rendered_html
            assert "神人名片颁发" in rendered_html
            assert "亚托莉的宝藏瓶" in rendered_html
            assert "测试话题1" in rendered_html
            assert "水群之王" in rendered_html
            assert "名言名句" in rendered_html
        elif template_theme == "scrapbook":
            assert "今日话题 Topics" in rendered_html
            assert "群友画像 Portraits" in rendered_html
            assert "群贤毕至 Bible Quotes" in rendered_html
            assert "测试话题1" in rendered_html
            assert "水群之王" in rendered_html
            assert "名言名句" in rendered_html
        elif template_theme == "art_nouveau":
            assert "核心热议话题" in rendered_html
            assert "群芳雅鉴" in rendered_html
            assert "精选金句回响" in rendered_html
            assert "测试话题1" in rendered_html
            assert "水群之王" in rendered_html
            assert "名言名句" in rendered_html
        elif template_theme == "deepseek_maid":
            assert "上下文还在，别急" in rendered_html
            assert "今日鱼塘图鉴" in rendered_html
            assert "今日名言收藏" in rendered_html
            assert "测试话题1" in rendered_html
            assert "水群之王" in rendered_html
            assert "名言名句" in rendered_html
    finally:
        await generator.close()
