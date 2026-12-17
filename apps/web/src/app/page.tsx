import Link from 'next/link';
import {
  Activity,
  ArrowRight,
  BellRing,
  BrainCircuit,
  CheckCircle2,
  ChevronDown,
  Clock,
  Gauge,
  Layers,
  MessageSquareText,
  Server,
  ShieldAlert,
  ShieldCheck,
  Siren,
  SlidersHorizontal,
  Users,
  type LucideIcon,
} from 'lucide-react';
import { AuthActions, PublicLayout } from '@/components/public-layout';
import { HeroBackground, HeroNetwork } from '@/components/landing/hero-visual';
import { ProductPreview } from '@/components/landing/product-preview';
import { Reveal } from '@/components/landing/reveal';
import { ContactCards, SectionHeading, SupervisorCard, TeamCards } from '@/components/landing/team-and-contact';
import { PROJECT } from '@/lib/site-content';

// Public home page: one long page with the product story, an example of the app, the team and
// contact details. Signed-in visitors see "Open dashboard" instead of the sign-in buttons.
// Every section follows the light or dark theme (the slate and white classes switch with it).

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

// Short product features: what a user gets, one line each.
const FEATURES: { icon: LucideIcon; title: string; text: string; tone: string }[] = [
  { icon: Gauge, title: 'Real-time server metrics', text: 'CPU, memory, disk, network and load from every server.', tone: 'bg-indigo-50 text-indigo-600' },
  { icon: ShieldAlert, title: 'Security event monitoring', text: 'SSH logins watched for brute-force and credential-stuffing attacks.', tone: 'bg-red-50 text-red-600' },
  { icon: SlidersHorizontal, title: 'Custom detection rules', text: 'Create, edit and switch rules on or off for your organization.', tone: 'bg-amber-50 text-amber-600' },
  { icon: BrainCircuit, title: 'AI anomaly detection', text: 'An LSTM model learns what normal looks like on each server.', tone: 'bg-violet-50 text-violet-600' },
  { icon: Siren, title: 'Incident management', text: 'Related alerts become one incident that closes itself once cleared.', tone: 'bg-orange-50 text-orange-600' },
  { icon: BellRing, title: 'Live alert notifications', text: 'A bell in the app shows new alerts as they arrive.', tone: 'bg-cyan-50 text-cyan-600' },
  { icon: MessageSquareText, title: 'AI incident assistant', text: 'Ask what happened in plain English and get a clear answer.', tone: 'bg-emerald-50 text-emerald-600' },
  { icon: Users, title: 'Teams and organizations', text: 'Six roles from Owner to Viewer; each organization sees only its own data.', tone: 'bg-slate-100 text-slate-700' },
];

const STEPS: { icon: LucideIcon; title: string; text: string; tech: string }[] = [
  { icon: Server, title: 'Collect', text: 'The agent on each server sends metrics every 10 s and SSH events as they happen.', tech: 'Python agent' },
  { icon: ShieldCheck, title: 'Detect', text: 'The API stores everything in PostgreSQL and runs the rule engine every 30 s.', tech: 'NestJS · Prisma · PostgreSQL' },
  { icon: BrainCircuit, title: 'Score', text: 'The AI service scores each server’s recent readings with its own LSTM model.', tech: 'FastAPI · PyTorch' },
  { icon: Siren, title: 'Respond', text: 'Alerts become incidents on the dashboard, the bell flags new ones and the assistant explains them.', tech: 'Next.js · RAG · Groq' },
];

const STACK = ['Next.js', 'NestJS', 'FastAPI', 'PostgreSQL (Neon)', 'Prisma', 'PyTorch', 'pgvector', 'SentenceTransformers', 'Groq LLM', 'GitHub Actions'];

