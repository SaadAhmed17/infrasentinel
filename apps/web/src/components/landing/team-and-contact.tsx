import { ArrowUpRight, GraduationCap, Mail } from 'lucide-react';
import { GitHubIcon, LinkedInIcon } from '@/components/brand-icons';
import { CONTACT, PROJECT, SUPERVISOR, TEAM, initials } from '@/lib/site-content';
import { Reveal } from '@/components/landing/reveal';

// Building blocks shared by the home page and the About and Contact pages.

/** Small coloured label, big heading and an optional line of text above a section. */
export function SectionHeading({
  eyebrow,
  title,
  text,
  center = false,
  dark = false,
}: {
  eyebrow: string;
  title: string;
  text?: string;
  center?: boolean;
  dark?: boolean; // on a stay-dark background
}) {
  return (
    <Reveal className={center ? 'mx-auto max-w-2xl text-center' : 'max-w-2xl'}>
      <p className={`text-sm font-semibold tracking-wider uppercase ${dark ? 'text-cyan-300' : 'text-indigo-600'}`}>{eyebrow}</p>
      <h2 className={`mt-3 text-3xl font-semibold tracking-tight sm:text-4xl ${dark ? 'text-white' : 'text-slate-900'}`}>{title}</h2>
      {text && <p className={`mt-4 text-lg leading-relaxed ${dark ? 'text-slate-400' : 'text-slate-600'}`}>{text}</p>}
    </Reveal>
  );
}

/** One card per team member, with initials in place of a photo. */
export function TeamCards({ columns = 3 }: { columns?: 1 | 3 }) {
  return (
    <div className={`grid gap-4 ${columns === 3 ? 'sm:grid-cols-3' : ''}`}>
      {TEAM.map((m, i) => (
        <Reveal key={m.name} delay={i * 90}>
          <div
            className={`flex h-full items-center gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm ${
              columns === 3 ? 'sm:flex-col sm:text-center' : ''
            }`}
          >
            <span className="flex size-14 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-indigo-500 to-cyan-400 text-lg font-semibold text-white shadow-md">
              {initials(m.name)}
            </span>
            <div>
              <p className="font-semibold text-slate-900">{m.name}</p>
              <p className="mt-0.5 text-sm text-slate-500">{m.role}</p>
            </div>
          </div>
        </Reveal>
      ))}
    </div>
  );
}

/** Supervisor, department and university. */
export function SupervisorCard() {
  return (
    <Reveal>
      <div className="flex items-start gap-4 rounded-xl border border-slate-200 bg-slate-50 p-5">
        <span className="flex size-11 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
          <GraduationCap className="size-6" aria-hidden />
        </span>
        <div>
          <p className="text-xs font-medium tracking-wide text-slate-500 uppercase">Supervised by</p>
          <p className="font-semibold text-slate-900">{SUPERVISOR}</p>
          <p className="text-sm text-slate-500">
            {PROJECT.department}, {PROJECT.university}
          </p>
        </div>
      </div>
    </Reveal>
  );
}

const CHANNELS = [
  { label: 'Email', value: CONTACT.email, href: `mailto:${CONTACT.email}`, icon: Mail, external: false },
  { label: 'GitHub', value: CONTACT.github.replace('https://', ''), href: CONTACT.github, icon: GitHubIcon, external: true },
  { label: 'LinkedIn', value: CONTACT.linkedin.replace('https://www.', ''), href: CONTACT.linkedin, icon: LinkedInIcon, external: true },
];

/** Email, GitHub and LinkedIn cards; the external ones open in a new tab. */
export function ContactCards() {
  return (
    <div className="grid gap-4 sm:grid-cols-3">
      {CHANNELS.map(({ label, value, href, icon: Icon, external }, i) => (
        <Reveal key={label} delay={i * 90}>
          <a
            href={href}
            {...(external ? { target: '_blank', rel: 'noopener noreferrer' } : {})}
            className="group flex h-full flex-col rounded-xl border border-slate-200 bg-white p-6 shadow-sm transition hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-md"
          >
            <div className="flex items-center justify-between">
              <span className="flex size-11 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600 transition-colors group-hover:bg-indigo-600 group-hover:text-white">
                <Icon className="size-5" />
              </span>
              <ArrowUpRight className="size-4 text-slate-300 transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-indigo-500" aria-hidden />
            </div>
            <p className="mt-5 text-sm font-medium text-slate-500">{label}</p>
            <p className="mt-1 text-sm font-medium break-all text-slate-900 group-hover:text-indigo-700">{value}</p>
          </a>
        </Reveal>
      ))}
    </div>
  );
}
