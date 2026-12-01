"""自定义分析模块的声明、结果及边界校验。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal, TypedDict

from ...shared.type_guards import is_object_list, is_string_mapping

if TYPE_CHECKING:
    from .analysis_results import TokenUsage

MAX_EXTENSION_MODULES = 5
MAX_EXTENSION_FIELDS = 6
MAX_EXTENSION_SAMPLE = 4000
_MAX_LIST_ITEMS = 8
_MAX_VALUE_LENGTH = 500
_IDENTIFIER_RE = re.compile(r"[a-z][a-z0-9_-]{0,39}", re.ASCII)
_UNSAFE_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]")


class ExtensionModuleRunError(RuntimeError):
    """模型未返回有效结构；如果已有响应，保留已消耗的用量。"""

    def __init__(self, message: str, token_usage: TokenUsage | None = None) -> None:
        """记录明确的失败原因及可知的模型用量。

        Args:
            message: 可安全显示的简短原因。
            token_usage: 已收到的响应所报告的用量。
        """
        super().__init__(message)
        self.token_usage = token_usage


class ExtensionFieldDefinition(TypedDict):
    """一个稳定键及其展示标签、取值类型。"""

    key: str
    label: str
    kind: Literal["text", "list"]


class ExtensionModuleDefinition(TypedDict):
    """管理员提交的版本一声明，不包含模板代码。"""

    id: str
    title: str
    instructions: str
    enabled: bool
    fields: list[ExtensionFieldDefinition]


class ExtensionFieldResult(TypedDict):
    """仅含可显示的标签与纯文本数据。"""

    label: str
    value: str | list[str]


class ExtensionModuleResult(TypedDict):
    """历史快照自带展示标签，不依赖目前的配置。"""

    id: str
    title: str
    fields: list[ExtensionFieldResult]


def _bounded_text(raw: object, name: str, limit: int) -> str:
    """校验输入是去除首尾空白后的非空短文本。

    Args:
        raw: 外部输入。
        name: 用户能看到的字段名称。
        limit: 最大字符数。

    Returns:
        去除首尾空白后的文本。

    Raises:
        ValueError: 文本为空或超长。
    """
    if not isinstance(raw, str) or not (1 <= len(raw.strip()) <= limit):
        raise ValueError(f"{name}须填写 1～{limit} 个字符。")
    if _UNSAFE_CHAR_RE.search(raw):
        raise ValueError(f"{name}包含不可显示字符。")
    return raw.strip()


def _identifier(raw: object, name: str) -> str:
    """验证报告内部使用的稳定标识。

    Args:
        raw: 外部输入。
        name: 用户能看到的字段名称。

    Returns:
        合法的机器标识。

    Raises:
        ValueError: 标识含无效字符。
    """
    if not isinstance(raw, str) or not _IDENTIFIER_RE.fullmatch(raw):
        raise ValueError(
            f"{name}须以小写英文字母开头，最多 40 个小写字母、数字、横线或下划线。"
        )
    return raw


def parse_extension_definition(raw: object) -> ExtensionModuleDefinition:
    """验证 API 或持久化配置中的一个模块。

    Args:
        raw: 未校验的模块 JSON。

    Returns:
        已验证模块，保持字段顺序。

    Raises:
        ValueError: 有必填项缺失或不符合约束。
    """
    if not is_string_mapping(raw):
        raise ValueError("模块须为对象。")
    raw_fields = raw.get("fields")
    if (
        not is_object_list(raw_fields)
        or not 1 <= len(raw_fields) <= MAX_EXTENSION_FIELDS
    ):
        raise ValueError(f"每个模块须有 1～{MAX_EXTENSION_FIELDS} 个结果字段。")
    enabled = raw.get("enabled")
    if not isinstance(enabled, bool):
        raise ValueError("须明确选择是否启用模块。")
    fields: list[ExtensionFieldDefinition] = []
    keys: set[str] = set()
    labels: set[str] = set()
    for item in raw_fields:
        if not is_string_mapping(item):
            raise ValueError("结果字段须为对象。")
        key = _identifier(item.get("key"), "字段标识")
        if key in keys:
            raise ValueError(f"字段标识「{key}」重复。")
        keys.add(key)
        label = _bounded_text(item.get("label"), "字段名称", 40)
        if label.casefold() in labels:
            raise ValueError(f"字段名称「{label}」重复。")
        labels.add(label.casefold())
        kind = item.get("kind")
        field_kind: Literal["text", "list"]
        if kind == "text":
            field_kind = "text"
        elif kind == "list":
            field_kind = "list"
        else:
            raise ValueError("字段类型只能是文本或列表。")
        fields.append(
            {
                "key": key,
                "label": label,
                "kind": field_kind,
            }
        )
    return {
        "id": _identifier(raw.get("id"), "模块标识"),
        "title": _bounded_text(raw.get("title"), "模块名称", 40),
        "instructions": _bounded_text(raw.get("instructions"), "分析要求", 1000),
        "enabled": enabled,
        "fields": fields,
    }


def parse_extension_definitions(raw: object) -> list[ExtensionModuleDefinition]:
    """验证整份配置，拒绝重复标识，不提交部分修改。

    Args:
        raw: 未校验的模块数组。

    Returns:
        已验证的模块。

    Raises:
        ValueError: 列表或其中一个模块不合法。
    """
    if not is_object_list(raw) or len(raw) > MAX_EXTENSION_MODULES:
        raise ValueError(f"最多可创建 {MAX_EXTENSION_MODULES} 个模块。")
    modules = [parse_extension_definition(item) for item in raw]
    if len({module["id"] for module in modules}) != len(modules):
        raise ValueError("模块标识不能重复。")
    return modules


def build_extension_result(
    module: ExtensionModuleDefinition, raw: object
) -> ExtensionModuleResult:
    """仅接受声明过的键及对应类型，按原声明顺序构造快照。

    Args:
        module: 管理员声明。
        raw: 模型输出的 JSON。

    Returns:
        可由两个报告渲染端共享的纯文本结构。

    Raises:
        ExtensionModuleRunError: 输出不满足声明。
    """
    if not is_string_mapping(raw):
        raise ExtensionModuleRunError("模型未返回结构化结果，请调整分析要求后重试。")
    fields: list[ExtensionFieldResult] = []
    try:
        for field in module["fields"]:
            value = raw.get(field["key"])
            if field["kind"] == "text" and isinstance(value, str):
                if len(value) > _MAX_VALUE_LENGTH or _UNSAFE_CHAR_RE.search(value):
                    raise ValueError
                parsed: str | list[str] = value.strip()
            elif field["kind"] == "list" and is_object_list(value):
                if len(value) > _MAX_LIST_ITEMS:
                    raise ValueError
                parsed = [
                    _bounded_text(item, "列表条目", _MAX_VALUE_LENGTH) for item in value
                ]
            else:
                raise ValueError
            fields.append({"label": field["label"], "value": parsed})
    except ValueError as exc:
        raise ExtensionModuleRunError(
            "模型结果缺少字段、类型不符或内容过长，请调整分析要求后重试。"
        ) from exc
    return {"id": module["id"], "title": module["title"], "fields": fields}


def parse_extension_results(raw: object) -> list[ExtensionModuleResult]:
    """读取纯文本历史快照，忽略损坏的模块但保留其他结果。

    Args:
        raw: 快照或报告上下文中的外部值。

    Returns:
        带有当时标题、标签及结果的数据。
    """
    results: list[ExtensionModuleResult] = []
    if not is_object_list(raw):
        return results
    for entry in raw[:MAX_EXTENSION_MODULES]:
        if not is_string_mapping(entry):
            continue
        try:
            module_id = _identifier(entry.get("id"), "模块标识")
            title = _bounded_text(entry.get("title"), "模块名称", 40)
            raw_fields = entry.get("fields")
            if (
                not is_object_list(raw_fields)
                or not 1 <= len(raw_fields) <= MAX_EXTENSION_FIELDS
            ):
                continue
            fields: list[ExtensionFieldResult] = []
            for item in raw_fields:
                if not is_string_mapping(item):
                    raise ValueError
                label = _bounded_text(item.get("label"), "字段名称", 40)
                value = item.get("value")
                if (
                    isinstance(value, str)
                    and len(value) <= _MAX_VALUE_LENGTH
                    and not _UNSAFE_CHAR_RE.search(value)
                ):
                    fields.append({"label": label, "value": value})
                elif is_object_list(value) and len(value) <= _MAX_LIST_ITEMS:
                    fields.append(
                        {
                            "label": label,
                            "value": [
                                _bounded_text(part, "列表条目", _MAX_VALUE_LENGTH)
                                for part in value
                            ],
                        }
                    )
                else:
                    raise ValueError
        except ValueError:
            continue
        results.append({"id": module_id, "title": title, "fields": fields})
    return results
