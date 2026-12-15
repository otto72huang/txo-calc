// Extracts the calc block from index.html and checks it against hand-worked TXO cases.
const fs = require('fs'), assert = require('assert');
const src = fs.readFileSync(__dirname + '/index.html', 'utf8');
const code = src.slice(src.indexOf('// calc-start'), src.indexOf('// calc-end'));
const { b76, impliedVol, single, margin } = new Function(code + '; return { b76, impliedVol, single, margin };')();
const near = (a, b, tol, msg) => assert.ok(Math.abs(a - b) <= tol, `${msg}: ${a} vs ${b}`);

const mv = { A: 20000, B: 10000, C: 2000, TX: 300000 };
const leg = (side, type, k, px, q = 1, exp = '202701', expiry = '20270120') => ({ side, type, k, px, q, exp, expiry });
const S = 23000;

// single short call: 23200C px 50, OTM 200pt = 10000 -> 2500 + max(10000, 10000)
assert.strictEqual(single(leg('sell', 'c', 23200, 50), S, mv), 12500);
// buyers only: no margin
assert.strictEqual(margin([leg('buy', 'c', 23000, 100)], S, mv, true).total, 0);
// bear call (credit) spread 23200/23400 -> gap 200 * 50
let r = margin([leg('sell', 'c', 23200, 50), leg('buy', 'c', 23400, 20)], S, mv, true);
assert.strictEqual(r.total, 10000); assert.strictEqual(r.items[0].kind, '貸方價差');
// bull call (debit) spread -> 0
r = margin([leg('buy', 'c', 23000, 120), leg('sell', 'c', 23200, 50)], S, mv, true);
assert.strictEqual(r.total, 0); assert.strictEqual(r.items[0].kind, '借方價差');
// wide credit spread costs more than the single leg -> single wins
r = margin([leg('sell', 'p', 22000, 10), leg('buy', 'p', 21000, 5)], S, mv, true);
assert.strictEqual(r.items[0].kind, '單一賣方'); assert.strictEqual(r.total, 500 + 10000);
// strangle 23500C px30 / 22500P px40: call 1500+10000, put 2000+10000 -> 12000 + 1500 + C 2000
r = margin([leg('sell', 'c', 23500, 30), leg('sell', 'p', 22500, 40)], S, mv, true);
assert.strictEqual(r.total, 15500); assert.strictEqual(r.items[0].kind, '賣出勒式');
// same without C-value eligibility -> charged separately
assert.strictEqual(margin([leg('sell', 'c', 23500, 30), leg('sell', 'p', 22500, 40)], S, mv, false).total, 23500);
// iron condor at real-scale A/B: two credit spreads of 400 points each
const mvR = { A: 187000, B: 94000, C: 18800, TX: 701000 };
r = margin([leg('sell', 'c', 37800, 300), leg('buy', 'c', 38200, 180), leg('sell', 'p', 36200, 320), leg('buy', 'p', 35800, 200)], 37000, mvR, true);
assert.strictEqual(r.total, 40000);
// toy A/B where the short strangle + free longs is cheaper than both spreads -> pick the cheaper
r = margin([leg('sell', 'c', 23500, 30), leg('buy', 'c', 23900, 10), leg('sell', 'p', 22500, 40), leg('buy', 'p', 22100, 15)], S, mv, true);
assert.strictEqual(r.total, 15500);
// calendar: short near, long far -> max(TX*10%, 2*|diff|*50) = max(70100, 2*100*50)
r = margin([leg('sell', 'c', 37000, 200, 1, '202612', '20261216'), leg('buy', 'c', 37000, 300)], 37000, mvR, true);
assert.strictEqual(r.total, 70100); assert.strictEqual(r.items[0].kind, '時間價差');
// quantities pair lot by lot: 2 short vs 1 long -> one spread + one single
r = margin([leg('sell', 'c', 23200, 50, 2), leg('buy', 'c', 23400, 20)], S, mv, true);
assert.strictEqual(r.total, 10000 + 12500);

// Black-76: put-call parity C - P = F - K, and IV round-trip
const c = b76('c', 23000, 23200, 30 / 365, 0.2), p = b76('p', 23000, 23200, 30 / 365, 0.2);
near(c.px - p.px, -200, 1e-6, 'parity');
near(impliedVol('c', 23000, 23200, 30 / 365, c.px), 0.2, 1e-6, 'iv');
near(c.delta - p.delta, 1, 1e-9, 'delta parity');
// expiry collapses to intrinsic
assert.strictEqual(b76('p', 22000, 23000, 0, 0.2).px, 1000);
console.log('all calc checks passed');
