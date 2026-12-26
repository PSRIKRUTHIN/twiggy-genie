import { RenderBoundary } from '../components/RenderBoundary';
import { chatReference, closePreviews } from '../confirmation';
import { inr, ist } from '../format';
import { ChatMarkdown } from '../components/ChatMarkdown';
import { Countdown } from '../components/Countdown';
import {
  CloudSun,
  Loader2,
  Mic,
  MicOff,
  Plus,
  Send,
  ShieldAlert,
  Square,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { CartSidebar } from '../components/CartSidebar';
import { OrderPreviewCard } from '../components/OrderPreviewCard';
import { ToolTracePanel } from '../components/ToolTracePanel';
import { useAuth } from '../hooks/useAuth';
import { useToast } from '../hooks/useToast';
import { useVoice } from '../hooks/useVoice';
import { api, streamChatSSE, subscribeOrderStreamSSE } from '../services/api';

const SUGGESTED_PROMPTS = [
  'Order something spicy under 350, no peanuts',
  'Bhai ek Jain dinner suggest kar under 500',
  'Show my cart and preview my order',
  'Order my usual dinner',
];


function WeatherSummary({ weather }) {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const timer = setInterval(() => {
      setNow(new Date());
    }, 1000);

    return () => clearInterval(timer);
  }, []);

  if (!weather?.meal_slot) return null;

  const currentTime = now.toLocaleTimeString('en-IN', {
    timeZone: 'Asia/Kolkata',
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
  });

  const providers = {
    'Open-Meteo': 'https://open-meteo.com/',
    'WeatherAPI': 'https://www.weatherapi.com/',
  };

  const source = weather.source;
  const sourceUrl = providers[source];

  const observedTime = weather.observed_at?.slice(11, 16);

  return (
    <div className="mt-2 flex items-start gap-1.5 text-xs text-stone-600 dark:text-stone-300">

      <CloudSun className="mt-0.5 h-3.5 w-3.5 shrink-0 text-orange-500" />

      <div className="space-y-1">

        <p className="font-medium">
          {weather.city} · {weather.meal_slot}
        </p>

        <p>
          Current time: {currentTime} IST
        </p>

        {weather.available &&
        Number.isFinite(weather.temperature_c) &&
        weather.sky ? (
          <>
            <p className="font-medium">
              {weather.sky} · {weather.temperature_c}°C
            </p>

            {observedTime && (
              <p>
                Weather observed: {observedTime} IST
              </p>
            )}

            <p>
              Source:{' '}
              {sourceUrl ? (
                <a
                  className="underline"
                  href={sourceUrl}
                  target="_blank"
                  rel="noreferrer"
                >
                  {source}
                </a>
              ) : (
                source || 'Not specified'
              )}
            </p>
          </>
        ) : (
          <p className="text-amber-600 dark:text-amber-400">
            Live weather temporarily unavailable.
          </p>
        )}

      </div>
    </div>
  );
}


