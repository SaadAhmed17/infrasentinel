import {
  CheckCircle2,
  Cpu,
  Database,
  Globe,
  HardDrive,
  KeyRound,
  Network,
  Radar,
  Server,
  TriangleAlert,
  type LucideIcon,
} from 'lucide-react';

// The hero's moving background and its network picture. Everything is CSS and inline SVG, so
// it works offline; the animations stop for visitors who ask for reduced motion (globals.css).
// The picture is an illustration: the node names and labels are examples, not live data.

/** Grid, glows and drifting colour behind the hero text. */
export function HeroBackground() {
  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
      <div className="absolute inset-0 bg-gradient-to-b from-slate-950 via-[#0b1130] to-slate-950" />
      <div className="hero-grid absolute inset-0" />
      <div className="anim-drift absolute -top-40 left-[8%] size-[34rem] rounded-full bg-indigo-600/25 blur-3xl" />
      <div className="anim-drift-slow absolute top-[20%] right-[-10%] size-[30rem] rounded-full bg-cyan-500/15 blur-3xl" />
      <div className="anim-drift absolute bottom-[-30%] left-[35%] size-[28rem] rounded-full bg-violet-600/15 blur-3xl" />
      <div className="absolute inset-x-0 bottom-0 h-px bg-gradient-to-r from-transparent via-cyan-400/40 to-transparent" />
    </div>
  );
}

type NodeSpec = { x: number; y: number; icon: LucideIcon; label: string; alert?: boolean };

// Positions are percentages of a square box; the sentinel sits in the middle (50, 50).
const NODES: NodeSpec[] = [
  { x: 18, y: 16, icon: Globe, label: 'web-01' },
  { x: 50, y: 7, icon: Server, label: 'api-01' },
  { x: 83, y: 18, icon: Database, label: 'db-01' },
  { x: 93, y: 52, icon: KeyRound, label: 'auth' },
  { x: 80, y: 85, icon: HardDrive, label: 'backup' },
  { x: 47, y: 94, icon: Server, label: 'app-02' },
  { x: 15, y: 82, icon: Cpu, label: 'vm-03', alert: true },
  { x: 6, y: 47, icon: Network, label: 'gateway' },
];

const HUB = { x: 50, y: 50 };

