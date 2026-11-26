import { useState, type FormEvent } from "react";
import { Send, Square } from "lucide-react";

interface ChatInputBarProps {
  onSend: (text: string) => void;
  /** Blocks sending while the assistant is answering. */
  disabled?: boolean;
  /** Shows a Stop button instead of Send while a response streams in. */
  streaming?: boolean;
  onStop?: () => void;
  placeholder?: string;
}

export function ChatInputBar({
  onSend,
  disabled,
  streaming,
  onStop,
  placeholder = "Hỏi về chuyến đi của bạn...",
}: ChatInputBarProps) {
  const [text, setText] = useState("");

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const value = text.trim();
    if (!value || disabled) return;
    onSend(value);
    setText("");
  };

  return (
    <form
      onSubmit={submit}
      className="flex items-center gap-2 border-t border-blue-100 bg-white px-3 pb-[max(0.625rem,env(safe-area-inset-bottom))] pt-2.5"
    >
      <input
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={placeholder}
        aria-label="Tin nhắn"
        className="min-w-0 flex-1 rounded-full border border-blue-200 bg-blue-50/50 px-4 py-2.5
          text-base placeholder:text-gray-400 focus:border-primary focus:bg-white focus:outline-none"
      />
      {streaming && onStop ? (
        <button
          type="button"
          onClick={onStop}
          aria-label="Dừng trả lời"
          title="Dừng trả lời"
          className="flex size-10 shrink-0 items-center justify-center rounded-full border border-red-200
            bg-white text-red-600 transition-colors hover:bg-red-50"
        >
          <Square className="size-3.5 fill-current" />
        </button>
      ) : (
        <button
          type="submit"
          disabled={disabled || !text.trim()}
          aria-label="Gửi tin nhắn"
          className="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary text-white
            transition-colors hover:bg-primary-dark disabled:opacity-40"
        >
          <Send className="size-4" />
        </button>
      )}
    </form>
  );
}
