// Calls to the internal AI service (ai-service). The shared token never leaves the server.
import { env } from '../config/env.js';
import { ApiError } from '../utils/apiResponse.js';

// a model may take a while to write; reading stored text should not
const SLOW_MS = 180_000;
const QUICK_MS = 8_000;

let send = (url, options) => fetch(url, options);
/** Tests put their own stand-in here. */
export const setAiTransport = (fn) => {
  send = fn || ((url, options) => fetch(url, options));
};

export const aiConfigured = () => env.AI_SERVICE_TOKEN.length >= 32;

export async function aiRequest(path, { method = 'GET', body, slow = false } = {}) {
  if (!aiConfigured()) throw ApiError.unavailable('AI analysis is not set up: AI_SERVICE_TOKEN is missing');
  let res;
  try {
    res = await send(`${env.AI_SERVICE_URL.replace(/\/$/, '')}${path}`, {
      method,
      headers: { 'X-Internal-Token': env.AI_SERVICE_TOKEN, ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(slow ? SLOW_MS : QUICK_MS),
    });
  } catch {
    throw ApiError.unavailable('The AI service cannot be reached. Is it running? npm run ai:start');
  }
  const data = await res.json().catch(() => null);
  if (res.ok && data) return data;
  // the service's own messages are written for an admin and hold no secrets
  const detail = typeof data?.detail === 'string' ? data.detail : `The AI service answered ${res.status}`;
  if (res.status === 401)
    throw ApiError.unavailable('The AI service refused the token: AI_SERVICE_TOKEN differs between the two');
  if (res.status === 404) throw ApiError.notFound('The AI service does not know this match');
  if (res.status === 409) throw ApiError.conflict(detail);
  throw new ApiError(res.status === 429 ? 429 : res.status === 503 ? 503 : 502, detail);
}
