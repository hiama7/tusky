// The written analysis, used by the match page and by the admin's review.

function List({ title, items }) {
  if (!items?.length) return null;
  return (
    <div>
      <h4 className="text-xs uppercase tracking-wider text-muted">{title}</h4>
      <ul className="mt-2 list-disc space-y-1.5 pl-5 text-sm">
        {items.map((t, i) => (
          <li key={i}>{t}</li>
        ))}
      </ul>
    </div>
  );
}

function Part({ title, text }) {
  if (!text) return null;
  return (
    <div>
      <h4 className="text-xs uppercase tracking-wider text-muted">{title}</h4>
      <p className="mt-2 text-sm leading-relaxed">{text}</p>
    </div>
  );
}

export default function AiAnalysisText({ analysis: a, teamA, teamB }) {
  return (
    <div className="space-y-5">
      <Part title="Overview" text={a.overview} />
      <Part title="Comparison" text={a.teamComparison} />
      <div className="grid gap-5 md:grid-cols-2">
        {[
          [teamA, a.teamA],
          [teamB, a.teamB],
        ].map(([name, side]) => (
          <div key={name} className="space-y-3 rounded-xl border border-white/5 p-4">
            <p className="font-medium">{name}</p>
            <List title="Strengths" items={side.strengths} />
            <List title="Weaknesses" items={side.weaknesses} />
          </div>
        ))}
      </div>
      <List title="Players" items={a.keyPlayers.map((p) => `${p.name}: ${p.reason}`)} />
      <Part title="History" text={a.history} />
      <List title="Key factors" items={a.keyFactors} />
      <div className="rounded-xl bg-white/[.03] p-4">
        {a.probabilities && <p className="text-sm font-medium">{a.probabilities}</p>}
        {a.modelExplanation && <p className="mt-2 text-sm leading-relaxed text-muted">{a.modelExplanation}</p>}
        {a.modelFactors.some((f) => f.favours) && (
          <ul className="mt-3 space-y-1 text-xs text-muted">
            {a.modelFactors
              .filter((f) => f.favours)
              .map((f) => (
                <li key={f.factor}>
                  <span className="text-white">{f.factor}</span>: {f.strength}, towards {f.favours}
                </li>
              ))}
          </ul>
        )}
      </div>
      <List title="What could change this" items={a.risks} />
      <Part title="In short" text={a.summary} />
      {a.sources.length > 0 && (
        <List
          title="News used"
          items={a.sources.map((s) => (
            <span key={s.title}>
              {s.url ? (
                <a href={s.url} target="_blank" rel="noopener noreferrer" className="text-brand">
                  {s.title}
                </a>
              ) : (
                s.title
              )}
              {s.publisher ? ` (${s.publisher})` : ''}
            </span>
          ))}
        />
      )}
      <p className="text-[11px] text-muted">
        Written by an AI model from stored results{a.sources.length ? ' and news' : ''}, and reviewed before publishing.
        It can still be wrong.
        {a.notKnown.length ? ` Not known: ${a.notKnown.join(', ')}.` : ''}
      </p>
    </div>
  );
}
