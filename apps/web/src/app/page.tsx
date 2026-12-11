import Link from 'next/link';
import {
  Activity,
  ArrowRight,
  BellRing,
  BrainCircuit,
  CheckCircle2,
  ChevronDown,
  Clock,
  FlaskConical,
  Info,
  Layers,
  Lock,
  MessageSquareText,
  Server,
  ShieldCheck,
  Siren,
  TestTubes,
  Timer,
  type LucideIcon,
} from 'lucide-react';
import { AuthActions, PublicLayout } from '@/components/public-layout';
import { HeroBackground, HeroNetwork } from '@/components/landing/hero-visual';
import { ProductPreview } from '@/components/landing/product-preview';
import { Reveal } from '@/components/landing/reveal';
import { ContactCards, SectionHeading, SupervisorCard, TeamCards } from '@/components/landing/team-and-contact';
import { PROJECT } from '@/lib/site-content';

// Public home page: one long page with the product story, an example of the app, our
// evaluation results, the team and contact details. Signed-in visitors see "Open dashboard"
// instead of the sign-in buttons. Dark bands carry "stay-dark", so they look the same in both themes.

const PROBLEMS: { icon: LucideIcon; pain: string; painText: string; answer: string }[] = [
  {
    icon: Layers,
    pain: 'Data scattered across machines',
    painText: 'Metrics and login records sit on each server, so nobody sees the whole picture.',
    answer: 'A lightweight agent on every server streams metrics, heartbeats and SSH events to one dashboard.',
  },
  {
    icon: Activity,
    pain: 'Fixed thresholds miss the unusual',
    painText: 'A CPU limit catches a spike, not a pattern that has never been seen before.',
    answer: 'An LSTM autoencoder learns each server’s normal behaviour and flags what it cannot reconstruct.',
  },
  {
    icon: BellRing,
    pain: 'Alerts pile up and never close',
    painText: 'Repeated alerts and stale incidents bury the ones that matter.',
    answer: 'Alerts from one server are grouped into incidents, which close themselves after 10 minutes clear.',
  },
  {
    icon: Clock,
    pain: 'No time to investigate',
    painText: 'Finding out what happened means digging through logs and dashboards.',
    answer: 'Ask the assistant in plain English; it answers from your own incident history.',
  },
];

const FEATURES: { icon: LucideIcon; title: string; text: string }[] = [
  {
    icon: Server,
    title: 'Multi-server monitoring',
    text: 'A Python agent on each server sends CPU, memory, disk, network and load every 10 seconds, plus heartbeats and SSH login events.',
  },
  {
    icon: ShieldCheck,
    title: 'SIEM-style rule engine',
    text: 'Six rule types: metric thresholds, brute-force event frequency, credential stuffing, missing heartbeats, unusual access and anomaly detection. Checked every 30 seconds.',
  },
  {
    icon: BrainCircuit,
    title: 'LSTM anomaly detection',
    text: 'A PyTorch LSTM autoencoder per server reads the last 20 readings (about 200 s) and alerts when the reconstruction error passes the 95th percentile of its validation error.',
  },
  {
    icon: Siren,
    title: 'Incidents that resolve themselves',
    text: 'Alerts on the same server are grouped into incidents. Once a condition has been clear for 10 minutes, its alerts and incident close on their own.',
  },
  {
    icon: MessageSquareText,
    title: 'AI incident assistant',
    text: 'Retrieval-augmented answers: incidents are embedded with SentenceTransformers, searched in pgvector and summarised by a Groq-hosted LLM.',
  },
  {
    icon: Lock,
    title: 'RBAC and multi-tenancy',
    text: 'JWT sign-in with refresh tokens, six roles from Owner to Viewer, and every request limited to the user’s own organization.',
  },
];

const STEPS: { icon: LucideIcon; title: string; text: string; tech: string }[] = [
  { icon: Server, title: 'Collect', text: 'The agent on each server sends metrics every 10 s and SSH events as they happen.', tech: 'Python agent' },
  { icon: ShieldCheck, title: 'Detect', text: 'The API stores everything in PostgreSQL and runs the rule engine every 30 s.', tech: 'NestJS · Prisma · PostgreSQL' },
  { icon: BrainCircuit, title: 'Score', text: 'The AI service scores each server’s recent readings with its own LSTM model.', tech: 'FastAPI · PyTorch' },
  { icon: Siren, title: 'Respond', text: 'Alerts become incidents on the dashboard, the bell flags new ones and the assistant explains them.', tech: 'Next.js · RAG · Groq' },
];

