"""自定义分析模块的 OpenAPI 数据契约。"""

from __future__ import annotations


def _ref(name: str) -> dict[str, str]:
    """引用一个复用的接口结构。"""
    return {"$ref": f"#/components/schemas/{name}"}


def _object(**properties: object) -> dict[str, object]:
    """声明一个由必填字段组成的数据对象。"""
    return {"type": "object", "required": list(properties), "properties": properties}


def _body(schema: object) -> dict[str, object]:
    """以 JSON 携带数据结构。"""
    return {"content": {"application/json": {"schema": schema}}}


def _response(name: str, **errors: dict[str, str]) -> dict[str, object]:
    """声明成功数据和面向用户的错误结果。"""
    return {
        "200": {
            "description": "操作成功",
            **_body(_object(status={"const": "ok"}, data=_ref(name))),
        },
        **errors,
    }


_text = {"type": "string"}
_revision = {**_text, "pattern": "^[0-9a-f]{64}$"}
_key = {**_text, "pattern": "^[a-z][a-z0-9_-]{0,39}$"}
_title = {**_text, "minLength": 1, "maxLength": 40}
_list = {"type": "array", "maxItems": 5, "items": _ref("AnalysisModule")}
_unavailable = {"description": "分析服务尚未启动"}
_bad_input = {"description": "请求格式或内容不正确"}
_list_response = _response(
    "AnalysisModuleList",
    **{"500": {"description": "无法读取模块配置"}, "503": _unavailable},
)
_save_response = _response(
    "AnalysisModuleList",
    **{
        "400": _bad_input,
        "409": {"description": "列表版本已变化"},
        "500": {"description": "模块配置没有保存成功"},
        "503": _unavailable,
    },
)

_placements = {**_text, "enum": ["before_footer", "after_topics"]}
_output = {**_text, "enum": ["fields", "table"]}
_nullable_text = {"type": ["string", "null"]}
_presentation = _object(
    layout={**_text, "enum": ["table", "cards"]}, placement=_placements
)
_group = _object(
    platform={**_text, "maxLength": 128}, group_id={**_text, "maxLength": 128}
)


def _with_optional(
    required: dict[str, object], **optional: object
) -> dict[str, object]:
    """保持旧输出字段可选，不把旧配置迁移为新默认。"""
    properties = required.get("properties")
    if not isinstance(properties, dict):
        raise TypeError("数据契约缺少属性")
    return {**required, "properties": {**properties, **optional}}


_result = _with_optional(
    _object(
        id=_key,
        title=_title,
        fields={
            "type": "array",
            "maxItems": 6,
            "items": _object(
                label=_title,
                value={"oneOf": [_text, {"type": "array", "items": _text}]},
            ),
        },
    ),
    presentation=_ref("ModulePresentation"),
    table=_object(
        columns={"type": "array", "minItems": 2, "maxItems": 6, "items": _title},
        rows={
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "array",
                "minItems": 2,
                "maxItems": 6,
                "items": {**_text, "maxLength": 120},
            },
        },
    ),
)

MODULE_PATHS: dict[str, object] = {
    "/config/analysis-modules/catalog": {
        "get": {
            "summary": "获取主题样张与可选位置",
            "operationId": "getModuleCatalog",
            "responses": _response("ModuleCatalog"),
        },
    },
    "/config/analysis-modules/render": {
        "post": {
            "summary": "不调用模型地重绘样例",
            "operationId": "renderModulePreview",
            "requestBody": {
                "required": True,
                **_body(
                    _object(
                        result=_ref("ModuleResult"),
                        theme=_text,
                        presentation=_ref("ModulePresentation"),
                    )
                ),
            },
            "responses": _response(
                "ModuleReportPreview",
                **{
                    "400": _bad_input,
                    "409": {"description": "样张正在渲染"},
                    "502": {"description": "本主题未生成可用 HTML"},
                    "503": _unavailable,
                },
            ),
        },
    },
    "/config/analysis-modules": {
        "get": {
            "summary": "读取自定义分析模块",
            "operationId": "getAnalysisModules",
            "responses": _list_response,
        },
        "post": {
            "summary": "按版本保存自定义分析模块",
            "operationId": "saveAnalysisModules",
            "requestBody": {"required": True, **_body(_ref("AnalysisModuleList"))},
            "responses": _save_response,
        },
    },
    "/config/analysis-modules/preview": {
        "post": {
            "summary": "仅用指定样例试跑自定义分析模块",
            "operationId": "previewAnalysisModule",
            "requestBody": {
                "required": True,
                **_body(
                    _object(
                        module=_ref("AnalysisModule"),
                        sample={**_text, "minLength": 1, "maxLength": 4000},
                    )
                ),
            },
            "responses": _response(
                "AnalysisModulePreview",
                **{
                    "400": _bad_input,
                    "409": {"description": "另一项试跑正在执行"},
                    "502": {"description": "模型未能返回有效内容"},
                    "503": _unavailable,
                },
            ),
        },
    },
}

MODULE_SCHEMAS: dict[str, object] = {
    "AnalysisModule": _with_optional(
        _object(
            id=_key,
            title=_title,
            instructions={**_text, "minLength": 1, "maxLength": 1000},
            enabled={"type": "boolean"},
            fields={
                "type": "array",
                "minItems": 1,
                "maxItems": 6,
                "items": _object(
                    key=_key, label=_title, kind={**_text, "enum": ["text", "list"]}
                ),
            },
        ),
        output=_output,
        groups={"type": "array", "maxItems": 20, "items": _ref("ModuleGroup")},
        presentation=_ref("ModulePresentation"),
    ),
    "AnalysisModuleList": _object(modules=_list, revision=_revision),
    "AnalysisModulePreview": _object(result=_ref("ModuleResult")),
    "ModulePresentation": _presentation,
    "ModuleGroup": _group,
    "ModuleResult": _result,
    "ModuleCatalog": _object(
        themes={
            "type": "array",
            "items": _object(id=_text, label=_text, after_topics={"type": "boolean"}),
        }
    ),
    "ModuleReportPreview": _object(
        html=_text,
        typst_data_url=_nullable_text,
        typst_error=_nullable_text,
        placement=_placements,
    ),
}
