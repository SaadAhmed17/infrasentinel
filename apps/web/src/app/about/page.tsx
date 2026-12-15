import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowRight, BrainCircuit, Building2, CheckCircle2, GraduationCap, LayoutDashboard, Server, UserRound, Workflow, type LucideIcon } from 'lucide-react';
import { PublicLayout } from '@/components/public-layout';
import { HeroBackground } from '@/components/landing/hero-visual';
import { Reveal } from '@/components/landing/reveal';
import { SectionHeading, SupervisorCard, TeamCards } from '@/components/landing/team-and-contact';
import { PROJECT, SUPERVISOR } from '@/lib/site-content';

export const metadata: Metadata = { title: 'About · InfraSentinel' };

const FACTS: { icon: LucideIcon; label: string; value: string }[] = [
  { icon: GraduationCap, label: 'Degree', value: PROJECT.degree },
  { icon: Building2, label: 'Department', value: PROJECT.department },
  { icon: Building2, label: 'University', value: PROJECT.university },
  { icon: UserRound, label: 'Supervisor', value: SUPERVISOR },
];

const GOALS = [
  'Collect metrics, heartbeats and security events from many servers with a lightweight agent.',
  'Detect known problems with configurable, SIEM-style rules.',
  'Detect unfamiliar behaviour with an LSTM autoencoder trained for each server.',
  'Cut alert noise by grouping alerts into incidents that close themselves once cleared.',
  'Let anyone ask about incidents in plain English.',
  'Keep every organization’s data separate, with role-based access for its team.',
];

const LAYERS: { icon: LucideIcon; title: string; tech: string; points: string[] }[] = [
  {
    icon: Server,
    title: 'Monitoring agents',
    tech: 'Python',
    points: ['Metrics every 10 seconds', 'Heartbeats to show who is online', 'SSH login events from the auth log'],
  },
  {
    icon: Workflow,
    title: 'Backend API',
    tech: 'NestJS · Prisma · PostgreSQL (Neon)',
    points: ['JWT sign-in, roles and organizations', 'Rule engine every 30 seconds', 'Incidents grouped and auto-resolved'],
  },
  {
    icon: BrainCircuit,
    title: 'AI service',
    tech: 'FastAPI · PyTorch · pgvector · Groq',
    points: ['LSTM autoencoder per server', 'Retrieval with SentenceTransformers', 'Answers from a Groq-hosted LLM'],
  },
  {
    icon: LayoutDashboard,
    title: 'Web app',
    tech: 'Next.js · React · Tailwind CSS',
    points: ['Live dashboard and alert bell', 'Incidents, servers and rules', 'AI assistant, light and dark theme'],
  },
];

