import { IconRefresh } from "@tabler/icons-react";
import { Button } from "@/shared/ui/button";
import { Input } from "@/shared/ui/input";
import { SearchSelect } from "@/shared/ui/search-select";
import { useComicModels } from "@/widgets/config-form/model/useComicModels";

interface ComicModelFieldProps {
  id: string;
  "aria-label": string;
  "aria-describedby"?: string;
  "aria-invalid": boolean;
  value: string;
  onChange: (value: string) => void;
}

export function ComicModelField({ value, onChange, ...common }: ComicModelFieldProps) {
  const { loading, notice, options, refresh } = useComicModels(value);
  return (
    <div className="grid min-w-0 gap-2">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <Input
          {...common}
          className="min-w-40 grow basis-64"
          value={value}
          placeholder="跟随会话或全局默认模型"
          onChange={(event) => onChange(event.target.value)}
        />
        <div className="grid grid-cols-[8rem_auto] items-center gap-2">
          <SearchSelect
            label="选择生图模型"
            triggerText={loading ? "读取中…" : "选择模型"}
            value={value.trim()}
            options={options}
            onChange={onChange}
            disabled={loading || options.length === 1}
            virtual
          />
          <Button
            variant="outline"
            size="icon"
            aria-label="刷新生图模型列表"
            disabled={loading}
            onClick={refresh}
          >
            <IconRefresh aria-hidden="true" />
          </Button>
        </div>
      </div>
      {notice && !common["aria-invalid"] && (
        <p role="status" className="m-0 text-sm text-muted-foreground">
          {notice}
        </p>
      )}
    </div>
  );
}
