import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft, Building2, Lightbulb, MessageCircleQuestion, Wrench, type LucideIcon } from 'lucide-react';
import { PublicLayout } from '@/components/public-layout';
import { HeroBackground } from '@/components/landing/hero-visual';
import { Reveal } from '@/components/landing/reveal';
import { ContactCards, SectionHeading } from '@/components/landing/team-and-contact';
import { PROJECT, SUPERVISOR } from '@/lib/site-content';

export const metadata: Metadata = { title: 'Contact · InfraSentinel' };

const TOPICS: { icon: LucideIcon; title: string; text: string }[] = [
  {
    icon: MessageCircleQuestion,
    title: 'Questions about InfraSentinel',
    text: 'What the platform does, who it is for and how to try it on your own servers.',
  },
  {
    icon: Wrench,
    title: 'Technical details',
    text: 'The architecture, the rule engine, the LSTM model or the AI assistant.',
  },
  {
    icon: Lightbulb,
    title: 'Feedback and ideas',
    text: 'Suggestions for features, or anything that could be clearer or simpler.',
  },
];

export default function ContactPage() {
  return (
    <PublicLayout>
      {/* Page header */}
      <section className="relative overflow-hidden">
        <HeroBackground />
        <div className="relative mx-auto max-w-4xl px-6 py-20 text-center lg:py-24">
          <Reveal>
            <p className="inline-flex items-center gap-2 text-sm font-medium text-slate-600"><span className="size-2 rounded-full bg-indigo-600" aria-hidden />Contact</p>
            <h1 className="mt-4 text-5xl leading-[1.02] font-semibold tracking-[-0.04em] text-slate-900 sm:text-6xl">
              Let’s{' '}
              <em className="accent-serif">talk</em>
            </h1>
            <p className="mx-auto mt-6 max-w-2xl text-lg leading-relaxed text-slate-600">
              Questions about InfraSentinel or the project? Reach the team lead, Saad Ahmed, through any of the
              channels below.
            </p>
          </Reveal>
        </div>
      </section>

      {/* Channels */}
      <section className="bg-white">
        <div className="mx-auto max-w-5xl px-6 pt-4 pb-20 lg:px-8">
          <ContactCards />
        </div>
      </section>

      {/* Topics */}
      <section className="section-glow bg-slate-50">
        <div className="mx-auto max-w-7xl px-6 py-24 lg:px-8">
          <SectionHeading center eyebrow="How we can help" title={<>What you can contact us <em className="accent-serif">about.</em></>} />
          <div className="mx-auto mt-12 grid max-w-5xl gap-5 md:grid-cols-3">
            {TOPICS.map(({ icon: Icon, title, text }, i) => (
              <Reveal key={title} delay={i * 90}>
                <div className="h-full rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
                  <span className="flex size-11 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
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

      {/* Department */}
      <section className="bg-white">
        <div className="mx-auto max-w-5xl px-6 py-20 lg:px-8">
          <Reveal>
            <div className="flex flex-col gap-6 rounded-2xl border border-slate-200 bg-slate-100 p-8 shadow-sm sm:flex-row sm:items-center">
              <span className="flex size-14 shrink-0 items-center justify-center rounded-2xl bg-slate-900 text-indigo-400 shadow-md">
                <Building2 className="size-7" aria-hidden />
              </span>
              <div className="flex-1">
                <p className="text-lg font-semibold text-slate-900">{PROJECT.department}</p>
                <p className="text-slate-600">{PROJECT.university}</p>
                <p className="mt-1 text-sm text-slate-500">
                  Final Year Project, {PROJECT.degree} · supervised by {SUPERVISOR}
                </p>
              </div>
              <Link
                href="/"
                className="inline-flex items-center gap-1.5 self-start text-sm font-semibold text-indigo-600 hover:text-indigo-700 sm:self-center"
              >
                <ArrowLeft className="size-4" aria-hidden /> Back to home
              </Link>
            </div>
          </Reveal>
        </div>
      </section>
    </PublicLayout>
  );
}