export default function Home() {
  return (
    <PublicLayout>
      {/* Hero */}
      <section className="relative overflow-hidden">
        <HeroBackground />
        <div className="relative mx-auto grid max-w-7xl items-center gap-14 px-6 pt-20 pb-24 lg:grid-cols-[1.05fr_1fr] lg:px-8 lg:pt-24 lg:pb-32">
          <Reveal>
            <span className="inline-flex items-center gap-2 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-medium text-indigo-700">
              <Activity className="size-3.5" aria-hidden />
              AI-augmented operational intelligence
            </span>
            <h1 className="mt-6 text-4xl leading-[1.1] font-semibold tracking-tight text-slate-900 sm:text-5xl lg:text-6xl">
              Monitor every server.
              <br />
              <span className="bg-gradient-to-r from-indigo-600 via-cyan-500 to-emerald-500 bg-clip-text text-transparent dark:from-indigo-300 dark:via-cyan-300 dark:to-emerald-300">
                Catch incidents early.
              </span>
            </h1>
            <p className="mt-6 max-w-xl text-lg leading-relaxed text-slate-600">
              InfraSentinel brings metrics and security events from all your servers into one place, detects problems
              with SIEM-style rules and an LSTM model, and explains incidents in plain English. Built for small and
              medium software houses and IT teams.
            </p>
            <div className="mt-9">
              <AuthActions size="lg" />
            </div>
            <ul className="mt-10 flex flex-wrap gap-x-6 gap-y-3 text-sm text-slate-600">
              {['Rules + LSTM detection', 'Self-resolving incidents', 'Role-based, multi-tenant'].map((t) => (
                <li key={t} className="flex items-center gap-2">
                  <CheckCircle2 className="size-4 text-emerald-600" aria-hidden />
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
          className="absolute bottom-6 left-1/2 hidden -translate-x-1/2 items-center gap-1 text-xs text-slate-500 transition-colors hover:text-slate-900 md:flex"
        >
          Scroll to explore <ChevronDown className="size-4" aria-hidden />
        </Link>
      </section>

      {/* The problem */}
      <section id="problem" className="section-glow bg-white">
        <div className="mx-auto max-w-7xl px-6 py-24 lg:px-8">
          <SectionHeading
            center
            eyebrow="The problem"
            title="Small teams, many servers, too many blind spots"
            text="A few engineers often look after dozens of machines. These are the gaps InfraSentinel was built to close."
          />
          <div className="mt-14 grid gap-6 md:grid-cols-2">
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
        <div className="mx-auto max-w-7xl px-6 py-24 lg:px-8">
          <SectionHeading
            center
            eyebrow="Features"
            title="Everything you need to watch your servers"
            text="Monitoring, security detection and incident response in one platform."
          />
          <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map(({ icon: Icon, title, text, tone }, i) => (
              <Reveal key={title} delay={(i % 4) * 80}>
                <div className="group h-full rounded-2xl border border-slate-200 bg-white p-6 shadow-sm transition hover:-translate-y-1 hover:border-indigo-200 hover:shadow-lg">
                  <span className={`flex size-12 items-center justify-center rounded-xl transition group-hover:scale-110 ${tone}`}>
                    <Icon className="size-6" aria-hidden />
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
      <section id="how-it-works" className="section-glow relative bg-white">
        <div className="mx-auto max-w-7xl px-6 py-24 lg:px-8">
          <SectionHeading
            center
            eyebrow="How it works"
            title="From a reading on a server to an answer in seconds"
            text="Collection is distributed; detection and intelligence are central."
          />
          <div className="relative mt-16">
            <div
              className="absolute top-8 right-[12%] left-[12%] hidden h-px bg-gradient-to-r from-indigo-400/0 via-indigo-400/60 to-cyan-400/0 lg:block"
              aria-hidden
            />
            <ol className="relative grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
              {STEPS.map(({ icon: Icon, title, text, tech }, i) => (
                <Reveal as="li" key={title} delay={i * 120} className="relative text-center">
                  <span className="relative mx-auto flex size-16 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-cyan-400 text-white shadow-lg shadow-indigo-500/25">
                    <Icon className="size-7" aria-hidden />
                    <span className="absolute -top-2 -right-2 flex size-6 items-center justify-center rounded-full border-2 border-card bg-slate-900 text-xs font-semibold text-white dark:bg-indigo-500">
                      {i + 1}
                    </span>
                  </span>
                  <h3 className="mt-6 text-lg font-semibold text-slate-900">{title}</h3>
                  <p className="mx-auto mt-2 max-w-xs text-sm leading-relaxed text-slate-600">{text}</p>
                  <p className="mt-3 font-mono text-xs text-indigo-600">{tech}</p>
                </Reveal>
              ))}
            </ol>
          </div>
          <Reveal className="mt-16 text-center">
            <p className="text-xs font-medium tracking-wider text-slate-500 uppercase">Built with</p>
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              {STACK.map((t) => (
                <span key={t} className="rounded-full border border-slate-200 bg-white px-3 py-1 text-sm text-slate-600 shadow-sm">
                  {t}
                </span>
              ))}
            </div>
          </Reveal>
        </div>
      </section>

      {/* Product preview */}
      <section id="preview" className="bg-slate-50">
        <div className="mx-auto max-w-7xl px-6 py-24 lg:px-8">
          <SectionHeading
            center
            eyebrow="Product preview"
            title="One view from metrics to answers"
            text="The dashboard, an incident and the assistant, as they look in the app."
          />
          <Reveal className="mx-auto mt-14 max-w-5xl">
            <ProductPreview />
          </Reveal>
        </div>
      </section>

      {/* About */}
      <section id="about" className="section-glow bg-white">
        <div className="mx-auto grid max-w-7xl items-center gap-12 px-6 py-24 lg:grid-cols-[1fr_1.1fr] lg:px-8">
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
        <div className="mx-auto max-w-7xl px-6 py-24 lg:px-8">
          <SectionHeading
            center
            eyebrow="Contact"
            title="Get in touch"
            text="Questions about InfraSentinel or the project? Reach the team lead, Saad Ahmed, through any of these."
          />
          <div className="mx-auto mt-12 max-w-5xl">
            <ContactCards />
          </div>
          <Reveal className="mt-8 text-center">
            <Link href="/contact" className="inline-flex items-center gap-1.5 text-sm font-semibold text-indigo-600 hover:text-indigo-700">
              Open the contact page <ArrowRight className="size-4" aria-hidden />
            </Link>
          </Reveal>
        </div>
      </section>

      {/* Call to action */}
      <section className="bg-white">
        <div className="mx-auto max-w-7xl px-6 py-20 lg:px-8">
          <Reveal>
            <div className="relative overflow-hidden rounded-3xl border border-indigo-100 bg-white bg-gradient-to-br from-indigo-50 via-transparent to-cyan-50 px-8 py-14 shadow-xl shadow-indigo-500/5 sm:px-14">
              <div className="hero-grid pointer-events-none absolute inset-0" aria-hidden />
              <div className="anim-drift pointer-events-none absolute -top-24 -right-16 size-80 rounded-full bg-indigo-400/20 blur-3xl" aria-hidden />
              <div className="anim-drift-slow pointer-events-none absolute -bottom-28 left-10 size-72 rounded-full bg-cyan-400/20 blur-3xl" aria-hidden />
              <div className="relative flex flex-col items-start justify-between gap-8 md:flex-row md:items-center">
                <div>
                  <h2 className="text-3xl font-semibold tracking-tight text-slate-900">See your infrastructure in one view</h2>
                  <p className="mt-3 max-w-lg text-slate-600">
                    Create an organization, add a server and watch the first metrics arrive within seconds.
                  </p>
                </div>
                <AuthActions size="lg" />
              </div>
            </div>
          </Reveal>
        </div>
      </section>
    </PublicLayout>
  );
}
