"""验证同一份自定义结果在内置、定制和旧 HTML 报告中只出现一次。"""

from unittest.mock import MagicMock

import pytest
from test_template_section_conditional_rendering import (
    MockConfigManager,
    create_analysis_result,
    fake_avatar,
)

from src.domain.value_objects.extension_module import ExtensionModuleResult
from src.infrastructure.reporting.generators import ReportGenerator
from src.infrastructure.reporting.templates import HTMLTemplates

MODULES: list[ExtensionModuleResult] = [
    {
        "id": "followup",
        "title": "待确认的事 <b>不是标签</b>",
        "fields": [
            {"label": "结论", "value": "第一行\n第二行"},
            {"label": "待办", "value": ["确认地图", "<img src=x onerror=alert(1)>"]},
        ],
    }
]
THEMES = (
    "ATRI",
    "BlueArchive",
    "HatsuneMiku",
    "art_nouveau",
    "deepseek_maid",
    "format",
    "hack",
    "maria",
    "retro_futurism",
    "scrapbook",
    "simple",
    "spring_festival",
)


@pytest.mark.asyncio
@pytest.mark.parametrize("theme", THEMES)
async def test_both_html_entries_use_themes_without_changing_empty_reports(
    tmp_path, theme
):
    generator = ReportGenerator(MockConfigManager(theme), tmp_path)
    try:
        context = await generator.prepare_render_data(
            create_analysis_result(empty=True),
            avatar_url_getter=fake_avatar,
            nickname_getter=lambda _uid: "示例群友",
            chart_template="activity_chart.html",
            template_theme=theme,
        )
        assert generator.html_templates is not None
        for name in ("html_template.html", "image_template.html"):
            plain = generator.render_prepared_html(name, theme, context)
            empty = generator.render_prepared_html(
                name, theme, {**context, "extension_modules": []}
            )
            enriched = generator.render_prepared_html(
                name, theme, {**context, "extension_modules": MODULES}
            )
            assert plain == empty
            assert "data-analysis-modules" not in plain
            assert f'class="analysis-modules analysis-modules--{theme}"' in enriched
            assert enriched.count("data-analysis-modules") == 1
            assert enriched.count('data-analysis-module-id="followup"') == 1
            assert "待确认的事 &lt;b&gt;不是标签&lt;/b&gt;" in enriched
            assert "&lt;img src=x onerror=alert(1)&gt;" in enriched
            assert "<img src=x onerror=alert(1)>" not in enriched
            if theme == "spring_festival":
                assert (
                    enriched.index('class="sf-main-flow"')
                    < enriched.index("data-analysis-modules")
                    < enriched.index("<footer>")
                )
                assert 'class="analysis-modules__heading sf-section-title"' in enriched
    finally:
        await generator.close()


@pytest.mark.parametrize("placement", ["old", "slot", "whole", "component"])
def test_custom_theme_placement_component_and_legacy_fallback(tmp_path, placement):
    config = MagicMock()
    config.get_custom_report_template_dir.return_value = tmp_path
    themes = HTMLTemplates(config)
    slot = ""
    if placement in {"slot", "component"}:
        slot = "{{ analysis_modules_html }}"
    elif placement == "whole":
        slot = (
            "<section data-analysis-modules>{{ extension_modules[0].title }}</section>"
        )
    if placement == "component":
        (tmp_path / "analysis_modules_component.html").write_text(
            '<section data-analysis-modules class="theme-owned">{{ extension_modules[0].title }}</section>',
            encoding="utf-8",
        )
    (tmp_path / "html_template.html").write_text(
        f"<html><body><main>{slot}<p>内置板块</p></main>\n<footer>脚注</footer></body></html>",
        encoding="utf-8",
    )
    rendered = themes.render_template(
        "html_template.html", "custom_module_theme", extension_modules=MODULES
    )
    assert rendered.count("data-analysis-modules") == 1
    assert "待确认的事 &lt;b&gt;不是标签&lt;/b&gt;" in rendered
    assert rendered.index("data-analysis-modules") < rendered.index("<footer>")
    assert (rendered.index("data-analysis-modules") < rendered.index("内置板块")) is (
        placement != "old"
    )
    assert ('class="theme-owned"' in rendered) is (placement == "component")


@pytest.mark.parametrize(
    ("language", "heading"),
    [
        (None, "补充分析"),
        ("zh-Hans", "补充分析"),
        ("zh-Hant", "補充分析"),
        ("en", "Additional analysis"),
        ("ja", "補足分析"),
    ],
)
def test_shared_heading_follows_report_language_without_translating_module(
    language, heading
):
    rendered = HTMLTemplates(MagicMock()).render_template(
        "html_template.html",
        "simple",
        extension_modules=MODULES,
        report_language=language,
        t2i_font_mode="local",
    )
    assert heading in rendered
    assert "待确认的事 &lt;b&gt;不是标签&lt;/b&gt;" in rendered


@pytest.mark.parametrize("shared_available", [True, False])
def test_broken_optional_component_preserves_main_report(tmp_path, shared_available):
    config = MagicMock()
    config.get_custom_report_template_dir.return_value = tmp_path
    themes = HTMLTemplates(config)
    if not shared_available:
        themes.base_dir = str(tmp_path / "missing_shared")
    (tmp_path / "html_template.html").write_text(
        "<html><body><main>{{ analysis_modules_html }}<p>内置板块</p></main></body></html>",
        encoding="utf-8",
    )
    (tmp_path / "analysis_modules_component.html").write_text("{% if", encoding="utf-8")
    (tmp_path / "analysis_modules_styles.html").write_text(
        "不应加载的自定义样式", encoding="utf-8"
    )
    rendered = themes.render_template(
        "html_template.html", "custom_module_theme", extension_modules=MODULES
    )
    assert "<p>内置板块</p>" in rendered
    assert "不应加载的自定义样式" not in rendered
    assert rendered.count("data-analysis-modules") == int(shared_available)
    if shared_available:
        assert "待确认的事 &lt;b&gt;不是标签&lt;/b&gt;" in rendered
        assert rendered.index("data-analysis-modules") < rendered.index("内置板块")
