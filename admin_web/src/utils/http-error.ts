/**
 * HTTP 错误与中文提示
 *
 * 后端为 FastAPI，业务错误统一返回 `{ detail: string | [{ msg }] }`。
 */

export class ApiError extends Error {
  readonly status: number;
  readonly payload: unknown;

  constructor(message: string, status: number, payload?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

const STATUS_TEXT: Record<number, string> = {
  400: "请求参数有误",
  401: "登录已过期，请重新登录",
  402: "积分不足",
  403: "没有权限执行该操作",
  404: "请求的资源不存在",
  409: "操作冲突，请刷新后重试",
  422: "提交的数据不合法",
  429: "请求过于频繁，请稍后重试",
  500: "服务器内部错误",
  502: "网关错误，请稍后重试",
  503: "服务暂不可用，请稍后重试",
  504: "请求超时，请稍后重试",
};

function extractDetail(payload: unknown): string {
  if (typeof payload === "string") return payload.trim();
  if (!payload || typeof payload !== "object") return "";

  const record = payload as Record<string, unknown>;
  const detail = record.detail ?? record.message ?? record.error;

  if (typeof detail === "string") return detail.trim();

  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && typeof (item as { msg?: unknown }).msg === "string") {
          return (item as { msg: string }).msg;
        }
        return "";
      })
      .filter(Boolean)
      .join("；");
  }
  return "";
}

/**
 * 组合中文错误提示：后端已有中文说明时直接展示，否则追加状态说明。
 */
export function buildErrorMessage(status: number, payload: unknown): string {
  const base = STATUS_TEXT[status] ?? "请求失败";
  const detail = extractDetail(payload);
  if (!detail) return `${base}（状态码 ${status}）`;

  const hasChinese = /[\u4e00-\u9fa5]/.test(detail);
  return hasChinese ? detail : `${base}（${detail}）`;
}

/** 把任意异常转换成可展示的中文提示。 */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return "请求失败，请稍后重试";
}
