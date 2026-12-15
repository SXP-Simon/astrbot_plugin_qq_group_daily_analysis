import { useEffect, useState } from "react";
import { fetchComicModels } from "@/entities/comic/api/comicApi";

/** 仅在显示漫画专用模型字段时查询，列表刷新不改动表单草稿。 */
export function useComicModels(value: string) {
  const [revision, setRevision] = useState(0);
  const [models, setModels] = useState<string[] | null>();
  useEffect(() => {
    let active = true;
    void fetchComicModels().then(
      (items) => {
        if (active) setModels(items);
      },
      () => {
        if (active) setModels(null);
      },
    );
    return () => {
      active = false;
    };
  }, [revision]);

  let notice = "";
  if (models === null) notice = "暂时无法读取模型列表，可手动填写或稍后刷新。";
  else if (models?.length === 0) notice = "通用生图暂无可选模型，可手动填写。";
  else if (models && value.trim() && !models.includes(value.trim()))
    notice = "当前填写的模型不在可用列表中，请核对名称或刷新列表。";

  return {
    loading: models === undefined,
    notice,
    options: [
      { value: "", label: "跟随会话或全局默认模型" },
      ...(models ?? []).map((model) => ({ value: model, label: model })),
    ],
    refresh() {
      setModels(undefined);
      setRevision((current) => current + 1);
    },
  };
}