const STACK = ['Next.js', 'NestJS', 'FastAPI', 'PostgreSQL (Neon)', 'Prisma', 'PyTorch', 'pgvector', 'SentenceTransformers', 'Groq LLM', 'GitHub Actions'];

// Only numbers recorded in docs/PROGRESS.md (development evaluation, December 2026).
const RESULTS: { icon: LucideIcon; value: string; label: string; detail: string }[] = [
  {
    icon: BrainCircuit,
    value: '80.6 %',
    label: 'of faults detected by the LSTM',
    detail: 'Recall on 36 labelled development faults, against 8.3 % for the static rules alone. The cost: 7.04 false alarms per server-day at the live threshold.',
  },
  {
    icon: Timer,
    value: '14–28 s',
    label: 'to detect the live demo faults',
    detail: 'Network fault 14 s, combined fault 26 s and CPU fault 28 s on a test VM.',
  },
  {
    icon: CheckCircle2,
    value: '≈ 10 min',
    label: 'to close a cleared incident',
    detail: 'Alerts and incidents resolved themselves about 10 minutes after their condition cleared, checked on live servers.',
  },
  {
    icon: MessageSquareText,
    value: '6 / 6',
    label: 'assistant questions answered correctly',
    detail: 'Demo questions checked against the database; 2 of 6 were right before the retrieval fix.',
  },
  {
    icon: FlaskConical,
    value: '51',
    label: 'labelled development events',
    detail: '36 injected faults, 12 benign tasks and 3 × 24 h of normal running, on three Ubuntu VMs.',
  },
  {
    icon: TestTubes,
    value: '237',
    label: 'automated tests passing',
    detail: '214 for the AI service and evaluation code, 23 for the API.',
  },
];