/** Servers joined to a central sentinel, with data pulses travelling along the lines. */
export function HeroNetwork() {
  return (
    <div className="relative mx-auto aspect-square w-full max-w-[30rem]" aria-hidden>
      {/* radar sweep behind the sentinel */}
      <div className="absolute inset-[22%] overflow-hidden rounded-full">
        <div className="anim-spin-slow absolute inset-0 rounded-full bg-[conic-gradient(from_0deg,transparent_0deg,rgb(34_211_238/0.28)_50deg,transparent_95deg)]" />
      </div>

      <svg viewBox="0 0 100 100" className="absolute inset-0 size-full overflow-visible">
        <defs>
          <radialGradient id="hero-hub-glow">
            <stop offset="0%" stopColor="rgb(99 102 241)" stopOpacity="0.45" />
            <stop offset="100%" stopColor="rgb(99 102 241)" stopOpacity="0" />
          </radialGradient>
        </defs>

        {/* radar rings */}
        {[14, 26, 38].map((r) => (
          <circle key={r} cx={HUB.x} cy={HUB.y} r={r} fill="none" stroke="rgb(148 163 184 / 0.14)" strokeWidth="0.25" strokeDasharray="0.8 1.6" />
        ))}
        <circle cx={HUB.x} cy={HUB.y} r="16" fill="url(#hero-hub-glow)" />

        {/* faint ring between neighbouring servers */}
        {NODES.map((n, i) => {
          const next = NODES[(i + 1) % NODES.length];
          return <line key={`ring-${n.label}`} x1={n.x} y1={n.y} x2={next.x} y2={next.y} stroke="rgb(148 163 184 / 0.1)" strokeWidth="0.25" />;
        })}

        {/* each server's link to the sentinel, with a dashed flow */}
        {NODES.map((n) => (
          <g key={`link-${n.label}`}>
            <line x1={n.x} y1={n.y} x2={HUB.x} y2={HUB.y} stroke={n.alert ? 'rgb(248 113 113 / 0.35)' : 'rgb(99 102 241 / 0.35)'} strokeWidth="0.45" />
            <line
              x1={n.x}
              y1={n.y}
              x2={HUB.x}
              y2={HUB.y}
              className="anim-dash"
              stroke={n.alert ? 'rgb(248 113 113 / 0.8)' : 'rgb(34 211 238 / 0.55)'}
              strokeWidth="0.45"
              strokeDasharray="1.5 4.5"
            />
          </g>
        ))}

        {/* data pulses: SVG motion along each link, hidden for reduced motion */}
        {NODES.map((n, i) => {
          const dur = 2.6 + (i % 4) * 0.45;
          return (
            <circle key={`pulse-${n.label}`} className="hero-pulse" r="0.9" fill={n.alert ? 'rgb(248 113 113)' : 'rgb(103 232 249)'}>
              <animateMotion dur={`${dur}s`} begin={`-${(i * 0.7) % dur}s`} repeatCount="indefinite" path={`M${n.x},${n.y} L${HUB.x},${HUB.y}`} />
              <animate attributeName="opacity" values="0;1;1;0" dur={`${dur}s`} begin={`-${(i * 0.7) % dur}s`} repeatCount="indefinite" />
            </circle>
          );
        })}
      </svg>

      {/* the sentinel */}
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2">
        <span className="anim-ring absolute inset-0 rounded-2xl border border-cyan-300/50" />
        <span className="relative flex size-16 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-cyan-400 text-white shadow-[0_0_40px_rgb(56_189_248/0.45)]">
          <Radar className="size-8" />
        </span>
      </div>

      {/* servers */}
      {NODES.map(({ x, y, icon: Icon, label, alert }) => (
        <div key={label} className="absolute -translate-x-1/2 -translate-y-1/2" style={{ left: `${x}%`, top: `${y}%` }}>
          {alert && <span className="anim-ring absolute inset-0 rounded-xl border border-red-400/70" />}
          <span
            className={`relative flex size-10 items-center justify-center rounded-xl border backdrop-blur ${
              alert
                ? 'border-red-400/60 bg-red-500/15 text-red-300 shadow-[0_0_24px_rgb(248_113_113/0.45)]'
                : 'border-white/15 bg-white/5 text-slate-200 shadow-[0_0_18px_rgb(99_102_241/0.25)]'
            }`}
          >
            <Icon className="size-5" />
          </span>
          <span className="absolute top-full left-1/2 mt-1.5 -translate-x-1/2 font-mono text-[10px] whitespace-nowrap text-slate-400">{label}</span>
        </div>
      ))}

      {/* floating example notifications */}
      <div className="anim-float absolute top-[62%] left-[-4%] hidden rounded-lg border border-red-400/30 bg-slate-900/85 px-3 py-2 shadow-xl backdrop-blur sm:block">
        <p className="flex items-center gap-1.5 text-xs font-medium text-red-300">
          <TriangleAlert className="size-3.5" /> LSTM anomaly
        </p>
        <p className="mt-0.5 text-[11px] text-slate-400">vm-03 · unusual CPU and disk pattern</p>
      </div>
      <div
        className="anim-float absolute top-[24%] right-[-6%] hidden rounded-lg border border-emerald-400/30 bg-slate-900/85 px-3 py-2 shadow-xl backdrop-blur sm:block"
        style={{ animationDelay: '-3s' }}
      >
        <p className="flex items-center gap-1.5 text-xs font-medium text-emerald-300">
          <CheckCircle2 className="size-3.5" /> Auto-resolved
        </p>
        <p className="mt-0.5 text-[11px] text-slate-400">db-01 · clear for 10 minutes</p>
      </div>
    </div>
  );
}
