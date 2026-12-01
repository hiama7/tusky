// AI analysis: who may have one written, who may read it, and what they get.
// The AI service is replaced by an in-memory stand-in; no network, model or cost.
import { readFileSync } from 'node:fs';
import { afterAll, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { env } from '../src/config/env.js';
import { setAiTransport } from '../src/services/aiClient.js';
import { api, auth, loginAs, makeMatch, makeSport, makeUser, prisma, uniq } from './helpers.js';

const TOKEN = 'a'.repeat(40);
// shared with the AI service's own tests, which check these are what it accepts and produces
const contract = (name) =>
  JSON.parse(readFileSync(new URL(`../../../ai-service/contract/${name}.json`, import.meta.url), 'utf8'));
let calls = [];
let store = {}; // ml id → { latest, approved }
let nextId = 1;
let down = false;

const stored = (published, status = 'ok') => ({
  id: nextId++,
  cached: false,
  approved_at: null,
  approved_by: null,
  result: {
    status,
    published,
    analysis:
      status === 'ok'
        ? {
            overview: 'AI OVERVIEW only for buyers',
            team_comparison: 'c',
            home: { strengths: ['s'], weaknesses: [] },
            away: { strengths: [], weaknesses: [] },
            key_players: [],
            historical: 'h',
            key_factors: [],
            model_explanation: 'm',
            risk_factors: [],
            summary: 'sum',
          }
        : null,
    probability_statement: 'statement',
    model_factors: [],
    news_used: [],
    unavailable: { injuries_and_availability: 'x' },
    data_as_of: '2026-01-01T00:00:00Z',
    generated_at: '2026-01-01T00:00:00Z',
    usage: { input_tokens: 999 },
    problems: [],
    model_output: { features: { secret: 1 } },
  },
});

const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });

function fakeService(url, options) {
  const path = new URL(url).pathname;
  const body = options.body ? JSON.parse(options.body) : undefined;
  calls.push({ path, body, token: options.headers['X-Internal-Token'] });
  if (down) throw new Error('connect ECONNREFUSED');
  let m;
  if ((m = /^\/ai\/analyze\/match\/(\d+)$/.exec(path))) {
    const row = stored(body.published);
    store[m[1]] = { approved: null, ...store[m[1]], latest: row };
    return reply(200, row);
  }
  if ((m = /^\/ai\/analyses\/match\/(\d+)$/.exec(path)))
    return reply(200, store[m[1]] || { latest: null, approved: null });
  if ((m = /^\/ai\/analyses\/(\d+)\/approve$/.exec(path))) {
    const entry = Object.values(store).find((e) => e.latest?.id === Number(m[1]));
    entry.approved = { ...entry.latest, approved_by: body.approved_by };
    return reply(200, entry.approved);
  }
  if ((m = /^\/ai\/analyses\/match\/(\d+)\/withdraw$/.exec(path))) {
    store[m[1]].approved = null;
    return reply(200, { withdrawn: 1 });
  }
  if (path === '/ai/usage') return reply(200, { by_status: [], recent_errors: [], daily_limit: 100 });
  if (path === '/ai/health') return reply(200, { status: 'ok' });
  return reply(404, { detail: 'Not found' });
}

let adminToken;
let buyer;
let stranger;
let mlSeq = 900_000 + Math.floor(Math.random() * 50_000);

async function mlMatch({ externalId = `ml:${(mlSeq += 1)}`, ...options } = {}) {
  const match = await makeMatch(options);
  await prisma.match.update({ where: { id: match.id }, data: { externalId } });
  return { ...match, mlId: externalId.slice(3) };
}

async function buy(user, match) {
  const userId = user.user.id;
  const txn = await prisma.transaction.create({
    data: {
      transactionReference: uniq('T'),
      userId,
      transactionType: 'PREDICTION',
      amount: '49.00',
      matchId: match.id,
      paymentStatus: 'CAPTURED',
    },
  });
  await prisma.purchase.create({ data: { userId, matchId: match.id, transactionId: txn.id, amount: '49.00' } });
}

const write = (match) => api().post(`/api/admin/matches/${match.id}/analysis`).set(auth(adminToken)).send({});
const approve = (match, analysisId) =>
  api().post(`/api/admin/matches/${match.id}/analysis/approve`).set(auth(adminToken)).send({ analysisId });
const read = (match, user) => {
  const request = api().get(`/api/matches/${match.id}/analysis`);
  return user ? request.set(auth(user.token)) : request;
};

