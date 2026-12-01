// Admin: have an analysis written, read it, and decide whether buyers may see it.
import { useState } from 'react';
import { Skeleton } from '../ui';
import AiAnalysisText from '../match/AiAnalysisText';
import { useToast } from '../../context/ToastContext';
import { useAsync } from '../../hooks/useAsync';
import { approveAnalysis, generateAnalysis, getAdminAnalysis, withdrawAnalysis } from '../../services/admin';
import { fmtDateTime } from '../../utils/format';

const STATUS = {
  rejected: 'The text failed the automatic checks, so none was kept.',
  dry_run: 'Dry run: no model was called, so there is nothing to approve.',
};

export default function AnalysisReview({ match }) {
  const toast = useToast();
  const [busy, setBusy] = useState('');
  const { data, loading, error, reload } = useAsync(() => getAdminAnalysis(match.id), [match.id], { live: false });

  async function act(name, fn) {
    setBusy(name);
    try {
      await fn();
    } catch (e) {
      toast.error(e.message);
    } finally {
      setBusy('');
      reload();
    }
  }

  const write = (force) =>
    act('write', async () => {
      const s = await generateAnalysis(match.id, force);
      if (s.result.status === 'insufficient_data')
        toast.error('Too little is stored about this match to write an analysis.');
      else
        toast.success(
          s.cached
            ? 'Nothing has changed since the last one, so it was kept.'
            : 'Analysis written. Read it before approving.',
        );
    });

  if (loading) return <Skeleton className="h-40" />;
  if (error) return <p className="text-sm text-red">{error.message}</p>;
  if (!data.available) return <p className="text-sm text-muted">{data.reason}.</p>;

  const { latest, approved } = data;
  const live = approved && approved.id === latest?.id;
  const canApprove = latest?.result.status === 'ok' && latest.current && !live;

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">
        {!approved
          ? 'Buyers see no AI analysis for this match.'
          : approved.current
            ? 'Buyers see an approved analysis.'
            : 'The probabilities changed after approval, so buyers see nothing. Write it again.'}
      </p>
      <div className="flex flex-wrap gap-2">
        <button className="btn-primary btn-sm" disabled={!!busy} onClick={() => write(false)}>
          {busy === 'write' ? (
            <>
              <span className="spinner" /> Writing…
            </>
          ) : latest ? (
            'Update'
          ) : (
            'Write analysis'
          )}
        </button>
        {latest && (
          <button className="btn-ghost btn-sm" disabled={!!busy} onClick={() => write(true)}>
            Write again anyway
          </button>
        )}
        {canApprove && (
          <button
            className="btn-success btn-sm"
            disabled={!!busy}
            onClick={() =>
              act('approve', async () => {
                await approveAnalysis(match.id, latest.id);
                toast.success('Buyers can now see it.');
              })
            }
          >
            Approve for buyers
          </button>
        )}
        {approved && (
          <button
            className="btn-ghost btn-sm text-red"
            disabled={!!busy}
            onClick={() =>
              act('withdraw', async () => {
                await withdrawAnalysis(match.id);
                toast.success('Hidden from buyers.');
              })
            }
          >
            Withdraw
          </button>
        )}
      </div>
      <p className="text-xs text-muted">
        Each new text may cost money. Read it in full before approving: the checks cannot catch every wrong statement.
      </p>

      {latest && (
        <div className="space-y-3 border-t border-white/5 pt-4">
          <p className="text-xs text-muted">
            Newest text: {fmtDateTime(latest.result.generated_at)}
            {latest.result.usage?.model ? ` · ${latest.result.usage.model}` : ''}
            {live ? ' · approved' : ''}
            {latest.current ? '' : ' · written about different probabilities'}
          </p>
          {STATUS[latest.result.status] && <p className="text-sm text-orange">{STATUS[latest.result.status]}</p>}
          {latest.result.problems?.length > 0 && (
            <ul className="list-disc pl-5 text-xs text-muted">
              {latest.result.problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          )}
          {latest.preview && (
            <AiAnalysisText analysis={latest.preview} teamA={match.teamA.name} teamB={match.teamB.name} />
          )}
        </div>
      )}
    </div>
  );
}
