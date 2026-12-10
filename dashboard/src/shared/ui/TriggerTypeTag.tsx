import type { CSSProperties } from "react";
import {
  IconTerminal,
  IconHandClick,
  IconClock,
  IconBolt,
  IconCalendar,
  IconPhoto,
  IconPlayerPlay,
  IconPalette,
  IconTag,
} from "@tabler/icons-react";
import { formatTriggerType } from "@/shared/lib/formatters";

export function TriggerTypeTag({
  triggerType,
  style,
}: {
  triggerType?: string;
  style?: CSSProperties;
}) {
  const consoleTone = "bg-trigger-console-soft text-trigger-console";
  const manualTone = "bg-trigger-manual-soft text-trigger-manual";
  const automaticTone = "bg-trigger-automatic-soft text-trigger-automatic";
  const appearances = {
    web_ui: { Icon: IconTerminal, tone: consoleTone },
    web_manual: { Icon: IconTerminal, tone: consoleTone },
    manual: { Icon: IconHandClick, tone: manualTone },
    auto: { Icon: IconClock, tone: automaticTone },
    scheduled: { Icon: IconClock, tone: automaticTone },
    incremental: { Icon: IconBolt, tone: automaticTone },
    auto_report: { Icon: IconCalendar, tone: automaticTone },
    incremental_report: { Icon: IconCalendar, tone: automaticTone },
    comic: { Icon: IconPhoto, tone: manualTone },
    comic_manual: { Icon: IconPhoto, tone: manualTone },
    resume: { Icon: IconPlayerPlay, tone: consoleTone },
    resume_analysis: { Icon: IconPlayerPlay, tone: consoleTone },
    rerender: { Icon: IconPalette, tone: manualTone },
    rerender_report: { Icon: IconPalette, tone: manualTone },
  };
  const { Icon, tone } =
    triggerType && Object.prototype.hasOwnProperty.call(appearances, triggerType)
      ? appearances[triggerType as keyof typeof appearances]
      : { Icon: IconTag, tone: "bg-muted text-muted-foreground" };
  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2 py-1 text-xs ${tone}`}
      style={style}
    >
      <Icon aria-hidden="true" className="size-3.5 shrink-0" />
      {formatTriggerType(triggerType).text}
    </span>
  );
}
