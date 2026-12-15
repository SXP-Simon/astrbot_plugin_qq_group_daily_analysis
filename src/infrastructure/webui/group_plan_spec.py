"""群计划接口的独立契约。导出环境不依赖 AstrBot 或 Pydantic。"""

GROUP_SCHEMAS: dict[str, object] = {
    "GroupBinding": {
        "additionalProperties": False,
        "properties": {
            "plan": {"default": "", "type": "string"},
            "rule": {"$ref": "#/components/schemas/GroupRule"},
            "options": {"$ref": "#/components/schemas/GroupOptions"},
        },
        "type": "object",
    },
    "GroupBook": {
        "additionalProperties": False,
        "properties": {
            "scopes": {
                "additionalProperties": {"$ref": "#/components/schemas/GroupScope"},
                "propertyNames": {"maxLength": 64, "minLength": 1},
                "type": "object",
            },
            "plans": {
                "additionalProperties": {"$ref": "#/components/schemas/GroupPlan"},
                "propertyNames": {"maxLength": 64, "minLength": 1},
                "type": "object",
            },
            "bindings": {
                "patternProperties": {
                    "^[^:\\s]+:GroupMessage:\\S+$": {
                        "$ref": "#/components/schemas/GroupBinding"
                    }
                },
                "propertyNames": {"maxLength": 512},
                "type": "object",
            },
            "profiles": {
                "items": {"$ref": "#/components/schemas/GroupProfile"},
                "type": "array",
            },
        },
        "type": "object",
    },
    "GroupOptions": {
        "additionalProperties": False,
        "properties": {
            "analysis_days": {
                "anyOf": [
                    {"maximum": 7, "minimum": 1, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "max_messages": {
                "anyOf": [
                    {"maximum": 100000, "minimum": 1, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "min_messages_threshold": {
                "anyOf": [
                    {"maximum": 100000, "minimum": 0, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "filter_bot_messages": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "llm_provider_id": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "topic_provider_id": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "user_title_provider_id": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "golden_quote_provider_id": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "quality_provider_id": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "drawing_prompt_provider_id": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "llm_retries": {
                "anyOf": [
                    {"maximum": 10, "minimum": 0, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "llm_backoff": {
                "anyOf": [
                    {"maximum": 120, "minimum": 0, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "llm_hard_timeout": {
                "anyOf": [
                    {"maximum": 3600, "minimum": 0, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "enable_streaming_llm_call": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "topic_analysis_enabled": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "user_title_analysis_enabled": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "golden_quote_analysis_enabled": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "chat_quality_analysis_enabled": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "max_topics": {
                "anyOf": [
                    {"maximum": 1000, "minimum": 1, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "max_user_titles": {
                "anyOf": [
                    {"maximum": 1000, "minimum": 1, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "max_golden_quotes": {
                "anyOf": [
                    {"maximum": 1000, "minimum": 1, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "keep_original_persona": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "use_plugin_specific_persona": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "plugin_specific_persona_id": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "incremental_topics_per_batch": {
                "anyOf": [
                    {"maximum": 1000, "minimum": 1, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "incremental_quotes_per_batch": {
                "anyOf": [
                    {"maximum": 1000, "minimum": 1, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "enable_auto_daily_comic": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "enable_user_card": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "enable_runtime_metrics": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "enable_analysis_reply": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "show_report_caption": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "qq_official_show_overview": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "telegram_send_image_as_file": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "output_format": {
                "anyOf": [
                    {
                        "items": {"enum": ["image", "text", "html"], "type": "string"},
                        "maxItems": 3,
                        "minItems": 1,
                        "type": "array",
                    },
                    {"type": "null"},
                ],
                "default": None,
            },
            "report_template": {
                "anyOf": [
                    {
                        "maxLength": 128,
                        "minLength": 1,
                        "pattern": "^[^/\\\\:\\x00-\\x1f]+$",
                        "type": "string",
                    },
                    {"type": "null"},
                ],
                "default": None,
            },
            "report_template_pool": {
                "anyOf": [
                    {
                        "items": {
                            "maxLength": 128,
                            "minLength": 1,
                            "pattern": "^[^/\\\\:\\x00-\\x1f]+$",
                            "type": "string",
                        },
                        "maxItems": 128,
                        "type": "array",
                    },
                    {"type": "null"},
                ],
                "default": None,
            },
            "report_language": {
                "anyOf": [
                    {
                        "enum": ["auto", "zh-Hans", "zh-Hant", "en", "ja"],
                        "type": "string",
                    },
                    {"type": "null"},
                ],
                "default": None,
            },
            "profile_display_mode": {
                "anyOf": [
                    {"enum": ["mbti", "sbti", "acgti"], "type": "string"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "profile_image_size_mode": {
                "anyOf": [
                    {"enum": ["contain", "cover"], "type": "string"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "profile_image_opacity": {
                "anyOf": [
                    {"maximum": 1, "minimum": 0, "type": "number"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "incremental_fallback_enabled": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "llm_fallback_policy": {
                "anyOf": [
                    {"enum": ["default", "primary", "host", "off"], "type": "string"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "topic_prompt_scheme": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "user_title_prompt_scheme": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "golden_quote_v2_prompt_scheme": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "quality_v2_prompt_scheme": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "quality_summary_prompt_scheme": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "comic_character_name": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "random_daily_comic_character": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "comic_style_name": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "comic_style_mode": {
                "anyOf": [
                    {
                        "enum": [
                            "fixed",
                            "sequential",
                            "daily_sequential",
                            "random",
                            "daily_random",
                            "shuffle",
                        ],
                        "type": "string",
                    },
                    {"type": "null"},
                ],
                "default": None,
            },
            "comic_style_scope": {
                "anyOf": [
                    {"enum": ["global", "group"], "type": "string"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "enable_group_file_upload": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "group_file_folder": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "enable_group_album_upload": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "group_album_name": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "group_album_strict_mode": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "enable_comic_album_upload": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "comic_album_name": {
                "anyOf": [{"maxLength": 256, "type": "string"}, {"type": "null"}],
                "default": None,
            },
            "html_only_url": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
        },
        "type": "object",
    },
    "GroupPlan": {
        "additionalProperties": False,
        "properties": {
            "name": {"maxLength": 64, "minLength": 1, "type": "string"},
            "rule": {"$ref": "#/components/schemas/GroupRule"},
            "options": {"$ref": "#/components/schemas/GroupOptions"},
        },
        "required": ["name", "rule"],
        "type": "object",
    },
    "GroupProfile": {
        "additionalProperties": False,
        "properties": {
            "id": {"pattern": "^[a-zA-Z0-9_-]{1,64}$", "type": "string"},
            "name": {"maxLength": 64, "minLength": 1, "type": "string"},
            "enabled": {"default": True, "type": "boolean"},
            "scopes": {
                "items": {"maxLength": 64, "minLength": 1, "type": "string"},
                "minItems": 1,
                "type": "array",
            },
            "include": {
                "items": {
                    "enum": [
                        "basic",
                        "auto_analysis",
                        "incremental",
                        "daily_comic",
                        "history_extra_groups",
                        "history_only_groups",
                        "history_excluded_groups",
                    ],
                    "type": "string",
                },
                "type": "array",
            },
            "rule": {"$ref": "#/components/schemas/GroupRule"},
            "options": {"$ref": "#/components/schemas/GroupOptions"},
        },
        "required": ["id", "name", "scopes"],
        "type": "object",
    },
    "GroupRule": {
        "additionalProperties": False,
        "properties": {
            "auto": {"anyOf": [{"type": "boolean"}, {"type": "null"}], "default": None},
            "times": {
                "anyOf": [
                    {
                        "items": {
                            "pattern": "^(?:[01]\\d|2[0-3]):[0-5]\\d$",
                            "type": "string",
                        },
                        "type": "array",
                    },
                    {"type": "null"},
                ],
                "default": None,
            },
            "mode": {
                "anyOf": [
                    {"enum": ["traditional", "incremental"], "type": "string"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "batch": {
                "anyOf": [
                    {"maximum": 100000, "minimum": 1, "type": "integer"},
                    {"type": "null"},
                ],
                "default": None,
            },
            "immediate": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
        },
        "type": "object",
    },
    "GroupScope": {
        "additionalProperties": False,
        "properties": {
            "name": {"maxLength": 64, "minLength": 1, "type": "string"},
            "members": {
                "items": {
                    "maxLength": 512,
                    "pattern": "^[^:\\s]+:GroupMessage:\\S+$",
                    "type": "string",
                },
                "minItems": 1,
                "type": "array",
            },
            "enabled": {"default": True, "type": "boolean"},
        },
        "required": ["name", "members"],
        "type": "object",
    },
    "GroupPlanRequest": {
        "additionalProperties": False,
        "properties": {
            "action": {
                "enum": [
                    "load",
                    "status",
                    "save",
                    "preview",
                    "activate",
                    "restore",
                    "trial",
                ],
                "type": "string",
            },
            "revision": {"default": 0, "type": "integer"},
            "book": {
                "anyOf": [{"$ref": "#/components/schemas/GroupBook"}, {"type": "null"}],
                "default": None,
            },
            "scope": {"default": "", "type": "string"},
            "kind": {
                "default": "regular",
                "enum": ["regular", "trial", "slot", "duration"],
                "type": "string",
            },
            "at": {"default": "", "type": "string"},
            "until": {"default": "", "type": "string"},
            "rule": {"$ref": "#/components/schemas/GroupRule"},
            "options": {"$ref": "#/components/schemas/GroupOptions"},
            "exclusive": {"default": False, "type": "boolean"},
            "pause": {"default": False, "type": "boolean"},
            "send": {"default": False, "type": "boolean"},
        },
        "required": ["action"],
        "type": "object",
    },
    "GroupDecision": {
        "additionalProperties": False,
        "properties": {
            "allowed": {"type": "boolean"},
            "save_history": {
                "anyOf": [{"type": "boolean"}, {"type": "null"}],
                "default": None,
            },
            "auto": {"type": "boolean"},
            "times": {"items": {"type": "string"}, "type": "array"},
            "mode": {"enum": ["traditional", "incremental"], "type": "string"},
            "batch": {"type": "integer"},
            "immediate": {"type": "boolean"},
            "due": {"default": False, "type": "boolean"},
            "volume": {"default": False, "type": "boolean"},
            "paused": {"default": False, "type": "boolean"},
            "sources": {"additionalProperties": {"type": "string"}, "type": "object"},
            "conflicts": {
                "additionalProperties": {"items": {"type": "string"}, "type": "array"},
                "type": "object",
            },
            "profiles": {"items": {"type": "string"}, "type": "array"},
            "options": {"$ref": "#/components/schemas/GroupOptions"},
        },
        "required": ["allowed", "auto", "times", "mode", "batch", "immediate"],
        "type": "object",
    },
    "GroupPreviewRow": {
        "additionalProperties": False,
        "properties": {
            "sid": {
                "maxLength": 512,
                "pattern": "^[^:\\s]+:GroupMessage:\\S+$",
                "type": "string",
            },
            "name": {"type": "string"},
            "online": {"type": "boolean"},
            "running": {"type": "boolean"},
            "regular": {"$ref": "#/components/schemas/GroupDecision"},
            "effective": {"$ref": "#/components/schemas/GroupDecision"},
            "selected": {"type": "boolean"},
        },
        "required": [
            "sid",
            "name",
            "online",
            "running",
            "regular",
            "effective",
            "selected",
        ],
        "type": "object",
    },
    "GroupState": {
        "additionalProperties": False,
        "properties": {
            "revision": {"default": 0, "type": "integer"},
            "book": {"$ref": "#/components/schemas/GroupBook"},
            "temporary": {
                "anyOf": [
                    {"$ref": "#/components/schemas/GroupTemporary"},
                    {"type": "null"},
                ],
                "default": None,
            },
        },
        "type": "object",
    },
    "GroupTemporary": {
        "additionalProperties": False,
        "properties": {
            "name": {"maxLength": 64, "minLength": 1, "type": "string"},
            "members": {
                "items": {
                    "maxLength": 512,
                    "pattern": "^[^:\\s]+:GroupMessage:\\S+$",
                    "type": "string",
                },
                "minItems": 1,
                "type": "array",
            },
            "until": {"type": "integer"},
            "slot": {"default": "", "type": "string"},
            "exclusive": {"default": False, "type": "boolean"},
            "pause": {"default": False, "type": "boolean"},
            "rule": {"$ref": "#/components/schemas/GroupRule"},
            "options": {"$ref": "#/components/schemas/GroupOptions"},
        },
        "required": ["name", "members", "until"],
        "type": "object",
    },
    "GroupPlanResponse": {
        "additionalProperties": False,
        "properties": {
            "state": {"$ref": "#/components/schemas/GroupState"},
            "now": {"type": "string"},
            "until": {"type": "string"},
            "rows": {
                "items": {"$ref": "#/components/schemas/GroupPreviewRow"},
                "type": "array",
            },
            "queued": {"items": {"type": "string"}, "type": "array"},
            "defaults": {"$ref": "#/components/schemas/GroupOptions"},
        },
        "required": ["state", "now", "until", "rows", "queued"],
        "type": "object",
    },
}
