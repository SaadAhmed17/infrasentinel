import type { Metadata } from 'next';
import { GraduationCap, UserRound } from 'lucide-react';
import { PublicLayout } from '@/components/public-layout';

export const metadata: Metadata = { title: 'About · InfraSentinel' };

const TEAM = [
  { name: 'Saad Ahmed', role: 'Team Lead, AI & Backend' },
  { name: 'Hashim Ahmed Khan', role: 'Developer' },
  { name: 'Farhan Ali', role: 'Frontend' },
];

function initials(name: string) {
  return name
    .split(' ')
    .map((w) => w.charAt(0))
    .slice(0, 2)
    .join('');
}

export default function AboutPage() {
  return (
    <PublicLayout>
      <section className="bg-gradient-to-b from-slate-50 to-white">
        <div className="mx-auto max-w-4xl px-6 py-16 text-center lg:py-20">
          <p className="text-sm font-medium uppercase tracking-wider text-indigo-600">About the project</p>
          <h1 className="mt-3 text-4xl font-semibold tracking-tight text-slate-900">InfraSentinel</h1>
          <p className="mx-auto mt-4 max-w-2xl text-lg leading-relaxed text-slate-600">
            An AI-augmented operational intelligence platform for monitoring many servers from one place. Agents collect
            data on each server, and a central platform turns it into alerts, incidents and plain-English answers.
          </p>
        </div>
      </section>

      <section className="mx-auto max-w-4xl px-6 pb-8">
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
          <div className="flex items-start gap-4">
            <span className="flex size-12 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-cyan-400 text-white shadow-sm">
              <GraduationCap className="size-6" aria-hidden />
            </span>
            <div>
              <h2 className="text-xl font-semibold text-slate-900">Final Year Project</h2>
              <dl className="mt-4 grid gap-x-8 gap-y-4 text-sm sm:grid-cols-2">
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Degree</dt>
                  <dd className="mt-1 text-slate-900">BS Computer Science</dd>
                </div>
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Department</dt>
                  <dd className="mt-1 text-slate-900">Department of Computer Science</dd>
                </div>
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">University</dt>
                  <dd className="mt-1 text-slate-900">Air University Islamabad</dd>
                </div>
                <div>
                  <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Project</dt>
                  <dd className="mt-1 text-slate-900">InfraSentinel</dd>
                </div>
              </dl>
            </div>
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-4xl px-6 py-12">
        <h2 className="text-2xl font-semibold tracking-tight text-slate-900">The team</h2>
        <div className="mt-6 grid gap-5 sm:grid-cols-3">
          {TEAM.map((m) => (
            <div key={m.name} className="rounded-xl border border-slate-200 bg-white p-6 text-center shadow-sm">
              <span className="mx-auto flex size-16 items-center justify-center rounded-full bg-indigo-50 text-lg font-semibold text-indigo-700 ring-4 ring-indigo-50/60">
                {initials(m.name)}
              </span>
              <p className="mt-4 font-semibold text-slate-900">{m.name}</p>
              <p className="mt-1 text-sm text-slate-500">{m.role}</p>
            </div>
          ))}
        </div>

        <div className="mt-6 flex items-center gap-4 rounded-xl border border-slate-200 bg-slate-50 p-6">
          <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-white text-slate-500 ring-1 ring-slate-200">
            <UserRound className="size-6" aria-hidden />
          </span>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Supervised by</p>
            <p className="font-semibold text-slate-900">Ms. Quratulain Zahid</p>
            <p className="text-sm text-slate-500">Department of Computer Science, Air University Islamabad</p>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
