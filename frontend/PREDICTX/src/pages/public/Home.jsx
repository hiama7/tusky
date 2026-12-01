// Homepage: hero, stats, sport categories, featured matches, how it works,
// pricing, about.
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  Sparkles,
  Activity,
  Target,
  UserPlus,
  Trophy,
  CalendarCheck,
  Unlock,
  Lock,
  ShieldCheck,
  Cpu,
  AlertTriangle,
  RefreshCw,
  Clock,
  Goal,
  HockeyStick,
  Volleyball,
  Gamepad2,
  Feather,
  CircleDot,
} from 'lucide-react';
import { AnimatedNumber, CardSkeleton, EmptyState, Skeleton, TeamCrest } from '../../components/ui';
import MatchCard from '../../components/match/MatchCard';
import StadiumArt from '../../components/graphics/StadiumArt';
import { Reveal, useTilt } from '../../components/ui/effects';
import SportsGrid from '../../components/sections/SportsGrid';
import PricingPlans from '../../components/sections/PricingPlans';
import { useAsync } from '../../hooks/useAsync';
import { getMatchPage } from '../../services/matches';
import { fmtDate, fmtTime, inr } from '../../utils/format';
import { useAuth } from '../../context/AuthContext';

/** Moving strip of the competitions that have matches listed. The list is repeated
 *  so the loop has no seam. */
function Ticker({ names }) {
  if (!names.length) return null;
  const loop = Array.from({ length: Math.ceil(12 / names.length) }, () => names).flat();
  return (
    <div className="marquee mb-12 border-y border-white/5 bg-white/[.02] py-3.5" aria-hidden="true">
      <div className="marquee-track">
        {[...loop, ...loop].map((name, i) => (
          <span
            key={i}
            className="flex items-center gap-3 whitespace-nowrap px-6 font-display text-sm font-semibold uppercase tracking-[.2em] text-white/60"
          >
            <span className="h-2 w-2 rotate-45 bg-brand" />
            {name}
          </span>
        ))}
      </div>
    </div>
  );
}

/** Re-renders every `ms` so time-based labels stay current. */
function useNow(ms = 30_000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
}

const COUNTDOWN_WINDOW_MS = 7 * 86_400_000; // the ring fills over the last 7 days before kick-off

