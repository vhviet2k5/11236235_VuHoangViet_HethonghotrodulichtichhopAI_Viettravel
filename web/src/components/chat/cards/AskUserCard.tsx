import { CornerDownRight, HelpCircle, Send } from "lucide-react";
import { useState } from "react";
import type { AskUserEvent } from "../../../lib/types";

interface AskUserCardProps {
  event: AskUserEvent;
  /** value is what the backend expects; label is what the user tapped and
   *  what gets echoed into the transcript. */
  onAnswer: (questionId: string, value: string, label: string) => void;
  disabled?: boolean;
  error?: string | null;
}

/** Answer panel shown in place of the input while a question is pending.
 *  The question itself lives in the conversation above; this card carries a
 *  short summary, the quick answers (never more than 3 - the server caps the
 *  list, this slice guards older restored events), and one free-text field. */
export function AskUserCard({ event, onAnswer, disabled, error }: AskUserCardProps) {
  const [text, setText] = useState("");
  const allowFreeText = event.free_text_allowed !== false;
  const options = event.options.slice(0, 3);

  const submitFreeText = () => {
    const value = text.trim();
    if (!value || disabled) return;
    onAnswer(event.question_id, value, value);
    setText("");
  };

  return (
    <div className="rounded-2xl border border-blue-200 bg-white p-4 shadow-sm">
      <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-primary">
        <HelpCircle className="size-3.5" /> Trợ lý cần bạn trả lời
      </p>
      <p className="mt-1 line-clamp-2 text-xs text-gray-500">{event.question}</p>

      {options.length > 0 && (
        <div className="mt-3 grid gap-1.5">
          {options.map((opt) => (
            <button
              key={opt.value}
              disabled={disabled}
              onClick={() => onAnswer(event.question_id, opt.value, opt.label)}
              className="flex items-center gap-2 rounded-xl border border-blue-200 bg-blue-50/40 px-3
                py-2.5 text-left text-sm font-medium text-blue-900 transition-colors
                hover:border-primary hover:bg-primary hover:text-white
                disabled:cursor-not-allowed disabled:opacity-50"
            >
              <CornerDownRight className="size-3.5 shrink-0 opacity-60" />
              <span className="min-w-0 flex-1 truncate">{opt.label}</span>
            </button>
          ))}
        </div>
      )}

      {allowFreeText && (
        <div className="mt-2 flex gap-2">
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && submitFreeText()}
            disabled={disabled}
            placeholder="Hoặc tự nhập câu trả lời..."
            className="min-w-0 flex-1 rounded-xl border border-blue-200 bg-white px-3 py-2 text-base
              placeholder:text-gray-400 focus:border-primary focus:outline-none"
          />
          <button
            type="button"
            onClick={submitFreeText}
            disabled={disabled || !text.trim()}
            aria-label="Gửi câu trả lời"
            className="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary
              text-white transition-colors hover:bg-primary-dark disabled:opacity-40"
          >
            <Send className="size-4" />
          </button>
        </div>
      )}

      {error && (
        <p role="alert" className="mt-2 text-xs font-medium text-red-600">
          {error}
        </p>
      )}
    </div>
  );
}
