import {
  Activity,
  BellRing,
  BrainCircuit,
  Lock,
  MessageSquareText,
  Server,
  ShieldCheck,
  type LucideIcon,
} from 'lucide-react';
import { AuthActions, PublicLayout } from '@/components/public-layout';

// Public home page. Signed-in visitors see "Open dashboard" instead of the sign-in buttons.

const FEATURES: { icon: LucideIcon; title: string; text: string }[] = [
  {
    icon: Server,
    title: 'Distributed agents',
    text: 'A Python agent on each server sends metrics, heartbeats and security events from its auth logs to one central platform.',
  },
  {
    icon: ShieldCheck,
    title: 'SIEM-style rule engine',
    text: 'Rules for metric thresholds, brute-force logins, credential stuffing, missing heartbeats and unauthorized root access.',
  },
  {
    icon: BrainCircuit,
    title: 'LSTM anomaly detection',
    text: 'A PyTorch LSTM autoencoder learns each server’s normal behaviour and flags readings it cannot reconstruct.',
  },
  {
    icon: BellRing,
    title: 'Alerts and incidents',
    text: 'Related alerts are grouped into incidents. An incident closes itself once its condition has been clear for 10 minutes.',
  },
  {
    icon: MessageSquareText,
    title: 'AI incident assistant',
    text: 'Ask questions in plain English. Answers come from your own incident history through retrieval-augmented generation.',
  },
  {
    icon: Lock,
    title: 'Secure and multi-tenant',
    text: 'JWT sign-in, role-based access and strict separation of each organization’s servers, rules and incidents.',
  },
];

const STEPS = [
  { title: 'Connect', text: 'Add a server and run the agent with its API key.' },
  { title: 'Detect', text: 'Rules and the LSTM model check the new data on every evaluation cycle.' },
  { title: 'Respond', text: 'Follow incidents on the dashboard and ask the assistant what happened.' },
];

const STACK = ['Next.js', 'NestJS', 'FastAPI', 'PostgreSQL', 'Prisma', 'PyTorch', 'pgvector', 'Groq LLM'];

