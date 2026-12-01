"""
历史记录管理器模块 - 基础设施持久化层
负责存储和查询群聊分析报告的摘要信息
使用 AstrBot 的 put_kv_data/get_kv_data 实现
"""

from __future__ import annotations

import datetime
import json
import uuid
from typing import TYPE_CHECKING, cast

from ...domain.value_objects import (
    GroupStatistics,
    QualityReview,
    SummaryTopic,
    UserTitle,
)
from ...domain.value_objects.extension_module import parse_extension_results
from ...shared.trace_context import TraceContext
from ...shared.type_guards import is_object_list, is_string_mapping
from ...utils.logger import logger

if TYPE_CHECKING:
    from collections.abc import Mapping

    from astrbot.api.star import Star

    from .kv_contracts import KeyValueWriter


class HistoryManager:
    """核心组件：历史分析存档管理器。

    该类负责将每日生成的群消息分析报告摘要持久化存储，并提供查询接口。
    底层基于 AstrBot 提供的 KV 存储能力（put_kv_data/get_kv_data），
    确保即使在 Bot 重启后也能回溯历史数据。
    """

    plugin: Star

    def __init__(self, star_instance: Star) -> None:
        """初始化历史记录管理器。

        Args:
            star_instance: Star 插件实例，用于访问底层持久化引擎。
        """
        self.plugin = star_instance

    @staticmethod
    def latest_key(
        group_id: str, date_str: str, platform_id: str, time_str: str | None = None
    ) -> str:
        """构建会话最新记录指针，供存取与管理操作共同使用。

        Args:
            group_id: 群标识。
            date_str: 分析日期。
            platform_id: 真实实例 ID，空值表示旧共享记录。
            time_str: 可选的分钟定位。

        Returns:
            不同会话不会碰撞的指针键。
        """
        if not platform_id:
            return f"analysis_{group_id}_{date_str}" + (
                f"_{time_str.replace(':', '-')}" if time_str else ""
            )
        identity = (
            json.dumps(
                [platform_id, group_id, date_str, time_str or ""], ensure_ascii=False
            )
            .encode()
            .hex()
        )
        return f"analysis_session_{identity}"

    async def save_analysis(
        self,
        group_id: str,
        analysis_result: Mapping[str, object],
        date_str: str | None = None,
        time_str: str | None = None,
        *,
        platform_id: str = "",
    ) -> bool:
        """
        序列化并存储分析快照及可独立查询的摘要。

        快照包含完整分析产物；摘要接口保持兼容，不保存原始消息流。

        Args:
            group_id (str): 群组 ID
            analysis_result (dict[str, object]): 包含 statistics, topics, user_titles 的完整分析对象
            date_str (str, optional): 归档日期 (YYYY-MM-DD)，缺省为当天
            time_str (str, optional): 归档时间点 (HH-MM)，缺省为当前时刻
            platform_id: 真实平台实例 ID；空值仅用于旧共享记录。

        Returns:
            bool: 存储是否成功
        """
        try:
            now = datetime.datetime.now()
            if not date_str:
                date_str = now.strftime("%Y-%m-%d")
            if not time_str:
                time_str = now.strftime("%H-%M")

            # 消解非法字符，确保 Key 兼容性
            time_str = time_str.replace(":", "-")

            # 从分析结果中剥离非持久化字段，提取核心统计元数据
            stats = analysis_result.get("statistics")
            topics_raw = analysis_result.get("topics")
            topics = topics_raw if is_object_list(topics_raw) else []
            user_titles_raw = analysis_result.get("user_titles")
            user_titles = user_titles_raw if is_object_list(user_titles_raw) else []

            topics_summary: list[dict[str, str]] = []
            for t in topics:
                if is_string_mapping(t):
                    topics_summary.append(
                        {
                            "topic": str(t.get("topic", "")),
                            "detail": str(t.get("detail", "")),
                        }
                    )
                elif isinstance(t, SummaryTopic):
                    topics_summary.append(
                        {
                            "topic": t.topic,
                            "detail": t.detail,
                        }
                    )

            summary = {
                "message_count": stats.message_count
                if isinstance(stats, GroupStatistics)
                else 0,
                "participant_count": stats.participant_count
                if isinstance(stats, GroupStatistics)
                else 0,
                "topics": topics_summary,
                "user_titles_count": len(user_titles),
                "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            }

            quality = analysis_result.get("chat_quality_review")
            key = f"analysis_{group_id}_{date_str}_{time_str}"
            trace = TraceContext.current()
            if platform_id:
                key += f"_{uuid.uuid4().hex}"
            extension_results = parse_extension_results(
                analysis_result.get("extension_modules")
            )
            snapshot = {
                **(
                    {"extension_modules": extension_results}
                    if extension_results
                    else {}
                ),
                "trace_id": trace.trace_id if trace else "",
                "statistics": stats.to_dict()
                if isinstance(stats, GroupStatistics)
                else stats,
                "topics": [
                    t.to_dict() if isinstance(t, SummaryTopic) else t for t in topics
                ],
                "user_titles": [
                    t.to_dict() if isinstance(t, UserTitle) else t for t in user_titles
                ],
                "user_analysis": analysis_result.get("user_analysis", {}),
                "chat_quality_review": stats.chat_quality_review.to_dict()
                if isinstance(stats, GroupStatistics) and stats.chat_quality_review
                else quality.to_dict()
                if isinstance(quality, QualityReview)
                else quality,
                "generated_at": summary["generated_at"],
                "platform_id": platform_id,
                "group_id": group_id,
            }
            await cast("KeyValueWriter", self.plugin).put_kv_data(
                key,
                {
                    "summary": summary,
                    "analysis": snapshot,
                    "platform_id": platform_id,
                    "group_id": group_id,
                    "date_str": date_str,
                    "created_at": now.isoformat(),
                },
            )
            if platform_id:
                if trace and trace.trace_id:
                    await cast("KeyValueWriter", self.plugin).put_kv_data(
                        f"analysis_task_{trace.trace_id.encode().hex()}", key
                    )
                await cast("KeyValueWriter", self.plugin).put_kv_data(
                    self.latest_key(group_id, date_str, platform_id, time_str), key
                )
            # 时间点保留独立版本，日期键只指向最近一次成功保存的记录。
            await cast("KeyValueWriter", self.plugin).put_kv_data(
                self.latest_key(group_id, date_str, platform_id), key
            )

            logger.info(
                f"已保存群 {group_id} 在 {date_str} {time_str} 的分析摘要到历史记录 (Key: {key})"
            )
            return True
        except Exception as e:
            logger.error(f"保存历史分析记录失败: {e}", exc_info=True)
            return False

    async def get_analysis(
        self,
        group_id: str,
        date_str: str,
        time_str: str | None = None,
        *,
        platform_id: str = "",
        trace_id: str | None = None,
    ) -> dict[str, object] | None:
        """根据群组和日期获取分析数据。

        Args:
            group_id: 群组 ID。
            date_str: 归档日期。
            time_str: 可选归档时间；省略时读取每日最新记录。
            platform_id: 真实平台实例 ID；指定后不读取归属不明的旧记录。
            trace_id: 精确任务身份；指定后不回退到其他任务。

        Returns:
            完整分析快照；旧版本仅保存摘要的记录仍原样返回。
        """
        key = (
            f"analysis_task_{trace_id.encode().hex()}"
            if trace_id
            else self.latest_key(group_id, date_str, platform_id, time_str)
        )
        record = cast("object", await self.plugin.get_kv_data(key, None))
        if isinstance(record, str) and record.startswith(
            f"analysis_{group_id}_{date_str}_"
        ):
            record = cast("object", await self.plugin.get_kv_data(record, None))
        if not is_string_mapping(record):
            return None
        analysis = record.get("analysis")
        if platform_id and record.get("platform_id") != platform_id:
            return None
        if trace_id and (
            record.get("group_id") != group_id
            or record.get("date_str") != date_str
            or not is_string_mapping(analysis)
            or analysis.get("trace_id") != trace_id
        ):
            return None
        return analysis if is_string_mapping(analysis) else record

    async def get_history(
        self, group_id: str, date_str: str, time_str: str
    ) -> dict[str, object] | None:
        """
        根据群组、日期和时间点检索一份历史摘要。
        """
        time_str = time_str.replace(":", "-")
        key = f"analysis_{group_id}_{date_str}_{time_str}"
        record = cast("object", await self.plugin.get_kv_data(key, None))
        if not is_string_mapping(record):
            return None
        summary = record.get("summary")
        return summary if is_string_mapping(summary) else record

    async def has_history(self, group_id: str, date_str: str, time_str: str) -> bool:
        """
        快速判定是否存在指定时间点的历史分析记录。
        """
        history = await self.get_history(group_id, date_str, time_str)
        return history is not None
