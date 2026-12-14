// Regression tests for dist/danfoss-schedule-card.js – run with `npm test`.
// jsdom has no layout, so the scroll-jump fix is covered by checking that <ha-card> survives re-renders.
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import assert from 'node:assert/strict';

const SRC = fs.readFileSync(new URL('../dist/danfoss-schedule-card.js', import.meta.url), 'utf8');
const tick = () => new Promise((r) => setTimeout(r, 0));
// objects from inside jsdom have other prototypes; compare their JSON
const plain = (o) => JSON.parse(JSON.stringify(o));

function env(url) {
  const w = new JSDOM('<!doctype html><body></body>', { runScripts: 'outside-only', ...(url ? { url } : {}) }).window;
  w.setInterval = () => 0;
  w.console.info = () => {};
  w.eval(`customElements.define('ha-form', class extends HTMLElement {})`);
  w.eval(SRC);
  return w;
}

const P = [
  { name: 'Comfort', temp: 22, color: '#ff8a3d' },
  { name: 'Away', temp: 15, color: '#8e8e93' },
  { name: 'Warm', temp: 23, color: '#ff453a' },
];
function saved(extra = {}) {
  return { state: 'ok', attributes: { presets: P, days: Array(7).fill('1'.repeat(16) + '0'.repeat(32)), climates: ['climate.a'], status: { 'climate.a': { state: 'ok' } }, ...extra } };
}
function hassWith(ent, more = {}) {
  const calls = [];
  return {
    calls,
    hass: {
      states: { 'pyscript.climate_schedule_living_room': ent, 'climate.a': { state: 'heat', attributes: { friendly_name: 'TRV A', current_temperature: 21 } }, ...more },
      entities: { 'climate.a': { platform: 'zha' } },
      callService: async (...a) => calls.push(a),
    },
  };
}
function mount(w, cfg, hass) {
  const c = w.document.createElement('danfoss-schedule-card');
  w.document.body.appendChild(c);
  c.setConfig({ schedule_id: 'living_room', climates: ['climate.a'], ...cfg });
  c.hass = hass;
  const R = c.shadowRoot;
  return { c, R, q: (x) => R.querySelector(x), btns: () => [...R.querySelectorAll('.tools .btn')].map((b) => b.textContent.trim() + (b.disabled ? '(off)' : '')) };
}

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test('view mode: locked grid, no -/+ buttons, taps do not paint', () => {
  const w = env(); const { hass } = hassWith(saved());
  const { c, q, R, btns } = mount(w, {}, hass);
  assert.deepEqual(btns(), ['✎ Edit schedule', '🏠 Home today', '🔥 Boost', 'Re-sync']);
  assert.equal(R.querySelectorAll('.chip .tb').length, 0);
  q('.cell[data-d="0"][data-c="20"]').dispatchEvent(new w.Event('pointerdown', { bubbles: true }));
  assert.equal(c._draft, null);
});

test('edit mode: buttons, painting enables Save, Cancel drops the draft', () => {
  const w = env(); const { hass } = hassWith(saved());
  const { c, q, R, btns } = mount(w, {}, hass);
  q('[data-a=edit]').click();
  assert.deepEqual(btns(), ['Copy Mon → Tue–Fri', 'Copy Sat → Sun', 'Cancel', 'Save & program(off)']);
  assert.ok(q('.grid').classList.contains('editing'));
  R.querySelectorAll('.chip')[2].click();
  c._edit().days[0] = '2'.repeat(48); c._render();
  assert.equal(btns().at(-1), 'Save & program');
  q('[data-a=cancel]').click();
  assert.equal(c._draft, null);
  assert.equal(btns()[0], '✎ Edit schedule');
});

test('<ha-card> is created once and no-op updates do not touch the DOM', () => {
  const w = env(); const { hass } = hassWith(saved());
  const { c, q } = mount(w, {}, hass);
  const card = q('ha-card'), head = q('.head');
  c.hass = { ...hass, states: { ...hass.states, 'sensor.unrelated': { state: '1' } } };
  assert.equal(q('ha-card'), card);
  assert.equal(q('.head'), head, 'unchanged content must not be rebuilt');
  c.hass = { ...hass, states: { ...hass.states, 'climate.a': { state: 'heat', attributes: { friendly_name: 'TRV A', current_temperature: 22.5 } } } };
  assert.equal(q('ha-card'), card, 'ha-card survives a real update');
  assert.match(q('.valves').textContent, /22\.5°/);
});

test('presets changed in the editor show a note and are saved', async () => {
  const w = env(); const { hass, calls } = hassWith(saved());
  const { q, btns } = mount(w, { presets: [{ ...P[0], temp: 21 }, P[1], P[2]] }, hass);
  assert.ok(q('.note'));
  assert.ok(btns().includes('Save & program'));
  q('[data-a=save]').click(); await tick();
  assert.equal(calls[0][2].presets[0].temp, 21);
});