beforeAll(async () => {
  env.AI_SERVICE_TOKEN = TOKEN;
  setAiTransport(async (url, options) => fakeService(url, options));
  adminToken = (await loginAs(await makeUser({ role: 'ADMIN' }), 'admin')).token;
  buyer = await loginAs(await makeUser());
  stranger = await loginAs(await makeUser());
});
beforeEach(() => {
  calls = [];
  down = false;
});
afterAll(() => {
  env.AI_SERVICE_TOKEN = '';
  setAiTransport(null);
});

describe('the contract with the AI service', () => {
  const shape = (o) => Object.keys(o).sort();

  it('sends requests of the agreed shape', async () => {
    const agreed = contract('match-request');
    const sport = await makeSport({ outcomeFormat: 'THREE_WAY' });
    const match = await mlMatch({ sport });
    await prisma.news.create({
      data: {
        title: 't',
        slug: uniq('n'),
        description: 'd',
        content: 'd\n\nSource: P',
        category: sport.name,
        externalUrl: 'https://example.com/a',
        publicationStatus: 'PUBLISHED',
        publishedAt: new Date(Date.now() - 3600_000),
      },
    });
    await write(match);
    const { body } = calls.at(-1);
    expect(shape(body)).toEqual(shape(agreed));
    expect(shape(body.published)).toEqual(shape(agreed.published));
    expect(shape(body.articles[0])).toEqual(shape(agreed.articles[0]));
  });

  it('turns an agreed result into a complete reader view', async () => {
    const result = contract('match-response');
    const match = await mlMatch({ sport: await makeSport({ outcomeFormat: 'THREE_WAY' }) });
    await prisma.prediction.update({
      where: { matchId: match.id },
      data: { teamAProbability: '52.40', drawProbability: '27.60', teamBProbability: '20.00', source: 'MODEL' },
    });
    const row = { id: nextId++, cached: false, approved_at: null, approved_by: null, result };
    store[match.mlId] = { latest: row, approved: row };
    const reader = await loginAs(await makeUser());
    await buy(reader, match);

    const { analysis } = (await read(match, reader)).body.data;
    const missing = Object.entries(analysis)
      .filter(([, v]) => v === undefined || v === null)
      .map(([k]) => k);
    expect(missing).toEqual([]);
    expect(Object.keys(analysis)).toHaveLength(16);
    expect(analysis.teamA.strengths).toEqual(result.analysis.home.strengths);
    expect(analysis.probabilities).toBe(result.probability_statement);
    expect(analysis.modelFactors[0]).toEqual(result.model_factors[0]);
    expect(analysis.sources[0]).toEqual({
      title: 'Alpha striker injured',
      publisher: 'The Paper',
      url: 'https://example.com/a',
      publishedAt: result.news_used[0].published_at,
    });
    expect(analysis.notKnown).toContain('injuries and availability');
  });
});

