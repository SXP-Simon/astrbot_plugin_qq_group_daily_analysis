"""AstrBot QQ群聊分析插件 Web API 的 OpenAPI 3.1 规范提供器。

本模块构建并提供控制台所需的全量 REST 与 SSE 端点的 OpenAPI 3.1 契约定义。
"""

from __future__ import annotations

from pathlib import Path
from runpy import run_path
from typing import cast

if __package__:
    from .group_plan_spec import GROUP_SCHEMAS as _group_schemas
    from .managed_data_spec import FILE_PATHS as _file_paths
    from .managed_data_spec import FILE_SCHEMAS as _file_schemas
    from .managed_data_spec import RECORD_PATHS as _record_paths
    from .managed_data_spec import RECORD_SCHEMAS as _record_schemas
else:
    # 独立导出脚本不初始化插件包，避免依赖已启动的 AstrBot 宿主。

    _group_schemas = cast(
        "dict[str, object]",
        run_path(str(Path(__file__).with_name("group_plan_spec.py")))["GROUP_SCHEMAS"],
    )
    _managed_specs = run_path(str(Path(__file__).with_name("managed_data_spec.py")))
    _file_paths = cast("dict[str, object]", _managed_specs["FILE_PATHS"])
    _file_schemas = cast("dict[str, object]", _managed_specs["FILE_SCHEMAS"])
    _record_paths = cast("dict[str, object]", _managed_specs["RECORD_PATHS"])
    _record_schemas = cast("dict[str, object]", _managed_specs["RECORD_SCHEMAS"])


