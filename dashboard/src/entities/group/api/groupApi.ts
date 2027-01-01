import { apiGet, extractData } from "@/shared/api/bridge";
import { z } from "zod";
import { groupItemSchema, type GroupItem } from "@/entities/group/model/types";

let cachedGroups: GroupItem[] | null = null;

export function invalidateGroupsCache(): void {
  cachedGroups = null;
}

export async function fetchDistinctGroups(forceRefresh = false): Promise<GroupItem[]> {
  if (!forceRefresh && cachedGroups !== null) {
    return cachedGroups;
  }

  const res = await apiGet<unknown>("groups");
  const parsed = z.array(groupItemSchema).safeParse(extractData<unknown>(res));
  if (!parsed.success) throw new Error("群列表格式不正确，请刷新页面或检查插件版本。");
  const list = parsed.data;

  cachedGroups = list;
  return list;
}

export async function fetchSeenQqGroups(instance: string): Promise<GroupItem[]> {
  const res = await apiGet<unknown>("groups", { qq_platform_id: instance });
  const parsed = z.array(groupItemSchema).safeParse(extractData<unknown>(res));
  if (!parsed.success) throw new Error("已登记群列表格式不正确。");
  return parsed.data.filter((group) => group.platform === instance);
}

export async function fetchGroupSessions(): Promise<GroupItem[]> {
  const res = await apiGet<unknown>("groups", { by_session: true });
  const parsed = z.array(groupItemSchema).safeParse(extractData<unknown>(res));
  if (!parsed.success) throw new Error("群列表格式不正确，请刷新页面或检查插件版本。");
  return parsed.data;
}
