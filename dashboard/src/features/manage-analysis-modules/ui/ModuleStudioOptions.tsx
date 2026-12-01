import { useEffect, useRef, useState } from "react";
import { fetchGroupSessions } from "@/entities/group/api/groupApi";
import type { GroupItem } from "@/entities/group/model/types";
import { fetchConnectedPlatforms, type ConnectedPlatform } from "@/entities/task/api/taskApi";
import { Button } from "@/shared/ui/button";
import { Input } from "@/shared/ui/input";
import { NativeSelect } from "@/shared/ui/native-select";
import { defaultPresentation } from "@/features/manage-analysis-modules/model/analysisModulesApi";
import type { useAnalysisModulesViewModel } from "@/features/manage-analysis-modules/model/useAnalysisModulesViewModel";

type ViewModel = ReturnType<typeof useAnalysisModulesViewModel>;

export function ModuleScope({ vm }: { vm: ViewModel }) {
  const [sessions, setSessions] = useState<GroupItem[]>([]);
  const [platforms, setPlatforms] = useState<ConnectedPlatform[]>([]);
  const [manual, setManual] = useState(false);
  const [platform, setPlatform] = useState("");
  const [groupId, setGroupId] = useState("");
  const [choice, setChoice] = useState("");
  const [loadError, setLoadError] = useState(false);
  const scoped = vm.draft?.groups !== undefined;
  useEffect(() => {
    if (!scoped) return;
    let alive = true;
    void Promise.allSettled([fetchGroupSessions(), fetchConnectedPlatforms()]).then(
      ([groups, bots]) => {
        if (!alive) return;
        if (groups.status === "fulfilled")
          setSessions(groups.value.filter((item) => !!item.platform));
        if (bots.status === "fulfilled") setPlatforms(bots.value);
        setLoadError(groups.status === "rejected");
      },
    );
    return () => {
      alive = false;
    };
  }, [scoped]);
  if (!vm.draft) return null;
  const groups = vm.draft.groups;
  const groupList = groups ?? [];
  function add(bot: string, id: string) {
    if (!bot || !id.trim() || groupList.length >= 20) return;
    if (groupList.some((g) => g.platform === bot && g.group_id === id.trim())) return;
    vm.update({ groups: [...groupList, { platform: bot, group_id: id.trim() }] });
    setChoice("");
    setGroupId("");
  }
  return (
    <section className="space-y-2 rounded-xl border border-border p-3">
      <label className="block space-y-1 text-sm">
        <span className="font-medium">哪些群使用这个模块？</span>
        <NativeSelect
          value={scoped ? "selected" : "all"}
          onChange={(event) =>
            vm.update({ groups: event.target.value === "selected" ? [] : undefined })
          }
        >
          <option value="all">全部使用全量日报的群</option>
          <option value="selected">只在选中的群使用</option>
        </NativeSelect>
      </label>
      {scoped && (
        <>
          <p className="m-0 text-sm text-muted-foreground">
            群编号和机器人实例必须同时匹配。没选群时只能保存为草稿。
          </p>
          {groupList.map((g) => {
            const match = sessions.find(
              (item) => item.group_id === g.group_id && item.platform === g.platform,
            );
            return (
              <div
                key={JSON.stringify(g)}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-secondary/50 px-2 py-1 text-sm"
              >
                <span className="break-all">
                  {match?.group_name ?? g.group_id} · {g.platform}
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() =>
                    vm.update({
                      groups: groupList.filter(
                        (old) => old.platform !== g.platform || old.group_id !== g.group_id,
                      ),
                    })
                  }
                >
                  移除
                </Button>
              </div>
            );
          })}
          <div className="flex flex-wrap gap-2">
            <NativeSelect
              aria-label="历史群会话"
              value={choice}
              onChange={(event) => setChoice(event.target.value)}
            >
              <option value="">{loadError ? "历史群暂不可用" : "从历史记录选群"}</option>
              {sessions.map((g, index) => (
                <option key={JSON.stringify([g.platform, g.group_id])} value={String(index)}>
                  {g.group_name} · {g.platform} ({g.group_id})
                </option>
              ))}
            </NativeSelect>
            <Button
              size="sm"
              variant="outline"
              disabled={!choice || groupList.length >= 20}
              onClick={() => {
                const g = sessions[Number(choice)];
                if (g?.platform) add(g.platform, g.group_id);
              }}
            >
              加入群
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setManual(!manual)}>
              {manual ? "收起手动输入" : "添加没有历史的新群"}
            </Button>
          </div>
          {manual && (
            <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
              <NativeSelect
                aria-label="机器人实例"
                value={platform}
                onChange={(event) => setPlatform(event.target.value)}
              >
                <option value="">选择机器人实例</option>
                {platforms.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </NativeSelect>
              <Input
                aria-label="新群编号"
                value={groupId}
                maxLength={128}
                onChange={(event) => setGroupId(event.target.value)}
                placeholder="群编号"
              />
              <Button
                size="sm"
                variant="outline"
                disabled={!platform || !groupId.trim() || groupList.length >= 20}
                onClick={() => add(platform, groupId)}
              >
                加入新群
              </Button>
            </div>
          )}
        </>
      )}
    </section>
  );
}