test('nightly_resync toggle counts as a change and is sent', async () => {
  const w = env(); const { hass, calls } = hassWith(saved({ nightly_resync: false }));
  const { q } = mount(w, { nightly_resync: true }, hass);
  assert.ok(q('.note'));
  q('[data-a=save]').click(); await tick();
  assert.equal(calls[0][2].nightly_resync, true);
});

test('boost: panel defaults, service call, header and cancel', async () => {
  const w = env(); const { hass, calls } = hassWith(saved());
  const { c, q, btns } = mount(w, {}, hass);
  q('[data-a=boost]').click();
  assert.equal(q('.bt').textContent, '24.0°'); // warmest preset 23 vs current + 2 = 24
  assert.equal(q('.dur.on').textContent, '1 h');
  q('[data-b="1"]').click(); q('[data-m="120"]').click(); q('[data-a=bstart]').click(); await tick();
  assert.deepEqual(calls[0].slice(0, 2), ['pyscript', 'climate_schedule_boost']);
  assert.deepEqual(plain(calls[0][2]), { schedule_id: 'living_room', temperature: 24.5, minutes: 120 });
  c.hass = hassWith(saved({ boost: { temp: 24.5, until: '2030-01-01T16:30:00', kind: 'timed' } })).hass;
  assert.match(q('.nowt').textContent, /24\.5°/);
  assert.ok(btns().includes('Cancel boost'));
  c._hass.callService = hass.callService;
  q('[data-a=unboost]').click(); await tick();
  assert.equal(calls[1][1], 'climate_schedule_boost_cancel');
});

test('room temperature sensor and unavailable tooltip', () => {
  const w = env();
  const { hass } = hassWith(saved(), { 'sensor.t': { state: '21.43', attributes: {} }, 'climate.a': { state: 'unavailable', attributes: {} } });
  const { q } = mount(w, { temperature_sensor: 'sensor.t' }, hass);
  assert.equal(q('.room b').textContent, '21.4°');
  assert.match(q('.valve').title, /unavailable in Home Assistant/);
});

test('icon option: default, mdi and emoji', () => {
  const w = env(); const { hass } = hassWith(saved());
  assert.equal(mount(w, {}, hass).q('.ic ha-icon').getAttribute('icon'), 'mdi:thermometer');
  assert.equal(mount(w, { icon: 'mdi:sofa' }, hass).q('.ic ha-icon').getAttribute('icon'), 'mdi:sofa');
  assert.equal(mount(w, { icon: '🔥' }, hass).q('.ic').textContent, '🔥');
});

test('new card uses the default presets and a valid default week', () => {
  const w = env();
  const { c, R } = mount(w, { schedule_id: 'fresh' }, { states: {}, entities: {} });
  assert.deepEqual([...R.querySelectorAll('.chip .nm')].map((n) => n.textContent), ['Eco', 'Night', 'Away', 'Comfort', 'Warm']);
  assert.equal(c._invalid(c._data()), null);
});

test('editor: shows saved presets, undo, only last unused preset removable', () => {
  const w = env(); const { hass } = hassWith(saved());
  const ed = w.document.createElement('danfoss-schedule-card-editor'); w.document.body.appendChild(ed);
  const evs = []; ed.addEventListener('config-changed', (e) => { evs.push(e.detail.config); ed.setConfig(e.detail.config); });
  ed.hass = hass; ed.setConfig({ schedule_id: 'living_room', climates: ['climate.a'] });
  const E = ed.shadowRoot;
  assert.deepEqual([...E.querySelectorAll('input[data-k=name]')].map((i) => i.value), ['Comfort', 'Away', 'Warm']);
  assert.equal(E.querySelectorAll('.del').length, 1);
  assert.equal(E.querySelector('.del').disabled, false);
  const t = E.querySelector('.pr[data-i="0"] input[data-k=temp]'); t.value = '21.5'; t.dispatchEvent(new w.Event('input', { bubbles: true }));
  assert.equal(E.querySelector('.pr[data-i="0"] input[data-k=temp]'), t, 'typing keeps the same input (focus)');
  E.querySelector('.undo').click();
  assert.equal('presets' in evs.at(-1), false);
  ed.hass = hassWith(saved({ days: Array(7).fill('2'.repeat(48)) })).hass;
  assert.equal(E.querySelector('.del').disabled, true, 'last preset in use');
  assert.deepEqual(plain(E.querySelector('ha-form').schema.map((x) => x.name)),
    ['schedule_id', 'title', 'icon', 'climates', 'temperature_sensor', 'show_graph', 'battery_low', 'mode', 'oper_mode', 'presence_persons', 'presence_replace', 'presence_preset', 'presence_delay', 'nightly_resync', 'z2m_base_topic']);
});

