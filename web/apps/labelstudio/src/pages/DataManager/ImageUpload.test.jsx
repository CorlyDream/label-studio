import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { API } from "../../providers/ApiProvider";
import { ImageUpload } from "./ImageUpload";

afterEach(() => {
  cleanup();
  mock.restore();
});

test("stages files for preview before uploading, sends one shared batch id on confirm, and continues after 400 errors", async () => {
  const done = mock(() => Promise.resolve());
  const createUrl = spyOn(URL, "createObjectURL").mockImplementation((file) => `blob:${file.name}`);
  const revokeUrl = spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  let finishFirst;
  const send = spyOn(API, "invoke")
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishFirst = resolve;
        }),
    )
    .mockResolvedValueOnce({ $meta: { status: 400 }, response: { detail: "Invalid image" } })
    .mockResolvedValue({ task_id: 12 });

  render(<ImageUpload projectId={25} projectTitle="产线质检" onComplete={done} />);
  fireEvent.click(screen.getByRole("button", { name: "上传图片" }));

  const first = new File(["first"], "first.jpg");
  const middle = new File(["mid"], "middle.jpg");
  const last = new File(["last"], "last.jpg");
  const invalid = new File(["note"], "readme.txt");
  const files = [first, ...Array(298).fill(middle), last, invalid];

  fireEvent.change(screen.getByLabelText("选择图片或将图片拖到这里"), { target: { files } });

  // Selecting files must not start uploading before confirmation.
  expect(send).not.toHaveBeenCalled();
  expect(screen.getByRole("heading", { name: "上传图片 - 产线质检" })).toBeTruthy();
  expect(screen.getByText(/已选择 300 张待上传图片/)).toBeTruthy();
  expect(screen.getByText(/已排除 1 个不支持格式的文件：readme\.txt/)).toBeTruthy();
  expect(createUrl).toHaveBeenCalledTimes(2);
  expect(screen.getByAltText("first.jpg").getAttribute("src")).toBe("blob:first.jpg");
  expect(screen.getByAltText("last.jpg").getAttribute("src")).toBe("blob:last.jpg");

  fireEvent.click(screen.getByRole("button", { name: "确认上传（300 张）" }));
  expect(revokeUrl).toHaveBeenCalledTimes(2);
  expect(send).toHaveBeenCalledTimes(1);

  await act(async () => {
    finishFirst({ task_id: 11 });
  });
  await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
  expect(send).toHaveBeenCalledTimes(300);

  const batchIds = new Set();
  for (const [endpoint, params, options] of send.mock.calls) {
    expect(endpoint).toBe("uploadProjectImage");
    expect(params.pk).toBe(25);
    expect([...options.body.keys()]).toEqual(["image", "upload_batch"]);
    batchIds.add(options.body.get("upload_batch"));
  }
  expect(batchIds.size).toBe(1);
  const [batchId] = [...batchIds];
  expect(batchId).toMatch(/^\d{8}-\d{4}-[a-z0-9]{4}$/);
  expect(screen.getByText(`上传批次：${batchId}`)).toBeTruthy();
  expect(screen.getByRole("status")).toHaveTextContent("已处理 300 / 300 张 · 成功 299 · 失败 1");
  expect(screen.getByText(/Invalid image/)).toBeTruthy();
});

test("replaces staged selection on re-select and disables confirm when no supported images are selected", () => {
  spyOn(URL, "createObjectURL").mockImplementation((file) => `blob:${file.name}`);
  const revokeUrl = spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  const send = spyOn(API, "invoke");

  render(<ImageUpload projectId={25} projectTitle="产线质检" onComplete={mock()} />);
  fireEvent.click(screen.getByRole("button", { name: "上传图片" }));

  fireEvent.change(screen.getByLabelText("选择图片或将图片拖到这里"), {
    target: { files: [new File(["a"], "a.png")] },
  });
  expect(screen.getByAltText("a.png")).toBeTruthy();
  expect(screen.getByRole("button", { name: "确认上传（1 张）" }).disabled).toBe(false);

  // Re-selecting replaces the previous staged batch and revokes old preview URLs.
  fireEvent.change(screen.getByLabelText(/重新选择或拖入图片/), {
    target: { files: [new File(["bad"], "doc.pdf")] },
  });
  expect(revokeUrl).toHaveBeenCalledWith("blob:a.png");
  expect(screen.queryByAltText("a.png")).toBeNull();
  expect(screen.getByRole("button", { name: "确认上传（0 张）" }).disabled).toBe(true);
  expect(send).not.toHaveBeenCalled();
});

test("stops uploading remaining files after clicking stop while finishing the in-flight image cleanly", async () => {
  const done = mock(() => Promise.resolve());
  spyOn(URL, "createObjectURL").mockImplementation((file) => `blob:${file.name}`);
  spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  let finishFirst;
  const send = spyOn(API, "invoke").mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finishFirst = resolve;
      }),
  );

  render(<ImageUpload projectId={25} projectTitle="产线质检" onComplete={done} />);
  fireEvent.click(screen.getByRole("button", { name: "上传图片" }));
  fireEvent.drop(screen.getByLabelText("选择图片或将图片拖到这里").parentElement, {
    dataTransfer: { files: [new File(["1"], "1.jpg"), new File(["2"], "2.jpg"), new File(["3"], "3.jpg")] },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认上传（3 张）" }));
  expect(send).toHaveBeenCalledTimes(1);

  fireEvent.click(screen.getByRole("button", { name: "停止上传" }));
  expect(screen.getByRole("button", { name: "正在停止..." }).disabled).toBe(true);

  await act(async () => {
    finishFirst({ task_id: 101 });
  });
  await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
  expect(send).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("status")).toHaveTextContent("已处理 1 / 3 张 · 成功 1 · 失败 0 · 已停止，未上传 2");
});

test("stops on an unknown save result and reports unsent dropped files", async () => {
  spyOn(URL, "createObjectURL").mockImplementation((file) => `blob:${file.name}`);
  spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  const send = spyOn(API, "invoke").mockResolvedValue(null);
  render(<ImageUpload projectId={25} onComplete={mock()} />);
  fireEvent.click(screen.getByRole("button", { name: "上传图片" }));
  const file = new File(["test"], "one.jpg");
  fireEvent.drop(screen.getByLabelText("选择图片或将图片拖到这里").parentElement, {
    dataTransfer: { files: [file, file] },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认上传（2 张）" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("待确认 1 · 未上传 1"));
  expect(send).toHaveBeenCalledTimes(1);
});
