import React, { useState, useRef, useEffect } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  Send,
  Sparkles,
  Copy,
  Check,
  Trash2,
  History,
  ExternalLink,
  AlertCircle,
  Loader2,
  Bot,
  User as UserIcon,
} from 'lucide-react';
import {
  ModelConfig,
  PipelineRunResponse,
  ConversationTurn,
} from '../types';
import { apiService } from '../services/api';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  result?: PipelineRunResponse;
  error?: string;
}

interface QueryPageProps {
  availableModels: ModelConfig[];
  messages: ChatMessage[];
  setMessages: React.Dispatch<React.SetStateAction<ChatMessage[]>>;
  onExecutionComplete: (result: PipelineRunResponse) => void;
  conversationHistory: ConversationTurn[];
  onClearContext: () => void;
  onViewDetails: (result: PipelineRunResponse) => void;
}

export const QueryPage: React.FC<QueryPageProps> = ({
  availableModels,
  messages,
  setMessages,
  onExecutionComplete,
  conversationHistory,
  onClearContext,
  onViewDetails,
}) => {
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isLoading]);

  const handleCopy = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 2000);
    } catch {
      // Ignore clipboard failures
    }
  };

  const handleSend = async () => {
    const trimmed = input.trim();
    if (!trimmed || isLoading) return;

    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: trimmed,
    };

    setMessages((prev) => [...prev, userMsg]);
    setInput('');
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
    }
    setIsLoading(true);

    try {
      const enabledIds = availableModels
        .filter((m) => m.enabled && m.role === 'candidate')
        .map((m) => m.id);
      const result = await apiService.runPipeline({
        query: trimmed,
        models: enabledIds.length > 0 ? enabledIds : undefined,
        scoring_mode: 'balanced',
        execution_mode: 'live',
        conversation_history: conversationHistory,
      });

      const assistantText =
        result.synthesis?.final_response || 'No synthesized response was returned.';

      const assistantMsg: ChatMessage = {
        id: `assistant-${Date.now()}`,
        role: 'assistant',
        content: assistantText,
        result,
      };

      setMessages((prev) => [...prev, assistantMsg]);
      onExecutionComplete(result);
    } catch (err: any) {
      const errDetail =
        err?.response?.data?.detail ||
        err?.message ||
        'Failed to generate response. Please check that the backend is running.';

      const errorMsg: ChatMessage = {
        id: `error-${Date.now()}`,
        role: 'assistant',
        content: '',
        error: typeof errDetail === 'string' ? errDetail : JSON.stringify(errDetail),
      };
      setMessages((prev) => [...prev, errorMsg]);
    } finally {
      setIsLoading(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    e.target.style.height = 'auto';
    e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`;
  };

  return (
    <div className="flex flex-col h-full min-h-0">
      {/* Compact Chat Header */}
      <div className="flex items-center justify-between py-3.5 border-b border-slate-800/80 shrink-0">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-sky-500/20 to-indigo-500/20 border border-sky-500/30 flex items-center justify-center">
            <Sparkles className="w-4 h-4 text-sky-400" />
          </div>
          <div>
            <h1 className="text-sm font-semibold text-white">Multi-LLM Assistant</h1>
            <p className="text-[11px] text-slate-400">
              Rank-guided synthesis with session context memory
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {conversationHistory.length > 0 && (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-sky-500/10 text-sky-300 border border-sky-500/20">
              <History className="w-3 h-3" />
              Context: {conversationHistory.length} turns
            </span>
          )}
          {(messages.length > 0 || conversationHistory.length > 0) && (
            <button
              onClick={onClearContext}
              disabled={isLoading}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium text-slate-400 hover:text-rose-300 hover:bg-rose-500/10 border border-transparent hover:border-rose-500/20 transition-colors disabled:opacity-50"
              title="Clear chat and context window"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Clear Chat</span>
            </button>
          )}
        </div>
      </div>

      {/* Scrollable Message Thread */}
      <div className="flex-1 overflow-y-auto py-6 space-y-6 pr-1">
        {messages.length === 0 && !isLoading ? (
          <div className="h-full flex flex-col items-center justify-center text-center px-4 py-12">
            <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-sky-500/20 to-indigo-500/20 border border-sky-500/30 flex items-center justify-center mb-4">
              <Sparkles className="w-6 h-6 text-sky-400" />
            </div>
            <h2 className="text-xl sm:text-2xl font-semibold text-white tracking-tight">
              How can I help you today?
            </h2>
            <p className="text-sm text-slate-400 mt-2 max-w-md">
              Ask any question. Multiple LLMs collaborate and synthesize a single verified answer while remembering your conversation context.
            </p>
          </div>
        ) : (
          messages.map((msg) => {
            if (msg.role === 'user') {
              return (
                <div key={msg.id} className="flex justify-end gap-3">
                  <div className="max-w-[85%] sm:max-w-[75%] rounded-2xl rounded-tr-sm px-4 py-3 bg-sky-600/20 border border-sky-500/30 text-slate-100 text-sm leading-relaxed whitespace-pre-wrap">
                    {msg.content}
                  </div>
                  <div className="w-8 h-8 rounded-full bg-slate-800 border border-slate-700 flex items-center justify-center shrink-0 mt-0.5">
                    <UserIcon className="w-4 h-4 text-slate-300" />
                  </div>
                </div>
              );
            }

            return (
              <div key={msg.id} className="flex justify-start gap-3">
                <div className="w-8 h-8 rounded-full bg-gradient-to-br from-sky-500/20 to-indigo-500/20 border border-sky-500/30 flex items-center justify-center shrink-0 mt-0.5">
                  <Bot className="w-4 h-4 text-sky-400" />
                </div>
                <div className="flex-1 min-w-0 max-w-[90%] sm:max-w-[85%]">
                  {msg.error ? (
                    <div className="rounded-2xl rounded-tl-sm px-4 py-3 bg-rose-950/40 border border-rose-500/30 text-rose-200 text-sm flex items-start gap-2.5">
                      <AlertCircle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                      <span>{msg.error}</span>
                    </div>
                  ) : (
                    <div className="rounded-2xl rounded-tl-sm px-4 py-3.5 bg-slate-900/70 border border-slate-800 text-slate-200 text-sm leading-relaxed">
                      <div className="prose prose-invert prose-sm max-w-none prose-p:leading-relaxed prose-pre:bg-slate-950 prose-pre:border prose-pre:border-slate-800 prose-code:text-sky-300 prose-headings:text-white prose-strong:text-white prose-a:text-sky-400">
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>
                          {msg.content}
                        </ReactMarkdown>
                      </div>

                      <div className="mt-3 pt-2.5 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                        <div className="flex items-center gap-2">
                          {msg.result?.synthesis?.synthesis_model && (
                            <span className="px-2 py-0.5 rounded bg-slate-800/80 text-slate-300 border border-slate-700/60">
                              {msg.result.synthesis.synthesis_model}
                            </span>
                          )}
                          {msg.result?.total_pipeline_latency_ms !== undefined && (
                            <span>{(msg.result.total_pipeline_latency_ms / 1000).toFixed(1)}s</span>
                          )}
                        </div>

                        <div className="flex items-center gap-1.5">
                          <button
                            onClick={() => handleCopy(msg.id, msg.content)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded hover:bg-slate-800 text-slate-400 hover:text-slate-200 transition-colors"
                          >
                            {copiedId === msg.id ? (
                              <>
                                <Check className="w-3.5 h-3.5 text-emerald-400" />
                                <span className="text-emerald-400">Copied</span>
                              </>
                            ) : (
                              <>
                                <Copy className="w-3.5 h-3.5" />
                                <span>Copy</span>
                              </>
                            )}
                          </button>

                          {msg.result && (
                            <button
                              onClick={() => onViewDetails(msg.result!)}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded hover:bg-slate-800 text-slate-400 hover:text-sky-300 transition-colors"
                            >
                              <ExternalLink className="w-3.5 h-3.5" />
                              <span>View Details</span>
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            );
          })
        )}

        {isLoading && (
          <div className="flex justify-start gap-3">
            <div className="w-8 h-8 rounded-full bg-gradient-to-br from-sky-500/20 to-indigo-500/20 border border-sky-500/30 flex items-center justify-center shrink-0 mt-0.5">
              <Bot className="w-4 h-4 text-sky-400" />
            </div>
            <div className="rounded-2xl rounded-tl-sm px-4 py-3 bg-slate-900/70 border border-slate-800 text-slate-300 text-sm inline-flex items-center gap-2.5">
              <Loader2 className="w-4 h-4 text-sky-400 animate-spin" />
              <span>Synthesizing response across models...</span>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Pinned Bottom Input Bar */}
      <div className="py-4 border-t border-slate-800/80 shrink-0 bg-[#0b0f19]">
        <div className="relative flex items-end gap-2 bg-slate-900/90 border border-slate-700/80 focus-within:border-sky-500/60 rounded-2xl px-3.5 py-2.5 shadow-lg transition-colors">
          <textarea
            ref={textareaRef}
            rows={1}
            value={input}
            onChange={handleInputChange}
            onKeyDown={handleKeyDown}
            placeholder="Message Multi-LLM Assistant..."
            disabled={isLoading}
            className="flex-1 bg-transparent text-sm text-slate-100 placeholder-slate-500 resize-none focus:outline-none max-h-40 py-1.5 leading-relaxed disabled:opacity-60"
          />
          <button
            onClick={handleSend}
            disabled={!input.trim() || isLoading}
            className="p-2 rounded-xl bg-sky-500 hover:bg-sky-400 disabled:bg-slate-800 disabled:text-slate-500 text-slate-950 font-medium transition-colors shrink-0"
            title="Send message (Enter)"
          >
            {isLoading ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Send className="w-4 h-4" />
            )}
          </button>
        </div>
        <p className="text-[11px] text-slate-500 text-center mt-2">
          Press Enter to send, Shift+Enter for a new line
        </p>
      </div>
    </div>
  );
};