/** "2d 14h", "5h 20m", "12m" — or null once the match has started. */
function timeUntil(ms) {
  if (ms <= 0) return null;
  const m = Math.floor(ms / 60_000);
  const d = Math.floor(m / 1440);
  const h = Math.floor((m % 1440) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m % 60}m`;
  return `${Math.max(1, m)}m`;
}

/**
 * Semicircle gauge under the match card. It fills as kick-off approaches
 * (empty a week out, full at kick-off) and a dot marks the current point.
 * Drawn left → bottom → right, so the part hidden behind the card is unused.
 */
function CountdownRing({ progress }) {
  const t = Math.min(1, Math.max(0, progress));
  const angle = Math.PI * (1 - t);
  const dot = { x: 200 + 170 * Math.cos(angle), y: 200 + 170 * Math.sin(angle) };
  const arc = 'M 30 200 A 170 170 0 0 0 370 200';
  return (
    <svg
      viewBox="0 0 400 400"
      aria-hidden="true"
      className="absolute left-1/2 top-6 hidden aspect-square w-[440px] max-w-full -translate-x-1/2 sm:block"
    >
      <defs>
        <linearGradient id="ring-fill" x1="0" x2="1" y1="0" y2="0">
          <stop offset="0" stopColor="#34D399" stopOpacity=".35" />
          <stop offset="1" stopColor="#34D399" />
        </linearGradient>
      </defs>
      <path d={arc} fill="none" stroke="#FFFFFF" strokeOpacity=".08" strokeWidth="6" strokeLinecap="round" />
      <path
        d={arc}
        fill="none"
        stroke="url(#ring-fill)"
        strokeWidth="6"
        strokeLinecap="round"
        pathLength="100"
        strokeDasharray={`${Math.max(t * 100, 0.5)} 100`}
        className="transition-[stroke-dasharray] duration-1000"
      />
      <circle cx={dot.x} cy={dot.y} r="9" fill="#34D399" opacity=".18" className="animate-pulse" />
      <circle cx={dot.x} cy={dot.y} r="5" fill="#34D399" />
    </svg>
  );
}

/** Icon per sport for the hero orbit (lucide has no exact icon for every sport). */
const SPORT_ICONS = {
  football: Goal,
  hockey: HockeyStick,
  volleyball: Volleyball,
  esports: Gamepad2,
  badminton: Feather,
  cricket: Target,
  tennis: CircleDot,
  basketball: CircleDot,
};
const COMPETITION_CODES = {
  Bundesliga: 'BL',
  'Premier League': 'PL',
  'La Liga': 'LL',
  'Ligue 1': 'L1',
  'Serie A': 'SA',
};

/** Short badge text for a competition: known codes, else word initials. */
function competitionCode(name) {
  if (COMPETITION_CODES[name]) return COMPETITION_CODES[name];
  const words = name.split(/\s+/).filter(Boolean);
  return (words.length > 1 ? words.map((w) => w[0]).join('') : name.slice(0, 2)).slice(0, 3).toUpperCase();
}

/**
 * Builds the orbit from the matches listed right now: one icon per sport with
 * fixtures, then one badge per competition with fixtures (at most 8 in total).
 */
function orbitItems(matches) {
  const sports = new Map();
  const comps = new Map();
  for (const m of matches) {
    if (!sports.has(m.sport))
      sports.set(m.sport, {
        key: `s-${m.sport}`,
        kind: 'sport',
        sport: m.sport,
        label: m.sportName,
        color: m.sportColor,
      });
    if (!comps.has(m.tournament))
      comps.set(m.tournament, {
        key: `c-${m.tournament}`,
        kind: 'competition',
        label: m.tournament,
        code: competitionCode(m.tournament),
        color: m.sportColor,
      });
  }
  return [...sports.values(), ...comps.values()].slice(0, 8);
}

const ORBIT_SECONDS = 60; // one full lap

/** Position on the oval (percent of the orbit box) for a given angle. */
const ovalPoint = (a) => ({ left: `${50 + 50 * Math.cos(a)}%`, top: `${50 + 50 * Math.sin(a)}%` });

/**
 * Sport icons and competition badges travelling slowly around an oval that hugs
 * the outside of the match card, so they stay visible (a circle would hide most
 * of them behind the card). Moved with requestAnimationFrame; with reduced
 * motion they stay still. Desktop only.
 */
function SportOrbit({ items }) {
  const refs = useRef([]);
  useEffect(() => {
    const place = (offset) =>
      items.forEach((_, i) => {
        const el = refs.current[i];
        if (el) Object.assign(el.style, ovalPoint((i / items.length) * 2 * Math.PI - Math.PI / 2 + offset));
      });
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      place(0);
      return undefined;
    }
    let raf;
    const start = performance.now();
    const tick = (now) => {
      place(((now - start) / 1000 / ORBIT_SECONDS) * 2 * Math.PI);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [items]);

  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-2 hidden h-[280px] sm:block">
      {items.map((item, i) => {
        const Icon = SPORT_ICONS[item.sport] || Trophy;
        return (
          <div
            key={item.key}
            ref={(el) => {
              refs.current[i] = el;
            }}
            title={item.label}
            className="absolute flex h-9 w-9 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border bg-ink-2/95 shadow-lg"
            style={{
              ...ovalPoint((i / items.length) * 2 * Math.PI - Math.PI / 2),
              borderColor: `${item.color}66`,
              boxShadow: `0 0 14px -4px ${item.color}`,
            }}
          >
            {item.kind === 'sport' ? (
              <Icon className="h-4 w-4" style={{ color: item.color }} />
            ) : (
              <span className="font-display text-[10px] font-bold tracking-wide text-white/85">{item.code}</span>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** Small linked stat tile. Solid background so the ring line doesn't show through. */
function StatTile({ to, icon: Icon, iconClass, label, value, hint, className = '' }) {
  return (
    <Link
      to={to}
      className={`group block rounded-2xl border border-white/10 bg-ink-2/95 p-4 shadow-2xl backdrop-blur transition-all duration-200 hover:-translate-y-1 hover:border-brand/40 sm:absolute sm:w-40 ${className}`}
    >
      <p className="flex items-center justify-between gap-2 text-xs text-muted">
        <span className="flex items-center gap-2">
          <Icon className={`h-4 w-4 ${iconClass}`} /> {label}
        </span>
        <ArrowRight className="h-3.5 w-3.5 opacity-0 transition-all group-hover:translate-x-0.5 group-hover:opacity-100" />
      </p>
      <p className="mt-1 font-display text-2xl font-bold">{value}</p>
      <p className="text-[10px] text-muted">{hint}</p>
    </Link>
  );
}

/** The hero's floating cards: the next real fixture, a kick-off countdown and live
 *  counts. No probabilities here — those are only sent to viewers entitled to them.
 *  While loading it shows a placeholder; if the API can't be reached it says so
 *  (with a retry) instead of leaving the space empty. On phones everything stacks. */
function NextMatch({ match, total, competitions, orbit = [], tilt, loading, error, onRetry, retrying }) {
  const { user } = useAuth();
  const now = useNow();
  const cardPos = 'relative sm:absolute sm:inset-x-6 sm:top-8';
  const msLeft = match ? new Date(match.date).getTime() - now : 0;
  const started = match && (match.status === 'LIVE' || msLeft <= 0);
  const left = match && !started ? timeUntil(msLeft) : null;

  return (
    <div ref={tilt} className="relative mx-auto w-full max-w-lg sm:h-[470px]">
      <div className="tilt relative sm:absolute sm:inset-0">
        {match && <CountdownRing progress={started ? 1 : 1 - msLeft / COUNTDOWN_WINDOW_MS} />}
        {match && orbit.length > 0 && <SportOrbit items={orbit} />}

        {loading && !match && (
          <div className={`glass p-6 shadow-2xl ${cardPos}`} aria-busy="true" aria-label="Loading the next match">
            <Skeleton className="h-5 w-28 rounded-full" />
            <div className="mt-5 flex items-center justify-between">
              <Skeleton className="h-16 w-16 rounded-2xl" />
              <Skeleton className="h-4 w-6" />
              <Skeleton className="h-16 w-16 rounded-2xl" />
            </div>
            <Skeleton className="mt-5 h-4 w-full" />
          </div>
        )}
        {!loading && error && !match && (
          <div className={`glass p-6 shadow-2xl ${cardPos}`} role="alert">
            <span className="badge-orange">
              <AlertTriangle className="h-3 w-3" /> Matches unavailable
            </span>
            <p className="mt-4 font-semibold">We couldn’t load upcoming matches.</p>
            <p className="mt-1 text-sm text-muted">
              {error.status === 0 || error.status >= 500
                ? 'The match service can’t be reached right now.'
                : error.message || 'Something went wrong on our side.'}{' '}
              Please try again in a moment.
            </p>
            <button type="button" onClick={onRetry} disabled={retrying} className="btn-ghost btn-sm mt-5">
              {retrying ? <span className="spinner" /> : <RefreshCw className="h-3.5 w-3.5" />} Try again
            </button>
          </div>
        )}
        {!loading && !error && !match && (
          <div className={`glass p-6 shadow-2xl ${cardPos}`}>
            <span className="badge-muted">Next match</span>
            <p className="mt-4 font-semibold">No upcoming matches listed yet.</p>
            <p className="mt-1 text-sm text-muted">New fixtures are added regularly — check back soon.</p>
          </div>
        )}
        {match && (
          <Link to={`/user/match/${match.id}`} className={`glass ring-gradient block p-6 shadow-2xl ${cardPos}`}>
            <div className="flex items-center justify-between gap-3">
              <span className="badge-green">Next match</span>
              <span className="truncate text-xs text-muted">{match.tournament}</span>
            </div>
            <div className="mt-5 grid grid-cols-[1fr_auto_1fr] items-center gap-3 text-center">
              {[match.teamA, null, match.teamB].map((team) =>
                team ? (
                  <div key={team.name} className="flex min-w-0 flex-col items-center gap-2">
                    <TeamCrest team={team} />
                    <span className="w-full truncate text-sm font-semibold">{team.name}</span>
                  </div>
                ) : (
                  <span key="vs" className="text-xs text-muted">
                    vs
                  </span>
                ),
              )}
            </div>
            {!match.unlocked && (
              <div className="mt-5" aria-hidden="true">
                <div className="flex items-center justify-between text-[11px] text-muted">
                  <span>Win probabilities</span>
                  <span className="flex items-center gap-1">
                    <Lock className="h-3 w-3" /> Locked
                  </span>
                </div>
                <div className="locked-bar mt-2 h-2 rounded-full" />
              </div>
            )}
            <p className="mt-5 flex items-center justify-between border-t border-white/10 pt-4 text-xs text-muted">
              <span>
                {fmtDate(match.date, { day: 'numeric', month: 'short' })} · {fmtTime(match.date)}
              </span>
              <span className="flex items-center gap-1.5 font-semibold text-brand">
                {match.unlocked ? (
                  'View prediction'
                ) : (
                  <>
                    <Lock className="h-3.5 w-3.5" /> {inr(match.price)}
                  </>
                )}
              </span>
            </p>
          </Link>
        )}

        {match && (
          <p
            className="relative mt-3 flex justify-center sm:absolute sm:inset-x-0 sm:bottom-0 sm:mt-0"
            aria-live="polite"
          >
            <span className="flex items-center gap-2 rounded-full border border-brand/30 bg-ink-2/95 px-4 py-1.5 text-xs font-semibold text-white shadow-lg">
              {started ? (
                <>
                  <span className="h-2 w-2 animate-pulse rounded-full bg-red" /> Live now
                </>
              ) : (
                <>
                  <Clock className="h-3.5 w-3.5 text-brand" /> Kick-off in {left}
                </>
              )}
            </span>
          </p>
        )}

        {total > 0 && (
          <div className="mt-3 hidden grid-cols-2 gap-3 sm:contents">
            <StatTile
              to={user ? '/user/matches' : '/sports'}
              icon={CalendarCheck}
              iconClass="text-green"
              label="Upcoming"
              value={total}
              hint="matches listed now"
              className="sm:bottom-14 sm:left-0"
            />
            <StatTile
              to="/sports"
              icon={Trophy}
              iconClass="text-accent"
              label="Competitions"
              value={competitions}
              hint="with upcoming matches"
              className="sm:bottom-14 sm:right-0"
            />
          </div>
        )}
      </div>
    </div>
  );
}

function Hero({ next, total, competitions, orbit, ...status }) {
  const tilt = useTilt();
  return (
    <section className="relative isolate overflow-hidden pt-24 pb-10 md:pt-40 md:pb-20">
      {/* animated background */}
      <StadiumArt className="absolute inset-x-0 -bottom-10 -z-10 h-48 w-full opacity-40" />

      <div className="mx-auto grid max-w-7xl items-center gap-8 px-4 md:px-6 lg:grid-cols-2 lg:gap-14">
        <div className="page-enter">
          <span className="badge-glow ring-gradient !px-3 !py-1">
            <Sparkles className="h-3 w-3" /> Sports analytics from past results
          </span>
          <h1 className="mt-5 text-[2.5rem] font-bold leading-[1.05] sm:text-5xl lg:text-6xl">
            <span className="text-gradient">Predict Smarter.</span>
            <br />
            Analyze Better.
            <br />
            Stay Ahead.
          </h1>
          <p className="mt-6 max-w-xl text-base text-muted md:text-lg">
            Win probabilities from a model trained on past results, with recent form and head-to-head records for each
            match.
          </p>
          <div className="mt-7 grid gap-3 sm:flex sm:flex-wrap">
            <Link to="/user/predictions" className="btn-primary btn-lg group">
              Explore Predictions <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-1" />
            </Link>
            <Link to="/user/free-trial" className="btn-ghost btn-lg">
              Start Free Trial
            </Link>
          </div>
          <div className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-muted">
            <span className="flex items-center gap-1.5">
              <ShieldCheck className="h-4 w-4 text-green" /> First prediction free
            </span>
            <span className="flex items-center gap-1.5">
              <Cpu className="h-4 w-4 text-glow" /> Model-driven insights
            </span>
          </div>
        </div>

        <NextMatch match={next} total={total} competitions={competitions} orbit={orbit} tilt={tilt} {...status} />
      </div>
    </section>
  );
}

const STEPS = [
  { icon: UserPlus, title: 'Register', text: 'Create your free account in under a minute.' },
  { icon: Trophy, title: 'Choose your sport', text: 'Choose one with upcoming fixtures.' },
  { icon: CalendarCheck, title: 'Select an upcoming match', text: 'Browse fixtures with dates and prices.' },
  { icon: Unlock, title: 'Unlock its prediction', text: 'See win probabilities and the numbers behind them.' },
];

function Section({ id, eyebrow, title, sub, children, action }) {
  return (
    <section id={id} className="mx-auto max-w-7xl scroll-mt-24 px-4 py-10 md:px-6 md:py-20">
      <Reveal className="mb-6 flex flex-col gap-4 md:mb-10 md:flex-row md:items-end md:justify-between">
        <div>
          <p className="eyebrow">{eyebrow}</p>
          <h2 className="section-title mt-2">{title}</h2>
          {sub && <p className="section-sub">{sub}</p>}
        </div>
        {action}
      </Reveal>
      <Reveal delay={120}>{children}</Reveal>
    </section>
  );
}

export default function Home({ scrollTo }) {
  const { user } = useAuth();
  const {
    data: page,
    loading,
    error,
    reload,
  } = useAsync(() => getMatchPage({ upcoming: true, limit: 100 }), [user?.id]);
  const [retrying, setRetrying] = useState(false);
  // useAsync's reload is silent, so show progress on the button until the new result (or error) arrives.
  useEffect(() => {
    setRetrying(false);
  }, [page, error]);
  const retry = () => {
    setRetrying(true);
    reload();
  };
  const matches = page?.items || [];
  const total = page?.pagination?.total ?? matches.length;
  const picked = matches.filter((m) => m.featured);
  const shown = (picked.length ? picked : matches).slice(0, 6);
  const carousel = !loading && !error && shown.length > 0;
  const competitions = new Set(matches.map((m) => m.tournament)).size;
  const stats = matches.length
    ? [
        { value: total, label: 'Upcoming matches', icon: CalendarCheck },
        { value: competitions, label: 'Competitions covered', icon: Trophy },
        { value: new Set(matches.map((m) => m.sportName)).size, label: 'Sports with fixtures', icon: Activity },
        {
          value: Math.min(...matches.map((m) => Number(m.price))),
          prefix: '₹',
          label: 'Predictions from',
          icon: Target,
        },
      ]
    : [];

  useEffect(() => {
    if (scrollTo) setTimeout(() => document.getElementById(scrollTo)?.scrollIntoView({ behavior: 'smooth' }), 150);
  }, [scrollTo]);

  return (
    <>
      <Hero
        next={matches[0]}
        total={total}
        competitions={competitions}
        orbit={orbitItems(matches)}
        loading={loading}
        error={error}
        onRetry={retry}
        retrying={retrying}
      />
      <Ticker names={[...new Set(matches.map((m) => m.tournament))]} />

      {/* Statistics, counted from the matches listed right now */}
      {stats.length > 0 && (
        <section className="mx-auto max-w-7xl px-4 md:px-6">
          <div className="glass ring-gradient grid grid-cols-2 gap-6 p-6 md:grid-cols-4 md:p-8">
            {stats.map(({ value, prefix, label, icon: Icon }) => (
              <div key={label} className="text-center">
                <Icon className="mx-auto h-5 w-5 text-glow" />
                <p className="mt-2 font-display text-3xl font-bold md:text-4xl">
                  <AnimatedNumber value={value} prefix={prefix} />
                </p>
                <p className="mt-1 text-sm text-muted">{label}</p>
              </div>
            ))}
          </div>
        </section>
      )}

      <Section
        eyebrow="Sports"
        title="Pick your arena"
        sub="Pick a sport to see its upcoming fixtures and unlock the matches you care about."
        action={
          <Link to="/sports" className="btn-ghost">
            All sports <ArrowRight className="h-4 w-4" />
          </Link>
        }
      >
        <SportsGrid />
      </Section>

      <Section
        eyebrow="Fixtures"
        title="Upcoming matches"
        sub="Every prediction is locked until you unlock it — individually, with a subscription, or with your free trial."
        action={
          <Link to="/user/matches" className="btn-ghost">
            View all matches <ArrowRight className="h-4 w-4" />
          </Link>
        }
      >
        <div className={carousel ? 'carousel' : 'grid gap-5 sm:grid-cols-2 lg:grid-cols-3'}>
          {loading ? (
            <CardSkeleton count={6} className="h-72" />
          ) : error ? (
            <div className="sm:col-span-2 lg:col-span-3">
              <EmptyState title="Couldn’t load matches" text={error.message} />
            </div>
          ) : shown.length ? (
            shown.map((m) => (
              <div key={m.id} className="carousel-item">
                <MatchCard match={m} />
              </div>
            ))
          ) : (
            <div className="sm:col-span-2 lg:col-span-3">
              <EmptyState
                title="No upcoming matches right now"
                text="Check back soon — new fixtures are added regularly."
              />
            </div>
          )}
        </div>
      </Section>

      <Section eyebrow="How it works" title="From sign-up to insight in four steps">
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {STEPS.map(({ icon: Icon, title, text }, i) => (
            <div key={title} className="card card-lift relative overflow-hidden">
              <span className="absolute -right-2 -top-4 font-display text-8xl font-bold text-accent/[.12]">
                {i + 1}
              </span>
              <div className="stat-icon bg-gradient-to-br from-brand/25 to-accent/25 text-white">
                <Icon className="h-5 w-5" />
              </div>
              <p className="mt-4 text-xs font-semibold uppercase tracking-wider text-brand">Step {i + 1}</p>
              <h3 className="mt-1 font-semibold">{title}</h3>
              <p className="mt-1 text-sm text-muted">{text}</p>
            </div>
          ))}
        </div>
      </Section>

      <Section
        id="pricing"
        eyebrow="Pricing"
        title="Simple, flexible pricing"
        sub="Unlock a single match or go unlimited with a subscription."
      >
        <PricingPlans />
      </Section>

      <Section id="about" eyebrow="About TUSKY" title="Analytics first, hype never">
        <div className="grid gap-6 lg:grid-cols-3">
          <p className="text-muted lg:col-span-2">
            TUSKY turns past match results into win probabilities, shown with recent form, head-to-head records and the
            ratings behind them. The model does not know about injuries or line-ups. Predictions are for entertainment
            and analysis only and never guarantee outcomes.
          </p>
          <div className="card">
            <p className="font-semibold">Ready to start?</p>
            <p className="mt-1 text-sm text-muted">Your first prediction is on us.</p>
            <Link to={user ? '/user/free-trial' : '/register'} className="btn-primary mt-4 w-full">
              Get Started
            </Link>
          </div>
        </div>
      </Section>
    </>
  );
}