export function ChatDashboard({ onNavigate, onSelectRestaurant, onTrackOrder }) {
  const { token, user, cart, setCart, refreshCart } = useAuth();
  const { notify, toasts, dismiss } = useToast();
  const voice = useVoice(token);

  const [query,setQuery] = useState('');
  const [historyOpen,setHistoryOpen] = useState(false);
  const [conversations, setConversations] = useState([]);
  const [activeConvId, setActiveConvId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [statusLabel, setStatusLabel] = useState(null);
  const [cartBusy, setCartBusy] = useState(false);
  const [confirming, setConfirming] = useState(null);
  const [recContext, setRecContext] = useState(null);
  const abortRef = useRef(null);
  const inputRef = useRef(null);
  // Any new navigation or send supersedes outstanding history reads.
  const revision = useRef(0);
  const scrollEndRef = useRef(null);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, statusLabel]);

  useEffect(() => {
    if (!token) return;
    api
      .listConversations(token)
      .then(setConversations)
      .catch(() => {});
  }, [token]);

  useEffect(() => {
    if (!token) return;
    let current = true;
    const load = async () => {
      if (document.hidden) return;
      try {
        const context = await api.getRecommendationsContext(token);
        if (current) setRecContext(context);
      } catch {
        if (current) setRecContext(null);
      }
    };
    load();
    const timer = setInterval(load, 300000);
    document.addEventListener('visibilitychange', load);
    return () => {
      current = false;
      clearInterval(timer);
      document.removeEventListener('visibilitychange', load);
    };
  }, [token, user?.city]);

  const chatKey = 'twiggy.chat.' + user?.id;
  useEffect(() => {
    if (!token || !user?.id) return;
    const request = revision.current;
    const id = sessionStorage.getItem(chatKey);
    let current = true;
    if (id) api.getConversation(token, id).then(detail => {
      if (!current || revision.current !== request || abortRef.current || sessionStorage.getItem(chatKey) !== id) return;
      setActiveConvId(id);
      setMessages((Array.isArray(detail.messages) ? detail.messages.filter(Boolean) : []).map((m, index) => ({ ...m, id: id + '-' + index })));
    }).catch(() => {});
    return () => { current = false; };
  }, [chatKey, token, user?.id]);

  const openConversation = async (convId) => {
    const request = ++revision.current;
    abortRef.current?.abort();
    setInput('');
    voice.cancelRecording();
    voice.stopSpeaking();
    try {
      const detail = await api.getConversation(token, convId);
      if (revision.current !== request) return;
      sessionStorage.setItem(chatKey, detail.id);
      setActiveConvId(detail.id);
      setMessages(
        (Array.isArray(detail.messages) ? detail.messages.filter(Boolean) : []).map((m, i) => ({
          id: `${convId}-${i}`,
          role: m.role,
          content: m.content,
          timestamp: m.timestamp,
          tool_trace: m.tool_trace,
          preview: m.preview,
          order: m.order,
        }))
      );
    } catch (err) {
      if (revision.current === request) notify(err instanceof Error ? err.message : 'Unable to load conversation.', 'error');
    }
  };

  const liveIds = [...new Set(messages.map(m => m.order)
    .filter(o => o && !['DELIVERED', 'CANCELLED'].includes(o.status))
    .map(o => o.id))].join(',');
  useEffect(() => {
    if (!token || !liveIds) return;
    const stops = liveIds.split(',').map(id => subscribeOrderStreamSSE(token, id, order => {
      setMessages(prev => prev.map(m => m.order?.id === id ? { ...m, order } : m));
    }));
    return () => stops.forEach(stop => stop());
  }, [token, liveIds]);
  useEffect(() => () => {
    revision.current++;
    abortRef.current?.abort();
  }, []);

  if (!user || !token) {
    return (
      <main className="mx-auto max-w-xl px-4 py-20 text-center">
        <h1 className="font-display text-3xl font-bold text-stone-900 dark:text-stone-100">
          Sign in to talk with Genie
        </h1>
        <p className="mt-3 text-sm text-stone-600 dark:text-stone-400">
          Genie uses your authenticated profile to enforce diet, allergen, budget, and delivery
          address rules through the remote MCP server.
        </p>
        <div className="mt-6 flex justify-center gap-3">
          <button
            onClick={() => onNavigate('login')}
            className="rounded-xl bg-orange-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-orange-700 cursor-pointer"
          >
            Sign in
          </button>
          <button
            onClick={() => onNavigate('register')}
            className="rounded-xl border border-stone-300 px-5 py-2.5 text-sm font-medium text-stone-800 hover:bg-stone-100 dark:border-stone-700 dark:text-stone-200 dark:hover:bg-stone-800 cursor-pointer"
          >
            Create Account
          </button>
        </div>
      </main>
    );
  }

  const startNewChat = () => {
    revision.current++;
    const previous = abortRef.current;
    abortRef.current = null;
    previous?.abort();
    for (const toast of toasts) if (toast.tone === 'error') dismiss(toast.id);
    setHistoryOpen(false);
    setQuery('');
    setStreaming(false);
    setConfirming(null);
    setInput('');
    voice.cancelRecording();
    voice.stopSpeaking();
    sessionStorage.removeItem(chatKey);
    setActiveConvId(null);
    setMessages([]);
    setStatusLabel(null);
    inputRef.current?.focus();
    if (previous) refreshCart();
  };

  const sendMessage = async (text, opts) => {
    const cleaned = text.trim();
    if (!cleaned || streaming || abortRef.current) return;

    revision.current++;
    const userMsg = {
      id: `u-${Date.now()}`,
      role: 'user',
      content: cleaned,
      timestamp: new Date().toISOString(),
    };
    const assistantId = `a-${Date.now()}`;
    const placeholder = {
      id: assistantId,
      role: 'assistant',
      content: '',
      timestamp: new Date().toISOString(),
      tool_trace: [],
      restaurants: [],
      safety_notices: [],
    };

    setMessages((prev) => [...prev, userMsg, placeholder]);
    setInput('');
    setConfirming(opts?.action === 'confirm_preview' ? opts.preview.preview_ref : null);
    setStreaming(true);
    setStatusLabel('Connecting to Genie agent…');

    const controller = new AbortController();
    abortRef.current = controller;

    const cold = setTimeout(()=>abortRef.current === controller && setStatusLabel('Still waiting for Genie. The service may be waking up…'),12000);
    const timer = setTimeout(() => controller.abort(), 100000);
    try {
      await streamChatSSE(
        token,
        {
          message: cleaned,
          conversation_id: activeConvId || undefined,
          preview_ref: chatReference(opts?.preview ?? messages.findLast(m => m.preview)?.preview),
          trusted_ui_action: opts?.action,
          acknowledged_total: opts?.second ? opts.preview.total : undefined,
        },
        {
          onStatus: (label) => setStatusLabel(label),
          onToolTrace: (entry) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, tool_trace: [...(m.tool_trace || []), entry] }
                  : m
              )
            );
          },
          onRestaurants: (restaurants) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, restaurants } : m))
            );
          },
          onCart: (nextCart) => setCart(nextCart),
          onPreview: (preview) => {
            setMessages((prev) =>
              closePreviews(prev, 'Invalidated').map((m) => (m.id === assistantId ? { ...m, pendingPreview: preview ?? {} } : m))
            );
          },
          onOrder: (order) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, order } : m))
            );
            notify(`Simulated order ${order.id} updated (${order.status}).`, 'success');
          },
          onToken: (chunk) => {
            setStatusLabel(null);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: (m.content || '') + chunk } : m
              )
            );
          },
          onDone: (meta) => {
            if (meta.usage) {
              setMessages(prev => prev.map(m => m.id === assistantId ? { ...m, usage: meta.usage } : m));
            }
            if (meta.conversation_id) {
              setMessages(prev => prev.map(m => m.id === assistantId && m.pendingPreview
                ? { ...m, preview: m.pendingPreview, pendingPreview: undefined } : m));
            }
            if (meta.confirmation_status) {
              setMessages(prev => closePreviews(prev, meta.confirmation_status));
            }
            if (meta.reply) setMessages(prev => prev.map(m =>
              m.id === assistantId ? { ...m, content: meta.reply } : m));
            if (meta.conversation_id) {
              sessionStorage.setItem(chatKey, meta.conversation_id);
              setActiveConvId(meta.conversation_id);
            }
            if (meta.weather_context?.city && meta.weather_context.city === user.city) {
              setRecContext(prev => ({ ...prev, weather: meta.weather_context }));
            }
            setStatusLabel(null);
            setStreaming(false);
            if (meta.safety_notices?.length) {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId ? { ...m, safety_notices: meta.safety_notices } : m
                )
              );
            }
            api.listConversations(token).then(setConversations).catch(() => {});
          },
          onError: (msg) => {
            setStatusLabel(null);
            setStreaming(false);
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, failed: true, content: msg } : m))
            );
            notify(msg, 'error');
          },
        },
        controller.signal
      );
    } catch {
      controller.abort();
    } finally {
      clearTimeout(timer);
      clearTimeout(cold);
      if (abortRef.current === controller) {
        if (controller.signal.aborted) setMessages(prev => prev.map(m => m.id === assistantId
          ? { ...m, failed:true, content: 'Chat stopped. Check your cart and orders before retrying.' } : m));
        setMessages(prev => prev.map(m => m.id === assistantId && m.pendingPreview
          ? { ...m, preview: {}, pendingPreview: undefined } : m));
        setConfirming(null);
        abortRef.current = null;
        setStreaming(false);
        setStatusLabel(null);
        refreshCart();
      }
    }
  };

  const handleFormSubmit = (e) => {
    e.preventDefault();
    sendMessage(input);
  };

  const handleVoiceToggle = async () => {
    if (voice.recording) {
      const text = await voice.stopAndTranscribe((msg) => notify(msg, 'error'));
      if (text) {
        setInput(text);
        notify('Transcribed via Groq Whisper. Review and send.', 'info');
      }
    } else {
      await voice.startRecording((msg) => notify(msg, 'error'));
    }
  };

  const handlePreviewFromCart = () => sendMessage('Show my cart and preview my order.');

  const handleUpdateQty = async (dishId, qty) => {
    setCartBusy(true);
    try {
      const updated = await api.updateCartItem(token, dishId, qty);
      setCart(updated);
      setMessages(prev => closePreviews(prev, 'Invalidated'));
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to update item.', 'error');
    } finally {
      setCartBusy(false);
    }
  };

  const handleRemoveItem = async (dishId) => {
    setCartBusy(true);
    try {
      const updated = await api.removeCartItem(token, dishId);
      setCart(updated);
      setMessages(prev => closePreviews(prev, 'Invalidated'));
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to remove item.', 'error');
    } finally {
      setCartBusy(false);
    }
  };

  const handleClearCart = async () => {
    if (!window.confirm('Clear your cart and invalidate its preview?')) return;
    setCartBusy(true);
    try {
      const updated = await api.clearCart(token);
      setCart(updated);
      setMessages(prev => closePreviews(prev, 'Invalidated'));
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Unable to clear cart.', 'error');
    } finally {
      setCartBusy(false);
    }
  };

  return (
    <div className="relative grid h-[calc(100dvh-4rem)] grid-rows-[minmax(0,1fr)] grid-cols-1 lg:grid-cols-[220px_minmax(0,1fr)_290px] xl:grid-cols-[248px_minmax(0,1fr)_320px]">
      {/* Left Sidebar: Conversations & User Context */}
      <aside className={(historyOpen?'absolute inset-0 z-20 flex lg:static':'hidden')+' min-h-0 flex-col border-r border-stone-200 bg-[#f6f1e8] lg:flex dark:border-stone-800 dark:bg-[#141210]'}>
        <button className="p-3 lg:hidden" onClick={()=>setHistoryOpen(false)}>Back to chat</button>
        <div className="border-b border-stone-200 p-3 dark:border-stone-800">
          <button
            onClick={startNewChat}
            className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-stone-900 px-3 py-2 text-xs font-medium text-white hover:bg-orange-600 dark:bg-stone-100 dark:text-stone-900 dark:hover:bg-orange-500 dark:hover:text-white cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            New chat
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3">
          <p className="px-2 text-[11px] font-semibold uppercase tracking-wider text-stone-500 dark:text-stone-400">
            Conversations
          </p>
          <div className="mt-2 space-y-1">
            <input type="search" aria-label="Search conversations" className="w-full rounded-xl border p-2 text-sm dark:bg-stone-900" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search chats"/>
            {conversations.length === 0 ? (
              <p className="px-2 py-2 text-xs text-stone-500 dark:text-stone-400">
                Your past chats will appear here.
              </p>
            ) : (
              conversations.filter(c=>c.title.toLowerCase().includes(query.toLowerCase())).map((conv) => (
                <div key={conv.id} className="border-b border-stone-300/50 py-2">
                <button disabled={streaming} aria-current={activeConvId === conv.id ? "true" : undefined}
                  onClick={() => {openConversation(conv.id);setHistoryOpen(false);}}
                  className={`w-full break-words rounded-lg px-2.5 py-2 text-left text-xs font-medium transition-colors cursor-pointer ${
                    activeConvId === conv.id
                      ? 'bg-white text-stone-900 shadow-xs dark:bg-stone-800 dark:text-stone-100'
                      : 'text-stone-600 hover:bg-stone-200/60 dark:text-stone-400 dark:hover:bg-stone-800/70'
                  }`}
                >
                  {conv.title}
                  <span className="block mt-1 font-normal">{ist(conv.updated_at)} IST</span>
                </button>
                <div className="flex gap-4 px-2 text-xs">
                  <button disabled={streaming} onClick={async()=>{
                    const title=window.prompt('Conversation name',conv.title)?.trim();
                    if(!title)return;
                    try {await api.renameChat(token,conv.id,title);setConversations(rows=>rows.map(c=>c.id===conv.id?{...c,title}:c));}
                    catch(e){notify(e.message,'error');}
                  }}>Rename</button>
                  <button disabled={streaming} onClick={async()=>{
                    if(!window.confirm('Delete this conversation? Orders and your cart will stay.'))return;
                    try {await api.deleteChat(token,conv.id);setConversations(rows=>rows.filter(c=>c.id!==conv.id));if(conv.id===activeConvId)startNewChat();}
                    catch(e){notify(e.message,'error');}
                  }}>Delete</button>
                </div></div>
              ))
            )}
          </div>
        </div>

        {/* Active Safety Profile Summary */}
        <div className="border-t border-stone-200 p-3.5 text-xs dark:border-stone-800">
          <p className="font-semibold text-stone-900 dark:text-stone-100">{user.city}</p>
          <p className="mt-0.5 text-stone-600 dark:text-stone-400">
            Diet: {user.diet}
            {user.default_budget ? ` · ${inr(user.default_budget)}` : ''}
          </p>
          {user.allergens.length > 0 && (
            <p className="mt-0.5 text-red-700 dark:text-red-400">
              No {user.allergens.join(', ')}
            </p>
          )}
          <WeatherSummary weather={recContext?.weather} />
        </div>
      </aside>

      {/* Center Pane: Streaming Chat */}
      <section className="flex h-full min-w-0 min-h-0 flex-col bg-[#faf7f2] dark:bg-[#12100e]">
        <div className="flex justify-between px-4 py-2 text-sm lg:hidden">
          <button onClick={()=>setHistoryOpen(true)}>Chats</button>
          <button onClick={startNewChat}>New chat</button>
          <button onClick={()=>onNavigate('cart')}>Cart · {inr(cart?.total || 0)}</button>
        </div>
        <div className="flex-1 min-h-0 overflow-y-auto px-4 py-6 sm:px-6">
          {messages.length === 0 ? (
            <div className="mx-auto max-w-xl py-8">
              <h2 className="font-display text-2xl font-bold text-stone-900 dark:text-stone-100">
                What would you like to eat, {user.name.split(' ')[0]}?
              </h2>
              <div className="lg:hidden"><WeatherSummary weather={recContext?.weather} /></div>
              <p className="mt-2 text-sm text-stone-600 dark:text-stone-400">
                {recContext?.weather?.suggestion_hint ||
                  'Try ordering in English or Hinglish. Genie enforces your safety profile via MCP tools.'}
              </p>

              <div className="mt-6 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {SUGGESTED_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => sendMessage(prompt)}
                    className="rounded-xl border border-stone-200 bg-white px-3.5 py-3 text-left text-xs font-medium text-stone-700 transition-colors hover:border-orange-400 hover:text-stone-900 dark:border-stone-800 dark:bg-stone-900 dark:text-stone-300 dark:hover:border-orange-600 cursor-pointer"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="mx-auto max-w-2xl space-y-6">
              {messages.map((msg) => (
                <RenderBoundary key={msg.id} fallback={<p role="alert">This message could not be displayed.</p>}>
                  <ChatMessage {...{ msg, voice, streaming, onSelectRestaurant, handlePreviewFromCart, cart, cartBusy, confirming, sendMessage, onTrackOrder }} />
                </RenderBoundary>
              ))}

              {statusLabel && (
                <div className="flex items-center gap-2 text-xs text-stone-500 dark:text-stone-400">
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-orange-600" />
                  <span>{statusLabel}</span>
                </div>
              )}
              <div ref={scrollEndRef} />
            </div>
          )}
        </div>

        <div className="flex justify-center gap-4 text-xs" role="status">
          {messages.length>3 && <button onClick={()=>scrollEndRef.current?.scrollIntoView({behavior:'smooth'})}>Latest ↓</button>}
          {voice.recording && <button onClick={voice.cancelRecording}>Recording · Cancel</button>}
          {voice.transcribing && 'Transcribing…'}
          {messages.at(-1)?.failed && <button onClick={()=>setInput(messages.at(-2)?.content || '')}>Review last message before resending</button>}
        </div>
        <form
          onSubmit={handleFormSubmit}
          className="border-t border-stone-200 bg-white px-4 py-3 dark:border-stone-800 dark:bg-[#161412]"
        >
          <div className="mx-auto flex max-w-2xl items-center gap-2">
            <button
              type="button"
              onClick={handleVoiceToggle}
              disabled={voice.transcribing}
              aria-label={voice.recording ? 'Stop recording' : 'Record voice order'}
              className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border transition-colors cursor-pointer ${
                voice.recording
                  ? 'border-red-500 bg-red-50 text-red-600 dark:bg-red-950/40'
                  : 'border-stone-200 text-stone-600 hover:bg-stone-100 dark:border-stone-700 dark:text-stone-300 dark:hover:bg-stone-800'
              }`}
            >
              {voice.transcribing ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : voice.recording ? (
                <MicOff className="h-4 w-4" />
              ) : (
                <Mic className="h-4 w-4" />
              )}
            </button>

            <input
              type="text"
              ref={inputRef} aria-label="Message Genie" value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask in English or Hinglish… e.g. spicy paneer under 400"
              className="h-10 min-w-0 flex-1 rounded-xl border border-stone-300 bg-stone-50 px-3.5 text-sm text-stone-900 outline-none focus:border-orange-500 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-100"
            />

            {streaming ? (
              <button
                type="button"
                onClick={() => abortRef.current?.abort()}
                aria-label="Stop response"
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-stone-800 text-white cursor-pointer"
              >
                <Square className="h-4 w-4" />
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                aria-label="Send message"
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-orange-600 text-white transition-colors hover:bg-orange-700 disabled:opacity-40 cursor-pointer"
              >
                <Send className="h-4 w-4" />
              </button>
            )}
          </div>
        </form>
      </section>

      {/* Right Pane: Live Cart */}
      <div className="hidden h-full min-h-0 lg:block">
        <CartSidebar
          cart={cart}
          busy={cartBusy || streaming}
          onUpdateQty={handleUpdateQty}
          onRemove={handleRemoveItem}
          onPreview={handlePreviewFromCart}
          onClear={handleClearCart}
        />
      </div>
    </div>
  );
}

function ChatMessage({ msg, voice, streaming, onSelectRestaurant, handlePreviewFromCart, cart, cartBusy, confirming, sendMessage, onTrackOrder }) {
  const { notify } = useToast();
  return (
    <div
      className={msg.role === 'user' ? 'flex justify-end' : 'flex justify-start'}
    >
      <div
        className={
          msg.role === 'user'
            ? 'max-w-[82%] rounded-2xl bg-stone-900 px-4 py-2.5 text-sm text-white dark:bg-stone-100 dark:text-stone-900'
            : 'min-w-0 w-full max-w-full'
        }
      >
        {msg.role === 'assistant' ? (
          <div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-orange-600">
                Twiggy Genie {msg.timestamp && <time className="ml-2 font-normal text-stone-500">{ist(msg.timestamp)} IST</time>}
              </span>
              {msg.content && <button type="button" className="ml-auto text-xs" onClick={async()=>{
                try {await navigator.clipboard.writeText(msg.content);notify('Reply copied','success');}
                catch {notify('Clipboard unavailable. Select the reply to copy it.','error');}
              }}>Copy</button>}
              {msg.content && (
                <button
                  type="button"
                  onClick={() =>
                    voice.speaking ? voice.stopSpeaking() : voice.speak(msg.content)
                  }
                  aria-label="Read reply aloud"
                  className="text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 cursor-pointer"
                >
                  {voice.speaking ? (
                    <VolumeX className="h-3.5 w-3.5" />
                  ) : (
                    <Volume2 className="h-3.5 w-3.5" />
                  )}
                </button>
              )}
            </div>
            <div className="mt-1 min-w-0 break-words text-sm leading-relaxed [&_p]:my-2 [&_ul]:list-disc [&_ol]:list-decimal [&_li]:ml-5 [&_a]:text-orange-600 [&_a]:underline [&_code]:font-mono [&_pre]:overflow-auto [&_td]:border [&_th]:border [&_td]:p-2 [&_th]:p-2">
          <ChatMarkdown text={msg.content || (streaming ? 'Thinking…' : '')} />
        </div>

            {Array.isArray(msg.safety_notices) && msg.safety_notices.length > 0 && (
              <div className="mt-2.5 space-y-1">
                {msg.safety_notices.map((note, idx) => (
                  <p
                    key={idx}
                    className="flex items-start gap-1.5 rounded-lg bg-amber-50 px-3 py-1.5 text-xs text-amber-900 dark:bg-amber-950/30 dark:text-amber-300"
                  >
                    <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    {note.replace(/^[A-Z_]+:\s*/, '')}
                  </p>
                ))}
              </div>
            )}

            {(msg.usage || msg.tool_trace?.length > 0) && (
              <ToolTracePanel trace={msg.tool_trace} usage={msg.usage} />
            )}

            {Array.isArray(msg.restaurants) && msg.restaurants.length > 0 && (
              <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {msg.restaurants.filter(Boolean).map((rest) => (
                  <button
                    key={rest.id + "-" + rest.matching_dishes?.[0]?.id}
                    type="button"
                    onClick={() => onSelectRestaurant(rest.id)}
                    className="rounded-xl border border-stone-200 bg-white p-3 text-left transition-colors hover:border-orange-400 dark:border-stone-800 dark:bg-stone-900 dark:hover:border-orange-600 cursor-pointer"
                  >
                    <p className="text-sm font-semibold text-stone-900 dark:text-stone-100">
                      {rest.name}
                    </p>
                    <p className="mt-0.5 text-xs text-stone-500 dark:text-stone-400">
                      {rest.cuisine} · Restaurant ★ {Number.isFinite(rest.rating) ? rest.rating.toFixed(1) : 'N/A'} ·{' '}
                      {rest.matching_dishes?.[0]?.eta_minutes != null &&
                        <span>Dish ETA {rest.matching_dishes[0].eta_minutes} min</span>}
                      {rest.estimated_eta_minutes != null && rest.estimated_eta_minutes !== rest.matching_dishes?.[0]?.eta_minutes &&
                        <span className="block">Fastest restaurant match {rest.estimated_eta_minutes} min</span>}
                      {rest.matching_dishes?.[0]?.estimated_total != null &&
                        <span className="block">{rest.matching_dishes[0].name} · {inr(rest.matching_dishes[0].estimated_total)} incl. fees</span>}
                    </p>
                    <span className="block text-xs mt-1">View menu →</span>
                  </button>
                ))}
              </div>
            )}

            {msg.preview != null && (
              <OrderPreviewCard
                source="chat"
                onRegenerate={handlePreviewFromCart}
                preview={msg.preview}
                cartVersion={cart?.version}
                busy={cartBusy || streaming}
                confirming={confirming === msg.preview.preview_ref}
                onConfirmPlace={(_, second) => sendMessage('Confirm order', {
                  action: 'confirm_preview', preview: msg.preview, second,
                })}
                onCancel={msg.preview.status === 'Awaiting confirmation' ? () =>
                  sendMessage('Cancel preview', { action: 'reject_preview', preview: msg.preview }) : undefined}
              />
            )}

            {msg.order && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-green-200 bg-green-50/80 px-4 py-3 text-sm dark:border-green-900 dark:bg-green-950/30">
                <div>
                  <p className="font-mono text-xs font-semibold text-green-800 dark:text-green-300">
                    Simulated Order {msg.order.id} · {msg.order.status}<Countdown order={msg.order} />
                  </p>
                  <p className="text-xs text-stone-600 dark:text-stone-400">
                    {msg.order.restaurant_name} · {inr(msg.order.total)}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => onTrackOrder(msg.order.id)}
                  className="rounded-lg bg-green-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-green-800 cursor-pointer"
                >
                  Track live
                </button>
              </div>
            )}
          </div>
        ) : (
          msg.content
        )}
      </div>
    </div>
  );
}
