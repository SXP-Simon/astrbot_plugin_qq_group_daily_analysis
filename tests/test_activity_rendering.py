"""使用生产渲染入口验证跨日统计，不调用外部服务。"""

from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from test_activity_timeline import messages
from test_template_section_conditional_rendering import MockConfigManager

from src.domain.services.statistics_service import StatisticsService
from src.infrastructure.reporting.generators import ReportGenerator
from src.infrastructure.reporting.markdown_report_generator import (
    MarkdownReportGenerator,
)
from src.infrastructure.reporting.typst_contracts import TypstIdentityOptions
from src.infrastructure.reporting.typst_data import TypstDataPreparer
from src.infrastructure.visualization.activity_charts import ActivityVisualizer


@pytest.mark.asyncio
async def test_dated_hours_reach_all_report_formats(tmp_path):
    stats = StatisticsService(ActivityVisualizer()).calculate_group_statistics(
        messages()
    )
    viz = stats.activity_visualization
    viz.timeline = viz.timeline.with_window(
        datetime(2026, 12, 13, 22, 30).timestamp(),
        datetime(2026, 12, 14, 22, 30).timestamp(),
    )
    data = {"statistics": stats, "topics": [], "user_titles": [], "user_analysis": {}}
    period = "统计窗口 2026-12-13 22:30 – 2026-12-14 22:30"
    config = MockConfigManager("HatsuneMiku")
    generator = ReportGenerator(config, tmp_path)
    try:
        native = await TypstDataPreparer(
            config, generator._avatar_service, MagicMock(), data, TypstIdentityOptions()
        ).prepare({}, "")
        assert native["period"] == period
        assert native["peak_date"] == "2026-12-13"
        assert native["activity_max"] == 3
        (row,) = native["activity_rows"]
        assert row["labels"] == ["22", "23"] + [f"{hour:02d}" for hour in range(23)]
        assert row["counts"] == [2, 3] + [0] * 22 + [2]
        assert row["dates"] == ["2026-12-13"] * 2 + ["2026-12-14"] * 23
        assert row["periods"][0] == "22:30-23:00"
        assert row["periods"][-1] == "22:00-22:30"
        assert native["hours"][22] == 4
        assert period in generator.generate_text_report(data)
        markdown = MarkdownReportGenerator.build_activity_chart(stats)
        boundary = markdown.index("2026-12-14")
        assert markdown[boundary - 1] == markdown[boundary + 1] == ""
        templates = Path(generator.html_templates.base_dir)
        for chart in sorted(templates.glob("*/activity_chart.html")):
            theme = chart.parent.name
            payload = await generator.prepare_render_data(data, template_theme=theme)
            assert payload["peak_date"] == native["peak_date"]
            for template in ("html_template.html", "image_template.html"):
                html = generator.html_templates.render_template(
                    template, template_theme=theme, **payload
                )
                assert period in html, (theme, template)
                assert html.count("<section data-activity-date=") == 1, (
                    theme,
                    template,
                )
                assert "23:00-00:00" in html, (theme, template)
                assert "22:30–24:00" not in html and "00:00–22:30" not in html, (
                    theme,
                    template,
                )
                if theme == "deepseek_maid":
                    assert f'aria-label="{period} 分时群聊消息活跃度"' in html
                if theme == "HatsuneMiku":
                    assert html.count('data-period="') == 25
                    assert 'data-date="2026-12-13" data-period="22:30-23:00"' in html
                    assert 'data-date="2026-12-14" data-period="22:00-22:30"' in html
                if theme in (
                    "simple",
                    "format",
                    "hack",
                    "retro_futurism",
                    "spring_festival",
                ):
                    assert ">22:30<" in "".join(html.split()), (theme, template)
    finally:
        await generator.close()