function ReportHtmlFrame({ html, original }: { html: string; original: boolean }) {
  const viewport = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(440);
  useEffect(() => {
    const box = viewport.current;
    if (!box || typeof ResizeObserver === "undefined") return;
    const measure = () => setWidth(Math.max(1, box.clientWidth));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  const scale = original ? 1 : Math.min(1, width / 1000);
  return (
    <div
      ref={viewport}
      className="h-[27rem] overflow-auto rounded-xl border border-border bg-white"
    >
      <div style={{ width: 1000 * scale, height: 432, overflow: "hidden" }}>
        <iframe
          className="block border-0"
          style={{
            width: 1000,
            height: Math.ceil(432 / scale),
            transform: `scale(${scale})`,
            transformOrigin: "top left",
          }}
          title="HTML 报告样张"
          sandbox=""
          referrerPolicy="no-referrer"
          srcDoc={html.replace(
            /<head(?:\s[^>]*)?>/i,
            "$&<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:;\">",
          )}
        />
      </div>
    </div>
  );
}

export function ModulePresentationOptions({ vm }: { vm: ViewModel }) {
  const [original, setOriginal] = useState(false);
  if (!vm.draft) return null;
  const presentation = vm.draft.presentation ?? defaultPresentation;
  const theme = vm.catalog?.themes.find((row) => row.id === vm.theme);
  return (
    <section className="space-y-3 rounded-xl border border-border p-3">
      <div>
        <h4 className="m-0 text-sm font-medium">报告里的样子</h4>
        <p className="m-0 mt-1 text-sm text-muted-foreground">
          栏目结构和位置可保存；主题沿用日报设置，此处选主题只为看效果。
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {vm.draft.output === "table" && (
          <label className="text-sm">
            <span>表格怎么展示</span>
            <NativeSelect
              value={presentation.layout}
              onChange={(event) =>
                vm.update({
                  presentation: {
                    ...presentation,
                    layout: event.target.value === "cards" ? "cards" : "table",
                  },
                })
              }
            >
              <option value="table">带表头的表格</option>
              <option value="cards">每条记录一张卡</option>
            </NativeSelect>
          </label>
        )}
        <label className="text-sm">
          <span>栏目位置</span>
          <NativeSelect
            value={presentation.placement}
            onChange={(event) =>
              vm.update({
                presentation: {
                  ...presentation,
                  placement:
                    event.target.value === "after_topics" ? "after_topics" : "before_footer",
                },
              })
            }
          >
            <option value="before_footer">页脚前</option>
            <option value="after_topics">紧跟话题区</option>
          </NativeSelect>
        </label>
        <label className="text-sm">
          <span>预览主题</span>
          <NativeSelect
            value={vm.theme}
            disabled={!vm.catalog}
            onChange={(event) => vm.changeTheme(event.target.value)}
          >
            {vm.catalog?.themes.map((row) => (
              <option key={row.id} value={row.id}>
                {row.label}
              </option>
            ))}
          </NativeSelect>
        </label>
      </div>
      {!vm.catalog && (
        <Button size="sm" variant="ghost" onClick={() => void vm.loadCatalog()}>
          重新读取可预览主题
        </Button>
      )}
      {presentation.placement === "after_topics" && theme && !theme.after_topics && (
        <p className="m-0 text-sm text-muted-foreground">
          这个主题没有「话题后」放置点，成品会把栏目放在页脚前。
        </p>
      )}
      <Button
        variant="tonal"
        disabled={!vm.preview || !theme || !!vm.busy}
        onClick={() => void vm.renderReport()}
      >
        {vm.busy === "render" ? "正在渲染样张…" : "生成 HTML 和 Typst 样张"}
      </Button>
      <p className="m-0 text-xs text-muted-foreground">
        先试跑得到数据。此后换主题或排版可直接重绘，不再调用模型，也不发群。
      </p>
      {vm.report && (
        <div className="space-y-2">
          <Button size="sm" variant="outline" onClick={() => setOriginal(!original)}>
            {original ? "并排比较" : "查看原尺寸"}
          </Button>
          <div className={original ? "grid gap-3" : "grid gap-3 lg:grid-cols-2"}>
            <div className="min-w-0">
              <h5 className="mb-1 text-sm font-medium">HTML 网页</h5>
              <ReportHtmlFrame html={vm.report.html} original={original} />
            </div>
            <div className="min-w-0">
              <h5 className="mb-1 text-sm font-medium">Typst 长图</h5>
              {vm.report.typst_data_url ? (
                <div className="h-[27rem] overflow-auto rounded-xl border border-border">
                  <img
                    className={original ? "w-auto max-w-none" : "w-full"}
                    alt="Typst 报告样张"
                    src={vm.report.typst_data_url}
                  />
                </div>
              ) : (
                <p className="text-sm text-muted-foreground">{vm.report.typst_error}</p>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
