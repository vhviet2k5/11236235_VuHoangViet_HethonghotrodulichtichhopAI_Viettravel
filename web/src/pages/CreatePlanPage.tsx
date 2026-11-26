import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, Map } from "lucide-react";
import { AppBar } from "../components/layout/AppBar";
import { BottomNav } from "../components/layout/BottomNav";
import { Button, Input, Textarea } from "../components/ui";

interface WizardState {
  title: string;
  destination: string;
  start_date: string;
  end_date: string;
  notes: string;
}

const EMPTY: WizardState = { title: "", destination: "", start_date: "", end_date: "", notes: "" };
const PLAN_IDEAS = [
  "Tham quan các điểm nổi bật",
  "Thử ẩm thực địa phương",
  "Lịch trình nhẹ, ít di chuyển",
  "Ưu tiên chi phí tiết kiệm",
  "Phù hợp cho gia đình",
];

/** Build the first chat message from the required destination and optional hints. */
function buildSeedMessage(state: WizardState, ideas: string[]): string {
  const parts: string[] = [];
  if (state.title.trim()) parts.push(`tên chuyến đi: "${state.title.trim()}"`);
  parts.push(`điểm đến: ${state.destination.trim()}`);
  if (state.start_date && state.end_date) parts.push(`ngày đi: ${state.start_date} đến ${state.end_date}`);
  else if (state.start_date) parts.push(`khởi hành khoảng ${state.start_date}`);
  if (ideas.length) parts.push(`mong muốn lịch trình: ${ideas.join(", ")}`);
  if (state.notes.trim()) parts.push(`thông tin thêm: ${state.notes.trim()}`);

  return `Tôi muốn lên kế hoạch cho một chuyến đi. Đây là những gì tôi đã biết - ${parts.join("; ")}. Hãy hỏi thêm nếu cần, kiểm tra điều kiện thời tiết/tình hình rồi lập kế hoạch giúp tôi.`;
}

/** Create-plan flow: require a destination, then jump into the agent chat. */
export function CreatePlanPage() {
  const navigate = useNavigate();
  const [state, setState] = useState<WizardState>(EMPTY);
  const [ideas, setIdeas] = useState<string[]>([]);
  const [destinationError, setDestinationError] = useState("");
  const [loading, setLoading] = useState(false);

  const set = (key: keyof WizardState) => (e: { target: { value: string } }) => {
    setState((s) => ({ ...s, [key]: e.target.value }));
    if (key === "destination") setDestinationError("");
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!state.destination.trim()) {
      setDestinationError("Vui lòng nhập điểm đến để trợ lý lên lịch trình.");
      return;
    }
    setLoading(true);
    navigate("/chat", { state: { seedMessage: buildSeedMessage(state, ideas) } });
  };

  return (
    <div className="flex h-full flex-col">
      <AppBar />
      <main className="flex-1 overflow-y-auto px-4 py-4">
        <form onSubmit={submit} noValidate className="mx-auto max-w-md space-y-4">
          <h2 className="text-base font-semibold text-primary-dark">Kế hoạch chuyến đi mới</h2>
          <p className="text-xs text-gray-400">
            Hãy nhập điểm đến. Các thông tin khác có thể bổ sung khi trò chuyện với trợ lý.
          </p>
          <Input label="Tên chuyến đi (không bắt buộc)" name="title" placeholder="Hè ở Hạ Long" value={state.title} onChange={set("title")} />
          <Input
            label="Điểm đến (bắt buộc)"
            name="destination"
            placeholder="Vịnh Hạ Long"
            value={state.destination}
            onChange={set("destination")}
            required
            error={destinationError}
          />
          <div className="grid grid-cols-2 gap-3">
            <Input label="Ngày bắt đầu" name="start_date" type="date" value={state.start_date} onChange={set("start_date")} />
            <Input label="Ngày kết thúc" name="end_date" type="date" value={state.end_date} onChange={set("end_date")} />
          </div>
          <Textarea
            label="Trợ lý cần biết thêm gì không? (không bắt buộc)"
            name="notes"
            rows={3}
            placeholder="Thích hải sản, tránh chỗ đông, tiết kiệm chi phí..."
            value={state.notes}
            onChange={set("notes")}
          />
          <div>
            <p className="mb-1 text-sm font-medium text-gray-700">Gợi ý cho lịch trình</p>
            <p className="mb-2 text-xs text-gray-400">Chọn những điều bạn muốn, hoặc viết thêm số ngày, số người và ngân sách ở ô trên.</p>
            <div className="flex flex-wrap gap-2">
              {PLAN_IDEAS.map((idea) => {
                const selected = ideas.includes(idea);
                return (
                  <button
                    key={idea}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => setIdeas((current) => selected ? current.filter((item) => item !== idea) : [...current, idea])}
                    className={`rounded-full border px-3 py-1.5 text-xs transition-colors ${selected
                      ? "border-primary bg-primary text-white"
                      : "border-blue-200 bg-white text-primary hover:bg-blue-50"}`}
                  >
                    {idea}
                  </button>
                );
              })}
            </div>
          </div>
          <Button type="submit" fullWidth size="lg" loading={loading} icon={<ArrowRight className="size-4" />}>
            Lên kế hoạch cùng trợ lý
          </Button>
          <Button
            type="button"
            fullWidth
            variant="secondary"
            onClick={() => navigate("/planner")}
            icon={<Map className="size-4" />}
          >
            Tự lên kế hoạch trên bản đồ
          </Button>
        </form>
      </main>
      <BottomNav />
    </div>
  );
}
