import { Button, ModalWindow } from "@humansignal/ui";
import { useEffect, useId, useRef, useState } from "react";
import { API } from "../../providers/ApiProvider";

const extensions = [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"];
const maxDisplayedInvalidFiles = 5;

function isSupportedImage(file) {
  return extensions.some((ext) => file.name.toLowerCase().endsWith(ext));
}

function createUploadBatchId(now = new Date()) {
  const pad = (value) => String(value).padStart(2, "0");
  const date = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`;
  const time = `${pad(now.getHours())}${pad(now.getMinutes())}`;
  const alphabet = "abcdefghijklmnopqrstuvwxyz0123456789";
  let suffix = "";
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    const bytes = new Uint8Array(4);
    crypto.getRandomValues(bytes);
    suffix = Array.from(bytes, (byte) => alphabet[byte % alphabet.length]).join("");
  } else {
    for (let i = 0; i < 4; i++) {
      suffix += alphabet[Math.floor(Math.random() * alphabet.length)];
    }
  }
  return `${date}-${time}-${suffix}`;
}

function samplePreviewFiles(validFiles) {
  if (!validFiles.length) return [];
  if (validFiles.length === 1) {
    return [{ label: "预览图片", file: validFiles[0] }];
  }
  return [
    { label: "第 1 张", file: validFiles[0] },
    { label: `第 ${validFiles.length} 张（末尾）`, file: validFiles[validFiles.length - 1] },
  ];
}

async function uploadImage(projectId, file, uploadBatch) {
  const body = new FormData();
  body.append("image", file);
  body.append("upload_batch", uploadBatch);
  return API.invoke(
    "uploadProjectImage",
    { pk: projectId },
    { headers: { "Content-Type": "multipart/form-data" }, body },
  );
}

export function ImageUpload({ projectId, projectTitle, onComplete }) {
  const inputId = useId();
  const [open, setOpen] = useState(false);
  const [staged, setStaged] = useState(null);
  const [previews, setPreviews] = useState([]);
  const [batch, setBatch] = useState(null);
  const [stopping, setStopping] = useState(false);
  const [copied, setCopied] = useState(false);
  const active = useRef(false);
  const stopRequested = useRef(false);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      active.current = false;
      stopRequested.current = true;
    };
  }, []);

  useEffect(() => {
    if (!staged?.valid.length) {
      setPreviews([]);
      return;
    }
    const sampled = samplePreviewFiles(staged.valid);
    const createdUrls = [];
    const nextPreviews = sampled.map(({ label, file }) => {
      const url =
        typeof URL !== "undefined" && typeof URL.createObjectURL === "function" ? URL.createObjectURL(file) : "";
      if (url) createdUrls.push(url);
      return { label, name: file.name, url };
    });
    setPreviews(nextPreviews);
    return () => {
      if (typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") {
        for (const url of createdUrls) {
          URL.revokeObjectURL(url);
        }
      }
    };
  }, [staged]);

  function stageFiles(files) {
    if (active.current || !files.length) return;
    const valid = [];
    const invalid = [];
    for (const file of files) {
      if (isSupportedImage(file)) {
        valid.push(file);
      } else {
        invalid.push(file);
      }
    }
    setBatch(null);
    setCopied(false);
    setStaged({ valid, invalid });
  }

  async function confirmUpload() {
    if (active.current || !staged?.valid.length) return;
    const files = staged.valid;
    const batchId = createUploadBatchId();
    setStaged(null);
    setCopied(false);
    setStopping(false);
    active.current = true;
    stopRequested.current = false;

    const result = {
      batchId,
      total: files.length,
      success: 0,
      errors: [],
      unknown: 0,
      current: "",
      stopped: false,
    };
    const show = () => {
      if (mounted.current) {
        setBatch({ ...result, errors: [...result.errors] });
      }
    };

    for (const file of files) {
      if (stopRequested.current) {
        result.stopped = true;
        break;
      }
      result.current = file.name;
      show();
      let response;
      try {
        response = await uploadImage(projectId, file, batchId);
      } catch {
        // Without a response the server may already have committed this task.
      }
      if (!mounted.current) return;
      if (response?.task_id) {
        result.success++;
      } else {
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
      if (stopRequested.current) {
        result.stopped = true;
        break;
      }
    }

    result.current = "";
    show();
    if (mounted.current) {
      setStopping(false);
    }
    try {
      if (result.success || result.unknown) await onComplete();
    } catch {
      if (mounted.current) {
        setBatch((previous) => (previous ? { ...previous, refreshError: "任务列表刷新失败，请手动刷新。" } : previous));
      }
    } finally {
      active.current = false;
      stopRequested.current = false;
    }
  }

  async function copyBatchId() {
    if (!batch?.batchId) return;
    try {
      await navigator.clipboard?.writeText(batch.batchId);
      if (mounted.current) setCopied(true);
    } catch {
      // Clipboard API may be unavailable in restricted contexts.
    }
  }

  const uploading = Boolean(batch?.current);
  const processed = batch ? batch.success + batch.errors.length : 0;
  const remaining = batch ? batch.total - processed : 0;

  return (
    <>
      <Button
        size="small"
        look="outlined"
        onClick={() => {
          setStaged(null);
          setBatch(null);
          setCopied(false);
          setStopping(false);
          setOpen(true);
        }}
      >
        上传图片
      </Button>
      <ModalWindow
        open={open}
        title={projectTitle ? `上传图片 - ${projectTitle}` : "上传图片"}
        size="medium"
        onOpenChange={(next) => {
          if (!active.current) {
            if (!next) {
              setStaged(null);
              setCopied(false);
            }
            setOpen(next);
          }
        }}
        showCloseButton={!uploading}
        closeOnScrimClick={false}
      >
        <div
          className="flex flex-col gap-base rounded border border-dashed p-wide"
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => {
            event.preventDefault();
            stageFiles(Array.from(event.dataTransfer.files));
          }}
        >
          <label htmlFor={inputId}>
            {staged ? "重新选择或拖入图片（将替换当前待确认批次）" : "选择图片或将图片拖到这里"}
          </label>
          <input
            id={inputId}
            type="file"
            name="image"
            accept={extensions.join(",")}
            multiple
            disabled={uploading}
            onChange={(event) => {
              const files = Array.from(event.target.files);
              event.target.value = "";
              stageFiles(files);
            }}
          />
        </div>

        {staged && (
          <div className="mt-base flex flex-col gap-base">
            <div className="flex flex-col gap-tight">
              {staged.valid.length > 0 ? (
                <p>已选择 {staged.valid.length} 张待上传图片，请确认预览无误后点击「确认上传」。</p>
              ) : (
                <p role="alert">未选择支持的图片格式，请重新选择 JPEG、PNG、GIF、BMP 或 WebP 图片。</p>
              )}
              {staged.invalid.length > 0 && (
                <p role="alert">
                  已排除 {staged.invalid.length} 个不支持格式的文件：
                  {staged.invalid
                    .slice(0, maxDisplayedInvalidFiles)
                    .map((file) => file.name)
                    .join("、")}
                  {staged.invalid.length > maxDisplayedInvalidFiles ? " 等" : ""}
                </p>
              )}
            </div>

            {previews.length > 0 && (
              <div className={previews.length > 1 ? "grid grid-cols-2 gap-base" : "grid grid-cols-1 gap-base"}>
                {previews.map((preview) => (
                  <figure
                    key={`${preview.label}-${preview.name}`}
                    className="m-0 flex flex-col gap-tight rounded border p-tight"
                  >
                    {preview.url && (
                      <img src={preview.url} alt={preview.name} className="h-36 w-full rounded object-contain" />
                    )}
                    <figcaption className="truncate text-body-small" title={preview.name}>
                      {preview.label}：{preview.name}
                    </figcaption>
                  </figure>
                ))}
              </div>
            )}

            <div className="flex items-center justify-end gap-tight">
              <Button
                size="small"
                look="outlined"
                variant="neutral"
                onClick={() => {
                  setStaged(null);
                  setCopied(false);
                }}
              >
                清空
              </Button>
              <Button
                size="small"
                variant="primary"
                disabled={staged.valid.length === 0}
                onClick={() => {
                  void confirmUpload();
                }}
              >
                确认上传（{staged.valid.length} 张）
              </Button>
            </div>
          </div>
        )}

        {batch && (
          <div className="mt-base flex flex-col gap-tight">
            <div className="flex items-center justify-between gap-tight">
              <span>上传批次：{batch.batchId}</span>
              <Button size="smaller" look="outlined" variant="neutral" onClick={() => void copyBatchId()}>
                {copied ? "已复制" : "复制批次号"}
              </Button>
            </div>
            <progress aria-label="上传进度" value={processed} max={batch.total} className="w-full" />
            <p role="status">
              已处理 {processed} / {batch.total} 张 · 成功 {batch.success} · 失败 {batch.errors.length - batch.unknown}
              {batch.unknown > 0 && ` · 待确认 ${batch.unknown}`}
              {!uploading && remaining > 0 && ` · ${batch.stopped ? "已停止，未上传" : "未上传"} ${remaining}`}
            </p>
            {uploading && (
              <div className="flex items-center justify-between gap-tight">
                <p>正在上传 {batch.current}，请勿关闭页面。</p>
                <Button
                  size="small"
                  look="outlined"
                  variant="negative"
                  disabled={stopping}
                  onClick={() => {
                    stopRequested.current = true;
                    setStopping(true);
                  }}
                >
                  {stopping ? "正在停止..." : "停止上传"}
                </Button>
              </div>
            )}
            {batch.refreshError && <p role="alert">{batch.refreshError}</p>}
            {batch.errors.length > 0 && (
              <ul>
                {batch.errors.map(({ name, reason }, index) => (
                  <li key={index}>
                    {name} — {reason}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </ModalWindow>
    </>
  );
}
