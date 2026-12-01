// Shown to entitled viewers only; the server decides and sends nothing otherwise.
import { Bot } from 'lucide-react';
import { useAsync } from '../../hooks/useAsync';
import { getMatchAnalysis } from '../../services/matches';
import { fmtDate, fmtTime } from '../../utils/format';
import AiAnalysisText from './AiAnalysisText';

export default function AiAnalysis({ match }) {
  const { data } = useAsync(() => getMatchAnalysis(match.id), [match.id], { live: false });
  if (!data?.available) return null; // none approved, or the numbers have changed since
  return (
    <section className="card">
      <h3 className="mb-1 flex items-center gap-2 font-semibold">
        <Bot className="h-4 w-4 text-brand" /> AI match analysis
      </h3>
      <p className="mb-4 text-[11px] text-muted">
        Written {fmtDate(data.analysis.writtenAt)}, {fmtTime(data.analysis.writtenAt)}
      </p>
      <AiAnalysisText analysis={data.analysis} teamA={match.teamA.name} teamB={match.teamB.name} />
    </section>
  );
}