test('history graph: one day aligned with the rows, 48 preset-coloured bars, yesterday/today, hover', async () => {
  const w = env(); const { hass } = hassWith(saved(), { 'sensor.t': { state: '21.4', attributes: {}, last_updated: new Date().toISOString() } });
  const now = Date.now() / 1000, asked = [];
  hass.callWS = async (msg) => { asked.push(msg); return { 'sensor.t': [0, 1, 2, 3, 4, 5].map((i) => ({ s: String(19 + i / 2), lu: now - (40 - i * 7) * 3600 })) }; };
  const { c, q, R } = mount(w, { temperature_sensor: 'sensor.t' }, hass);
  await tick(); await tick();
  assert.equal(asked[0].type, 'history/history_during_period');
  const y0 = new Date(); y0.setHours(0, 0, 0, 0); y0.setDate(y0.getDate() - 1);
  assert.equal(Date.parse(asked[0].start_time), y0.getTime(), 'history starts yesterday 00:00');
  const bars = [...R.querySelectorAll('rect.eq')];
  assert.equal(bars.length, 48, 'one bar per half-hour cell');
  const today = (new Date().getDay() + 6) % 7, row = saved().attributes.days[today];
  bars.forEach((b, i) => assert.equal(b.style.fill, P[+row[i]].color, `bar ${i} has the colour of cell ${i}`));
  assert.equal(q('.gwrap').children.length, 3, 'same three columns as a schedule row');
  assert.ok(q('.gnow'), 'now line on today');
  assert.equal(q('.gh.on').textContent, 'Today');
  q('[data-gy="1"]').click();
  assert.equal(q('.gh.on').textContent, 'Yesterday');
  assert.equal(q('.gnow'), null, 'no now line on yesterday');
  assert.equal(R.querySelectorAll('rect.eq.fut').length, 0, 'yesterday has no planned part');
  c._gHover(0.5);
  assert.ok(q('.gplot').classList.contains('hov'));
  assert.match(q('.gtip').textContent, /Room/);
  c._gHover(null);
  assert.equal(asked.length, 1, 'history fetched once for both days');
});