def generate_openapi_spec() -> dict[str, object]:
    """生成插件 Web API 的 OpenAPI 3.1 契约规范字典。

    Returns:
        dict[str, object]: 完整的 OpenAPI 3.1 契约规范字典对象。
    """
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "AstrBot QQ Group Daily Analysis Web API",
            "version": "5.6.4",
            "description": "REST API and data contract specification for AstrBot QQ Group Daily Analysis Dashboard",
        },
        "paths": {
            **_file_paths,
            **_record_paths,
            "/config/group-plans": {
                "post": {
                    "summary": "管理群聊范围、分析计划和临时调试",
                    "operationId": "manageGroupPlans",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/GroupPlanRequest"
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "计划和逐群判定结果",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "data"],
                                        "properties": {
                                            "status": {"const": "ok"},
                                            "data": {
                                                "$ref": "#/components/schemas/GroupPlanResponse"
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/config/comic-models": {
                "get": {
                    "summary": "只读查询通用生图可用的供应商/模型标识",
                    "operationId": "getComicModels",
                    "responses": {
                        "200": {
                            "description": "按通用生图配置顺序返回模型标识",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "data"],
                                        "properties": {
                                            "status": {"const": "ok"},
                                            "data": {
                                                "type": "array",
                                                "items": {"type": "string"},
                                            },
                                        },
                                    }
                                }
                            },
                        },
                        "503": {"description": "通用生图模型列表暂不可用"},
                    },
                },
            },
            "/config/host-llm": {
                "get": {
                    "summary": "只读查询宿主默认或群会话的模型配置",
                    "operationId": "getHostLlmConfig",
                    "parameters": [
                        {
                            "name": "platform_id",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "group_id",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "仅返回模型展示信息，不返回密钥或 Provider 原始配置",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "data"],
                                        "properties": {
                                            "status": {"const": "ok"},
                                            "data": {
                                                "$ref": "#/components/schemas/HostLlmConfig"
                                            },
                                        },
                                    }
                                }
                            },
                        },
                        "400": {"description": "会话参数不完整或无效"},
                        "503": {"description": "宿主配置暂不可读取"},
                    },
                },
            },
            "/data/incremental/batches": {
                "get": {
                    "summary": "按页读取群聊增量批次",
                    "operationId": "getIncrementalBatchPage",
                    "parameters": [
                        {
                            "name": "platform_id",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "group_id",
                            "in": "query",
                            "required": True,
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "page",
                            "in": "query",
                            "schema": {"type": "integer", "minimum": 1, "default": 1},
                        },
                        {
                            "name": "page_size",
                            "in": "query",
                            "schema": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 100,
                                "default": 20,
                            },
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "分页总数与页码来自同一次索引读取",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"const": "ok"},
                                            "data": {
                                                "$ref": "#/components/schemas/IncrementalBatchesResponse"
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        },
                        "400": {"description": "缺少群号或分页参数格式错误"},
                        "500": {"description": "批次读取失败或索引对应内容已变化"},
                    },
                },
            },
            "/config": {
                "get": {
                    "summary": "读取插件配置、表单定义和内容版本",
                    "operationId": "getPluginConfig",
                    "responses": {
                        "200": {
                            "description": "版本对应原始配置；表单中的默认方案可能经过补齐",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"const": "ok"},
                                            "data": {
                                                "type": "object",
                                                "properties": {
                                                    "config": {
                                                        "type": "object",
                                                        "additionalProperties": True,
                                                    },
                                                    "schema": {
                                                        "type": "object",
                                                        "additionalProperties": True,
                                                    },
                                                    "revision": {
                                                        "type": "string",
                                                        "pattern": "^[0-9a-f]{64}$",
                                                    },
                                                },
                                                "required": [
                                                    "config",
                                                    "schema",
                                                    "revision",
                                                ],
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        },
                        "500": {"description": "读取配置失败"},
                    },
                },
                "post": {
                    "summary": "保存配置，带版本时拒绝覆盖过期快照",
                    "operationId": "savePluginConfig",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "config": {
                                            "type": "object",
                                            "additionalProperties": True,
                                        },
                                        "revision": {
                                            "type": "string",
                                            "pattern": "^[0-9a-f]{64}$",
                                            "description": "可选，兼容旧调用方；WebUI 应传入最近读取或保存成功的版本",
                                        },
                                    },
                                    "required": ["config"],
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "配置保存成功，返回独立回执与新版本，避免页面桥接解包时丢失版本",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"const": "ok"},
                                            "message": {"type": "string"},
                                            "revision": {
                                                "type": "string",
                                                "pattern": "^[0-9a-f]{64}$",
                                            },
                                        },
                                        "required": ["status", "revision"],
                                    }
                                }
                            },
                        },
                        "400": {"description": "配置或版本格式无效"},
                        "409": {
                            "description": "配置已被其他页面或管理界面修改，须重新读取后保存"
                        },
                        "500": {"description": "配置保存失败"},
                    },
                },
            },
            "/config/downloads/cancel": {
                "post": {
                    "summary": "取消指定下载，保留已经完成的文件",
                    "operationId": "cancelDownload",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["download_id"],
                                    "properties": {
                                        "download_id": {
                                            "type": "string",
                                            "format": "uuid",
                                        }
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "取消已确认，网络连接及临时文件已清理",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "data"],
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "object",
                                                "required": [
                                                    "download_id",
                                                    "cancelled",
                                                ],
                                                "properties": {
                                                    "download_id": {"type": "string"},
                                                    "cancelled": {"type": "boolean"},
                                                },
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/config/downloads/progress": {
                "post": {
                    "summary": "读取当前下载的来源、字节数和等待时长",
                    "operationId": "getDownloadProgress",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["download_id"],
                                    "properties": {
                                        "download_id": {
                                            "type": "string",
                                            "format": "uuid",
                                        }
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "当前进度；请求未启动或已结束时为 null",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "data"],
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "object",
                                                "nullable": True,
                                                "required": [
                                                    "name",
                                                    "url",
                                                    "received",
                                                    "total",
                                                    "phase",
                                                    "elapsed_seconds",
                                                    "idle_seconds",
                                                ],
                                                "properties": {
                                                    "name": {"type": "string"},
                                                    "url": {"type": "string"},
                                                    "received": {
                                                        "type": "integer",
                                                        "minimum": 0,
                                                    },
                                                    "total": {
                                                        "type": "integer",
                                                        "nullable": True,
                                                    },
                                                    "phase": {
                                                        "type": "string",
                                                        "enum": [
                                                            "connecting",
                                                            "downloading",
                                                            "validating",
                                                        ],
                                                    },
                                                    "elapsed_seconds": {
                                                        "type": "number"
                                                    },
                                                    "idle_seconds": {"type": "number"},
                                                },
                                            },
                                        },
                                    }
                                }
                            },
                        },
                        "400": {"description": "无效下载标识"},
                    },
                },
            },
            "/config/template-resources": {
                "get": {
                    "summary": "查询内置主题的本地素材",
                    "operationId": "getTemplateResources",
                    "responses": {
                        "200": {
                            "description": "仅查询本地资源，不联网",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "data"],
                                        "properties": {
                                            "status": {"const": "ok"},
                                            "data": {
                                                "$ref": "#/components/schemas/TemplateResourceStatus"
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/config/template-resources/download": {
                "post": {
                    "summary": "从选定CDN补齐一个固定素材",
                    "operationId": "downloadTemplateResource",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["name", "cdn_base_url"],
                                    "properties": {
                                        "download_id": {
                                            "type": "string",
                                            "format": "uuid",
                                        },
                                        "name": {"type": "string"},
                                        "cdn_base_url": {"type": "string"},
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "素材已就绪，已存在则不联网",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "data"],
                                        "properties": {
                                            "status": {"const": "ok"},
                                            "data": {
                                                "$ref": "#/components/schemas/TemplateResourceFile"
                                            },
                                        },
                                    }
                                }
                            },
                        },
                        "400": {"description": "非法CDN或不在清单中的资源名"},
                        "502": {"description": "下载失败，可切换CDN重试；已有资源保留"},
                    },
                }
            },
            "/config/typst-fonts": {
                "get": {
                    "summary": "读取受管理的 Typst 字体状态",
                    "operationId": "getTypstFonts",
                    "responses": {
                        "200": {
                            "description": "字体状态",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/TypstFontStatus"
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/config/typst-fonts/download": {
                "post": {
                    "summary": "按模板或完整预设下载字体到插件自己的 data 目录",
                    "operationId": "downloadTypstFonts",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "download_id": {
                                            "type": "string",
                                            "format": "uuid",
                                        },
                                        "name": {
                                            "type": "string",
                                            "maxLength": 128,
                                            "description": "逐文件下载的预设文件名，必须属于所选模板",
                                        },
                                        "cdn_base_url": {
                                            "type": "string",
                                            "maxLength": 2048,
                                        },
                                        "source": {
                                            "type": "string",
                                            "enum": ["cdn", "github"],
                                            "default": "cdn",
                                            "description": "CDN 优先（大字库固定来源直连），或全部使用 GitHub Raw",
                                        },
                                        "theme": {
                                            "type": "string",
                                            "minLength": 1,
                                            "maxLength": 64,
                                            "description": "内置模板名称；省略则下载全部预设字体",
                                        },
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "字体状态",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/TypstFontStatus"
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        },
                        "400": {"description": "无效模板或 CDN 地址"},
                        "409": {"description": "字体正在下载"},
                        "502": {"description": "下载未完成，已成功的文件会保留"},
                    },
                }
            },
            "/config/test-t2i": {
                "post": {
                    "summary": "按当前渲染方案测试 AstrBot 或自定义 T2I，不生成分析报告",
                    "operationId": "testT2i",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/T2iProbeRequest"
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "经校验的图片与耗时，不保存配置或报告",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string", "const": "ok"},
                                            "data": {
                                                "$ref": "#/components/schemas/T2iProbe"
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        },
                        "400": {"description": "服务配置无效"},
                        "502": {"description": "服务连接、鉴权、超时或图片校验失败"},
                        "503": {"description": "AstrBot 渲染接口尚未就绪"},
                    },
                },
            },
            "/config/test-template-cdn": {
                "post": {
                    "summary": "从插件服务器通过 HEAD 检查 GitHub 和 npm 资源链接",
                    "operationId": "testTemplateCdn",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/TemplateCdnProbeRequest"
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "仅返回 HEAD 可访问性检测结果，不下载正文；所有返回的 checks 均通过时 usable 才为 true",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/TemplateCdnProbe"
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        },
                        "400": {"description": "Invalid CDN root address"},
                        "500": {"description": "Unexpected probe error"},
                    },
                },
            },
            "/tasks/active": {
                "get": {
                    "summary": "Get active running analysis tasks",
                    "operationId": "getActiveTasks",
                    "responses": {
                        "200": {
                            "description": "Active tasks list",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "array",
                                                "items": {
                                                    "$ref": "#/components/schemas/ActiveTask"
                                                },
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/tasks/cancel": {
                "post": {
                    "summary": "Cancel an active analysis task",
                    "operationId": "cancelTask",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"task_id": {"type": "string"}},
                                    "required": ["task_id"],
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "Cancellation result",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "message": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/tasks/trigger": {
                "post": {
                    "summary": "Trigger an analysis task manually",
                    "operationId": "triggerTask",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "group_id": {"type": "string"},
                                        "group_name": {"type": "string"},
                                        "platform": {"type": "string"},
                                        "trigger_type": {"type": "string"},
                                        "template_id": {"type": "string"},
                                    },
                                    "required": ["group_id"],
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "Trigger task result",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "task_id": {"type": "string"},
                                            "message": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/tasks/{trace_id}/resume": {
                "post": {
                    "summary": "Resume an analysis task from checkpoint",
                    "operationId": "resumeTask",
                    "parameters": [
                        {
                            "name": "trace_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "Resume result",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "task_id": {"type": "string"},
                                            "message": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/data/incremental/groups": {
                "get": {
                    "tags": ["Data"],
                    "summary": "按平台区分的增量群聊目录",
                    "responses": {
                        "200": {
                            "description": "群聊目录",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/IncrementalGroupDirectory"
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/data/checkpoints": {
                "get": {
                    "tags": ["Data"],
                    "summary": "分页查询有效阶段快照",
                    "parameters": [
                        {
                            "name": "group_id",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "platform",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "date_str",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "stage_name",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "trace_id",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "limit",
                            "in": "query",
                            "schema": {"type": "integer", "minimum": 1},
                        },
                        {
                            "name": "offset",
                            "in": "query",
                            "schema": {"type": "integer", "minimum": 0},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "查询结果",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/CheckpointsListResponse"
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/data/checkpoints/groups": {
                "get": {
                    "tags": ["Data"],
                    "summary": "有效阶段快照的群聊身份",
                    "responses": {
                        "200": {
                            "description": "查询结果",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "object",
                                                "properties": {
                                                    "groups": {
                                                        "type": "array",
                                                        "items": {"type": "string"},
                                                    },
                                                    "sessions": {
                                                        "type": "array",
                                                        "items": {
                                                            "$ref": "#/components/schemas/GroupItem"
                                                        },
                                                    },
                                                },
                                                "required": ["groups", "sessions"],
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/traces": {
                "get": {
                    "summary": "List execution traces with filters",
                    "operationId": "listTraces",
                    "parameters": [
                        {
                            "name": "platform",
                            "in": "query",
                            "schema": {"type": "string"},
                            "description": "按记录中的平台标识筛选；不传表示全部，空字符串表示未记录平台",
                        },
                        {
                            "name": "group_id",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "status",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "trigger_type",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "limit",
                            "in": "query",
                            "schema": {"type": "integer", "default": 20},
                        },
                        {
                            "name": "offset",
                            "in": "query",
                            "schema": {"type": "integer", "default": 0},
                        },
                        {"name": "search", "in": "query", "schema": {"type": "string"}},
                        {
                            "name": "start_time",
                            "in": "query",
                            "schema": {"type": "number"},
                        },
                        {
                            "name": "end_time",
                            "in": "query",
                            "schema": {"type": "number"},
                        },
                        {
                            "name": "sort_by",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "sort_order",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "before_time",
                            "in": "query",
                            "schema": {"type": "number"},
                        },
                        {
                            "name": "before_id",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "List of traces",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "object",
                                                "properties": {
                                                    "items": {
                                                        "type": "array",
                                                        "items": {
                                                            "$ref": "#/components/schemas/TraceRecord"
                                                        },
                                                    },
                                                    "total": {"type": "integer"},
                                                    "has_more": {"type": "boolean"},
                                                },
                                                "required": ["items", "total"],
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/traces/{trace_id}/acknowledgement": {
                "post": {
                    "summary": "保存或撤销任务提醒的知晓状态",
                    "operationId": "acknowledgeTrace",
                    "parameters": [
                        {
                            "name": "trace_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["acknowledged"],
                                    "properties": {"acknowledged": {"type": "boolean"}},
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "知晓状态已保存",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "object",
                                                "required": [
                                                    "trace_id",
                                                    "acknowledged_at",
                                                ],
                                                "properties": {
                                                    "trace_id": {"type": "string"},
                                                    "acknowledged_at": {
                                                        "type": "number",
                                                        "nullable": True,
                                                    },
                                                },
                                            },
                                        },
                                    }
                                }
                            },
                        },
                        "400": {"description": "请求格式无效"},
                        "404": {"description": "任务不存在"},
                        "409": {"description": "任务尚未结束"},
                        "500": {"description": "保存失败"},
                    },
                },
            },
            "/traces/{trace_id}": {
                "get": {
                    "summary": "Get full trace details with spans and metrics",
                    "operationId": "getTraceDetail",
                    "parameters": [
                        {
                            "name": "trace_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "missing_ok",
                            "in": "query",
                            "description": "Return null instead of HTTP 404 for a missing trace.",
                            "schema": {"type": "string", "enum": ["1"]},
                        },
                    ],
                    "responses": {
                        "404": {"description": "Trace not found"},
                        "200": {
                            "description": "Trace details",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "anyOf": [
                                                    {
                                                        "$ref": "#/components/schemas/TraceRecord"
                                                    },
                                                    {"type": "null"},
                                                ]
                                            },
                                        },
                                    }
                                }
                            },
                        },
                    },
                }
            },
            "/metrics/summary": {
                "get": {
                    "summary": "Get KPI and token metrics summary",
                    "operationId": "getMetricsSummary",
                    "responses": {
                        "200": {
                            "description": "Metrics summary",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/MetricsSummary"
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/metrics/trends": {
                "get": {
                    "summary": "Get time-series trends with hour/day granularity",
                    "operationId": "getAnalyticsTrends",
                    "parameters": [
                        {
                            "name": "granularity",
                            "in": "query",
                            "schema": {
                                "type": "string",
                                "enum": ["day", "hour"],
                                "default": "day",
                            },
                        },
                        {
                            "name": "range_count",
                            "in": "query",
                            "schema": {"type": "integer", "default": 7},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "Trends data points",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/AnalyticsTrendsResponse"
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/group-directory": {
                "get": {
                    "summary": "获取群聊和缓存概况",
                    "operationId": "getGroupDirectory",
                    "parameters": [
                        {
                            "name": "view",
                            "in": "query",
                            "schema": {"type": "string", "enum": ["compact"]},
                            "description": "先返回目录，按页补查缓存",
                        },
                        {
                            "name": "platform",
                            "in": "query",
                            "schema": {"type": "string"},
                            "description": "仅重试指定实例的轻量目录",
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "操作成功",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/GroupDirectory"
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/group-directory/history": {
                "post": {
                    "summary": "补查已发现且有授权的会话缓存",
                    "operationId": "getGroupDirectoryHistory",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "required": ["targets"],
                                    "properties": {
                                        "targets": {
                                            "type": "array",
                                            "minItems": 1,
                                            "maxItems": 4,
                                            "items": {
                                                "type": "object",
                                                "required": ["platform", "group_id"],
                                                "properties": {
                                                    "platform": {"type": "string"},
                                                    "group_id": {"type": "string"},
                                                },
                                            },
                                        }
                                    },
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "各会话统计结果",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "object",
                                                "properties": {
                                                    "groups": {
                                                        "type": "array",
                                                        "items": {
                                                            "$ref": "#/components/schemas/GroupHistorySummary"
                                                        },
                                                    }
                                                },
                                                "required": ["groups"],
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/group-directory/manage": {
                "post": {
                    "summary": "登记、移除或检测群聊",
                    "operationId": "manageGroupDirectory",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/GroupDirectoryCommand"
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "操作成功",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "oneOf": [
                                                    {
                                                        "type": "object",
                                                        "properties": {
                                                            "saved": {"type": "boolean"}
                                                        },
                                                        "required": ["saved"],
                                                    },
                                                    {
                                                        "type": "object",
                                                        "properties": {
                                                            "setting": {
                                                                "type": "string",
                                                                "enum": [
                                                                    "all",
                                                                    "only_mention",
                                                                    "mention_and_context",
                                                                    "history_available",
                                                                    "history_empty",
                                                                    "channel_allowed",
                                                                    "privacy_on",
                                                                    "privacy_off",
                                                                    "administrator",
                                                                    "denied",
                                                                    "not_member",
                                                                    "rate_limited",
                                                                    "not_found",
                                                                    "auth_failed",
                                                                    "timeout",
                                                                    "unknown",
                                                                    "unsupported",
                                                                ],
                                                            },
                                                            "group_name": {
                                                                "type": "string"
                                                            },
                                                        },
                                                        "required": [
                                                            "setting",
                                                            "group_name",
                                                        ],
                                                    },
                                                ]
                                            },
                                        },
                                        "required": ["status", "data"],
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/groups": {
                "get": {
                    "summary": "Get distinct groups list",
                    "operationId": "getDistinctGroups",
                    "parameters": [
                        {
                            "name": "by_session",
                            "in": "query",
                            "schema": {"type": "boolean"},
                        },
                        {
                            "name": "qq_platform_id",
                            "in": "query",
                            "description": "指定 QQ 官方机器人实例时，仅返回该实例已登记且有分析权限的群，忽略 by_session。",
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "历史群聊或指定 QQ 官方机器人已登记群聊的标识、名称和平台实例",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "array",
                                                "items": {
                                                    "$ref": "#/components/schemas/GroupItem"
                                                },
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/platforms": {
                "get": {
                    "summary": "Get connected bot platforms",
                    "operationId": "getConnectedPlatforms",
                    "responses": {
                        "200": {
                            "description": "List of connected platforms",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "array",
                                                "items": {
                                                    "$ref": "#/components/schemas/ConnectedPlatform"
                                                },
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/reports/history": {
                "get": {
                    "summary": "Get generated report image history",
                    "operationId": "getReportHistory",
                    "parameters": [
                        {
                            "name": "report_type",
                            "in": "query",
                            "schema": {
                                "type": "string",
                                "enum": ["comic", "html", "image"],
                            },
                            "description": "按报告类型筛选；省略时显示全部",
                        },
                        {
                            "name": "platform",
                            "in": "query",
                            "schema": {"type": "string"},
                            "description": "按记录中的平台标识筛选；不传表示全部，空字符串表示未记录平台",
                        },
                        {
                            "name": "limit",
                            "in": "query",
                            "schema": {"type": "integer", "default": 20},
                        },
                        {
                            "name": "offset",
                            "in": "query",
                            "schema": {"type": "integer", "default": 0},
                        },
                        {
                            "name": "group_id",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "search",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                        {
                            "name": "start_time",
                            "in": "query",
                            "schema": {"type": "number"},
                        },
                        {
                            "name": "end_time",
                            "in": "query",
                            "schema": {"type": "number"},
                        },
                        {
                            "name": "sort_order",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "List of reports",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "object",
                                                "properties": {
                                                    "items": {
                                                        "type": "array",
                                                        "items": {
                                                            "$ref": "#/components/schemas/ReportItem"
                                                        },
                                                    },
                                                    "total": {"type": "integer"},
                                                    "limit": {"type": "integer"},
                                                    "offset": {"type": "integer"},
                                                },
                                                "required": ["items", "total"],
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/reports/templates": {
                "get": {
                    "summary": "Get available report visual templates",
                    "operationId": "getReportTemplates",
                    "parameters": [
                        {
                            "name": "render_format",
                            "in": "query",
                            "schema": {
                                "type": "string",
                                "enum": ["all", "configured", "image", "html"],
                                "default": "all",
                            },
                            "description": "按当前首选渲染引擎与目标输出格式筛选；all 返回全部入口能力",
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "List of templates",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "array",
                                                "items": {
                                                    "$ref": "#/components/schemas/ReportTemplateItem"
                                                },
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/logs": {
                "get": {
                    "summary": "Get live plugin logs with filters",
                    "operationId": "getPluginLogs",
                    "parameters": [
                        {"name": "level", "in": "query", "schema": {"type": "string"}},
                        {"name": "tag", "in": "query", "schema": {"type": "string"}},
                        {
                            "name": "search",
                            "in": "query",
                            "schema": {"type": "string"},
                        },
                    ],
                    "responses": {
                        "200": {
                            "description": "Logs list and tags",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/PluginLogResponse"
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/plugin-data/overview": {
                "get": {
                    "summary": "Get size overview for each data partition",
                    "operationId": "getPluginDataOverview",
                    "responses": {
                        "200": {
                            "description": "Storage overview",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/PluginDataOverview"
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/plugin-data/database/status": {
                "get": {
                    "summary": "获取链路与快照数据库占用统计与生效维护策略",
                    "operationId": "getTraceDatabaseStatus",
                    "responses": {
                        "200": {
                            "description": "数据库占用统计与维护策略",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "data"],
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/TraceDatabaseStatus"
                                            },
                                        },
                                    }
                                }
                            },
                        },
                        "503": {"description": "存储维护服务尚未初始化"},
                    },
                }
            },
            "/plugin-data/database/maintain": {
                "post": {
                    "summary": "执行数据库过期清理、历史提示词瘦身或磁盘空间回收",
                    "operationId": "maintainTraceDatabase",
                    "requestBody": {
                        "required": False,
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/TraceDatabaseMaintainRequest"
                                }
                            }
                        },
                    },
                    "responses": {
                        "200": {
                            "description": "维护执行结果与更新后的数据库状态",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "data"],
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/TraceDatabaseMaintainResult"
                                            },
                                        },
                                    }
                                }
                            },
                        },
                        "400": {"description": "维护参数格式无效"},
                        "503": {"description": "存储维护服务尚未初始化"},
                    },
                }
            },
            "/plugin-data/config-backups": {
                "get": {
                    "summary": "List configuration backups",
                    "operationId": "getConfigBackups",
                    "responses": {
                        "200": {
                            "description": "Backup list",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "type": "object",
                                                "properties": {
                                                    "items": {
                                                        "type": "array",
                                                        "items": {
                                                            "$ref": "#/components/schemas/ConfigBackupInfo"
                                                        },
                                                    }
                                                },
                                                "required": ["items"],
                                            },
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/plugin-data/config-backups/detail": {
                "get": {
                    "summary": "Read an original JSON configuration backup",
                    "operationId": "getConfigBackup",
                    "parameters": [
                        {
                            "in": "query",
                            "name": "filename",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "Backup JSON",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {
                                            "status": {"type": "string"},
                                            "data": {
                                                "$ref": "#/components/schemas/ConfigBackupDetail"
                                            },
                                        },
                                    }
                                }
                            },
                        },
                        "400": {"description": "Invalid backup or filename"},
                        "404": {"description": "Backup no longer exists"},
                    },
                }
            },
            "/openapi.json": {
                "get": {
                    "summary": "Get OpenAPI 3.1 specification for the plugin Web API",
                    "operationId": "getOpenApiSpec",
                    "responses": {
                        "200": {
                            "description": "OpenAPI 3.1 specification JSON",
                            "content": {
                                "application/json": {"schema": {"type": "object"}}
                            },
                        }
                    },
                }
            },
        },
        "components": {
            "schemas": {
                **_file_schemas,
                **_group_schemas,
                **_record_schemas,
                "CircuitBreakerSnapshot": {
                    "type": "object",
                    "required": [
                        "state",
                        "failure_count",
                        "failure_threshold",
                        "recovery_timeout_seconds",
                        "retry_after_seconds",
                    ],
                    "properties": {
                        "state": {
                            "type": "string",
                            "enum": ["CLOSED", "OPEN", "HALF_OPEN"],
                        },
                        "failure_count": {"type": "integer", "minimum": 0},
                        "failure_threshold": {"type": "integer", "minimum": 1},
                        "recovery_timeout_seconds": {"type": "integer", "minimum": 0},
                        "retry_after_seconds": {"type": "number", "minimum": 0},
                    },
                },
                "HostLlmProvider": {
                    "type": "object",
                    "required": ["id", "name", "model", "available"],
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "model": {"type": "string"},
                        "available": {"type": "boolean"},
                        "provider": {"type": "string"},
                    },
                },
                "HostLlmConfig": {
                    "type": "object",
                    "required": ["primary_id", "fallback_ids", "providers"],
                    "properties": {
                        "primary_id": {"type": ["string", "null"]},
                        "fallback_ids": {"type": "array", "items": {"type": "string"}},
                        "providers": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/HostLlmProvider"},
                        },
                    },
                },
                "GroupHistoryStatus": {
                    "type": ["string", "null"],
                    "enum": ["pending", "ok", "timeout", "failed", "unavailable", None],
                },
                "GroupHistorySummary": {
                    "type": "object",
                    "properties": {
                        "platform": {"type": "string"},
                        "group_id": {"type": "string"},
                        "today": {"type": ["integer", "null"]},
                        "last_at": {"type": ["number", "null"]},
                        "history_status": {
                            "$ref": "#/components/schemas/GroupHistoryStatus"
                        },
                    },
                    "required": [
                        "platform",
                        "group_id",
                        "today",
                        "last_at",
                        "history_status",
                    ],
                },
                "GroupDirectoryItem": {
                    "type": "object",
                    "properties": {
                        "platform": {"type": "string"},
                        "platform_type": {"type": "string"},
                        "group_id": {"type": "string"},
                        "group_name": {"type": "string"},
                        "manual": {"type": "boolean"},
                        "discovered": {"type": "boolean"},
                        "history_status": {
                            "$ref": "#/components/schemas/GroupHistoryStatus"
                        },
                        "plugin_enabled": {
                            "type": "boolean",
                            "description": "宿主是否为该会话启用插件，旧版响应可能省略",
                        },
                        "allowed": {"type": "boolean"},
                        "auto": {"type": ["boolean", "null"]},
                        "saving": {"type": "boolean"},
                        "today": {
                            "type": ["integer", "null"],
                            "description": "今日缓存数量，201 表示超过 200，空值表示未读取",
                        },
                        "last_at": {"type": ["number", "null"]},
                    },
                    "required": [
                        "platform",
                        "platform_type",
                        "group_id",
                        "group_name",
                        "manual",
                        "discovered",
                        "allowed",
                        "auto",
                        "saving",
                        "today",
                        "last_at",
                    ],
                },
                "GroupDirectory": {
                    "type": "object",
                    "properties": {
                        "groups": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/GroupDirectoryItem"
                            },
                        },
                        "issues": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "platform": {"type": "string"},
                                    "code": {
                                        "type": "string",
                                        "enum": ["timeout", "failed"],
                                    },
                                    "hint": {"type": "string"},
                                },
                                "required": ["platform", "code", "hint"],
                            },
                        },
                        "failed_platforms": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "qq_platforms": {"type": "array", "items": {"type": "string"}},
                        "warnings": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["groups", "qq_platforms", "warnings"],
                },
                "GroupDirectoryCommand": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["register", "remove", "check"],
                        },
                        "platform": {"type": "string"},
                        "group_id": {"type": "string"},
                    },
                    "required": ["action", "platform", "group_id"],
                },
                "GroupItem": {
                    "type": "object",
                    "properties": {
                        "group_id": {"type": "string", "minLength": 1},
                        "group_name": {"type": "string"},
                        "platform": {"type": "string"},
                    },
                    "required": ["group_id", "group_name", "platform"],
                },
                "TemplateResourceFile": {
                    "type": "object",
                    "required": ["name", "available"],
                    "properties": {
                        "name": {"type": "string"},
                        "available": {"type": "boolean"},
                    },
                },
                "TemplateResourceGroup": {
                    "type": "object",
                    "required": ["theme", "files"],
                    "properties": {
                        "theme": {"type": "string"},
                        "files": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/TemplateResourceFile"
                            },
                        },
                    },
                },
                "TemplateResourceStatus": {
                    "type": "object",
                    "required": ["directory", "groups"],
                    "properties": {
                        "directory": {"type": "string"},
                        "groups": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/TemplateResourceGroup"
                            },
                        },
                    },
                },
                "TypstFontStatus": {
                    "type": "object",
                    "properties": {
                        "presets": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/TypstFontPreset"},
                        },
                        "directory": {"type": "string"},
                        "files": {"type": "array", "items": {"type": "string"}},
                        "missing": {"type": "array", "items": {"type": "string"}},
                        "ready": {"type": "boolean"},
                        "groups": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/TypstFontGroup"},
                        },
                    },
                    "required": ["directory", "files", "missing", "ready"],
                },
                "TypstFontGroup": {
                    "type": "object",
                    "properties": {
                        "theme": {"type": "string"},
                        "required": {"type": "array", "items": {"type": "string"}},
                        "missing": {"type": "array", "items": {"type": "string"}},
                        "ready": {"type": "boolean"},
                    },
                    "required": ["theme", "required", "missing", "ready"],
                },
                "TypstFontPreset": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "download_url": {"type": "string", "format": "uri"},
                        "upstream_url": {"type": "string", "format": "uri"},
                        "cdn_path": {"type": "string", "nullable": True},
                    },
                    "required": ["name", "download_url", "upstream_url", "cdn_path"],
                },
                "T2iProbeRequest": {
                    "type": "object",
                    "properties": {
                        "render_service": {
                            "type": "string",
                            "enum": ["astrbot", "custom", "typst"],
                            "default": "custom",
                        },
                        "group_id": {"type": "string", "maxLength": 256},
                        "platform_id": {"type": "string", "maxLength": 256},
                        "service_endpoint": {
                            "type": "string",
                            "maxLength": 2048,
                            "description": "自定义方案的服务地址，省略时使用 http://127.0.0.1:8999/text2img",
                        },
                        "service_token": {
                            "type": "string",
                            "maxLength": 4096,
                            "writeOnly": True,
                        },
                        "raster_ppi": {
                            "type": "integer",
                            "enum": [144, 180, 216],
                            "description": "Typst 导出密度，版心不变，最高成品宽 1410px",
                        },
                        "timeout": {
                            "type": "integer",
                            "minimum": 1000,
                            "maximum": 300000,
                            "default": 20000,
                        },
                        "request_timeout": {
                            "type": "integer",
                            "minimum": 1000,
                            "maximum": 300000,
                            "description": "自定义方案的请求等待上限，省略时为 40000 毫秒",
                        },
                    },
                },
                "T2iProbe": {
                    "type": "object",
                    "properties": {
                        "image_data_url": {
                            "type": "string",
                            "pattern": "^data:image/(png|jpeg);base64,[A-Za-z0-9+/]+={0,2}$",
                        },
                        "elapsed_ms": {"type": "number", "minimum": 0},
                    },
                    "required": ["image_data_url", "elapsed_ms"],
                },
                "TemplateCdnProbeRequest": {
                    "type": "object",
                    "properties": {"base_url": {"type": "string", "maxLength": 2048}},
                    "required": ["base_url"],
                },
                "TemplateCdnCheck": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "label": {"type": "string"},
                        "description": {"type": "string"},
                        "kind": {"type": "string", "enum": ["gh", "npm"]},
                        "url": {"type": "string"},
                        "success": {"type": "boolean"},
                        "status_code": {"type": ["integer", "null"]},
                        "elapsed_ms": {"type": "number", "minimum": 0},
                        "error": {"type": ["string", "null"]},
                    },
                    "required": [
                        "id",
                        "label",
                        "description",
                        "kind",
                        "url",
                        "success",
                        "status_code",
                        "elapsed_ms",
                        "error",
                    ],
                },
                "TemplateCdnProbe": {
                    "type": "object",
                    "properties": {
                        "base_url": {"type": "string"},
                        "usable": {"type": "boolean"},
                        "checks": {
                            "type": "array",
                            "minItems": 2,
                            "items": {"$ref": "#/components/schemas/TemplateCdnCheck"},
                        },
                    },
                    "required": ["base_url", "usable", "checks"],
                },
                "ActiveTask": {
                    "type": "object",
                    "properties": {
                        "task_id": {"type": "string"},
                        "group_id": {"type": "string"},
                        "group_name": {"type": "string"},
                        "platform": {"type": "string"},
                        "trigger_type": {"type": "string"},
                        "current_stage": {"type": "string"},
                        "started_at": {"type": "number"},
                        "duration_s": {"type": "number"},
                        "last_heartbeat": {"type": "number"},
                    },
                    "required": [
                        "task_id",
                        "group_id",
                        "group_name",
                        "platform",
                        "trigger_type",
                        "current_stage",
                        "started_at",
                        "duration_s",
                        "last_heartbeat",
                    ],
                },
                "ConnectedPlatform": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "display_name": {"type": "string"},
                        "type": {"type": "string"},
                        "label": {"type": "string"},
                    },
                    "required": ["id", "display_name", "type", "label"],
                },
                "TraceSpan": {
                    "type": "object",
                    "properties": {
                        "span_id": {"type": "string"},
                        "trace_id": {"type": "string"},
                        "stage_name": {"type": "string"},
                        "status": {"type": "string"},
                        "started_at": {"type": "number"},
                        "duration_ms": {"type": "number", "nullable": True},
                        "start_memory_mb": {"type": "number", "nullable": True},
                        "end_memory_mb": {"type": "number", "nullable": True},
                        "delta_memory_mb": {"type": "number", "nullable": True},
                        "payload": {"type": "object", "additionalProperties": True},
                    },
                    "required": [
                        "span_id",
                        "trace_id",
                        "stage_name",
                        "status",
                        "started_at",
                        "payload",
                    ],
                },
                "ContextMetrics": {
                    "type": "object",
                    "properties": {
                        "trace_id": {"type": "string"},
                        "raw_message_count": {"type": "number"},
                        "cleaned_message_count": {"type": "number"},
                        "compression_ratio": {"type": "number"},
                        "incremental_batches": {"type": "number"},
                        "window_size": {"type": "number"},
                    },
                    "required": [
                        "trace_id",
                        "raw_message_count",
                        "cleaned_message_count",
                        "compression_ratio",
                        "incremental_batches",
                        "window_size",
                    ],
                },
                "TokenUsage": {
                    "type": "object",
                    "properties": {
                        "trace_id": {"type": "string"},
                        "prompt_tokens": {"type": "number"},
                        "completion_tokens": {"type": "number"},
                        "total_tokens": {"type": "number"},
                        "estimated_cost": {"type": "number"},
                        "per_analyzer": {
                            "type": "object",
                            "additionalProperties": {
                                "type": "object",
                                "properties": {
                                    "prompt_tokens": {"type": "number"},
                                    "completion_tokens": {"type": "number"},
                                    "total_tokens": {"type": "number"},
                                },
                                "required": [
                                    "prompt_tokens",
                                    "completion_tokens",
                                    "total_tokens",
                                ],
                            },
                        },
                    },
                    "required": [
                        "trace_id",
                        "prompt_tokens",
                        "completion_tokens",
                        "total_tokens",
                        "estimated_cost",
                        "per_analyzer",
                    ],
                },
                "PerformanceMetrics": {
                    "type": "object",
                    "properties": {
                        "trace_id": {"type": "string", "nullable": True},
                        "init_memory_mb": {"type": "number"},
                        "peak_memory_mb": {"type": "number"},
                        "final_memory_mb": {"type": "number"},
                        "delta_memory_mb": {"type": "number"},
                        "metrics_extra": {
                            "type": "object",
                            "additionalProperties": True,
                        },
                    },
                    "required": [
                        "init_memory_mb",
                        "peak_memory_mb",
                        "final_memory_mb",
                        "delta_memory_mb",
                    ],
                },
                "TraceRecord": {
                    "type": "object",
                    "properties": {
                        "trace_id": {"type": "string"},
                        "group_id": {"type": "string"},
                        "group_name": {"type": "string"},
                        "platform": {"type": "string"},
                        "trigger_type": {"type": "string"},
                        "status": {
                            "type": "string",
                            "enum": [
                                "pending",
                                "running",
                                "succeeded",
                                "completed",
                                "warning",
                                "failed",
                                "aborted",
                                "cancelled",
                                "skipped",
                            ],
                        },
                        "started_at": {"type": "number"},
                        "completed_at": {"type": "number", "nullable": True},
                        "duration_ms": {"type": "number", "nullable": True},
                        "error_stage": {"type": "string", "nullable": True},
                        "error_message": {"type": "string", "nullable": True},
                        "stack_trace": {"type": "string", "nullable": True},
                        "acknowledged_at": {"type": "number", "nullable": True},
                        "extra": {"type": "object", "additionalProperties": True},
                        "total_tokens": {"type": "number", "nullable": True},
                        "estimated_cost": {"type": "number", "nullable": True},
                        "raw_message_count": {"type": "number", "nullable": True},
                        "cleaned_message_count": {"type": "number", "nullable": True},
                        "compression_ratio": {"type": "number", "nullable": True},
                        "current_stage": {"type": "string", "nullable": True},
                        "spans": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/TraceSpan"},
                        },
                        "context_metrics": {
                            "$ref": "#/components/schemas/ContextMetrics",
                            "nullable": True,
                        },
                        "token_usage": {
                            "$ref": "#/components/schemas/TokenUsage",
                            "nullable": True,
                        },
                        "performance_metrics": {
                            "$ref": "#/components/schemas/PerformanceMetrics",
                            "nullable": True,
                        },
                        "report_files": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "filename": {"type": "string"},
                                    "path": {"type": "string"},
                                    "format": {"type": "string"},
                                    "report_type": {"type": "string"},
                                    "size_bytes": {"type": "number"},
                                    "created_at": {"type": "number"},
                                },
                            },
                        },
                    },
                    "required": [
                        "trace_id",
                        "group_id",
                        "group_name",
                        "platform",
                        "trigger_type",
                        "status",
                        "started_at",
                    ],
                },
                "AnalyticsTrendPoint": {
                    "type": "object",
                    "properties": {
                        "date": {"type": "string"},
                        "date_full": {"type": "string"},
                        "timestamp": {"type": "number"},
                        "request_count": {"type": "number"},
                        "succeeded_count": {"type": "number"},
                        "failed_count": {"type": "number"},
                        "prompt_tokens": {"type": "number"},
                        "completion_tokens": {"type": "number"},
                        "total_tokens": {"type": "number"},
                        "estimated_cost": {"type": "number"},
                    },
                    "required": [
                        "date",
                        "date_full",
                        "timestamp",
                        "request_count",
                        "succeeded_count",
                        "failed_count",
                        "prompt_tokens",
                        "completion_tokens",
                        "total_tokens",
                        "estimated_cost",
                    ],
                },
                "ProviderBreakdownItem": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "total_tokens": {"type": "number"},
                        "request_count": {"type": "number"},
                    },
                    "required": ["name", "total_tokens", "request_count"],
                },
                "ModelBreakdownItem": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "total_tokens": {"type": "number"},
                        "request_count": {"type": "number"},
                    },
                    "required": ["name", "total_tokens", "request_count"],
                },
                "AnalyticsTrendsResponse": {
                    "type": "object",
                    "properties": {
                        "granularity": {"type": "string", "enum": ["day", "hour"]},
                        "range_count": {"type": "number"},
                        "points": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/AnalyticsTrendPoint"
                            },
                        },
                        "provider_breakdown": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/ProviderBreakdownItem"
                            },
                        },
                        "model_breakdown": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/ModelBreakdownItem"
                            },
                        },
                    },
                    "required": [
                        "granularity",
                        "range_count",
                        "points",
                        "provider_breakdown",
                        "model_breakdown",
                    ],
                },
                "LlmRuntimeSnapshot": {
                    "type": "object",
                    "required": ["captured_at", "circuits"],
                    "properties": {
                        "captured_at": {"type": "number"},
                        "circuits": {
                            "type": "object",
                            "additionalProperties": {
                                "$ref": "#/components/schemas/CircuitBreakerSnapshot"
                            },
                        },
                    },
                },
                "AnalysisPerformance": {
                    "type": "object",
                    "required": ["recent_durations_ms"],
                    "properties": {
                        "recent_durations_ms": {
                            "type": "array",
                            "description": "最近成功分析的实测耗时（毫秒），按完成时间倒序。",
                            "maxItems": 5,
                            "items": {"type": "number", "exclusiveMinimum": 0},
                        },
                    },
                },
                "MetricsSummary": {
                    "type": "object",
                    "properties": {
                        "llm_runtime": {
                            "$ref": "#/components/schemas/LlmRuntimeSnapshot"
                        },
                        "analysis_performance": {
                            "$ref": "#/components/schemas/AnalysisPerformance"
                        },
                        "total_traces": {"type": "number"},
                        "succeeded_count": {"type": "number"},
                        "failed_count": {"type": "number"},
                        "success_rate": {"type": "number"},
                        "avg_duration_ms": {"type": "number"},
                        "today_traces": {"type": "number"},
                        "today_active_groups": {"type": "number"},
                        "total_tokens_spent": {"type": "number"},
                        "total_cost_spent": {"type": "number"},
                        "today_tokens_spent": {"type": "number"},
                        "today_cost_spent": {"type": "number"},
                        "trends": {
                            "$ref": "#/components/schemas/AnalyticsTrendsResponse"
                        },
                    },
                    "required": [
                        "total_traces",
                        "succeeded_count",
                        "failed_count",
                        "success_rate",
                        "avg_duration_ms",
                        "today_traces",
                        "today_active_groups",
                        "total_tokens_spent",
                        "total_cost_spent",
                        "today_tokens_spent",
                        "today_cost_spent",
                    ],
                },
                "ReportItem": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string"},
                        "size_bytes": {"type": "number"},
                        "modified_at": {"type": "number"},
                        "created_at": {"type": "number", "nullable": True},
                        "absolute_path": {"type": "string", "nullable": True},
                        "data_url": {"type": "string", "nullable": True},
                        "is_html": {"type": "boolean", "nullable": True},
                        "is_comic": {"type": "boolean", "nullable": True},
                        "report_type": {
                            "type": "string",
                            "enum": ["image", "html", "comic"],
                            "nullable": True,
                        },
                        "html_content": {"type": "string", "nullable": True},
                        "group_id": {"type": "string", "nullable": True},
                        "group_name": {"type": "string", "nullable": True},
                        "platform": {"type": "string", "nullable": True},
                        "trace_id": {"type": "string", "nullable": True},
                    },
                    "required": ["filename", "size_bytes", "modified_at"],
                },
                "ReportTemplateItem": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "label": {"type": "string"},
                        "display_name": {"type": "string", "nullable": True},
                        "desc": {"type": "string", "nullable": True},
                        "tag": {"type": "string", "nullable": True},
                        "tag_color": {"type": "string", "nullable": True},
                        "is_custom": {"type": "boolean", "nullable": True},
                        "can_uninstall": {"type": "boolean", "nullable": True},
                        "has_image": {"type": "boolean", "nullable": True},
                        "has_html": {"type": "boolean", "nullable": True},
                        "has_typst": {"type": "boolean", "nullable": True},
                    },
                    "required": ["id", "label"],
                },
                "PluginLogItem": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "timestamp": {"type": "number"},
                        "time_str": {"type": "string"},
                        "level": {
                            "type": "string",
                            "enum": ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
                        },
                        "logger_name": {"type": "string"},
                        "tag": {"type": "string"},
                        "message": {"type": "string"},
                        "raw": {"type": "string"},
                        "trace_id": {"type": "string", "nullable": True},
                        "stage": {"type": "string", "nullable": True},
                        "location": {"type": "string", "nullable": True},
                        "function_name": {"type": "string", "nullable": True},
                    },
                    "required": [
                        "id",
                        "timestamp",
                        "time_str",
                        "level",
                        "logger_name",
                        "tag",
                        "message",
                        "raw",
                    ],
                },
                "AvailableTag": {
                    "type": "object",
                    "properties": {
                        "key": {"type": "string"},
                        "label": {"type": "string"},
                    },
                    "required": ["key", "label"],
                },
                "PluginLogResponse": {
                    "type": "object",
                    "properties": {
                        "items": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/PluginLogItem"},
                        },
                        "total": {"type": "integer"},
                        "available_tags": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/AvailableTag"},
                        },
                    },
                    "required": ["items", "total", "available_tags"],
                },
                "ConfigBackupInfo": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string"},
                        "size_bytes": {"type": "integer"},
                        "kind": {
                            "type": "string",
                            "enum": ["upgrade", "comic_migration", "other"],
                        },
                        "plugin_version": {"type": "string", "nullable": True},
                        "saved_at": {"type": "string", "nullable": True},
                        "error": {"type": "string", "nullable": True},
                    },
                    "required": [
                        "filename",
                        "size_bytes",
                        "kind",
                        "plugin_version",
                        "saved_at",
                        "error",
                    ],
                },
                "ConfigBackupDetail": {
                    "type": "object",
                    "properties": {
                        "backup": {"$ref": "#/components/schemas/ConfigBackupInfo"},
                        "content": {"$ref": "#/components/schemas/BackupJsonValue"},
                    },
                    "required": ["backup", "content"],
                },
                "BackupJsonValue": {
                    "oneOf": [
                        {"type": "string"},
                        {"type": "number"},
                        {"type": "boolean"},
                        {"type": "null"},
                        {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/BackupJsonValue"},
                        },
                        {
                            "type": "object",
                            "additionalProperties": {
                                "$ref": "#/components/schemas/BackupJsonValue"
                            },
                        },
                    ],
                },
                "SectionStats": {
                    "type": "object",
                    "properties": {
                        "count": {"type": "number"},
                        "size_bytes": {"type": "number"},
                    },
                    "required": ["count", "size_bytes"],
                },
                "PluginDataOverview": {
                    "type": "object",
                    "properties": {
                        "avatars": {"$ref": "#/components/schemas/SectionStats"},
                        "custom_templates": {
                            "$ref": "#/components/schemas/SectionStats"
                        },
                        "config_files": {"$ref": "#/components/schemas/SectionStats"},
                        "config_backups": {"$ref": "#/components/schemas/SectionStats"},
                        "reports": {"$ref": "#/components/schemas/SectionStats"},
                        "temp_files": {"$ref": "#/components/schemas/SectionStats"},
                    },
                    "required": [
                        "avatars",
                        "custom_templates",
                        "config_files",
                        "config_backups",
                        "reports",
                        "temp_files",
                    ],
                },
                "StorageMaintenancePolicy": {
                    "type": "object",
                    "properties": {
                        "auto_cleanup_enabled": {"type": "boolean"},
                        "cleanup_time": {"type": "string"},
                        "trace_retention_days": {"type": "integer"},
                        "trace_max_count": {"type": "integer"},
                        "slim_trace_payloads_enabled": {"type": "boolean"},
                        "slim_trace_payloads_after_days": {"type": "integer"},
                        "clean_llm_analysis_checkpoints": {"type": "boolean"},
                        "llm_analysis_retention_days": {"type": "integer"},
                        "auto_vacuum_enabled": {"type": "boolean"},
                    },
                    "required": [
                        "auto_cleanup_enabled",
                        "cleanup_time",
                        "trace_retention_days",
                        "trace_max_count",
                        "slim_trace_payloads_enabled",
                        "slim_trace_payloads_after_days",
                        "clean_llm_analysis_checkpoints",
                        "llm_analysis_retention_days",
                        "auto_vacuum_enabled",
                    ],
                },
                "TraceStorageStats": {
                    "type": "object",
                    "properties": {
                        "db_bytes": {"type": "integer"},
                        "wal_bytes": {"type": "integer"},
                        "shm_bytes": {"type": "integer"},
                        "size_bytes": {"type": "integer"},
                        "page_count": {"type": "integer"},
                        "page_size": {"type": "integer"},
                        "freelist_count": {"type": "integer"},
                        "reclaimable_bytes": {"type": "integer"},
                        "trace_count": {"type": "integer"},
                        "span_count": {"type": "integer"},
                        "slimmed_trace_count": {"type": "integer"},
                        "prompt_payload_bytes": {"type": "integer"},
                        "report_artifact_count": {"type": "integer"},
                        "checkpoint_count": {"type": "integer"},
                        "intermediate_checkpoint_count": {"type": "integer"},
                        "intermediate_checkpoint_bytes": {"type": "integer"},
                        "llm_analysis_checkpoint_count": {"type": "integer"},
                        "llm_analysis_checkpoint_bytes": {"type": "integer"},
                        "expired_checkpoint_count": {"type": "integer"},
                        "oldest_trace_at": {"type": ["number", "null"]},
                    },
                    "required": [
                        "db_bytes",
                        "wal_bytes",
                        "shm_bytes",
                        "size_bytes",
                        "page_count",
                        "page_size",
                        "freelist_count",
                        "reclaimable_bytes",
                        "trace_count",
                        "span_count",
                        "slimmed_trace_count",
                        "prompt_payload_bytes",
                        "report_artifact_count",
                        "checkpoint_count",
                        "intermediate_checkpoint_count",
                        "intermediate_checkpoint_bytes",
                        "llm_analysis_checkpoint_count",
                        "llm_analysis_checkpoint_bytes",
                        "expired_checkpoint_count",
                        "oldest_trace_at",
                    ],
                },
                "StorageMaintenanceLastRun": {
                    "type": "object",
                    "properties": {
                        "ran_at": {"type": "number"},
                        "trigger": {
                            "type": "string",
                            "enum": ["startup", "scheduled", "manual"],
                        },
                        "action": {
                            "type": "string",
                            "enum": ["cleanup", "slim", "vacuum"],
                        },
                        "deleted_traces": {"type": "integer"},
                        "slimmed_traces": {"type": "integer"},
                        "slimmed_spans": {"type": "integer"},
                        "freed_payload_bytes": {"type": "integer"},
                        "deleted_intermediate_checkpoints": {"type": "integer"},
                        "deleted_llm_checkpoints": {"type": "integer"},
                        "before_bytes": {"type": "integer"},
                        "after_bytes": {"type": "integer"},
                        "reclaimed_bytes": {"type": "integer"},
                        "vacuum_mode": {"type": "string"},
                        "skipped_vacuum_reason": {"type": "string"},
                    },
                    "required": [
                        "ran_at",
                        "trigger",
                        "action",
                        "deleted_traces",
                        "slimmed_traces",
                        "slimmed_spans",
                        "freed_payload_bytes",
                        "deleted_intermediate_checkpoints",
                        "deleted_llm_checkpoints",
                        "before_bytes",
                        "after_bytes",
                        "reclaimed_bytes",
                        "vacuum_mode",
                        "skipped_vacuum_reason",
                    ],
                },
                "TraceDatabaseStatus": {
                    "type": "object",
                    "properties": {
                        "stats": {"$ref": "#/components/schemas/TraceStorageStats"},
                        "policy": {
                            "$ref": "#/components/schemas/StorageMaintenancePolicy"
                        },
                        "active_task_count": {"type": "integer"},
                        "last_run": {
                            "anyOf": [
                                {
                                    "$ref": "#/components/schemas/StorageMaintenanceLastRun"
                                },
                                {"type": "null"},
                            ]
                        },
                    },
                    "required": ["stats", "policy", "active_task_count", "last_run"],
                },
                "TraceDatabaseMaintainRequest": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["cleanup", "slim", "vacuum"],
                            "default": "cleanup",
                        },
                        "clean_llm_analysis_checkpoints": {"type": "boolean"},
                        "force_vacuum": {"type": "boolean"},
                    },
                },
                "TraceDatabaseMaintainResult": {
                    "type": "object",
                    "properties": {
                        "ran_at": {"type": "number"},
                        "trigger": {
                            "type": "string",
                            "enum": ["startup", "scheduled", "manual"],
                        },
                        "action": {
                            "type": "string",
                            "enum": ["cleanup", "slim", "vacuum"],
                        },
                        "deleted_traces": {"type": "integer"},
                        "slimmed_traces": {"type": "integer"},
                        "slimmed_spans": {"type": "integer"},
                        "freed_payload_bytes": {"type": "integer"},
                        "deleted_intermediate_checkpoints": {"type": "integer"},
                        "deleted_llm_checkpoints": {"type": "integer"},
                        "before_bytes": {"type": "integer"},
                        "after_bytes": {"type": "integer"},
                        "reclaimed_bytes": {"type": "integer"},
                        "vacuum_mode": {"type": "string"},
                        "skipped_vacuum_reason": {"type": "string"},
                        "status": {"$ref": "#/components/schemas/TraceDatabaseStatus"},
                    },
                    "required": [
                        "ran_at",
                        "trigger",
                        "action",
                        "deleted_traces",
                        "slimmed_traces",
                        "slimmed_spans",
                        "freed_payload_bytes",
                        "deleted_intermediate_checkpoints",
                        "deleted_llm_checkpoints",
                        "before_bytes",
                        "after_bytes",
                        "reclaimed_bytes",
                        "vacuum_mode",
                        "skipped_vacuum_reason",
                        "status",
                    ],
                },
                "IncrementalGroupDirectoryItem": {
                    "type": "object",
                    "properties": {
                        "group_id": {"type": "string"},
                        "platform_id": {"type": "string"},
                        "group_name": {"type": "string"},
                    },
                    "required": ["group_id", "platform_id", "group_name"],
                },
                "IncrementalGroupDirectory": {
                    "type": "object",
                    "properties": {
                        "groups": {"type": "array", "items": {"type": "string"}},
                        "group_details": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/IncrementalGroupDirectoryItem"
                            },
                        },
                    },
                    "required": ["groups", "group_details"],
                },
                "IncrementalBatchTopic": {
                    "type": "object",
                    "properties": {
                        "topic": {"type": "string"},
                        "detail": {"type": "string"},
                        "contributors": {"type": "array", "items": {"type": "string"}},
                        "contributor_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                },
                "ChatQualityDimension": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "percentage": {"type": "number"},
                        "comment": {"type": "string"},
                        "color": {"type": "string"},
                    },
                },
                "ChatQualityReviewObject": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "subtitle": {"type": "string"},
                        "dimensions": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/ChatQualityDimension"
                            },
                        },
                        "summary": {"type": "string"},
                    },
                },
                "IncrementalBatchGoldenQuote": {
                    "type": "object",
                    "properties": {
                        "content": {"type": "string"},
                        "sender": {"type": "string"},
                        "reason": {"type": "string"},
                        "user_id": {"type": "string"},
                    },
                },
                "IncrementalBatchItem": {
                    "type": "object",
                    "properties": {
                        "group_id": {"type": "string"},
                        "batch_id": {"type": "string"},
                        "timestamp": {"type": "number"},
                        "created_at_iso": {"type": "string"},
                        "messages_count": {"type": "number"},
                        "characters_count": {"type": "number"},
                        "topics_count": {"type": "number"},
                        "topics": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/IncrementalBatchTopic"
                            },
                        },
                        "golden_quotes_count": {"type": "number"},
                        "golden_quotes": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/IncrementalBatchGoldenQuote"
                            },
                        },
                        "hourly_msg_counts": {
                            "type": "object",
                            "additionalProperties": {"type": "number"},
                        },
                        "hourly_char_counts": {
                            "type": "object",
                            "additionalProperties": {"type": "number"},
                        },
                        "token_usage": {
                            "type": "object",
                            "properties": {
                                "prompt_tokens": {"type": "number"},
                                "completion_tokens": {"type": "number"},
                                "total_tokens": {"type": "number"},
                            },
                            "additionalProperties": True,
                        },
                        "last_message_timestamp": {"type": "number"},
                        "participant_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": [
                        "group_id",
                        "batch_id",
                        "timestamp",
                        "messages_count",
                        "characters_count",
                    ],
                    "additionalProperties": True,
                },
                "IncrementalCursorInfo": {
                    "type": "object",
                    "properties": {
                        "timestamp": {"type": "number", "nullable": True},
                        "group_id": {"type": "string"},
                        "last_analyzed_timestamp": {"type": "number"},
                        "last_message_timestamp": {"type": "number", "nullable": True},
                        "tracked_message_ids_count": {"type": "number"},
                    },
                    "required": [
                        "group_id",
                        "last_analyzed_timestamp",
                        "last_message_timestamp",
                        "tracked_message_ids_count",
                    ],
                },
                "IncrementalBatchesResponse": {
                    "type": "object",
                    "properties": {
                        "total": {"type": "integer"},
                        "page": {"type": "integer"},
                        "page_size": {"type": "integer"},
                        "group_id": {"type": "string"},
                        "platform_id": {"type": "string"},
                        "cursor": {
                            "$ref": "#/components/schemas/IncrementalCursorInfo"
                        },
                        "batches": {
                            "type": "array",
                            "items": {
                                "$ref": "#/components/schemas/IncrementalBatchItem"
                            },
                        },
                    },
                    "required": [
                        "group_id",
                        "cursor",
                        "batches",
                        "total",
                        "page",
                        "page_size",
                    ],
                },
                "CheckpointItem": {
                    "type": "object",
                    "properties": {
                        "checkpoint_id": {"type": "string"},
                        "group_id": {"type": "string"},
                        "group_name": {"type": "string"},
                        "platform": {"type": "string"},
                        "date_str": {"type": "string"},
                        "stage_name": {"type": "string"},
                        "trace_id": {"type": "string"},
                        "data_size_bytes": {"type": "number"},
                        "data_size": {"type": "number"},
                        "created_at": {"type": "number"},
                        "created_at_formatted": {"type": "string"},
                        "updated_at": {"type": "string"},
                        "expire_at": {"type": "number"},
                        "has_data": {"type": "boolean"},
                    },
                    "required": ["group_id", "date_str", "stage_name"],
                },
                "CheckpointsListResponse": {
                    "type": "object",
                    "properties": {
                        "items": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/CheckpointItem"},
                        },
                        "total": {"type": "number"},
                    },
                    "required": ["items", "total"],
                },
                "CheckpointDetail": {
                    "type": "object",
                    "properties": {
                        "checkpoint_id": {"type": "string"},
                        "group_id": {"type": "string"},
                        "date_str": {"type": "string"},
                        "stage_name": {"type": "string"},
                        "trace_id": {"type": "string"},
                        "data": {"type": "object", "additionalProperties": True},
                        "checkpoint_data": {
                            "type": "object",
                            "additionalProperties": True,
                        },
                        "data_size_bytes": {"type": "number"},
                        "data_size": {"type": "number"},
                        "created_at": {"type": "number"},
                        "created_at_formatted": {"type": "string"},
                        "expire_at": {"type": "number"},
                    },
                    "required": ["group_id", "date_str", "stage_name"],
                },
            }
        },
    }
