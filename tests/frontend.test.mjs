import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { ChatMarkdown } from '../src/components/ChatMarkdown.js';
import { inr, ist } from '../src/format.js';
import { streamChatSSE, subscribeOrderStreamSSE } from '../src/services/api.js';

test('Indian currency and IST date boundary', () => {
  assert.equal(inr(350 - 339.30), '₹10.70');
  assert.equal(inr(123456), '₹1,23,456.00');
  assert.match(ist('2026-12-21T19:00:00Z'), /22 Dec 2026/);
});

test('GFM table scrolls and untrusted markup cannot execute', () => {
  const text = '**Menu**\n\n|Name|Cost|\n|---|---|\n|Rice|50|\n\n<script>alert(1)</script>\n\n[x](javascript:alert(1))';
  const html = renderToStaticMarkup(createElement(ChatMarkdown, { text }));
  assert.match(html, /<strong>Menu/);
  assert.match(html, /overflow-x-auto.*<table>/);
  assert.doesNotMatch(html, /script|javascript:/i);
});

test('chat completes once and detects premature EOF without retrying', async t => {
  let done = 0;
  const fetchMock = t.mock.method(globalThis, 'fetch', async () =>
    new Response('event: done\r\ndata: {}\r\n\r\nevent: done\n' + 'data: {}\n\n'));
  await streamChatSSE('test', {}, { onDone: () => done++ });
  assert.equal(done, 1);
  fetchMock.mock.mockImplementation(async () => new Response(''));
  await assert.rejects(streamChatSSE('test', {}, {}), /interrupted/);
  assert.equal(fetchMock.mock.callCount(), 2);
});

test('live status uses bearer auth and ignores unrelated orders', async t => {
  const fetchMock = t.mock.method(globalThis, 'fetch', async () => new Response(
    'event: status\ndata: {"id":"other"}\n\nevent: status\ndata: {"id":"mine","status":"DELIVERED"}\n\n'));
  const updates = [];
  const stop = subscribeOrderStreamSSE('test', 'mine', data => updates.push(data));
  await new Promise(resolve => setTimeout(resolve, 20));
  stop();
  assert.deepEqual(updates, [{ id: 'mine', status: 'DELIVERED' }]);
  assert.equal(fetchMock.mock.calls[0].arguments[1].headers.Authorization, 'Bearer test');
});


import { closePreviews, previewState } from '../src/confirmation.js';

test('confirmation countdown uses absolute expiry and current cart version', () => {
  const now = Date.parse('2026-12-22T00:00:00Z');
  const preview = { expires_at: new Date(now + 5100).toISOString(), cart_version: 4, expires_in_seconds: 300 };
  assert.equal(previewState(preview, 4, now).seconds, 6);
  assert.equal(previewState(preview, 4, now + 5100).status, 'Expired');
  assert.equal(previewState(preview, 5, now).enabled, false);
});

test('newer previews, cancellation and placement disable prior actions', () => {
  const preview = { expires_at: new Date(10000).toISOString(), status: 'Awaiting confirmation' };
  for (const status of ['Invalidated', 'Cancelled', 'Order placed']) {
    const [message] = closePreviews([{ preview }], status, 1000);
    assert.equal(message.preview.status, status);
    assert.equal(previewState(message.preview, null, 1000).enabled, false);
    assert.equal(closePreviews([message], 'Invalidated', 1000)[0].preview.status, status);
  }
});

import { createServer } from 'vite';

test('order preview rendering', async t => {
  const server = await createServer({
    configFile: false, envDir: false, appType: 'custom',
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    oxc: { jsx: { runtime: 'automatic' } },
  });
  t.after(() => server.close());
  const { OrderPreviewCard } = await server.ssrLoadModule('/src/components/OrderPreviewCard.jsx');
  const render = (preview, source = 'chat') => renderToStaticMarkup(createElement(OrderPreviewCard, {
    preview, source, cartVersion: 4, onConfirmPlace() {}, onRegenerate() {},
  }));
  const chat = {
    preview_ref: 'a'.repeat(32), status: 'Awaiting confirmation', cart_version: 4,
    expires_at: new Date(Date.now() + 300000).toISOString(),
    restaurant_name: 'Cafe', delivery_address: 'Main Road', city: 'Delhi',
    estimated_eta_minutes: 20, distance_km: 2,
    items: [{ dish_id: 'dish', dish_name: 'Rice', quantity: 1, line_total: 100 }],
    subtotal: 100, taxes: 5, delivery_fee: 0, total: 105,
    requires_high_value_confirm: false, high_value_threshold_inr: 2000,
    safety_checks: { diet_verified: 'veg', allergens_checked: [] },
  };
  const cart = { ...chat, preview_ref: undefined, status: undefined, confirmation_id: 'cfm_' + 'b'.repeat(32) };
  const recovery = html => {
    assert.match(html, /Generate New Preview/);
    assert.doesNotMatch(html, /Place Simulated Order|NaN|Infinity/);
  };
  await t.test('valid REST and redacted chat previews hide identifiers', () => {
    for (const html of [render(cart, 'cart'), render(chat), render({ ...chat, confirmation_id: null })]) {
      assert.match(html, /Place Simulated Order/);
      assert.doesNotMatch(html, /cfm_|aaaaaaaa|disabled=/);
    }
  });
  await t.test('missing or null REST ID cannot use a chat reference', () => {
    for (const confirmation_id of [undefined, null, '', 'bad']) recovery(render({ ...chat, confirmation_id }, 'cart'));
  });
  await t.test('undefined, null and partial streaming previews', () => {
    assert.match(render({}), /incomplete/);
    for (const p of [undefined, null, {}, { ...chat, items: [null] }, { ...chat, safety_checks: {} }]) recovery(render(p));
  });
  await t.test('expired, changed cart and historical formats', () => {
    for (const p of [cart, { ...chat, status: undefined }, { ...chat, preview_ref: undefined },
      { ...chat, expires_at: new Date(0).toISOString() }, { ...chat, cart_version: 3 },
      { ...chat, status: 'Invalidated' }]) recovery(render(p));
  });
  await t.test('missing or malformed money', () => {
    for (const total of [undefined, null, NaN, Infinity, '105', {}, -1]) recovery(render({ ...chat, total }));
    recovery(render({ ...chat, items: [{ ...chat.items[0], line_total: null }] }));
  });
  await t.test('second confirmation is required above the threshold', () => {
    const high = { ...chat, high_value_threshold_inr: 100 };
    recovery(render(high));
    assert.match(render({ ...high, requires_high_value_confirm: true }), /button[^>]*disabled=/);
  });
});