test('graph off without sensor or with show_graph: false; compact rows class untouched in view', () => {
  const w = env(); const { hass } = hassWith(saved(), { 'sensor.t': { state: '21', attributes: {} } });
  assert.equal(mount(w, {}, hass).q('.graph'), null);
  assert.equal(mount(w, { temperature_sensor: 'sensor.t', show_graph: false }, hass).q('.graph'), null);
  assert.match(SRC, /\.cell\{height:20px\}\.grid\.editing \.cell\{height:30px/);
});

test('valve chips show the set temperature and flag a mismatch with the schedule / boost', () => {
  const w = env();
  const flat = saved({ days: Array(7).fill('0'.repeat(48)) }); // Comfort 22° all week: no block change, no grace
  const valve = (sp) => ({ state: 'heat', attributes: { friendly_name: 'TRV', current_temperature: 21, temperature: sp } });
  let { q } = mount(w, {}, hassWith(flat, { 'climate.a': valve(22) }).hass);
  assert.match(q('.set').textContent, /set 22\.0°/);
  assert.ok(!q('.set').classList.contains('off'));
  ({ q } = mount(w, {}, hassWith(flat, { 'climate.a': valve(17) }).hass));
  assert.ok(q('.set').classList.contains('off'));
  assert.match(q('.set').title, /set to 17\.0°, the schedule says 22\.0°/);
  const boosted = saved({ days: Array(7).fill('0'.repeat(48)), boost: { temp: 24.5, until: '2030-01-01T00:00:00', kind: 'timed' } });
  ({ q } = mount(w, {}, hassWith(boosted, { 'climate.a': valve(24.5) }).hass));
  assert.ok(!q('.set').classList.contains('off'), 'boost is the expected value');
  ({ q } = mount(w, {}, hassWith(flat, { 'climate.a': { state: 'unavailable', attributes: { temperature: 22 } } }).hass));
  assert.equal(q('.set'), null, 'no setpoint for an unavailable valve');
});

test('mismatch tooltip spots a valve clock that is hours behind', () => {
  const w = env();
  const now = new Date(), c = Math.floor((now.getHours() * 60 + now.getMinutes()) / 30);
  const two = new Date(Date.now() - 2 * 3600e3), c2 = Math.floor((two.getHours() * 60 + two.getMinutes()) / 30);
  const day = (now.getDay() + 6) % 7, day2 = (two.getDay() + 6) % 7;
  const days = Array.from({ length: 7 }, () => '1'.repeat(48).split(''));
  for (let k = Math.max(0, c - 3); k <= c; k++) days[day][k] = '0'; // Comfort 22° for the last 1.5–2 h, Away 15° before
  days[day2][c2] = '1';
  if (c < 4) return; // too close to midnight for this layout
  const sched = saved({ days: days.map((d) => d.join('')) });
  const { q } = mount(w, {}, hassWith(sched, { 'climate.a': { state: 'heat', attributes: { friendly_name: 'TRV', current_temperature: 21, temperature: 15 } } }).hass);
  if (now.getMinutes() % 30 >= 10) {          // outside the 10-minute grace after a block change
    assert.ok(q('.set').classList.contains('off'));
    assert.match(q('.set').title, /clock is probably 2 h behind/);
  }
});

test('valve chips: battery from the device, limited valve shows (max) without a warning', () => {
  const w = env();
  const flat = saved({ days: Array(7).fill('0'.repeat(48)) }); // Comfort 22° all week
  const { hass } = hassWith(flat, {
    'climate.a': { state: 'heat', attributes: { friendly_name: 'TRV', current_temperature: 21, temperature: 20, min_temp: 5, max_temp: 20 } },
    'sensor.trv_a_battery': { state: '14', attributes: { device_class: 'battery' } },
  });
  hass.entities = { 'climate.a': { platform: 'zha', device_id: 'dev1' }, 'sensor.trv_a_battery': { device_id: 'dev1' } };
  const { q } = mount(w, {}, hass);
  assert.match(q('.bat').textContent, /14%/);
  assert.ok(q('.bat').classList.contains('low'), 'under 15 % is red');
  assert.ok(!q('.set').classList.contains('off'), 'set 20° on a max-20° valve is not a mismatch');
  assert.match(q('.set').textContent, /set 20\.0° \(max\)/);
  assert.match(q('.set').title, /limited to max 20\.0°/);
});

test('Z2M max_heat_setpoint_limit number tightens the limit', () => {
  const w = env();
  const flat = saved({ days: Array(7).fill('0'.repeat(48)) });
  const { hass } = hassWith(flat, {
    'climate.a': { state: 'heat', attributes: { friendly_name: 'TRV', current_temperature: 21, temperature: 19, min_temp: 5, max_temp: 35 } },
    'number.trv_a_max_heat_setpoint_limit': { state: '19', attributes: {} },
  });
  hass.entities = { 'climate.a': { platform: 'mqtt', device_id: 'dev2' }, 'number.trv_a_max_heat_setpoint_limit': { device_id: 'dev2' } };
  const { q } = mount(w, {}, hass);
  assert.ok(!q('.set').classList.contains('off'));
  assert.match(q('.set').textContent, /\(max\)/);
});

test('boost mismatch tooltip talks about the boost; a Z2M limit below the boost is not a mismatch', () => {
  const w = env();
  const boosted = saved({ days: Array(7).fill('0'.repeat(48)), boost: { temp: 27, until: '2030-01-01T00:00:00', kind: 'timed' } });
  const v = (sp) => ({ state: 'heat', attributes: { friendly_name: 'TRV', current_temperature: 22, temperature: sp, min_temp: 5, max_temp: 35 } });
  let { hass } = hassWith(boosted, { 'climate.a': v(21) });
  let { q } = mount(w, {}, hass);
  assert.match(q('.set').title, /or the boost wasn't applied/);
  ({ hass } = hassWith(boosted, { 'climate.a': v(25), 'number.bathroom_max_heat_setpoint_limit': { state: '25', attributes: {} } }));
  hass.entities = { 'climate.a': { platform: 'mqtt', device_id: 'k' }, 'number.bathroom_max_heat_setpoint_limit': { device_id: 'k' } };
  ({ q } = mount(w, {}, hass));
  assert.ok(!q('.set').classList.contains('off'));
  assert.match(q('.set').textContent, /set 25\.0° \(max\)/);
  assert.match(q('.set').title, /The boost says 27\.0°, but this valve is limited to max 25\.0°/);
});

test('battery turns red only below 15 %', () => {
  const w = env();
  const chip = (pct) => {
    const { hass } = hassWith(saved(), { 'sensor.b': { state: String(pct), attributes: { device_class: 'battery' } } });
    hass.entities = { 'climate.a': { platform: 'zha', device_id: 'd' }, 'sensor.b': { device_id: 'd' } };
    return mount(w, {}, hass).q('.bat');
  };
  assert.ok(!chip(15).classList.contains('low'));
  assert.ok(chip(15).classList.contains('ok'), 'green from the threshold up');
  assert.ok(!chip(18).classList.contains('low'));
  assert.ok(chip(14).classList.contains('low'));
});

test('battery_low option moves the threshold', () => {
  const w = env();
  const { hass } = hassWith(saved(), { 'sensor.b': { state: '22', attributes: { device_class: 'battery' } } });
  hass.entities = { 'climate.a': { platform: 'zha', device_id: 'd' }, 'sensor.b': { device_id: 'd' } };
  assert.ok(!mount(w, {}, hass).q('.bat').classList.contains('low'));
  assert.ok(mount(w, { battery_low: 25 }, hass).q('.bat').classList.contains('low'));
});

test('failed valve: next try in tooltip, click the red dot to retry just that valve', async () => {
  const w = env();
  const { hass, calls } = hassWith(saved({ status: { 'climate.a': { state: 'error', at: '2026-10-13T08:00:00', msg: 'TimeoutError', next: '2026-10-13T08:15:00' } } }));
  const { q } = mount(w, {}, hass);
  assert.match(q('.valve').title, /TimeoutError · next try 08:15\. Click the red dot/);
  q('.sd.retry').click(); await tick();
  assert.deepEqual(plain(calls[0]), ['pyscript', 'climate_schedule_push', { schedule_id: 'living_room', valve: 'climate.a' }]);
});

test('unreachable valve: tapping the chip explains why instead of retrying', async () => {
  const w = env();
  const since = new Date(); since.setHours(0, 5, 0, 0);
  const { hass, calls } = hassWith(saved({ status: { 'climate.a': { state: 'error', at: '2026-10-13T08:00:00', msg: 'TimeoutError' } } }),
    { 'climate.a': { state: 'unavailable', attributes: { friendly_name: 'TRV A' }, last_changed: since.toISOString() } });
  const { q } = mount(w, {}, hass);
  assert.equal(q('.sd.retry'), null, 'no retry while HA has no contact');
  q('.valve.why').click(); await tick();
  assert.equal(calls.length, 0, 'nothing is sent');
  assert.match(q('.msg.err').textContent, /TRV A: no contact with Home Assistant since .*00:05.*Wake the valve/);
});

test('graph: glitch readings are dropped, unavailable leaves a "no data" gap', async () => {
  const w = env(); const { hass } = hassWith(saved(), { 'sensor.t': { state: '21', attributes: {} } });
  const d0 = new Date(); d0.setHours(0, 0, 0, 0); const at = (h) => d0.getTime() / 1000 + h * 3600;
  hass.callWS = async () => ({ 'sensor.t': [
    { s: '20.0', lu: at(0.5) }, { s: '655.35', lu: at(1) }, { s: '20.2', lu: at(1.5) },
    { s: 'unavailable', lu: at(2) }, { s: '20.4', lu: at(3) } ] });
  const { c, q } = mount(w, { temperature_sensor: 'sensor.t' }, hass);
  await tick(); await tick();
  if (new Date().getHours() < 4) return; // needs the test points to be in the past
  const d = q('.rl').getAttribute('d');
  assert.equal((d.match(/M/g) || []).length, 2, 'one gap (unavailable), no break for the glitch');
  assert.ok(!c._gm.room.some((p) => p.v > 60), 'glitch value dropped');
  c._gHover(2.5 / 24);
  assert.match(q('.gtip').textContent, /no data/);
  assert.match(q('.gtip').textContent, /unavailable since 02:00/);
});

test('history: a request that never answers does not block reloads; tab return reloads', async () => {
  const w = env(); const { hass } = hassWith(saved(), { 'sensor.t': { state: '21', attributes: {} } });
  let n = 0;
  hass.callWS = () => { n++; return n === 1 ? new Promise(() => {}) : Promise.resolve({ 'sensor.t': [{ s: '20', lu: Date.now() / 1000 - 60 }] }); };
  const { c } = mount(w, { temperature_sensor: 'sensor.t' }, hass);
  assert.equal(n, 1, 'first request hangs (tab went to sleep)');
  c._histBusy = Date.now() - 21e3; // 20 s later
  c._histCheck(null);
  await tick(); await tick();
  assert.equal(n, 2, 'a new request is made after the timeout');
  assert.equal(c._hist.pts.length, 1);
  Object.defineProperty(w.document, 'visibilityState', { value: 'visible', configurable: true });
  w.document.dispatchEvent(new w.Event('visibilitychange'));
  await tick();
  assert.equal(n, 3, 'coming back to the tab reloads the history');
});

test('graph: a reading holds until an unknown/unavailable (no gap before it)', async () => {
  const w = env(); const { hass } = hassWith(saved(), { 'sensor.t': { state: '25', attributes: {} } });
  const d0 = new Date(); d0.setHours(0, 0, 0, 0); const at = (h) => d0.getTime() / 1000 + h * 3600;
  // like a bedroom sensor: one reading at midnight, an HA restart blip, the value again
  hass.callWS = async () => ({ 'sensor.t': [{ s: '25', lu: at(0) }, { s: 'unknown', lu: at(1) }, { s: '25', lu: at(1.02) }] });
  const { c, q } = mount(w, { temperature_sensor: 'sensor.t' }, hass);
  await tick(); await tick();
  if (new Date().getHours() < 2) return;
  const d = q('.rl').getAttribute('d'), W = c._pw || 1000;
  assert.match(d, /^M0\.0,[\d.]+H[\d.]+M/, 'first piece runs flat from midnight up to the unknown');
  const h = +d.match(/^M0\.0,[\d.]+H([\d.]+)/)[1];
  assert.ok(Math.abs(h - W / 24) < 1, 'up to 01:00, where the unknown happened');
});

test('presence: settings sync to the backend once, with Away -> Comfort defaults', async () => {
  const w = env();
  const P2 = [{ name: 'Comfort', temp: 22, color: '#ff8a3d' }, { name: 'Away', temp: 15, color: '#8e8e93' }];
  const { hass, calls } = hassWith(saved({ presets: P2 }));
  const { c } = mount(w, { presence_persons: ['person.alex', 'person.sam'] }, hass);
  await tick();
  const sync = calls.filter((x) => x[1] === 'climate_schedule_settings');
  assert.equal(sync.length, 1);
  assert.deepEqual(plain(sync[0][2]), { schedule_id: 'living_room', presence_persons: ['person.alex', 'person.sam'], presence_replace: ['Away'], presence_preset: 'Comfort', presence_delay: 30 });
  c.hass = { ...hass }; await tick();
  assert.equal(calls.filter((x) => x[1] === 'climate_schedule_settings').length, 1, 'not sent again');
  // backend has it now -> nothing to send
  const { hass: h2, calls: c2 } = hassWith(saved({ presets: P2, presence: { persons: ['person.sam', 'person.alex'], replace: ['Away'], preset: 'Comfort', delay: 30 } }));
  mount(w, { presence_persons: ['person.alex', 'person.sam'] }, h2); await tick();
  assert.equal(c2.length, 0);
});

test('presence active: badge, target in header, chips expect the presence temperature', () => {
  const w = env();
  const flat = saved({ days: Array(7).fill('1'.repeat(48)), presence_state: { active: true, temp: 22, preset: 'Comfort', who: ['person.alex'], manual: false, sched: 15 } });
  const { hass } = hassWith(flat, { 'climate.a': { state: 'heat', attributes: { friendly_name: 'TRV', current_temperature: 20, temperature: 22 } },
    'person.alex': { state: 'home', attributes: { friendly_name: 'Alex' } } });
  const { q } = mount(w, {}, hass);
  assert.match(q('.badge.home').textContent, /Home$/);
  assert.match(q('.badge.home').title, /Alex/);
  assert.match(q('.nowt').textContent, /22\.0°\s*Comfort · home/);
  assert.ok(!q('.set').classList.contains('off'), 'valve at 22° matches home mode');
});

test('Home today button toggles the backend switch', async () => {
  const w = env();
  let { hass, calls } = hassWith(saved());
  let { q } = mount(w, {}, hass);
  q('[data-a=home]').click(); await tick();
  assert.deepEqual(plain(calls[0]), ['pyscript', 'climate_schedule_home_today', { schedule_id: 'living_room', enable: true }]);
  ({ hass, calls } = hassWith(saved({ home_today: true })));
  ({ q } = mount(w, {}, hass));
  assert.ok(q('[data-a=home]').classList.contains('on'));
  q('[data-a=home]').click(); await tick();
  assert.equal(calls[0][2].enable, false);
});

test('editor: presence selects list this room\'s presets', () => {
  const w = env(); const { hass } = hassWith(saved());
  const ed = w.document.createElement('danfoss-schedule-card-editor'); w.document.body.appendChild(ed);
  ed.hass = hass; ed.setConfig({ schedule_id: 'living_room', climates: ['climate.a'] });
  const f = ed.shadowRoot.querySelector('ha-form');
  const opt = (n) => plain(f.schema.find((x) => x.name === n).selector.select.options);
  assert.deepEqual(opt('presence_replace'), ['Comfort', 'Away', 'Warm']);
  assert.deepEqual(opt('presence_preset'), ['Comfort', 'Away', 'Warm']);
  assert.deepEqual(plain(f.data.presence_replace), ['Away']);
  assert.equal(f.data.presence_preset, 'Comfort');
});

test('presence pending: badge says when home mode starts / ends', () => {
  const w = env();
  const since = new Date(Date.now() - 10 * 60e3), sinceIso = new Date(since.getTime() - since.getTimezoneOffset() * 60e3).toISOString().slice(0, 19);
  const at = new Date(since.getTime() + 30 * 60e3), hhmm = `${String(at.getHours()).padStart(2, '0')}:${String(at.getMinutes()).padStart(2, '0')}`;
  const pend = (extra) => saved({ presence_state: { delay: 30, since: sinceIso, who: ['person.alex'], ...extra } });
  const people = { 'person.alex': { state: 'home', attributes: { friendly_name: 'Alex' } } };
  let { q } = mount(w, {}, hassWith(pend({ active: false, home: false, pending: true }), people).hass);
  assert.match(q('.badge.home.soon').textContent, new RegExp(`from ${hhmm}`));
  ({ q } = mount(w, {}, hassWith(pend({ active: true, temp: 22, preset: 'Comfort', home: true, pending: false, who: [] }), people).hass));
  assert.match(q('.badge.home').textContent, new RegExp(`until ${hhmm}`));
  assert.match(q('.badge.home').title, /back to the schedule/);
});

test('a valve temperature update only replaces the valve chips', () => {
  const w = env(); const { hass } = hassWith(saved());
  const { c, q } = mount(w, {}, hass);
  const head = q('.head'), grid = q('.grid'), chips = q('.valves');
  c.hass = { ...hass, states: { ...hass.states, 'climate.a': { state: 'heat', attributes: { friendly_name: 'TRV A', current_temperature: 22.7 } } } };
  assert.equal(q('.head'), head, 'header untouched');
  assert.equal(q('.grid'), grid, 'grid untouched');
  assert.notEqual(q('.valves'), chips, 'chips redrawn');
  assert.match(q('.valves').textContent, /22\.7°/);
});

test('off-screen card defers redraws until it becomes visible', () => {
  const w = env(); const { hass } = hassWith(saved());
  const { c, q } = mount(w, {}, hass);
  c._vis = false;
  c.hass = { ...hass, states: { ...hass.states, 'climate.a': { state: 'heat', attributes: { friendly_name: 'TRV A', current_temperature: 25.5 } } } };
  assert.doesNotMatch(q('.valves').textContent, /25\.5°/, 'not drawn while off-screen');
  assert.ok(c._dirty);
  c._vis = true; c._render();
  assert.match(q('.valves').textContent, /25\.5°/, 'caught up when visible');
});

test('home mode mismatch tooltip names home mode', () => {
  const w = env();
  const flat = saved({ days: Array(7).fill('1'.repeat(48)), presence_state: { active: true, temp: 23, preset: 'Comfort', who: ['person.t'], home: true, sched: 15 } });
  const { q } = mount(w, {}, hassWith(flat, { 'climate.a': { state: 'heat', attributes: { friendly_name: 'TRV', current_temperature: 21, temperature: 19 } } }).hass);
  assert.ok(q('.set').classList.contains('off'));
  assert.match(q('.set').title, /home mode says 23\.0°.*or the home mode wasn't applied/);
});

function mountTL(w, cfg, states) {
  const c = w.document.createElement('danfoss-schedule-timeline-card');
  w.document.body.appendChild(c);
  c.setConfig(cfg);
  c.hass = { states };
  const R = c.shadowRoot;
  return { c, R, q: (x) => R.querySelector(x), qa: (x) => [...R.querySelectorAll(x)] };
}
const nowSlot = () => { const d = new Date(); return Math.floor((d.getHours() * 60 + d.getMinutes()) / 30); };

test('timeline: one strip per schedule, merged preset blocks, now line, current target', () => {
  const w = env();
  const day = '1'.repeat(16) + '0'.repeat(32);
  const st = {
    'pyscript.climate_schedule_b': { last_updated: '1', attributes: { title: 'Bedroom', presets: P, days: Array(7).fill(day) } },
    'pyscript.climate_schedule_a': { last_updated: '1', attributes: { title: 'Attic', presets: P, days: Array(7).fill('2'.repeat(48)) } },
    'sensor.t': { state: '21.43' },
  };
  const { q, qa } = mountTL(w, { rooms: ['b', { schedule_id: 'a', temperature_sensor: 'sensor.t' }] }, st);
  assert.deepEqual(qa('.nm span').map((e) => e.textContent), ['Bedroom', 'Attic']);
  assert.equal(qa('.strip')[0].querySelectorAll('span').length, 2, 'Away 0-8, Comfort 8-24');
  assert.equal(qa('.strip')[1].querySelectorAll('span').length, 1);
  assert.match(qa('.strip')[0].querySelector('span').title, /Bedroom 00:00–08:00 · Away 15°/);
  assert.equal(qa('.now').length, 2);
  assert.equal(qa('.tg')[0].textContent.trim(), nowSlot() < 16 ? '15°' : '22°');
  assert.equal(qa('.nm small')[0].textContent, '21.4°');
  assert.deepEqual(qa('.lg span').map((e) => e.textContent), ['Comfort', 'Away', 'Warm']);
});

test('timeline: rooms default to every backend schedule, sorted by title', () => {
  const w = env();
  const e = (t) => ({ last_updated: '1', attributes: { title: t, presets: P, days: Array(7).fill('0'.repeat(48)) } });
  const { qa } = mountTL(w, {}, { 'pyscript.climate_schedule_z': e('Zeta'), 'pyscript.climate_schedule_y': e('Alpha'), 'sensor.x': { state: '1' } });
  assert.deepEqual(qa('.nm span').map((x) => x.textContent), ['Alpha', 'Zeta']);
});

test('timeline: boost is drawn from now and wins the target; home mode tagged', () => {
  const w = env();
  const until = new Date(Date.now() + 3600e3);
  const st = {
    'pyscript.climate_schedule_a': { last_updated: '1', attributes: { title: 'A', presets: P, days: Array(7).fill('1'.repeat(48)), boost: { temp: 26, until: until.toISOString() } } },
    'pyscript.climate_schedule_b': { last_updated: '1', attributes: { title: 'B', presets: P, days: Array(7).fill('1'.repeat(48)), presence_state: { active: true, temp: 22, preset: 'Comfort' } } },
  };
  const { qa } = mountTL(w, { rooms: ['a', 'b'] }, st);
  assert.equal(qa('.strip')[0].querySelectorAll('.boost').length, 1);
  assert.match(qa('.tg')[0].textContent, /26°\s*boost/);
  assert.match(qa('.tg')[1].textContent, /22°\s*home/);
});

test('timeline: Tomorrow shows a boost that runs past midnight, not one that ends today', () => {
  const w = env();
  const late = new Date(); late.setHours(23, 59, 0, 0); // ends today
  const st = {
    'pyscript.climate_schedule_a': { last_updated: '1', attributes: { title: 'A', presets: P, days: Array(7).fill('1'.repeat(48)), boost: { temp: 26, kind: 'hold', until: new Date(Date.now() + 365 * 864e5).toISOString() } } },
    'pyscript.climate_schedule_b': { last_updated: '1', attributes: { title: 'B', presets: P, days: Array(7).fill('1'.repeat(48)), boost: { temp: 25, kind: 'timed', until: late.toISOString() } } },
  };
  const { q, qa } = mountTL(w, { rooms: ['a', 'b'] }, st);
  q('[data-day="1"]').click();
  const hold = qa('.strip')[0].querySelector('.boost');
  assert.ok(hold, 'hold boost drawn tomorrow');
  assert.match(hold.getAttribute('style'), /left:0%;width:100%/);
  assert.match(hold.title, /until cancelled/);
  assert.match(qa('.tg')[0].textContent, /26°\s*boost/);
  assert.equal(qa('.strip')[1].querySelectorAll('.boost').length, 0);
  assert.doesNotMatch(qa('.tg')[1].textContent, /boost/);
});

test('timeline: Tomorrow shows the next day, the target at the same time tomorrow (dashed line); tap navigates', async () => {
  const w = env('http://ha.local/dashboard-heating/overview');
  const days = ['0', '1', '2', '0', '1', '2', '0'].map((c) => c.repeat(48));
  const { q, qa, R } = mountTL(w, { rooms: ['a'], tap_navigation: '#room-{id}' }, { 'pyscript.climate_schedule_a': { last_updated: '1', attributes: { title: 'A', presets: P, days } } });
  const di = (new Date().getDay() + 6) % 7;
  q('[data-day="1"]').click();
  assert.match(qa('.strip span')[0].title, new RegExp(P[+days[(di + 1) % 7][0]].name));
  assert.equal(qa('.now').length, 0);
  assert.equal(qa('.same').length, 1);
  const n = new Date(), slot = Math.floor((n.getHours() * 60 + n.getMinutes()) / 30);
  assert.equal(q('.tg').textContent.trim(), `${P[+days[(di + 1) % 7][slot]].temp}°`);
  let nav = 0; w.addEventListener('location-changed', () => nav++);
  q('.strip').click();
  assert.equal(w.location.hash, '#room-a');
  assert.equal(nav, 1);
});

test('timeline: tap_action fires a hass-action with {id} filled in', () => {
  const w = env();
  const act = { action: 'fire-dom-event', browser_mod: { service: 'browser_mod.popup', data: { popup_card_id: 'heating-{id}', title: 'Room {id}' } } };
  const { q, R } = mountTL(w, { rooms: ['a'], tap_action: act }, { 'pyscript.climate_schedule_a': { last_updated: '1', attributes: { title: 'A', presets: P, days: Array(7).fill('1'.repeat(48)) } } });
  let got = null; w.document.addEventListener('hass-action', (e) => { got = e.detail; });
  assert.ok(q('.strip').classList.contains('tap'));
  q('.nm').click();
  assert.equal(got.action, 'tap');
  assert.equal(got.config.tap_action.browser_mod.data.popup_card_id, 'heating-a');
  assert.equal(got.config.tap_action.browser_mod.data.title, 'Room a');
  assert.equal(act.browser_mod.data.popup_card_id, 'heating-{id}');
});

test('timeline: missing backend entity says so instead of crashing', () => {
  const w = env();
  const { q } = mountTL(w, { rooms: ['nope'] }, {});
  assert.match(q('.strip').textContent, /backend not found/);
});

test('a hostile preset colour, mode or saved time never reaches the markup', () => {
  const w = env();
  const bad = '"><img src=x onerror=alert(1)>';
  const presets = [{ name: 'Comfort', temp: 22, color: bad }, P[1], { name: 'Warm', temp: 23, color: 'red;background:url(x)' }];
  const { hass } = hassWith(saved({ presets, updated: '2026-12-14T10:00:00<img src=x>' }));
  const { R } = mount(w, { mode: '"><img src=x onerror=alert(1)>' }, hass);
  assert.equal(R.querySelectorAll('img').length, 0);
  assert.equal(R.querySelectorAll('[onerror]').length, 0);
  assert.ok([...R.querySelectorAll('[style]')].every((e) => !e.getAttribute('style').includes('url(')));
  assert.equal(R.querySelector('.cell[data-d="0"][data-c="0"]').style.background, 'rgb(142, 142, 147)'); // grey fallback
  const tl = mountTL(env(), { rooms: ['living_room'] }, { 'pyscript.climate_schedule_living_room': saved({ presets }) });
  assert.equal(tl.R.querySelectorAll('img').length, 0);
  assert.equal(tl.R.querySelectorAll('[onerror]').length, 0);
});

let failed = 0;
for (const [name, fn] of tests) {
  try { await fn(); console.log(`ok   ${name}`); } catch (e) { failed++; console.log(`FAIL ${name}\n     ${e.message}`); }
}
console.log(failed ? `\n${failed} failed` : `\nall ${tests.length} passed`);
process.exit(failed ? 1 : 0);
