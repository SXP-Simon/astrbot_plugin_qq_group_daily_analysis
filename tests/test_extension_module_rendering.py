"""验证同一份结构化模块结果进入网页、HTML 截图和脱敏逻辑。"""

from pathlib import Path

import pytest
from test_template_section_conditional_rendering import create_analysis_result

from src.domain.value_objects import TokenUsage
from src.infrastructure.config.config_manager import ConfigManager
from src.infrastructure.reporting.generators import ReportGenerator
from src.infrastructure.reporting.image_preparation import ImageHtmlPreparation, ImageReportRequest


@pytest.mark.asyncio
@pytest.mark.parametrize("theme", ["simple", "spring_festival"])
async def test_extension_module_uses_plain_text_in_html_report_and_image_input(tmp_path, theme):
    config = object.__new__(ConfigManager)
    config.config = {"html": {"html_output_dir": str(tmp_path)}}
    generator = ReportGenerator(config, tmp_path)
    data = create_analysis_result(empty=True)
    data["statistics"].token_usage = TokenUsage()
    data["extension_modules"] = [
        {
            "id": "followup",
            "title": "<b>后续事项</b>",
            "fields": [
                {"label": "<i>结论</i>", "value": "<script>alert(1)</script>\n下一行"},
                {"label": "待办", "value": ["补充说明", "<img src=x onerror=alert(1)>"]},
            ],
        }
    ]
    try:
        normal, _ = await generator.generate_html_report(
            data, "test", template_theme=theme, custom_filename="normal.html"
        )
        hidden, _ = await generator.generate_html_report(
            data, "test", template_theme=theme, custom_filename="anonymous.html",
            hide_user_names=True,
        )
        assert normal and hidden
        html = Path(normal).read_text(encoding="utf-8")
        screenshot = await ImageHtmlPreparation(
            generator, ImageReportRequest(data, "test", theme)
        ).prepare("Overseas", None, "network")
        for content in (html, screenshot):
            assert content.count("data-analysis-modules") == 1
            footer = '<div class="footer"' if theme == "simple" else "<footer>"
            assert content.index("data-analysis-modules") < content.index(footer)
            assert "&lt;b&gt;后续事项&lt;/b&gt;" in content
            assert "&lt;i&gt;结论&lt;/i&gt;" in content
            assert "&lt;script&gt;alert(1)&lt;/script&gt;\n下一行" in content
            assert "<li>补充说明</li>" in content
            assert "&lt;img src=x onerror=alert(1)&gt;" in content
            assert "<script>alert(1)</script>" not in content
        assert "data-analysis-modules" not in Path(hidden).read_text(encoding="utf-8")
        assert "extension_modules" not in generator._sanitize_analysis_result_for_export(data)
    finally:
        await generator.close()
