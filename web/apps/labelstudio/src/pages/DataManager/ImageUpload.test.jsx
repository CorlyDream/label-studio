import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { API } from "../../providers/ApiProvider";
import { ImageUpload } from "./ImageUpload";

afterEach(() => {
  cleanup();
  mock.restore();
});

test("uploads a 300-image selection one file at a time, continues after validation errors and counts repeated files", async () => {
  const done = mock(() => Promise.resolve());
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
  render(<ImageUpload projectId={25} onComplete={done} />);
  fireEvent.click(screen.getByRole("button", { name: "上传图片" }));
  const file = new File(["test"], "same.jpg");
  fireEvent.change(screen.getByLabelText("选择图片或将图片拖到这里"), { target: { files: Array(300).fill(file) } });
  expect(send).toHaveBeenCalledTimes(1);
  await act(async () => {
    finishFirst({ task_id: 11 });
  });
  await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
  expect(send).toHaveBeenCalledTimes(300);
  for (const [endpoint, params, options] of send.mock.calls) {
    expect(endpoint).toBe("uploadProjectImage");
    expect(params.pk).toBe(25);
    expect([...options.body.keys()]).toEqual(["image"]);
  }
  expect(screen.getByRole("status")).toHaveTextContent("已处理 300 / 300 张 · 成功 299 · 失败 1");
  expect(screen.getByText(/Invalid image/)).toBeTruthy();
});

test("stops on an unknown save result and reports unsent dropped files", async () => {
  const send = spyOn(API, "invoke").mockResolvedValue(null);
  render(<ImageUpload projectId={25} onComplete={mock()} />);
  fireEvent.click(screen.getByRole("button", { name: "上传图片" }));
  const file = new File(["test"], "one.jpg");
  fireEvent.drop(screen.getByLabelText("选择图片或将图片拖到这里").parentElement, {
    dataTransfer: { files: [file, file] },
  });
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("待确认 1 · 未上传 1"));
  expect(send).toHaveBeenCalledTimes(1);
});
