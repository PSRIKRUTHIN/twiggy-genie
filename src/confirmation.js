export function previewState(preview, cartVersion, now) {
  const expiry = typeof preview?.expires_at === 'string' ? Date.parse(preview.expires_at) : NaN;
  const seconds = Math.max(0, Math.ceil((expiry - now) / 1000)) || 0;
  let status = typeof preview?.status === 'string' ? preview.status : 'Awaiting confirmation';
  if (status === 'Awaiting confirmation') {
    if (!Number.isFinite(expiry)) status = 'Invalidated';
    else if (!seconds) status = 'Expired';
    else if (cartVersion != null && cartVersion !== preview.cart_version) status = 'Invalidated';
  }
  return { status, seconds, enabled: status === 'Awaiting confirmation' };
}

export function closePreviews(messages, status, now = Date.now()) {
  return messages.map(message => {
    const preview = message.preview;
    if (!preview || preview.status !== 'Awaiting confirmation') return message;
    const current = previewState(preview, null, now);
    const closed = current.enabled ? status : current.status;
    return { ...message, preview: { ...preview, status: closed } };
  });
}

const text = value => typeof value === 'string' && value.trim().length > 0;
const amount = value => Number.isFinite(value) && value >= 0;

export function chatReference(preview) {
  const ref = preview?.preview_ref;
  return typeof ref === 'string' && /^[a-f0-9]{32}$/.test(ref) ? ref : undefined;
}

// Chat exposes only a public reference. Direct cart checkout uses the REST ID.
export function checkoutKey(p, cartVersion, source, now = Date.now()) {
  if (!p || !previewState(p, cartVersion, now).enabled ||
      !Number.isSafeInteger(cartVersion) || cartVersion < 0 ||
      ![p.restaurant_name, p.delivery_address, p.city].every(text) ||
      !amount(p.distance_km) || !amount(p.estimated_eta_minutes) ||
      !Array.isArray(p.items) || !p.items.length ||
      !p.items.every(i => text(i?.dish_id) && text(i.dish_name) &&
        Number.isSafeInteger(i.quantity) && i.quantity > 0 && amount(i.line_total)) ||
      ![p.subtotal, p.delivery_fee, p.taxes, p.total, p.high_value_threshold_inr].every(amount) ||
      Math.abs(p.items.reduce((sum, item) => sum + item.line_total, 0) - p.subtotal) > 0.005 ||
      Math.abs(p.subtotal + p.delivery_fee + p.taxes - p.total) > 0.005 ||
      p.requires_high_value_confirm !== (p.total > p.high_value_threshold_inr) ||
      p.within_budget === false ||
      (p.budget_limit != null && (!amount(p.budget_limit) || p.total > p.budget_limit)) ||
      !text(p.safety_checks?.diet_verified) ||
      !Array.isArray(p.safety_checks.allergens_checked) ||
      !p.safety_checks.allergens_checked.every(text) ||
      p.safety_checks.restaurant_open === false || p.safety_checks.within_budget === false) return;
  if (source === 'chat') {
    if (p.status === 'Awaiting confirmation') return chatReference(p);
  } else if (source === 'cart' && (p.status === undefined || p.status === 'Awaiting confirmation') &&
      typeof p.confirmation_id === 'string' && /^cfm_[A-Za-z0-9_-]{32}$/.test(p.confirmation_id)) {
    return p.confirmation_id;
  }
}