/** A stylised picture of the dashboard for the hero (illustration only, no real data). */
function DashboardPreview() {
  const bars = ['w-3/4', 'w-1/2', 'w-2/3'];
  return (
    <div className="relative">
      <div className="absolute -inset-4 rounded-3xl bg-gradient-to-br from-indigo-500/20 to-cyan-400/20 blur-2xl" aria-hidden />
      <div className="relative overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl" aria-hidden>
        <div className="flex items-center gap-1.5 border-b border-slate-100 bg-slate-50 px-4 py-3">
          <span className="size-2.5 rounded-full bg-red-300" />
          <span className="size-2.5 rounded-full bg-amber-300" />
          <span className="size-2.5 rounded-full bg-emerald-300" />
        </div>
        <div className="space-y-4 p-5">
          <div className="grid grid-cols-4 gap-3">
            {['bg-emerald-50', 'bg-red-50', 'bg-indigo-50', 'bg-orange-50'].map((bg) => (
              <div key={bg} className="rounded-lg border border-slate-100 p-3">
                <div className={`mb-2 size-6 rounded-md ${bg}`} />
                <div className="h-2 w-10 rounded bg-slate-200" />
              </div>
            ))}
          </div>
          <div className="rounded-lg border border-slate-100 p-3">
            <svg viewBox="0 0 300 80" className="h-20 w-full">
              <polyline
                fill="none"
                stroke="#6366f1"
                strokeWidth="2.5"
                points="0,60 25,55 50,58 75,50 100,52 125,45 150,48 175,20 200,25 225,46 250,44 275,47 300,42"
              />
              <polyline
                fill="none"
                stroke="#06b6d4"
                strokeWidth="2.5"
                points="0,70 25,68 50,66 75,67 100,62 125,64 150,63 175,60 200,61 225,62 250,58 275,60 300,59"
              />
              <circle cx="175" cy="20" r="5" fill="#ef4444" />
            </svg>
          </div>
          <div className="space-y-2">
            {bars.map((w, i) => (
              <div key={w} className="flex items-center gap-3 rounded-lg border border-slate-100 px-3 py-2">
                <span className={`h-4 w-14 rounded-full ${i === 0 ? 'bg-red-500' : i === 1 ? 'bg-orange-100' : 'bg-amber-100'}`} />
                <span className={`h-2 rounded bg-slate-200 ${w}`} />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export default function Home() {
  return (
    <PublicLayout>
      {/* Hero */}
      <section className="relative overflow-hidden bg-gradient-to-b from-slate-50 to-white">
        <div className="mx-auto grid max-w-6xl items-center gap-12 px-6 py-20 lg:grid-cols-2 lg:py-28">
          <div>
            <span className="inline-flex items-center gap-2 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-medium text-indigo-700">
              <Activity className="size-3.5" aria-hidden />
              AI-augmented operational intelligence
            </span>
            <h1 className="mt-5 text-4xl font-semibold leading-tight tracking-tight text-slate-900 sm:text-5xl">
              Monitor every server.{' '}
              <span className="bg-gradient-to-r from-indigo-600 to-cyan-500 bg-clip-text text-transparent">
                Catch incidents early.
              </span>
            </h1>
            <p className="mt-5 max-w-xl text-lg leading-relaxed text-slate-600">
              InfraSentinel collects metrics and security events from all your servers, detects problems with
              SIEM-style rules and an LSTM model, and explains incidents with an AI assistant. Built for small and
              medium software houses and IT teams.
            </p>
            <div className="mt-8">
              <AuthActions size="lg" />
            </div>
          </div>
          <DashboardPreview />
        </div>
      </section>

      {/* Features */}
      <section className="mx-auto max-w-6xl px-6 py-20">
        <div className="max-w-2xl">
          <h2 className="text-3xl font-semibold tracking-tight text-slate-900">One place for monitoring and security</h2>
          <p className="mt-3 text-slate-600">
            Data is collected on each server and analysed centrally, so a small team can watch many machines at once.
          </p>
        </div>
        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map(({ icon: Icon, title, text }) => (
            <div
              key={title}
              className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md"
            >
              <span className="flex size-10 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-cyan-400 text-white shadow-sm">
                <Icon className="size-5" aria-hidden />
              </span>
              <h3 className="mt-4 font-semibold text-slate-900">{title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-slate-600">{text}</p>
            </div>
          ))}
        </div>
      </section>

      {/* How it works */}
      <section className="bg-slate-900">
        <div className="mx-auto max-w-6xl px-6 py-20">
          <h2 className="text-3xl font-semibold tracking-tight text-white">How it works</h2>
          <ol className="mt-10 grid gap-6 md:grid-cols-3">
            {STEPS.map((s, i) => (
              <li key={s.title} className="rounded-xl border border-white/10 bg-white/5 p-6">
                <span className="flex size-9 items-center justify-center rounded-full bg-cyan-400/15 text-sm font-semibold text-cyan-300">
                  {i + 1}
                </span>
                <h3 className="mt-4 font-semibold text-white">{s.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-slate-400">{s.text}</p>
              </li>
            ))}
          </ol>
          <div className="mt-14">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500">Built with</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {STACK.map((t) => (
                <span key={t} className="rounded-full border border-white/10 px-3 py-1 text-sm text-slate-300">
                  {t}
                </span>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Call to action */}
      <section className="mx-auto max-w-6xl px-6 py-20">
        <div className="flex flex-col items-start justify-between gap-6 rounded-2xl bg-gradient-to-r from-indigo-600 to-cyan-500 p-10 text-white shadow-lg md:flex-row md:items-center">
          <div>
            <h2 className="text-2xl font-semibold tracking-tight">See your infrastructure in one view</h2>
            <p className="mt-2 text-indigo-50">Create an organization, add a server and watch the first metrics arrive.</p>
          </div>
          <AuthActions />
        </div>
      </section>
    </PublicLayout>
  );
}