import { filterMenu, venueLabel } from '../src/groupMenu.js';

test('group menu combines search, diet and compatibility without changing the catalogue', () => {
  const menu = [
    {name:'Rice',price:80,safety_compatible:false,veg_type:'veg',rating:5},
    {name:'Rice bowl',price:150,safety_compatible:true,veg_type:'veg',jain_friendly:true,rating:4},
    {name:'Lemon rice',price:110,safety_compatible:true,veg_type:'veg',rating:3},
    {name:'Egg rice',price:100,safety_compatible:true,veg_type:'egg',rating:4}
  ];
  assert.deepEqual(filterMenu(menu,'RICE','veg',true,'low').map(d=>d.price),[110,150]);
  assert.equal(filterMenu(menu,'','jain',true,'rating').length,1);
  assert.equal(filterMenu(menu,'','',false,'high').length,4);
  assert.equal(menu[0].price,80);
  assert.match(venueLabel({name:'Venue',city:'Delhi',rating:4,is_open:false}),/Closed/);
});

test('group edits send no participant identity and never replay on network errors',async t=>{
  const {api}=await import('../src/services/api.js');
  const fetch=t.mock.method(globalThis,'fetch',async(path,opts)=>{
    assert.match(path,/groups\/group\/items\/dish$/);
    assert.equal(opts.method,'PATCH');
    assert.deepEqual(JSON.parse(opts.body),{quantity:0});
    throw new Error('offline');
  });
  await assert.rejects(api.editGroupItem('local','group','dish',0),/Connection lost/);
  assert.equal(fetch.mock.callCount(),1);
});

test('voice errors do not reveal provider details or resubmit audio',async t=>{
  const {api}=await import('../src/services/api.js');
  const fetch=t.mock.method(globalThis,'fetch',async()=>Response.json({detail:'private upstream detail'},{status:502}));
  await assert.rejects(api.transcribeVoice('local',new Blob(['voice'])),/Service unavailable/);
  assert.equal(fetch.mock.callCount(),1);
});

import {restoreAccount} from '../src/session.js';

test('session startup retries a cold server and restores the cart for the same account', async()=>{
  let calls=0;
  const result=await restoreAccount({
    session:async()=>{if(++calls===1)throw {status:503};return {id:'a'};},
    getCart:async session=>({user_id:session.userId,item_count:2})
  },new AbortController().signal);
  assert.equal(result.cart.item_count,2);
  assert.deepEqual(result.token,{userId:'a'});
  assert.equal(calls,2);
});

test('only 401 ends a restored session, unavailable startup can be retried', async()=>{
  const signal=new AbortController().signal;
  assert.equal(await restoreAccount({session:async()=>{throw {status:401};}},signal),null);
  await assert.rejects(restoreAccount({session:async()=>{throw new Error('offline');}},signal,1),/offline/);
  await assert.rejects(restoreAccount({session:async()=>({id:'a'}),getCart:async()=>({user_id:'b'})},signal,1),/changed/);
});

test('browser requests use credentials and a custom header without JS bearer tokens',async t=>{
  const {api}=await import('../src/services/api.js');
  t.mock.method(globalThis,'fetch',async(path,opts)=>{
    assert.equal(opts.credentials,'include');
    assert.equal(opts.headers.get('X-Twiggy-Session'),'browser');
    assert.equal(opts.headers.get('Authorization'),null);
    return Response.json({});
  });
  await api.session();
  await api.getCart({userId:'example'});
  await api.logout({userId:'example'});
});

test('New Chat discards late SSE frames even if the reader ignores abort', async t => {
  const controller = new AbortController();
  const calls = [];
  let deliver;
  const reading = new Promise(resolve => {
    t.mock.method(globalThis, 'fetch', async () => ({
      ok: true,
      body: { getReader: () => ({ read: () => new Promise(finish => {
        deliver = finish;
        resolve();
      }) }) },
    }));
  });
  const request = streamChatSSE('test', {}, {
    onDone: value => calls.push(value),
    onToken: value => calls.push(value),
  }, controller.signal);
  await reading;
  controller.abort();
  deliver({done:false, value:new TextEncoder().encode(
    'event: token\ndata: {"text":"old"}\n\nevent: done\ndata: {"conversation_id":"old"}\n\n')});
  await request;
  assert.deepEqual(calls, []);
});