export default function Home() {
  return (
    <PublicLayout>
      {/* Hero */}
      <section className="stay-dark relative overflow-hidden">
        <HeroBackground />
        <div className="relative mx-auto grid max-w-6xl items-center gap-14 px-6 pt-20 pb-24 lg:grid-cols-[1.05fr_1fr] lg:pt-24 lg:pb-32">
          <Reveal>
            <span className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/5 px-3 py-1 text-xs font-medium text-cyan-300 backdrop-blur">
              <Activity className="size-3.5" aria-hidden />
              AI-augmented operational intelligence
            </span>
            <h1 className="mt-6 text-4xl leading-[1.1] font-semibold tracking-tight text-white sm:text-5xl lg:text-6xl">
              Monitor every server.
              <br />
              <span className="bg-gradient-to-r from-indigo-300 via-cyan-300 to-emerald-300 bg-clip-text text-transparent">
                Catch incidents early.
              </span>
            </h1>
            <p className="mt-6 max-w-xl text-lg leading-relaxed text-slate-300">
              InfraSentinel brings metrics and security events from all your servers into one place, detects problems
              with SIEM-style rules and an LSTM model, and explains incidents in plain English. Built for small and
              medium software houses and IT teams.
            </p>
            <div className="mt-9">
              <AuthActions size="lg" tone="dark" />
            </div>
            <ul className="mt-10 flex flex-wrap gap-x-6 gap-y-3 text-sm text-slate-400">
              {['Rules + LSTM detection', 'Self-resolving incidents', 'Role-based, multi-tenant'].map((t) => (
                <li key={t} className="flex items-center gap-2">
                  <CheckCircle2 className="size-4 text-emerald-400" aria-hidden />
                  {t}
                </li>
              ))}
            </ul>
          </Reveal>
          <Reveal delay={150}>
            <HeroNetwork />
          </Reveal>
        </div>
        <Link
          href="#problem"
          className="absolute bottom-6 left-1/2 hidden -translate-x-1/2 items-center gap-1 text-xs text-slate-500 transition-colors hover:text-slate-300 md:flex"
        >
          Scroll to explore <ChevronDown className="size-4" aria-hidden />
        </Link>
      </section>

      {/* The problem */}
      <section id="problem" className="bg-white">
        <div className="mx-auto max-w-6xl px-6 py-24">
          <SectionHeading
            eyebrow="The problem"
            title="Small teams, many servers, too many blind spots"
            text="A few engineers often look after dozens of machines. These are the gaps InfraSentinel was built to close."
          />
          <div className="mt-12 grid gap-5 md:grid-cols-2">
            {PROBLEMS.map(({ icon: Icon, pain, painText, answer }, i) => (
              <Reveal key={pain} delay={(i % 2) * 100}>
                <div className="h-full overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                  <div className="flex gap-4 p-6">
                    <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-red-50 text-red-600">
                      <Icon className="size-5" aria-hidden />
                    </span>
                    <div>
                      <h3 className="font-semibold text-slate-900">{pain}</h3>
                      <p className="mt-1 text-sm leading-relaxed text-slate-600">{painText}</p>
                    </div>
                  </div>
                  <div className="flex gap-3 border-t border-slate-100 bg-emerald-50 px-6 py-4">
                    <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-emerald-600" aria-hidden />
                    <p className="text-sm leading-relaxed text-slate-700">{answer}</p>
                  </div>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* Features */}
      <section id="features" className="bg-slate-50">
        <div className="mx-auto max-w-6xl px-6 py-24">
          <SectionHeading
            eyebrow="Features"
            title="Monitoring and security in one platform"
            text="Data is collected on each server and analysed centrally, so a small team can watch many machines at once."
          />
          <div className="mt-12 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map(({ icon: Icon, title, text }, i) => (
              <Reveal key={title} delay={(i % 3) * 90}>
                <div className="group h-full rounded-2xl border border-slate-200 bg-white p-6 shadow-sm transition hover:-translate-y-1 hover:border-indigo-200 hover:shadow-lg">
                  <span className="flex size-11 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-cyan-400 text-white shadow-md transition group-hover:scale-105">
                    <Icon className="size-5" aria-hidden />
                  </span>
                  <h3 className="mt-5 font-semibold text-slate-900">{title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-slate-600">{text}</p>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* How it works */}
      <section id="how-it-works" className="stay-dark relative overflow-hidden bg-slate-950">
        <div className="hero-grid pointer-events-none absolute inset-0 opacity-60" aria-hidden />
        <div className="relative mx-auto max-w-6xl px-6 py-24">
          <SectionHeading
            dark
            eyebrow="How it works"
            title="From a reading on a server to an answer in seconds"
            text="Collection is distributed; detection and intelligence are central."
          />
          <div className="relative mt-14">
            <div
              className="absolute top-7 right-[12%] left-[12%] hidden h-px bg-gradient-to-r from-indigo-500/0 via-cyan-400/60 to-indigo-500/0 md:block"
              aria-hidden
            />
            <ol className="relative grid gap-6 md:grid-cols-4">
              {STEPS.map(({ icon: Icon, title, text, tech }, i) => (
                <Reveal as="li" key={title} delay={i * 120} className="relative">
                  <span className="relative mx-auto flex size-14 items-center justify-center rounded-2xl border border-cyan-300/30 bg-slate-900 text-cyan-300 shadow-[0_0_30px_rgb(34_211_238/0.25)] md:mx-0">
                    <Icon className="size-6" aria-hidden />
                    <span className="absolute -top-2 -right-2 flex size-6 items-center justify-center rounded-full bg-indigo-500 text-xs font-semibold text-white">
                      {i + 1}
                    </span>
                  </span>
                  <h3 className="mt-5 text-center font-semibold text-white md:text-left">{title}</h3>
                  <p className="mt-2 text-center text-sm leading-relaxed text-slate-400 md:text-left">{text}</p>
                  <p className="mt-3 text-center font-mono text-xs text-cyan-300/80 md:text-left">{tech}</p>
                </Reveal>
              ))}
            </ol>
          </div>
          <Reveal className="mt-16">
            <p className="text-xs font-medium tracking-wider text-slate-500 uppercase">Built with</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {STACK.map((t) => (
                <span key={t} className="rounded-full border border-white/10 bg-white/5 px-3 py-1 text-sm text-slate-300">
                  {t}
                </span>
              ))}
            </div>
          </Reveal>
        </div>
      </section>

      {/* Product preview */}
      <section id="preview" className="bg-white">
        <div className="mx-auto max-w-6xl px-6 py-24">
          <SectionHeading
            center
            eyebrow="Product preview"
            title="One view from metrics to answers"
            text="The dashboard, an incident and the assistant, as they look in the app."
          />
          <Reveal className="mx-auto mt-12 max-w-4xl">
            <ProductPreview />
          </Reveal>
        </div>
      </section>

      {/* Evaluation highlights */}
      <section id="evaluation" className="bg-slate-50">
        <div className="mx-auto max-w-6xl px-6 py-24">
          <SectionHeading
            eyebrow="Evaluation highlights"
            title="Measured, not assumed"
            text="Results from our development evaluation in December 2026, with faults we injected and labelled ourselves."
          />
          <div className="mt-12 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {RESULTS.map(({ icon: Icon, value, label, detail }, i) => (
              <Reveal key={label} delay={(i % 3) * 90}>
                <div className="h-full rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                  <div className="flex items-center justify-between">
                    <p className="bg-gradient-to-r from-indigo-600 to-cyan-500 bg-clip-text text-4xl dark:from-indigo-400 dark:to-cyan-300 font-semibold tracking-tight text-transparent tabular-nums">
                      {value}
                    </p>
                    <span className="flex size-10 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
                      <Icon className="size-5" aria-hidden />
                    </span>
                  </div>
                  <p className="mt-2 font-medium text-slate-900">{label}</p>
                  <p className="mt-2 text-sm leading-relaxed text-slate-600">{detail}</p>
                </div>
              </Reveal>
            ))}
          </div>
          <Reveal className="mt-6">
            <p className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
              <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
              These are development-set results, not final test results. The sealed final test, on fresh data with the
              settings locked in advance, is planned after the presentation.
            </p>
          </Reveal>
        </div>
      </section>

      {/* About */}
      <section id="about" className="bg-white">
        <div className="mx-auto grid max-w-6xl gap-12 px-6 py-24 lg:grid-cols-[1fr_1.1fr]">
          <div>
            <SectionHeading
              eyebrow="About"
              title="A final year project from Air University"
              text={`InfraSentinel is our Final Year Project for the ${PROJECT.degree} degree at the ${PROJECT.department}, ${PROJECT.university}. It is designed for small and medium software houses and IT teams that run many servers with few people.`}
            />
            <Reveal className="mt-8">
              <Link href="/about" className="inline-flex items-center gap-1.5 text-sm font-semibold text-indigo-600 hover:text-indigo-700">
                More about the project <ArrowRight className="size-4" aria-hidden />
              </Link>
            </Reveal>
          </div>
          <div className="space-y-4">
            <TeamCards columns={1} />
            <SupervisorCard />
          </div>
        </div>
      </section>

      {/* Contact */}
      <section id="contact" className="bg-slate-50">
        <div className="mx-auto max-w-6xl px-6 py-24">
          <SectionHeading
            eyebrow="Contact"
            title="Get in touch"
            text="Questions about InfraSentinel or the project? Reach the team lead, Saad Ahmed, through any of these."
          />
          <div className="mt-10">
            <ContactCards />
          </div>
          <Reveal className="mt-8">
            <Link href="/contact" className="inline-flex items-center gap-1.5 text-sm font-semibold text-indigo-600 hover:text-indigo-700">
              Open the contact page <ArrowRight className="size-4" aria-hidden />
            </Link>
          </Reveal>
        </div>
      </section>

      {/* Call to action */}
      <section className="bg-white">
        <div className="mx-auto max-w-6xl px-6 py-20">
          <Reveal>
            <div className="stay-dark relative overflow-hidden rounded-3xl bg-slate-950 px-8 py-14 shadow-2xl sm:px-14">
              <div className="anim-drift pointer-events-none absolute -top-24 -right-16 size-80 rounded-full bg-indigo-600/40 blur-3xl" aria-hidden />
              <div className="anim-drift-slow pointer-events-none absolute -bottom-28 left-10 size-72 rounded-full bg-cyan-500/25 blur-3xl" aria-hidden />
              <div className="relative flex flex-col items-start justify-between gap-8 md:flex-row md:items-center">
                <div>
                  <h2 className="text-3xl font-semibold tracking-tight text-white">See your infrastructure in one view</h2>
                  <p className="mt-3 max-w-lg text-slate-300">
                    Create an organization, add a server and watch the first metrics arrive within seconds.
                  </p>
                </div>
                <AuthActions size="lg" tone="dark" />
              </div>
            </div>
          </Reveal>
        </div>
      </section>
    </PublicLayout>
  );
}
