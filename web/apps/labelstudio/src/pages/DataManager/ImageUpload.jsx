import { Button, ModalWindow } from "@humansignal/ui";
import { useEffect, useId, useRef, useState } from "react";
import { API } from "../../providers/ApiProvider";

const extensions = [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"];

async function uploadImage(projectId, file) {
  const body = new FormData();
  body.append("image", file);
  return API.invoke(
    "uploadProjectImage",
    { pk: projectId },
    { headers: { "Content-Type": "multipart/form-data" }, body },
  );
}

export function ImageUpload({ projectId, onComplete }) {
  const inputId = useId();
  const [open, setOpen] = useState(false);
  const [batch, setBatch] = useState(null);
  const active = useRef(false);
  useEffect(
    () => () => {
      active.current = false;
    },
    [],
  );

  async function start(files) {
    if (active.current || !files.length) return;
    active.current = true;
    const result = { total: files.length, success: 0, errors: [], unknown: 0, current: "" };
    const show = () => setBatch({ ...result, errors: [...result.errors] });
    for (const file of files) {
      result.current = file.name;
      show();
      if (!extensions.some((ext) => file.name.toLowerCase().endsWith(ext))) {
        result.errors.push({ name: file.name, reason: "不支持的图片格式" });
        continue;
      }
      let response;
      try {
        response = await uploadImage(projectId, file);
      } catch {
        // Without a response the server may already have committed this task.
      }
      if (!active.current) return;
      if (response?.task_id) {
        result.success++;
        continue;
      }
      const status = response?.$meta?.status;
      if (!(status >= 400 && status < 500)) {
        result.unknown++;
        result.errors.push({ name: file.name, reason: "保存结果待确认，请查看任务列表" });
        break;
      }
      const error = response.response;
      const reason = error?.validation_errors?.non_field_errors?.join("；") || error?.detail || response.error;
      result.errors.push({ name: file.name, reason: reason || "上传失败" });
      if ([401, 403, 404, 429].includes(status)) break;
    }
    result.current = "";
    show();
    try {
      if (result.success || result.unknown) await onComplete();
    } catch {
      setBatch((previous) => ({ ...previous, refreshError: "任务列表刷新失败，请手动刷新。" }));
    } finally {
      active.current = false;
    }
  }

  const processed = batch ? batch.success + batch.errors.length : 0;
  return (
    <>
      <Button
        size="small"
        look="outlined"
        onClick={() => {
          setBatch(null);
          setOpen(true);
        }}
      >
        上传图片
      </Button>
      <ModalWindow
        open={open}
        title="上传图片"
        size="small"
        onOpenChange={(next) => {
          if (!active.current) setOpen(next);
        }}
        showCloseButton={!batch?.current}
        closeOnScrimClick={false}
      >
        <div
          className="flex flex-col gap-base rounded border border-dashed p-wide"
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => {
            event.preventDefault();
            void start(Array.from(event.dataTransfer.files));
          }}
        >
          <label htmlFor={inputId}>选择图片或将图片拖到这里</label>
          <input
            id={inputId}
            type="file"
            name="image"
            accept={extensions.join(",")}
            multiple
            disabled={Boolean(batch?.current)}
            onChange={(event) => {
              const files = Array.from(event.target.files);
              event.target.value = "";
              void start(files);
            }}
          />
        </div>
        {batch && (
          <div className="mt-base">
            <progress aria-label="上传进度" value={processed} max={batch.total} className="w-full" />
            <p role="status">
              已处理 {processed} / {batch.total} 张 · 成功 {batch.success} · 失败 {batch.errors.length - batch.unknown}
              {batch.unknown > 0 && ` · 待确认 ${batch.unknown}`}
              {!batch.current && processed < batch.total && ` · 未上传 ${batch.total - processed}`}
            </p>
            {batch.current && <p>正在上传 {batch.current}，请勿关闭页面。</p>}
            {batch.refreshError && <p role="alert">{batch.refreshError}</p>}
            <ul>
              {batch.errors.map(({ name, reason }, index) => (
                <li key={index}>
                  {name} — {reason}
                </li>
              ))}
            </ul>
          </div>
        )}
      </ModalWindow>
    </>
  );
}
