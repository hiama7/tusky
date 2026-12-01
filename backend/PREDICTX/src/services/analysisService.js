// =============================================================================
// Written match analyses.
//
//  * Only an admin can have one written (it can cost money), and it stays hidden
//    until an admin approves it: the service's automatic checks cannot catch
//    every wrong statement.
//  * A viewer sees it only under the same access rule as the prediction, and only
//    while the published probabilities are still the ones it was written about.
// =============================================================================
import { prisma } from '../config/database.js';
import { ApiError } from '../utils/apiResponse.js';
import { aiConfigured, aiRequest } from './aiClient.js';
import { predictionForViewer } from './predictionService.js';

const NEWS_DAYS = 14;
const NEWS_MAX = 300;

/** The ML database's match id, for matches that came from it. */
export const mlMatchId = (match) => Number(/^ml:(\d+)$/.exec(match.externalId || '')?.[1]) || null;

const num = (v) => (v === null || v === undefined ? null : Number(v));

export const publishedNumbers = (p) => ({
  team_a: num(p.teamAProbability),
  draw: num(p.drawProbability),
  team_b: num(p.teamBProbability),
  source: p.source === 'MODEL' ? 'model' : 'manual',
});

const sameNumbers = (written, now) =>
  Boolean(written) && ['team_a', 'draw', 'team_b'].every((k) => (written[k] ?? null) === (now[k] ?? null));

async function loadMatch(matchId) {
  const match = await prisma.match.findUnique({
    where: { id: matchId },
    include: { prediction: true, sport: true, teamA: true, teamB: true },
  });
  if (!match) throw ApiError.notFound('Match not found');
  return match;
}

/** Published, real articles of this sport; the AI service picks the ones naming the teams. */
async function recentNews(sportName, now = new Date()) {
  const rows = await prisma.news.findMany({
    where: {
      publicationStatus: 'PUBLISHED',
      isDemo: false,
      category: sportName,
      publishedAt: { lte: now, gte: new Date(now.getTime() - NEWS_DAYS * 86_400_000) },
    },
    orderBy: { publishedAt: 'desc' },
    take: NEWS_MAX,
  });
  return rows.map((n) => ({
    id: n.id,
    title: n.title.slice(0, 300),
    summary: n.description.slice(0, 2000),
    body: n.content.slice(0, 20_000),
    category: n.category,
    publisher: /^Source: (.{1,120})$/m.exec(n.content)?.[1]?.trim() || null,
    url: /^https?:\/\//i.test(n.externalUrl || '') ? n.externalUrl : null,
    published_at: n.publishedAt.toISOString(),
  }));
}

function requireAnalysable(match) {
  const id = mlMatchId(match);
  if (!id) throw ApiError.badRequest('AI analysis is only available for matches imported from the ML service');
  return id;
}

export async function generate(matchId, { force = false } = {}) {
  const match = await loadMatch(matchId);
  const id = requireAnalysable(match);
  if (!match.prediction) throw ApiError.badRequest('Add or sync a prediction for this match first');
  if (match.startsAt <= new Date()) throw ApiError.badRequest('This match has already started');
  return aiRequest(`/ai/analyze/match/${id}${force ? '?force=true' : ''}`, {
    method: 'POST',
    slow: true,
    body: { articles: await recentNews(match.sport.name), published: publishedNumbers(match.prediction) },
  });
}

/** Everything an admin needs to decide whether to approve. */
export async function adminView(matchId) {
  const match = await loadMatch(matchId);
  const id = mlMatchId(match);
  if (!id || !aiConfigured()) {
    return {
      available: false,
      reason: id ? 'AI analysis is not set up on the server' : 'This match did not come from the ML service',
    };
  }
  const { latest, approved } = await aiRequest(`/ai/analyses/match/${id}`);
  const now = match.prediction ? publishedNumbers(match.prediction) : null;
  const current = (stored) =>
    stored
      ? {
          ...stored,
          current: Boolean(now) && sameNumbers(stored.result.published, now),
          preview: stored.result.status === 'ok' ? forReader(stored) : null,
        }
      : null;
  return { available: true, latest: current(latest), approved: current(approved) };
}

export async function approve(matchId, analysisId, adminName) {
  const view = await adminView(matchId);
  if (!view.available) throw ApiError.badRequest(view.reason);
  // only the newest text of this match, written about the numbers on the site now
  if (view.latest?.id !== analysisId) throw ApiError.conflict('A newer analysis exists: reload and review that one');
  if (!view.latest.current)
    throw ApiError.conflict('The probabilities have changed since this was written: write it again');
  return aiRequest(`/ai/analyses/${analysisId}/approve`, { method: 'POST', body: { approved_by: adminName } });
}

export async function withdraw(matchId) {
  const id = requireAnalysable(await loadMatch(matchId));
  return aiRequest(`/ai/analyses/match/${id}/withdraw`, { method: 'POST' });
}

/** The reader's version: the text and its sources, nothing about cost, checks or internals. */
function forReader(stored) {
  const r = stored.result;
  const a = r.analysis;
  return {
    overview: a.overview,
    teamComparison: a.team_comparison,
    teamA: a.home,
    teamB: a.away,
    keyPlayers: a.key_players,
    history: a.historical,
    keyFactors: a.key_factors,
    modelExplanation: a.model_explanation,
    risks: a.risk_factors,
    summary: a.summary,
    probabilities: r.probability_statement,
    modelFactors: r.model_factors || [],
    sources: (r.news_used || []).map((n) => ({
      title: n.title,
      publisher: n.publisher,
      url: n.url,
      publishedAt: n.published_at,
    })),
    notKnown: Object.keys(r.unavailable || {}).map((k) => k.replaceAll('_', ' ')),
    dataAsOf: r.data_as_of,
    writtenAt: r.generated_at,
  };
}

/**
 * → { locked: true, price, available:false } or { locked: false, available, analysis? }.
 * A locked viewer learns nothing, not even whether an analysis exists.
 */
export async function analysisForViewer(matchId, userId) {
  const access = await predictionForViewer(matchId, userId);
  if (access.locked) return { locked: true, available: false };
  const nothing = { locked: false, available: false };
  const match = await loadMatch(matchId);
  const id = mlMatchId(match);
  if (!id || !aiConfigured()) return nothing;
  let approved;
  try {
    ({ approved } = await aiRequest(`/ai/analyses/match/${id}`));
  } catch {
    return nothing; // the page works without it
  }
  if (
    !approved ||
    approved.result.status !== 'ok' ||
    !sameNumbers(approved.result.published, publishedNumbers(match.prediction))
  )
    return nothing;
  return { locked: false, available: true, analysis: forReader(approved) };
}

/** Whether the service is up and what it has used, for the admin. */
export async function serviceStatus() {
  if (!aiConfigured())
    return { configured: false, problem: 'AI_SERVICE_TOKEN is missing or shorter than 32 characters' };
  try {
    const [health, usage] = await Promise.all([aiRequest('/ai/health'), aiRequest('/ai/usage')]);
    return { configured: true, health, usage };
  } catch (err) {
    return { configured: true, problem: err.message };
  }
}