describe('writing and approving', () => {
  it('is for admins only', async () => {
    const match = await mlMatch();
    for (const request of [
      api().post(`/api/admin/matches/${match.id}/analysis`),
      api().post(`/api/admin/matches/${match.id}/analysis`).set(auth(buyer.token)),
      api().get(`/api/admin/matches/${match.id}/analysis`).set(auth(buyer.token)),
      api().get('/api/admin/ai'),
    ]) {
      expect([401, 403]).toContain((await request).status);
    }
    expect(calls).toHaveLength(0);
  });

  it("sends the published numbers, the sport's published news and the token", async () => {
    const sport = await makeSport({ outcomeFormat: 'THREE_WAY' });
    const match = await mlMatch({ sport });
    const article = (title, extra) =>
      prisma.news.create({
        data: {
          title,
          slug: uniq('n'),
          description: 'd',
          content: 'd\n\nSource: The Paper',
          category: sport.name,
          publicationStatus: 'PUBLISHED',
          publishedAt: new Date(Date.now() - 3600_000),
          ...extra,
        },
      });
    await article('wanted');
    await article('draft', { publicationStatus: 'DRAFT' });
    await article('demo', { isDemo: true });
    await article('scheduled', { publishedAt: new Date(Date.now() + 3600_000) });

    expect((await write(match)).status).toBe(200);
    const sent = calls.at(-1);
    expect(sent.path).toBe(`/ai/analyze/match/${match.mlId}`);
    expect(sent.token).toBe(TOKEN);
    expect(sent.body.published).toEqual({ team_a: 61, draw: 20, team_b: 19, source: 'manual' });
    expect(sent.body.articles.map((a) => [a.title, a.publisher])).toEqual([['wanted', 'The Paper']]);
  });

  it('refuses matches it cannot analyse', async () => {
    const manual = await mlMatch({ externalId: uniq('manual') });
    expect((await write(manual)).status).toBe(400);
    expect((await write(await mlMatch({ withPrediction: false }))).status).toBe(400);
    const started = await mlMatch();
    await prisma.match.update({ where: { id: started.id }, data: { startsAt: new Date(Date.now() - 60_000) } });
    expect((await write(started)).status).toBe(400);
    expect(calls).toHaveLength(0);
  });

  it('approves only the newest text written about the current numbers', async () => {
    const match = await mlMatch();
    const first = (await write(match)).body.data.id;
    const second = (await write(match)).body.data.id;
    expect((await approve(match, first)).status).toBe(409);
    await prisma.prediction.update({
      where: { matchId: match.id },
      data: { teamAProbability: '55.00', teamBProbability: '45.00' },
    });
    expect((await approve(match, second)).status).toBe(409);
  });

  it('says so when the service is down or not set up', async () => {
    const match = await mlMatch();
    down = true;
    const res = await write(match);
    expect(res.status).toBe(503);
    expect(res.body.message).toMatch(/cannot be reached/);
    env.AI_SERVICE_TOKEN = '';
    expect((await write(match)).status).toBe(503);
    expect((await api().get('/api/admin/ai').set(auth(adminToken))).body.data.configured).toBe(false);
    env.AI_SERVICE_TOKEN = TOKEN;
  });
});

describe('reading', () => {
  let match;
  beforeAll(async () => {
    down = false; // the group before leaves it set
    match = await mlMatch();
    await buy(buyer, match);
    expect((await write(match)).status).toBe(200);
  });

  it('shows nothing before approval, even to a buyer', async () => {
    const res = await read(match, buyer);
    expect(res.body.data).toEqual({ locked: false, available: false });
  });

  it('gives an approved analysis to the buyer, without internals', async () => {
    const latest = store[match.mlId].latest.id;
    const review = (await api().get(`/api/admin/matches/${match.id}/analysis`).set(auth(adminToken))).body.data;
    expect(review.latest.current).toBe(true);
    expect(review.latest.preview.overview).toBe('AI OVERVIEW only for buyers');
    expect((await approve(match, latest)).status).toBe(200);
    const res = await read(match, buyer);
    expect(res.body.data.analysis.overview).toBe('AI OVERVIEW only for buyers');
    expect(res.body.data.analysis.notKnown).toEqual(['injuries and availability']);
    const text = JSON.stringify(res.body);
    expect(text).not.toMatch(/input_tokens|usage|model_output|secret|approved_by/);
    expect(res.headers['cache-control']).toContain('no-store');
  });

  it('gives nothing to anyone without access, and does not even ask the service', async () => {
    for (const user of [null, stranger]) {
      calls = [];
      const res = await read(match, user);
      expect(res.body.data).toEqual({ locked: true, available: false });
      expect(calls).toHaveLength(0);
    }
  });

  it('opens for the free trial on that match', async () => {
    const trialist = await loginAs(await makeUser());
    expect(
      (await api().post('/api/trial/activate').set(auth(trialist.token)).send({ matchId: match.id })).status,
    ).toBeLessThan(300);
    expect((await read(match, trialist)).body.data.available).toBe(true);
  });

  it('hides it once the published numbers change, or when the service is down', async () => {
    down = true;
    expect((await read(match, buyer)).body.data).toEqual({ locked: false, available: false });
    down = false;
    await prisma.prediction.update({
      where: { matchId: match.id },
      data: { teamAProbability: '55.00', teamBProbability: '45.00' },
    });
    expect((await read(match, buyer)).body.data).toEqual({ locked: false, available: false });
    await prisma.prediction.update({
      where: { matchId: match.id },
      data: { teamAProbability: '61.00', teamBProbability: '39.00' },
    });
    expect((await read(match, buyer)).body.data.available).toBe(true);
  });

  it('stops showing it when withdrawn', async () => {
    await api().post(`/api/admin/matches/${match.id}/analysis/withdraw`).set(auth(adminToken)).send({});
    expect((await read(match, buyer)).body.data.available).toBe(false);
  });
});
