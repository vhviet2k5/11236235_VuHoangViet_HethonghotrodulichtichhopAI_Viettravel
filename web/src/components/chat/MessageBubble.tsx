import { Bot, HelpCircle } from "lucide-react";
import { memo, type ReactNode } from "react";

interface MessageBubbleProps {
  role: "user" | "assistant" | "system";
  text: string;
}

/** Render **bold** spans inside a line. Escaped by construction - the split
 *  parts are rendered as text nodes, never as HTML. */
function renderInline(text: string, keyPrefix: string): ReactNode[] {
  return text
    .split(/(\*\*[^*]+\*\*)/g)
    .filter((part) => part.length > 0)
    .map((part, i) =>
      part.startsWith("**") && part.endsWith("**") && part.length > 4 ? (
        <strong key={`${keyPrefix}-${i}`} className="font-semibold">
          {part.slice(2, -2)}
        </strong>
      ) : (
        <span key={`${keyPrefix}-${i}`}>{part}</span>
      )
    );
}

/** Dependency-free markdown for agent messages: headings (###), bullets,
 *  numbered lists, and **bold**. Agent replies are written in markdown, so
 *  rendering them as raw text was unreadable for the main use case. */
function MarkdownText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let bullets: string[] = [];
  let ordered = false;

  const flushList = () => {
    if (bullets.length === 0) return;
    const items = bullets.map((item, i) => <li key={i}>{renderInline(item, `li-${blocks.length}-${i}`)}</li>);
    blocks.push(
      ordered ? (
        <ol key={`b${blocks.length}`} className="ml-5 list-decimal space-y-1">
          {items}
        </ol>
      ) : (
        <ul key={`b${blocks.length}`} className="ml-5 list-disc space-y-1">
          {items}
        </ul>
      )
    );
    bullets = [];
  };

  for (const raw of text.split("\n")) {
    const line = raw.trimEnd();
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    const bullet = line.match(/^[-*]\s+(.*)$/);
    const numbered = line.match(/^(\d+)[.)]\s+(.*)$/);
    if (heading) {
      flushList();
      blocks.push(
        <p key={`b${blocks.length}`} className="mt-1.5 font-semibold text-gray-900">
          {renderInline(heading[2], `h-${blocks.length}`)}
        </p>
      );
    } else if (bullet) {
      if (ordered) flushList();
      ordered = false;
      bullets.push(bullet[1]);
    } else if (numbered) {
      if (!ordered && bullets.length > 0) flushList();
      ordered = true;
      bullets.push(numbered[2]);
    } else if (!line.trim()) {
      flushList();
    } else {
      flushList();
      blocks.push(<p key={`b${blocks.length}`}>{renderInline(line, `p-${blocks.length}`)}</p>);
    }
  }
  flushList();
  return <div className="space-y-1.5">{blocks}</div>;
}

export const MessageBubble = memo(function MessageBubble({ role, text }: MessageBubbleProps) {
  if (role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-primary px-4 py-2.5 text-sm leading-relaxed text-white">
          {text}
        </div>
      </div>
    );
  }
  return (
    <div className="flex items-start gap-2">
      <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-surface">
        <Bot className="size-4 text-primary" />
      </span>
      <div className="max-w-[85%] rounded-2xl rounded-tl-md bg-blue-50 px-4 py-2.5 text-sm leading-relaxed text-gray-800">
        <MarkdownText text={text} />
      </div>
    </div>
  );
});

/** A clarifying question rendered in the conversation flow, as part of the
 *  agent's response. Answering happens in the answer panel below the chat. */
export const QuestionBubble = memo(function QuestionBubble({ question }: { question: string }) {
  return (
    <div className="flex items-start gap-2">
      <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-surface">
        <HelpCircle className="size-4 text-primary" />
      </span>
      <div
        className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-tl-md border border-primary/25
          bg-white px-4 py-2.5 text-sm leading-relaxed text-gray-800"
      >
        {question}
      </div>
    </div>
  );
});
