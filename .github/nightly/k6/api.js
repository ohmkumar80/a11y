// Nightly API load check. Runs ONLY against the stack the workflow starts inside the runner (never a live server).
// Load is deliberately small and bounded: at most 5 virtual users for about 50 seconds, plus 5 logins.
// Accounts are the synthetic demo users the seed creates (apps/api/a11y_api/seed.py).
import http from 'k6/http';
import { check, sleep } from 'k6';

const WEB = __ENV.WEB_URL || 'http://localhost:3000';   // what browsers use: the web app proxies /api/* to the API
const API = __ENV.API_URL || 'http://localhost:8000';   // the API directly, for the health check
const EMAIL = __ENV.DEMO_EMAIL || 'admin@demo.example.com';
const PASSWORD = __ENV.DEMO_PASSWORD || 'demo-passphrase-123'; // the public seed default, not a real credential

export const options = {
  scenarios: {
    reads: { executor: 'ramping-vus', startVUs: 1, stages: [{ duration: '10s', target: 5 }, { duration: '30s', target: 5 }, { duration: '5s', target: 0 }], exec: 'reads' },
    logins: { executor: 'per-vu-iterations', vus: 1, iterations: 5, maxDuration: '40s', exec: 'logins' },
  },
  thresholds: {
    // Any failed request or failed check under this light load is a broken endpoint.
    http_req_failed: ['rate<0.01'],
    checks: ['rate>0.99'],
    'http_req_duration{endpoint:health}': ['p(95)<500'],
    'http_req_duration{endpoint:legal}': ['p(95)<800'],
    'http_req_duration{endpoint:me}': ['p(95)<800'],
    'http_req_duration{endpoint:flags}': ['p(95)<800'],
    'http_req_duration{endpoint:scans}': ['p(95)<1000'],
    'http_req_duration{endpoint:projects}': ['p(95)<1000'],
    // Password hashing is deliberately slow; this only catches it getting much slower.
    'http_req_duration{endpoint:login}': ['p(95)<2000'],
  },
};

const json = { headers: { 'Content-Type': 'application/json' } };
function login() {
  return http.post(`${WEB}/api/auth/login`, JSON.stringify({ email: EMAIL, password: PASSWORD }), { ...json, tags: { endpoint: 'login' } });
}

export function setup() {
  const r = login();
  if (r.status !== 200 || !r.json('access_token')) throw new Error(`setup login failed: HTTP ${r.status}`);
  return { token: r.json('access_token') };
}

export function reads(data) {
  const auth = { headers: { Authorization: `Bearer ${data.token}` } };
  const get = (url, endpoint, opts = {}) => {
    const r = http.get(url, { ...opts, tags: { endpoint } });
    check(r, { [`${endpoint} is 200`]: (x) => x.status === 200 });
  };
  get(`${API}/health/ready`, 'health');
  get(`${WEB}/api/legal`, 'legal');
  get(`${WEB}/api/me`, 'me', auth);
  get(`${WEB}/api/org/flags`, 'flags', auth);
  get(`${WEB}/api/scans`, 'scans', auth);
  get(`${WEB}/api/projects`, 'projects', auth);
  sleep(1);
}

export function logins() {
  const r = login();
  check(r, { 'login is 200': (x) => x.status === 200 });
  sleep(2);
}

// The reporter reads this file: thresholds[expr].ok is unambiguous, unlike the legacy --summary-export flag.
export function handleSummary(data) {
  const out = { metrics: {} };
  for (const [name, m] of Object.entries(data.metrics)) out.metrics[name] = { values: m.values, thresholds: m.thresholds || {} };
  const bad = Object.entries(out.metrics).flatMap(([n, m]) => Object.entries(m.thresholds).filter(([, t]) => !t.ok).map(([e]) => `${n} ${e}`));
  const p95 = (n) => (out.metrics[n] && out.metrics[n].values['p(95)'] !== undefined ? out.metrics[n].values['p(95)'].toFixed(0) : 'n/a');
  const lines = Object.keys(options.thresholds).filter((n) => n.includes('{endpoint:')).map((n) => `  ${n.replace('http_req_duration', 'p95')}: ${p95(n)} ms`);
  return {
    [__ENV.K6_RESULTS || 'k6-results.json']: JSON.stringify(out),
    stdout: `\nk6: ${bad.length ? `THRESHOLDS BREACHED: ${bad.join('; ')}` : 'all thresholds passed'}\n${lines.join('\n')}\n`,
  };
}