export default function AboutPage() {
  return (
    <PublicLayout>
      {/* Page header */}
      <section className="relative overflow-hidden">
        <HeroBackground />
        <div className="relative mx-auto max-w-4xl px-6 py-20 text-center lg:py-24">
          <Reveal>
            <p className="inline-flex items-center gap-2 text-sm font-medium text-slate-600"><span className="size-2 rounded-full bg-indigo-600" aria-hidden />About the project</p>
            <h1 className="mt-4 text-5xl leading-[1.02] font-semibold tracking-[-0.04em] text-slate-900 sm:text-6xl">
              Operational intelligence for teams that{' '}
              <em className="accent-serif">run many servers</em>
            </h1>
            <p className="mx-auto mt-6 max-w-2xl text-lg leading-relaxed text-slate-600">
              InfraSentinel is an AI-augmented monitoring platform. Agents collect data on each server, and a central
              platform turns it into alerts, incidents and plain-English answers.
            </p>
          </Reveal>
        </div>
      </section>

      {/* Project facts */}
      <section className="bg-white">
        <div className="mx-auto max-w-7xl px-6 pt-4 pb-20 lg:px-8">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {FACTS.map(({ icon: Icon, label, value }, i) => (
              <Reveal key={label} delay={i * 80}>
                <div className="flex h-full items-center gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                  <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
                    <Icon className="size-5" aria-hidden />
                  </span>
                  <div>
                    <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">{label}</p>
                    <p className="mt-0.5 font-semibold text-slate-900">{value}</p>
                  </div>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* Why and goals */}
      <section className="section-glow bg-slate-50">
        <div className="mx-auto grid max-w-7xl gap-12 px-6 py-24 lg:grid-cols-2 lg:px-8">
          <div>
            <SectionHeading
              eyebrow="Why we built it"
              title={<>Many servers, <em className="accent-serif">few people.</em></>}
              text="Small and medium software houses often run dozens of servers with a handful of engineers. Metrics and login records stay on each machine, fixed thresholds miss unusual behaviour, and alerts pile up faster than anyone can read them."
            />
            <Reveal className="mt-6">
              <p className="max-w-2xl text-lg leading-relaxed text-slate-600">
                InfraSentinel brings that data into one place and adds the intelligence a small team lacks the time for:
                anomaly detection, grouping into incidents and an assistant that explains what happened.
              </p>
            </Reveal>
          </div>
          <Reveal delay={120}>
            <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
              <h3 className="text-lg font-semibold text-slate-900">Project goals</h3>
              <ul className="mt-6 space-y-4">
                {GOALS.map((g) => (
                  <li key={g} className="flex gap-3 text-sm leading-relaxed text-slate-700">
                    <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-indigo-600" aria-hidden />
                    {g}
                  </li>
                ))}
              </ul>
            </div>
          </Reveal>
        </div>
      </section>

      {/* Architecture */}
      <section className="bg-white">
        <div className="mx-auto max-w-7xl px-6 py-24 lg:px-8">
          <SectionHeading
            center
            eyebrow="Architecture"
            title={<>Distributed collection, <em className="accent-serif">central intelligence.</em></>}
            text="Four parts, each with one job, connected through the API."
          />
          <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {LAYERS.map(({ icon: Icon, title, tech, points }, i) => (
              <Reveal key={title} delay={i * 100}>
                <div className="h-full rounded-2xl border border-slate-200 bg-white p-6 shadow-sm transition hover:-translate-y-1 hover:shadow-lg">
                  <span className="flex size-12 items-center justify-center rounded-xl bg-slate-900 text-indigo-400 shadow-md">
                    <Icon className="size-6" aria-hidden />
                  </span>
                  <h3 className="mt-5 font-semibold text-slate-900">{title}</h3>
                  <p className="mt-1 font-mono text-xs text-indigo-600">{tech}</p>
                  <ul className="mt-4 space-y-2">
                    {points.map((p) => (
                      <li key={p} className="flex gap-2 text-sm text-slate-600">
                        <span className="mt-2 size-1.5 shrink-0 rounded-full bg-indigo-500" aria-hidden />
                        {p}
                      </li>
                    ))}
                  </ul>
                </div>
              </Reveal>
            ))}
          </div>
          <Reveal className="mt-6 text-center">
            <p className="text-sm text-slate-500">GitHub Actions lints and builds the code on every push and pull request.</p>
          </Reveal>
        </div>
      </section>

      {/* Team */}
      <section className="section-glow bg-slate-50">
        <div className="mx-auto max-w-7xl px-6 py-24 lg:px-8">
          <SectionHeading center eyebrow="The team" title={<>Who built <em className="accent-serif">InfraSentinel.</em></>} />
          <div className="mx-auto mt-12 max-w-4xl space-y-4">
            <TeamCards />
            <SupervisorCard />
          </div>
        </div>
      </section>

      {/* Next steps */}
      <section className="bg-white">
        <div className="mx-auto flex max-w-7xl flex-col items-center gap-4 px-6 py-20 text-center lg:px-8">
          <Reveal>
            <h2 className="text-2xl font-semibold tracking-tight text-slate-900">Want to know more?</h2>
            <div className="mt-6 flex flex-wrap justify-center gap-3">
              <Link
                href="/contact"
                className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-medium text-white shadow-sm transition-colors hover:bg-indigo-500"
              >
                Contact the team <ArrowRight className="size-4" aria-hidden />
              </Link>
              <Link
                href="/#features"
                className="inline-flex items-center rounded-lg border border-slate-300 bg-white px-5 py-2.5 text-sm font-medium text-slate-700 shadow-sm transition-colors hover:bg-slate-50"
              >
                See the features
              </Link>
            </div>
          </Reveal>
        </div>
      </section>
    </PublicLayout>
  );
}
