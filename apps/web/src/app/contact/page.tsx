import type { Metadata } from 'next';
import { ArrowUpRight, Building2, Mail } from 'lucide-react';
import { PublicLayout } from '@/components/public-layout';

export const metadata: Metadata = { title: 'Contact · InfraSentinel' };

// Contact details shown on this page; edit them here.
const CONTACT = {
  email: 'xaadahmed17@gmail.com',
  github: 'https://github.com/SaadAhmed17',
  linkedin: 'https://www.linkedin.com/in/saad~ahmed/',
};

// lucide-react has no brand logos, so the GitHub and LinkedIn marks are drawn here.
function GitHubIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" className={className} aria-hidden>
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z" />
    </svg>
  );
}

function LinkedInIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden>
      <path d="M20.45 20.45h-3.55v-5.57c0-1.33-.03-3.04-1.85-3.04-1.85 0-2.14 1.45-2.14 2.94v5.67H9.35V9h3.41v1.56h.05c.48-.9 1.64-1.85 3.37-1.85 3.6 0 4.27 2.37 4.27 5.46v6.28zM5.34 7.43a2.06 2.06 0 1 1 0-4.13 2.06 2.06 0 0 1 0 4.13zM7.12 20.45H3.56V9h3.56v11.45zM22.22 0H1.77C.79 0 0 .77 0 1.73v20.54C0 23.23.79 24 1.77 24h20.45c.98 0 1.78-.77 1.78-1.73V1.73C24 .77 23.2 0 22.22 0z" />
    </svg>
  );
}

const CHANNELS = [
  { label: 'Email', value: CONTACT.email, href: `mailto:${CONTACT.email}`, icon: Mail, external: false },
  { label: 'GitHub', value: CONTACT.github.replace('https://', ''), href: CONTACT.github, icon: GitHubIcon, external: true },
  { label: 'LinkedIn', value: CONTACT.linkedin.replace('https://www.', ''), href: CONTACT.linkedin, icon: LinkedInIcon, external: true },
];

export default function ContactPage() {
  return (
    <PublicLayout>
      <section className="bg-gradient-to-b from-slate-50 to-white">
        <div className="mx-auto max-w-4xl px-6 py-16 text-center lg:py-20">
          <p className="text-sm font-medium uppercase tracking-wider text-indigo-600">Contact</p>
          <h1 className="mt-3 text-4xl font-semibold tracking-tight text-slate-900">Get in touch</h1>
          <p className="mx-auto mt-4 max-w-xl text-lg leading-relaxed text-slate-600">
            Questions about InfraSentinel or the project? Reach the team lead, Saad Ahmed, through any of these.
          </p>
        </div>
      </section>

      <section className="mx-auto max-w-4xl px-6 pb-20">
        <div className="grid gap-5 sm:grid-cols-3">
          {CHANNELS.map(({ label, value, href, icon: Icon, external }) => (
            <a
              key={label}
              href={href}
              {...(external ? { target: '_blank', rel: 'noopener noreferrer' } : {})}
              className="group flex flex-col rounded-xl border border-slate-200 bg-white p-6 shadow-sm transition hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-md"
            >
              <div className="flex items-center justify-between">
                <span className="flex size-10 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
                  <Icon className="size-5" />
                </span>
                <ArrowUpRight className="size-4 text-slate-300 transition group-hover:text-indigo-500" aria-hidden />
              </div>
              <p className="mt-4 text-sm font-medium text-slate-500">{label}</p>
              <p className="mt-1 break-all text-sm font-medium text-slate-900 group-hover:text-indigo-700">{value}</p>
            </a>
          ))}
        </div>

        <div className="mt-6 flex items-start gap-4 rounded-xl border border-slate-200 bg-slate-50 p-6">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-white text-slate-500 ring-1 ring-slate-200">
            <Building2 className="size-5" aria-hidden />
          </span>
          <div>
            <p className="font-semibold text-slate-900">Department of Computer Science</p>
            <p className="text-sm text-slate-600">Air University Islamabad</p>
            <p className="mt-1 text-sm text-slate-500">Final Year Project, supervised by Ms. Quratulain Zahid</p>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
