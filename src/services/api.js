export const API_BASE_URL = (
  import.meta.env?.VITE_API_BASE_URL || (import.meta.env?.DEV ? 'http://localhost:8000' : '')
).replace(/\/+$/, '');

export class ApiError extends Error {
  constructor(message, status, code, details) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function requestJson(path, options = {}, token) {
  const headers = new Headers(options.headers);
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
    });
  } catch {
    throw new ApiError(
      'Connection lost. Check your cart and orders before retrying.',
      0,
      'BACKEND_UNREACHABLE'
    );
  }

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    let code;
    let details;
    try {
      const body = await response.json();
      if (typeof body?.detail === 'string') {
        message = body.detail;
      } else if (body?.detail && typeof body.detail === 'object') {
        message = body.detail.message || message;
        code = body.detail.code;
        details = body.detail.details;
      }
    } catch {
      // keep default status text
    }
    throw new ApiError(response.status >= 500 ? "Service unavailable. Check your orders before retrying." : message, response.status, code, details);
  }

  return response.json();
}

export const api = {
  health: () => requestJson('/health'),

  register: (payload) =>
    requestJson('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  login: (email, password) =>
    requestJson('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),

  getProfile: (token) => requestJson('/api/profile', {}, token),

  updateProfile: (token, payload) =>
    requestJson(
      '/api/profile',
      {
        method: 'PATCH',
        body: JSON.stringify(payload),
      },
      token
    ),

  searchRestaurants: (token, params) => {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([key, val]) => {
      if (val !== undefined && val !== null && val !== '') {
        qs.set(key, String(val));
      }
    });
    return requestJson(`/api/restaurants?${qs.toString()}`, {}, token);
  },

  getMenu: (token, restaurantId, includeIncompatible = true) =>
    requestJson(
      `/api/restaurants/${encodeURIComponent(restaurantId)}/menu?include_incompatible=${includeIncompatible}`,
      {},
      token
    ),

  getCart: (token) => requestJson('/api/cart', {}, token),

  addToCart: (token, dishId, quantity, replaceOther = false) =>
    requestJson(
      `/api/cart/items?replace_other_restaurant=${replaceOther}`,
      {
        method: 'POST',
        body: JSON.stringify({ dish_id: dishId, quantity }),
      },
      token
    ),

  updateCartItem: (token, dishId, quantity) =>
    requestJson(
      `/api/cart/items/${encodeURIComponent(dishId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify({ quantity }),
      },
      token
    ),

  removeCartItem: (token, dishId) =>
    requestJson(
      `/api/cart/items/${encodeURIComponent(dishId)}`,
      { method: 'DELETE' },
      token
    ),

  clearCart: (token) => requestJson('/api/cart', { method: 'DELETE' }, token),

  previewOrder: (token, budgetOverride) =>
    requestJson(
      '/api/orders/preview',
      {
        method: 'POST',
        body: JSON.stringify({ budget_override: budgetOverride ?? null }),
      },
      token
    ),

  confirmHighValue: (token, confirmationId, acknowledgeAmountInr) =>
    requestJson(
      '/api/orders/confirm-high-value',
      {
        method: 'POST',
        body: JSON.stringify({
          confirmation_id: confirmationId,
          acknowledge_amount_inr: acknowledgeAmountInr,
        }),
      },
      token
    ),

  placeOrder: (token, confirmationId, highValueToken) =>
    requestJson(
      '/api/orders/place',
      {
        method: 'POST',
        body: JSON.stringify({
          confirmation_id: confirmationId,
          high_value_confirmation_token: highValueToken ?? null,
        }),
      },
      token
    ),

  getOrders: (token) => requestJson('/api/orders', {}, token),

  getOrder: (token, orderId) =>
    requestJson(`/api/orders/${encodeURIComponent(orderId)}`, {}, token),

  cancelOrder: (token, orderId, reason = 'Cancelled by user') =>
    requestJson(
      `/api/orders/${encodeURIComponent(orderId)}/cancel`,
      {
        method: 'POST',
        body: JSON.stringify({ reason }),
      },
      token
    ),

  getRecommendationsContext: (token) =>
    requestJson('/api/recommendations/context', {}, token),

  listConversations: (token) => requestJson('/api/conversations', {}, token),

  getConversation: (token, conversationId) =>
    requestJson(`/api/conversations/${encodeURIComponent(conversationId)}`, {}, token),

  transcribeVoice: (token, blob) => {
    const form = new FormData();
    form.append('audio', blob, 'voice-order.webm');
    return requestJson('/api/voice/transcribe', { method: 'POST', body: form }, token);
  },

  listGroups: (token) => requestJson('/api/groups', {}, token),

  createGroup: (token, title, restaurantId) =>
    requestJson(
      '/api/groups',
      {
        method: 'POST',
        body: JSON.stringify({ title, restaurant_id: restaurantId }),
      },
      token
    ),

  joinGroup: (token, shareCode) =>
    requestJson(
      '/api/groups/join',
      {
        method: 'POST',
        body: JSON.stringify({ share_code: shareCode }),
      },
      token
    ),

  addGroupItem: (token, groupId, dishId, quantity) =>
    requestJson(
      `/api/groups/${encodeURIComponent(groupId)}/items`,
      {
        method: 'POST',
        body: JSON.stringify({ dish_id: dishId, quantity }),
      },
      token
    ),

  confirmGroupHighValue: (token, groupId, acknowledgeAmountInr) =>
    requestJson(
      `/api/groups/${encodeURIComponent(groupId)}/confirm-high-value`,
      {
        method: 'POST',
        body: JSON.stringify({ acknowledge_amount_inr: acknowledgeAmountInr }),
      },
      token
    ),

  previewGroup: (token, id) => requestJson('/api/groups/' + encodeURIComponent(id) + '/preview', { method: 'POST' }, token),

  finalizeGroup: (token, groupId, confirmationId, highValueToken) =>
    requestJson(
      `/api/groups/${encodeURIComponent(groupId)}/finalize`,
      {
        method: 'POST',
        body: JSON.stringify({ confirmation_id: confirmationId, high_value_confirmation_token: highValueToken ?? null }),
      },
      token
    ),

  getEvalResults: () => requestJson('/api/evals/results'),
};

export async function streamChatSSE(token, payload, handlers, signal) {
  let response;
  try {
    response = await fetch(`${API_BASE_URL}/api/chat/stream`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
      },
      body: JSON.stringify(payload),
      signal,
    });
  } catch {
    if (signal?.aborted) return;
    handlers.onError?.(
      'Connection lost. Check your cart and orders before retrying.'
    );
    return;
  }

  if (!response.ok || !response.body) {
    handlers.onError?.(response.status === 429 ? 'Genie is busy. Try again in a minute.' : 'Chat unavailable. Check your connection.');
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { value, done } = await reader.read();
    if (done) throw new Error('Stream interrupted');
    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split(/\r?\n\r?\n/);
    buffer = chunks.pop() || '';

    for (const block of chunks) {
      const lines = block.split('\n');
      let eventName = 'message';
      let dataLine = '';
      for (const line of lines) {
        if (line.startsWith('event:')) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith('data:')) {
          dataLine += line.slice(5).trim();
        }
      }
      if (!dataLine) continue;
      try {
        const parsed = JSON.parse(dataLine);
        if (eventName === 'status') handlers.onStatus?.(parsed.label);
        else if (eventName === 'tool_trace') handlers.onToolTrace?.(parsed);
        else if (eventName === 'restaurants') handlers.onRestaurants?.(parsed.restaurants || []);
        else if (eventName === 'cart') handlers.onCart?.(parsed);
        else if (eventName === 'preview') handlers.onPreview?.(parsed);
        else if (eventName === 'order') handlers.onOrder?.(parsed);
        else if (eventName === 'token') handlers.onToken?.(parsed.text || '');
        else if (eventName === 'done') return handlers.onDone?.(parsed);
        else if (eventName === 'error') return handlers.onError?.(parsed.message || 'Request interrupted.');
      } catch {
        // Ignore malformed SSE frame
      }
    }
  }
}

export function subscribeOrderStreamSSE(token, orderId, onOrder, onError) {
  const controller = new AbortController();
  let retry;
  let failures = 0;
  async function connect() {
    try {
      const resp = await fetch(
        `${API_BASE_URL}/api/orders/${encodeURIComponent(orderId)}/stream`,
        {
          headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' },
          signal: controller.signal,
        }
      );
      if ([401, 403, 404].includes(resp.status)) return onError?.('Order unavailable.');
      if (!resp.ok || !resp.body) throw new Error('Offline');
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split(/\r?\n\r?\n/);
        buffer = parts.pop() || '';
        for (const block of parts) {
          const lines = block.split('\n');
          let ev = '';
          let raw = '';
          for (const l of lines) {
            if (l.startsWith('event:')) ev = l.slice(6).trim();
            if (l.startsWith('data:')) raw += l.slice(5).trim();
          }
          if (!raw) continue;
          const data = JSON.parse(raw);
          if (ev === 'status' && data.id === orderId && !controller.signal.aborted) {
            failures = 0;
            onOrder(data);
            if (['DELIVERED', 'CANCELLED'].includes(data.status)) return controller.abort();
          }
          if (ev === 'error') return onError?.(data.message);
          if (ev === 'done') return;
        }
      }
    } catch {
      if (controller.signal.aborted) return;
    }
    if (controller.signal.aborted) return;
    if (++failures > 6) return onError?.('Reconnect to see current status.');
    retry = setTimeout(connect, Math.min(15000, 500 * 2 ** failures));
  }
  connect();
  return () => {
    clearTimeout(retry);
    controller.abort();
  };
}
