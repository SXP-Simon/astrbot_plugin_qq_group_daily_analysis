import type { GroupItem } from "@/entities/group/model/types";

export const mockGroups: GroupItem[] = [
  { group_id: "123456789", group_name: "技术交流与闲聊吹水群", platform: "aiocqhttp_main" },
  { group_id: "987654321", group_name: "AstrBot 核心测试群", platform: "aiocqhttp_main" },
  { group_id: "8899001122", group_name: "深度学习讨论群", platform: "aiocqhttp_main" },
  { group_id: "-1001987654321", group_name: "Telegram 日常交流群", platform: "telegram_main" },
  { group_id: "1082739182374", group_name: "Discord 社区", platform: "discord_main" },
  { group_id: "9988776655", group_name: "QQ 官方机器人测试群", platform: "qq_official_main" },
  { group_id: "oc_example", group_name: "飞书设计协作群", platform: "lark_main" },
  { group_id: "channel-159", group_name: "Satori 摄影分享群", platform: "satori_main" },
];
