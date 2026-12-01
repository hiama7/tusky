// AI match analysis: reading for entitled viewers, writing and approving for admins.
import * as analysis from '../services/analysisService.js';
import { adminLog } from '../services/notificationService.js';
import { ok } from '../utils/apiResponse.js';

/** GET /api/matches/:id/analysis */
export async function forViewer(req, res) {
  res.set('Cache-Control', 'private, no-store');
  ok(res, await analysis.analysisForViewer(req.valid.params.id, req.user?.id));
}

/** GET /api/admin/matches/:id/analysis */
export async function adminView(req, res) {
  ok(res, await analysis.adminView(req.valid.params.id));
}

/** POST /api/admin/matches/:id/analysis */
export async function generate(req, res) {
  const { id } = req.valid.params;
  const result = await analysis.generate(id, req.valid.body);
  await adminLog(
    req,
    'AI_ANALYSIS_GENERATED',
    `AI analysis for match #${id}: ${result.result.status}${result.cached ? ' (unchanged, reused)' : ''}`,
    { entityType: 'match', entityId: id },
  );
  ok(res, result);
}

/** POST /api/admin/matches/:id/analysis/approve */
export async function approve(req, res) {
  const { id } = req.valid.params;
  const { analysisId } = req.valid.body;
  const result = await analysis.approve(id, analysisId, `admin #${req.admin.id}`);
  await adminLog(req, 'AI_ANALYSIS_APPROVED', `Approved AI analysis #${analysisId} for match #${id}`, {
    entityType: 'match',
    entityId: id,
  });
  ok(res, result, 'Analysis is now shown to buyers');
}

/** POST /api/admin/matches/:id/analysis/withdraw */
export async function withdraw(req, res) {
  const { id } = req.valid.params;
  const result = await analysis.withdraw(id);
  await adminLog(req, 'AI_ANALYSIS_WITHDRAWN', `Withdrew the AI analysis for match #${id}`, {
    entityType: 'match',
    entityId: id,
  });
  ok(res, result, 'Analysis is no longer shown');
}

/** GET /api/admin/ai */
export async function status(_req, res) {
  ok(res, await analysis.serviceStatus());
}
