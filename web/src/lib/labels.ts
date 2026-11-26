/** Vietnamese display labels for server enums, agent tool names, and
 *  machine reasons. Anything unknown falls back to the raw value. */

export const STATUS_LABELS: Record<string, string> = {
  draft: "Bản nháp",
  planning: "Đang lập kế hoạch",
  ongoing: "Đang đi",
  completed: "Đã hoàn thành",
  cancelled: "Đã hủy",
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

export const CATEGORY_LABELS: Record<string, string> = {
  food: "Ăn uống",
  transport: "Di chuyển",
  ticket: "Vé tham quan",
  hotel: "Lưu trú",
  shopping: "Mua sắm",
  other: "Khác",
};

export function categoryLabel(category: string): string {
  return CATEGORY_LABELS[category] ?? category;
}

/** Agent tool names -> friendly progress lines shown in the chat. */
const TOOL_PROGRESS: Record<string, string> = {
  check_conditions: "Đang kiểm tra thời tiết và mức độ đông đúc…",
  search_places: "Đang tìm địa điểm phù hợp…",
  get_weather: "Đang tra thời tiết…",
  build_plan: "Đang dựng lịch trình…",
  plan_trip: "Đang dựng lịch trình…",
  news_check: "Đang đọc tin tức du lịch…",
  create_trip: "Đang tạo chuyến đi…",
  update_route_plan: "Đang cập nhật lộ trình…",
  delete_trip: "Đang xóa chuyến đi…",
  delete_cost: "Đang xóa ghi chú chi phí…",
};

/** Agent tool names -> what the tool does (for approval cards). */
const TOOL_NAMES: Record<string, string> = {
  check_conditions: "Kiểm tra thời tiết & đông đúc",
  search_places: "Tìm địa điểm",
  get_weather: "Tra thời tiết",
  build_plan: "Dựng lịch trình",
  plan_trip: "Dựng lịch trình",
  news_check: "Đọc tin tức du lịch",
  create_trip: "Tạo chuyến đi",
  update_route_plan: "Cập nhật lộ trình",
  delete_trip: "Xóa chuyến đi",
  delete_cost: "Xóa ghi chú chi phí",
};

export function toolProgressLabel(tool: string): string {
  return TOOL_PROGRESS[tool] ?? "Đang xử lý…";
}

export function toolNameLabel(tool: string): string {
  return TOOL_NAMES[tool] ?? tool;
}

/** Turn a raw status message from the agent ("Calling check_conditions…")
 *  into a user-facing Vietnamese line. */
export function friendlyStatusMessage(message: string): string {
  const calling = message.match(/Calling\s+(\w+)/);
  if (calling) return toolProgressLabel(calling[1]);
  const KNOWN: Record<string, string> = {
    "Planning model unavailable": "Mô hình lập kế hoạch đang bận — tạm dùng chế độ hạn chế.",
  };
  return KNOWN[message] ?? message;
}

export const STATUS_REASON_LABELS: Record<string, string> = {
  degraded: "chế độ hạn chế",
  max_iterations: "dừng sớm để tránh quá tải",
  token_budget: "dừng sớm do giới hạn dung lượng",
  wall_clock: "dừng sớm do hết thời gian chờ",
  usd_budget: "dừng sớm do giới hạn chi phí",
  no_progress: "dừng sớm vì thiếu tiến triển",
  approval_expired: "hết thời gian chờ phê duyệt",
  agent_error: "lỗi xử lý",
};

export function statusReasonLabel(reason: string): string {
  return STATUS_REASON_LABELS[reason] ?? reason;
}

export const APPROVAL_DECISION_LABELS: Record<string, string> = {
  approved: "đã được phê duyệt",
  rejected: "đã bị từ chối",
  cancelled: "đã bị hủy",
  expired: "hết thời gian chờ",
};

export function approvalDecisionLabel(decision: string): string {
  return APPROVAL_DECISION_LABELS[decision] ?? decision;
}
