'use client';

import Link from 'next/link';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { HeroNetwork } from '@/components/landing/hero-visual';

/*
 * Landing-page hero: a 3D story that plays as the visitor scrolls.
 *   01 Fleet       - a globe with three servers; an SSH brute force converges on web-01.
 *   02 Data centre - a flight down a server aisle to db-01, which turns orange.
 *   03 Model       - cubes form a 20-step window, pass through the LSTM autoencoder's narrow
 *                    middle, the anomaly rises above the threshold, and the cubes settle into
 *                    a shield with a check mark.
 * The section is tall (the scroll distance drives the story) and its stage is sticky.
 * three.js is imported only here, after the page has rendered, so other pages never load it.
 * Visitors who ask for reduced motion get one still frame and a normal-height section.
 * If WebGL is unavailable, the existing network illustration is shown instead.
 * The stage keeps the Ledger cream colours in both themes, like a lit photo studio.
 * Every name and number in the story is illustrative sample data.
 */

type Caption = { a: number; b: number; kicker?: [string, string]; title: ReactNode; text: string; first?: boolean; last?: boolean };

const CAPTIONS: Caption[] = [
  {
    a: 0,
    b: 0.1,
    first: true,
    title: (
      <>
        Know before
        <br />
        it <em className="accent-serif">breaks.</em>
      </>
    ),
    text: 'Distributed agents, central intelligence. InfraSentinel watches every server you run, finds the attack or the anomaly, and explains it in plain English.',
  },
  {
    a: 0.12,
    b: 0.25,
    kicker: ['Live', '47 failed SSH logins in 3 minutes'],
    title: (
      <>
        Every server.
        <br />
        <em className="accent-serif">Everywhere.</em>
      </>
    ),
    text: 'A lightweight agent reports from every machine. When logins start failing from across the world, a detection rule fires before anyone wakes up.',
  },
  {
    a: 0.3,
    b: 0.44,
    title: (
      <>
        Inside
        <br />
        the <em className="accent-serif">rack.</em>
      </>
    ),
    text: 'Each agent sends nine metrics every 10 seconds, and SSH login events as they happen.',
  },
  {
    a: 0.46,
    b: 0.58,
    kicker: ['Anomaly', 'db-01 · score 0.0841'],
    title: (
      <>
        db-01 is not
        <br />
        <em className="accent-serif">itself.</em>
      </>
    ),
    text: 'Memory and outbound traffic rose together. Nothing crossed a fixed limit, but nothing about it looked like db-01’s normal night.',
  },
  {
    a: 0.635,
    b: 0.715,
    title: (
      <>
        It learns
        <br />
        your <em className="accent-serif">normal.</em>
      </>
    ),
    text: 'Readings become a window: 20 time steps of nine signals, CPU, memory, disk and network, for one server.',
  },
  {
    a: 0.725,
    b: 0.81,
    title: (
      <>
        Compress.
        <br />
        <em className="accent-serif">Rebuild.</em>
      </>
    ),
    text: 'An LSTM autoencoder squeezes each window through a narrow middle and rebuilds it. Trained on normal behaviour, it rebuilds normal well.',
  },
  {
    a: 0.825,
    b: 0.91,
    title: (
      <>
        And finds what
        <br />
        doesn’t <em className="accent-serif">fit.</em>
      </>
    ),
    text: 'Whatever the model cannot rebuild rises above its threshold, the 95th percentile of its own validation error, and becomes an alert.',
  },
  {
    a: 0.93,
    b: 1.1,
    last: true,
    kicker: ['Resolved', 'INC-1042 · explained'],
    title: (
      <>
        Then tells you
        <br />
        <em className="accent-serif">why.</em>
      </>
    ),
    text: 'Ask the assistant what happened. It answers from your own incident history.',
  },
];

const CHAPTERS = [
  { label: 'Fleet', a: 0, b: 0.27 },
  { label: 'Data centre', a: 0.27, b: 0.6 },
  { label: 'Model', a: 0.6, b: 1 },
];

const LABELS = [
  ['Input', '20 steps × 9 metrics'],
  ['Latent', 'compressed'],
  ['Reconstruction', 'what normal looks like'],
];

export function ScrollFilm({ actions }: { actions: ReactNode }) {
  const root = useRef<HTMLElement>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');

  useEffect(() => {
    const el = root.current;
    if (!el) return;
    let stop = () => {};
    let cancelled = false;
    (async () => {
      const [THREE, { Reflector }, { RoomEnvironment }] = await Promise.all([
        import('three'),
        import('three/examples/jsm/objects/Reflector.js'),
        import('three/examples/jsm/environments/RoomEnvironment.js'),
      ]);
      if (cancelled) return;
      stop = startFilm(el, THREE, Reflector, RoomEnvironment);
      setState('ready');
    })().catch(() => {
      if (!cancelled) setState('failed');
    });
    return () => {
      cancelled = true;
      stop();
    };
  }, []);

  const ink = 'text-[#16130f]';
  return (
    <section
      ref={root}
      aria-label="InfraSentinel in three chapters"
      className="relative h-[900vh] bg-[#f1eadd] motion-reduce:h-[100dvh]"
    >
      <div className="sticky top-0 h-[100dvh] min-h-[560px] overflow-hidden">
        <canvas data-film="canvas" className="absolute inset-0 block size-full" aria-hidden />
        {/* Grain and a soft vignette, drawn in CSS so the 3D needs no extra render pass. */}
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 opacity-[0.07] mix-blend-multiply"
          style={{
            backgroundImage:
              "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence baseFrequency='.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='160' height='160' filter='url(%23n)'/%3E%3C/svg%3E\")",
          }}
        />
        <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_center,transparent_55%,rgb(107_74_42/0.14))]" />
        <div data-film="dip" aria-hidden className="pointer-events-none absolute inset-0 z-[1] bg-[#f1eadd] opacity-0" />

        {state === 'failed' && (
          <div className="absolute inset-y-0 right-0 hidden w-1/2 items-center p-10 lg:flex">
            <HeroNetwork />
          </div>
        )}

        {/* Status tag, top right */}
        <div className="absolute top-24 right-[max(5vw,16px)] z-[2] hidden sm:block">
          <div className="flex items-center gap-2.5 rounded-xl border border-[#16130f14] bg-[#fbf8f2cc] px-3.5 py-2.5 font-mono text-[13px] text-[#16130f] shadow-[0_10px_30px_rgb(107_74_42/0.08)] backdrop-blur">
            <span className="size-2 rounded-full bg-[#d9541e]" aria-hidden />
            <span data-film="hud">3 servers · 3 regions · live</span>
          </div>
        </div>

        {CAPTIONS.map((c, i) => (
          <div
            key={i}
            data-film="cap"
            data-a={c.a}
            data-b={c.b}
            className={`absolute bottom-[clamp(40px,11vh,130px)] left-[max(5vw,16px)] z-[2] max-w-[min(640px,90vw)] ${ink}`}
            style={c.first ? undefined : { opacity: 0, pointerEvents: 'none' }}
          >
            {/* Soft cream backing so text stays readable over dark 3D objects. */}
            <div aria-hidden className="absolute -inset-y-24 -right-48 -left-[14vw] -z-10 bg-[radial-gradient(ellipse_70%_60%_at_30%_55%,#f1eadd_45%,#f1eadd00_75%)]" />
            {c.kicker && (
              <p className="mb-3.5 flex items-center gap-2.5 text-sm text-[#4a4137]">
                <span className={`size-2 rounded-full ${c.last ? 'bg-[#16130f]' : 'bg-[#d9541e]'}`} aria-hidden />
                <b className="font-semibold text-[#d9541e]">{c.kicker[0]}</b> {c.kicker[1]}
              </p>
            )}
            {c.first ? (
              <h1 className="mb-5 text-[clamp(50px,7.6vw,118px)] leading-[0.95] font-semibold tracking-[-0.045em]">{c.title}</h1>
            ) : (
              <h2 className="mb-5 text-[clamp(44px,6vw,92px)] leading-[0.95] font-semibold tracking-[-0.045em]">{c.title}</h2>
            )}
            <p className="mb-7 max-w-[29em] text-[clamp(17px,1.35vw,20px)] leading-relaxed text-[#4a4137]">{c.text}</p>
            {c.first && actions}
            {c.last && (
              <div className="flex flex-wrap gap-3">
                <Link
                  href="/assistant"
                  className="inline-flex min-h-11 items-center rounded-full bg-[#16130f] px-5 font-semibold text-[#f3ede2] hover:bg-[#2e2822]"
                >
                  Ask the assistant
                </Link>
                <Link
                  href="#problem"
                  className="inline-flex min-h-11 items-center rounded-full border border-[#16130f38] px-5 font-semibold text-[#16130f] hover:bg-[#16130f0d]"
                >
                  See the platform
                </Link>
              </div>
            )}
          </div>
        ))}

        {/* Labels for the autoencoder stage; positioned from 3D coordinates each frame. */}
        {LABELS.map(([t, s]) => (
          <div
            key={t}
            data-film="label"
            aria-hidden
            className="pointer-events-none absolute top-0 left-0 z-[2] text-center text-sm font-semibold whitespace-nowrap text-[#16130f] opacity-0 after:mx-auto after:mt-1.5 after:block after:h-6 after:w-px after:bg-gradient-to-b after:from-[#16130f] after:to-transparent"
          >
            {t}
            <br />
            <span className="text-[13px] font-normal text-[#6f6558]">{s}</span>
          </div>
        ))}

        {/* Chapter progress, bottom right */}
        <div
          aria-hidden
          className="absolute right-[max(5vw,16px)] bottom-[clamp(40px,11vh,130px)] z-[2] hidden min-w-[220px] flex-col gap-2.5 rounded-2xl border border-[#16130f14] bg-[#fbf8f2cc] px-4.5 py-4 shadow-[0_10px_30px_rgb(107_74_42/0.08)] backdrop-blur md:flex"
        >
          {CHAPTERS.map((ch, i) => (
            <div key={ch.label}>
              <div data-film="chapter" data-a={ch.a} data-b={ch.b} className="flex justify-between gap-3.5 text-sm text-[#8c8173] data-[on=true]:text-[#16130f]">
                <span>{ch.label}</span>
                <span>0{i + 1}</span>
              </div>
              <div className="mt-2.5 h-0.5 overflow-hidden rounded bg-[#16130f1a]">
                <i data-film="bar" className="block h-0.5 w-0 bg-[#16130f]" />
              </div>
            </div>
          ))}
          <p className="mt-1 text-[11px] text-[#8c8173]">Sample data</p>
        </div>

        <div
          data-film="hint"
          aria-hidden
          className="absolute bottom-4 left-1/2 z-[2] flex -translate-x-1/2 flex-col items-center gap-1.5 text-[13px] text-[#8c8173] motion-reduce:hidden"
        >
          Scroll
          <i className="block h-7 w-px bg-gradient-to-b from-[#16130f] to-transparent" />
        </div>

        {state === 'loading' && (
          <p className="absolute top-1/2 right-[max(5vw,16px)] z-[2] hidden -translate-y-1/2 text-sm text-[#8c8173] lg:block">Loading the 3D scene…</p>
        )}
      </div>
    </section>
  );
}

type ThreeModule = typeof import('three');
type ReflectorClass = typeof import('three/examples/jsm/objects/Reflector.js').Reflector;
type RoomEnvironmentClass = typeof import('three/examples/jsm/environments/RoomEnvironment.js').RoomEnvironment;

/** Builds the scene inside `root` and returns a function that stops it and frees the GPU memory. */
function startFilm(root: HTMLElement, T: ThreeModule, Reflector: ReflectorClass, RoomEnvironment: RoomEnvironmentClass): () => void {
  const V = T.Vector3;
  const L = (a: number, b: number, t: number) => a + (b - a) * t;
  const cl = (x: number) => Math.min(1, Math.max(0, x));
  const ease = (x: number) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
  const seg = (p: number, a: number, b: number) => ease(cl((p - a) / (b - a)));
  const q1 = <E extends Element>(name: string) => root.querySelector<E>(`[data-film="${name}"]`)!;
  const qa = <E extends Element>(name: string) => [...root.querySelectorAll<E>(`[data-film="${name}"]`)];

  const RM = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const cv = q1<HTMLCanvasElement>('canvas');
  const dip = q1<HTMLDivElement>('dip');
  const hudEl = q1<HTMLSpanElement>('hud');
  const hint = q1<HTMLDivElement>('hint');
  const caps = qa<HTMLDivElement>('cap');
  const chapters = qa<HTMLDivElement>('chapter');
  const bars = qa<HTMLElement>('bar');
  const lbls = qa<HTMLDivElement>('label');

  // The colours and lights were tuned without colour management (raw hex values, then an
  // sRGB output), so keep that behaviour for this scene.
  T.ColorManagement.enabled = false;
  const R = new T.WebGLRenderer({ canvas: cv, antialias: true, powerPreference: 'high-performance' });
  R.setPixelRatio(Math.min(devicePixelRatio, 1.5));
  // The prototype rendered through a post-processing pass, which skipped tone mapping; match it.
  R.toneMapping = T.NoToneMapping;
  const scene = new T.Scene();
  const bg = new T.Color(0xf1eadd).convertSRGBToLinear();
  scene.background = bg;
  const fog = new T.Fog(bg.clone(), 10, 48);
  scene.fog = fog;
  const pm = new T.PMREMGenerator(R);
  const envTex = pm.fromScene(new RoomEnvironment(), 0.04).texture;
  const cam = new T.PerspectiveCamera(36, 1, 0.05, 200);

  const std = (c: number, m: number, r: number, env = 0.35) => {
    const x = new T.MeshStandardMaterial({ color: c, metalness: m, roughness: r });
    x.envMapIntensity = env;
    return x;
  };
  const glow = (c: number, o = 1) => new T.MeshBasicMaterial({ color: c, transparent: o < 1, opacity: o, toneMapped: false });
  const ORANGE = 0xd9541e;
  // Lights lost three.js's old built-in scaling (r155), so the tuned values are multiplied here.
  const PI = Math.PI;

  /* ---------- shared: lights, floor, warp streaks, dust ---------- */
  scene.add(new T.HemisphereLight(0xf3e6d2, 0x3a2e22, 0.5));
  const key = new T.DirectionalLight(0xfff1e0, 1.4);
  key.position.set(-5, 8, 6);
  scene.add(key);
  const redL = new T.PointLight(ORANGE, 0, 3.2, 2);
  scene.add(redL);
  const floor = new Reflector(new T.PlaneGeometry(80, 80), { clipBias: 0.003, textureWidth: 1024, textureHeight: 1024, color: 0xc9bfae });
  floor.rotation.x = -PI / 2;
  scene.add(floor);
  const floorTint = new T.Mesh(
    new T.PlaneGeometry(80, 80),
    new T.MeshBasicMaterial({ color: bg.clone(), transparent: true, opacity: 0.7, depthWrite: false }),
  );
  floorTint.rotation.x = -PI / 2;
  floorTint.position.y = 0.004;
  scene.add(floorTint);
  const wp: number[] = [];
  for (let i = 0; i < 420; i++) {
    const a = Math.random() * 6.283, r = 0.6 + Math.random() * 3.2, z = -Math.random() * 30 - 2, l = 1 + Math.random() * 4;
    wp.push(Math.cos(a) * r, Math.sin(a) * r, z, Math.cos(a) * r, Math.sin(a) * r, z - l);
  }
  const warpG = new T.BufferGeometry();
  warpG.setAttribute('position', new T.Float32BufferAttribute(wp, 3));
  const warpM = new T.LineBasicMaterial({ color: 0x16130f, transparent: true, opacity: 0, toneMapped: false });
  const warp = new T.LineSegments(warpG, warpM);
  scene.add(warp);
  const dp: number[] = [];
  for (let i = 0; i < 900; i++) dp.push((Math.random() - 0.5) * 40, Math.random() * 12, (Math.random() - 0.5) * 60);
  const dustG = new T.BufferGeometry();
  dustG.setAttribute('position', new T.Float32BufferAttribute(dp, 3));
  const dust = new T.Points(dustG, new T.PointsMaterial({ color: 0x9c8f7b, size: 0.03, transparent: true, opacity: 0.5 }));
  scene.add(dust);

  /* ---------- 01 fleet: globe ---------- */
  const G = new T.Group();
  scene.add(G);
  const RAD = 2.4;
  const ll = (la: number, lo: number, r = RAD) => {
    const a = (la * PI) / 180, b = (lo * PI) / 180;
    return new V(r * Math.cos(a) * Math.sin(b), r * Math.sin(a), r * Math.cos(a) * Math.cos(b));
  };
  G.add(new T.Mesh(new T.SphereGeometry(RAD * 0.99, 96, 96), std(0x0b0d10, 0.3, 0.8, 0.06)));
  {
    const P: number[] = [], N = 22000;
    for (let i = 0; i < N; i++) {
      const y = 1 - (2 * (i + 0.5)) / N, r = Math.sqrt(1 - y * y), th = i * 2.39996, x = Math.cos(th) * r, z = Math.sin(th) * r;
      const n = Math.sin(x * 3.1 + 1) * Math.cos(z * 2.7) + Math.sin(y * 4.2 + x * 1.3) + 0.35 * Math.sin(x * 9 + z * 7);
      if (n > 0.25) P.push(x * RAD, y * RAD, z * RAD);
    }
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(P, 3));
    G.add(new T.Points(g, new T.PointsMaterial({ color: 0xaab3be, size: 0.014 })));
  }
  for (let la = -60; la <= 60; la += 30) {
    const c: InstanceType<typeof V>[] = [];
    for (let lo = 0; lo <= 360; lo += 4) c.push(ll(la, lo, RAD * 1.002));
    G.add(new T.Line(new T.BufferGeometry().setFromPoints(c), new T.LineBasicMaterial({ color: 0x2a3038, transparent: true, opacity: 0.6 })));
  }
  const atmM = new T.ShaderMaterial({
    transparent: true,
    side: T.BackSide,
    depthWrite: false,
    uniforms: { c: { value: new T.Color(0x9fb6d0) }, k: { value: 1 } },
    vertexShader: 'varying vec3 n;void main(){n=normalize(normalMatrix*normal);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader: 'uniform vec3 c;uniform float k;varying vec3 n;void main(){float i=pow(.7-dot(n,vec3(0,0,1.)),3.);gl_FragColor=vec4(c*i*.28*k,i*.28*k);}',
  });
  G.add(new T.Mesh(new T.SphereGeometry(RAD * 1.16, 64, 64), atmM));
  const SV = [
    [33.7, 73],
    [51.5, -0.1],
    [40.7, -74],
  ].map(([la, lo]) => {
    const p = ll(la, lo);
    const dot = new T.Mesh(new T.SphereGeometry(0.045, 16, 16), glow(0xffffff));
    dot.position.copy(p);
    G.add(dot);
    const beam = new T.Mesh(new T.CylinderGeometry(0.008, 0.008, 0.9, 8), glow(0x16130f, 0.8));
    beam.position.copy(p.clone().setLength(RAD + 0.45));
    beam.quaternion.setFromUnitVectors(new V(0, 1, 0), p.clone().normalize());
    G.add(beam);
    const ring = new T.Mesh(new T.RingGeometry(0.08, 0.095, 48), glow(0xffffff, 1));
    ring.material.side = T.DoubleSide;
    ring.position.copy(p.clone().multiplyScalar(1.003));
    ring.lookAt(p.clone().multiplyScalar(2));
    G.add(ring);
    return { p, dot, beam, ring };
  });
  const shield = new T.Mesh(new T.SphereGeometry(0.38, 32, 32), glow(ORANGE, 0));
  shield.material.depthWrite = false;
  shield.position.copy(SV[0].p);
  G.add(shield);
  const mkArc = (a: InstanceType<typeof V>, b: InstanceType<typeof V>, red: boolean) => {
    const mid = a.clone().add(b).multiplyScalar(0.5);
    mid.setLength(RAD * (1.2 + a.distanceTo(b) * 0.13));
    const c = new T.QuadraticBezierCurve3(a, mid, b);
    const tube = new T.Mesh(new T.TubeGeometry(c, 64, red ? 0.007 : 0.004, 6, false), glow(red ? ORANGE : 0x8a7d6b, 0));
    G.add(tube);
    const pk = [0, 1, 2].map(() => {
      const m = new T.Mesh(new T.SphereGeometry(red ? 0.03 : 0.02, 10, 10), glow(red ? 0xf07a3c : 0xf3ede2, 0));
      G.add(m);
      return m;
    });
    return { c, tube, pk, red, o: Math.random() };
  };
  const arcs: ReturnType<typeof mkArc>[] = [];
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) if (i !== j) arcs.push(mkArc(SV[i].p, SV[j].p, false));
  const AT = [
    [55.7, 37.6], [1.3, 103.8], [-23.5, -46.6], [52.5, 13.4], [35.7, 139.7], [6.5, 3.4], [19.4, -99.1], [-33.9, 151.2],
  ];
  AT.forEach(([la, lo]) => arcs.push(mkArc(ll(la, lo), SV[0].p, true)));
  const srcs = AT.map(([la, lo]) => {
    const m = new T.Mesh(new T.SphereGeometry(0.035, 10, 10), glow(ORANGE, 0));
    m.position.copy(ll(la, lo));
    G.add(m);
    return m;
  });
  const sp_: number[] = [];
  for (let i = 0; i < 1600; i++) {
    const v = new V(Math.random() - 0.5, Math.random() - 0.5, Math.random() - 0.5).normalize().multiplyScalar(30 + Math.random() * 30);
    sp_.push(v.x, v.y, v.z);
  }
  const stG = new T.BufferGeometry();
  stG.setAttribute('position', new T.Float32BufferAttribute(sp_, 3));
  const stars = new T.Points(stG, new T.PointsMaterial({ color: 0xc2b6a2, size: 0.05 }));
  scene.add(stars);
  const scan = new T.Mesh(new T.TorusGeometry(RAD * 1.015, 0.004, 6, 160), glow(ORANGE, 0.55));
  G.add(scan);
  const face = SV[0].p.clone().normalize(), gY = -Math.atan2(face.x, face.z), gX = Math.asin(face.y);

  /* ---------- 02 data centre ---------- */
  const DC = new T.Group();
  scene.add(DC);
  const metal = std(0x111317, 0.9, 0.3, 0.75), dark = std(0x0d0e11, 0.7, 0.4, 0.6);
  const canvasTex = (c: HTMLCanvasElement) => {
    const t = new T.CanvasTexture(c);
    t.colorSpace = T.SRGBColorSpace;
    return t;
  };
  const vc = document.createElement('canvas');
  vc.width = 256;
  vc.height = 32;
  {
    const g = vc.getContext('2d')!;
    g.fillStyle = '#16181c';
    g.fillRect(0, 0, 256, 32);
    g.fillStyle = '#040506';
    for (let x = 40; x < 200; x += 6) g.fillRect(x, 8, 3, 16);
    g.fillStyle = '#2c3037';
    g.fillRect(0, 0, 256, 2);
  }
  const face2 = new T.MeshStandardMaterial({ map: canvasTex(vc), metalness: 0.75, roughness: 0.4 });
  face2.envMapIntensity = 0.4;
  const box = (w: number, h: number, d: number, m: InstanceType<typeof T.Material>, x: number, y: number, z: number, p: InstanceType<typeof T.Object3D>) => {
    const o = new T.Mesh(new T.BoxGeometry(w, h, d), m);
    o.position.set(x, y, z);
    p.add(o);
    return o;
  };
  const RW = 2.2, RH = 4.6, RD = 1.7, BAD = 6;
  const rack = new T.Group();
  DC.add(rack);
  box(RW, RH, 0.06, metal, 0, RH / 2, -RD / 2, rack);
  box(0.08, RH, RD, metal, -RW / 2, RH / 2, 0, rack);
  box(0.08, RH, RD, metal, RW / 2, RH / 2, 0, rack);
  box(RW, 0.08, RD, metal, 0, RH, 0, rack);
  box(RW, 0.12, RD, metal, 0, 0.06, 0, rack);
  const blades: InstanceType<typeof T.Group>[] = [];
  const strips: InstanceType<typeof T.MeshBasicMaterial>[] = [];
  for (let i = 0; i < 10; i++) {
    const b = new T.Group();
    b.position.set(0, 0.35 + i * 0.42, 0);
    rack.add(b);
    box(RW - 0.32, 0.34, RD - 0.25, dark, 0, 0, -0.05, b);
    box(RW - 0.28, 0.34, 0.04, face2, 0, 0, RD / 2 - 0.18, b);
    const bad = i === BAD;
    const lm = glow(bad ? ORANGE : 0xe8eef6);
    for (let k = 0; k < 3; k++) box(0.05, 0.05, 0.02, lm, RW / 2 - 0.32 - k * 0.1, 0.08, RD / 2 - 0.155, b);
    const sm = glow(bad ? ORANGE : 0x7f93aa);
    box(0.5, 0.022, 0.02, sm, -0.55, -0.1, RD / 2 - 0.155, b);
    blades.push(b);
    strips.push(sm);
  }
  const door = (side: number) => {
    const pv = new T.Group();
    pv.position.set((side * RW) / 2, RH / 2, RD / 2);
    rack.add(pv);
    const dc = document.createElement('canvas');
    dc.width = 128;
    dc.height = 256;
    const g = dc.getContext('2d')!;
    g.fillStyle = '#121418';
    g.fillRect(0, 0, 128, 256);
    g.fillStyle = '#030405';
    for (let y = 10; y < 246; y += 7)
      for (let x = 10 + (y % 14 ? 0 : 3); x < 118; x += 7) {
        g.beginPath();
        g.arc(x, y, 2, 0, 7);
        g.fill();
      }
    const m = new T.Mesh(new T.BoxGeometry(RW / 2, RH, 0.05), new T.MeshStandardMaterial({ map: canvasTex(dc), metalness: 0.8, roughness: 0.35 }));
    m.material.envMapIntensity = 0.45;
    m.position.x = (-side * RW) / 4;
    pv.add(m);
    return pv;
  };
  const dl = door(-1), dr = door(1);
  const AN = 26, aisle = new T.InstancedMesh(new T.BoxGeometry(RW, RH, RD), metal, AN), o3 = new T.Object3D(), lp: number[] = [], lr: number[] = [];
  for (let i = 0; i < AN; i++) {
    const side = i % 2 ? 1 : -1, z = 5 + Math.floor(i / 2) * 2.35;
    o3.position.set(side * 4.3, RH / 2, z);
    o3.rotation.set(0, (-side * PI) / 2, 0);
    o3.updateMatrix();
    aisle.setMatrixAt(i, o3.matrix);
    for (let r = 0; r < 10; r++) for (let c = 0; c < 3; c++) (Math.random() < 0.035 ? lr : lp).push(side * (4.3 - RD / 2 - 0.01), 0.4 + r * 0.42, z - 0.7 + c * 0.12);
  }
  DC.add(aisle);
  const pts = (arr: number[], color: number, size: number) => {
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(arr, 3));
    return new T.Points(g, new T.PointsMaterial({ color, size, toneMapped: false, transparent: true }));
  };
  const ledA = pts(lp, 0xcfe0ff, 0.045);
  const ledR = pts(lr, ORANGE, 0.06);
  DC.add(ledA, ledR);
  for (const x of [-1.4, 1.4]) box(0.08, 0.04, 36, glow(0x16130f), x, 7.2, 18, DC);
  for (let z = 4; z < 34; z += 4) box(5.6, 0.06, 0.06, glow(0x6b7380), 0, 7.25, z, DC);
  const slit = new T.Mesh(new T.PlaneGeometry(9, 0.18), glow(ORANGE));
  slit.position.set(0, 0.09, -3.2);
  DC.add(slit);
  const wall = new T.Mesh(new T.PlaneGeometry(10, 7), new T.MeshBasicMaterial({ color: 0xe7decd }));
  wall.position.set(0, 3.5, -3.25);
  DC.add(wall);
  const glowW = new T.Mesh(
    new T.PlaneGeometry(10, 2.2),
    new T.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      vertexShader: 'varying vec2 u;void main(){u=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
      fragmentShader: 'varying vec2 u;void main(){float a=pow(1.-u.y,3.)*(1.-pow(abs(u.x-.5)*2.,2.));gl_FragColor=vec4(vec3(.55,.62,.75)*a,a);}',
    }),
  );
  glowW.position.set(0, 1.1, -3.2);
  DC.add(glowW);
  for (const x of [-2.4, 2.4]) {
    const l = new T.PointLight(0xffd2a8, 2.4 * PI * 4, 9, 2);
    l.position.set(x, 3.2, -2.2);
    DC.add(l);
  }
  const topL = new T.SpotLight(0xffffff, 1.3 * PI * 6, 14, 0.5, 0.6, 1.5);
  topL.position.set(0, 9, 4);
  topL.target.position.set(0, 2, 0);
  DC.add(topL, topL.target);
  // Live sparkline screens on three servers; db-01's goes orange and jagged during the anomaly.
  const screens = [2, 6, 8].map((i) => {
    const c = document.createElement('canvas');
    c.width = 256;
    c.height = 64;
    const tx = canvasTex(c);
    const m = new T.Mesh(new T.PlaneGeometry(0.56, 0.14), new T.MeshBasicMaterial({ map: tx, toneMapped: false }));
    m.position.set(0.12, 0, RD / 2 - 0.155 + 0.012);
    blades[i].add(m);
    return { g: c.getContext('2d')!, tx, bad: i === BAD, h: Array.from({ length: 48 }, (_, k) => 0.35 + 0.1 * Math.sin(k * 0.6 + i)) };
  });
  let scrT = 0;
  const drawScreens = (bO: number, t: number) => {
    for (const s of screens) {
      const g = s.g;
      s.h.shift();
      let v = 0.35 + 0.08 * Math.sin(t * 2 + 48) + 0.05 * (Math.random() - 0.5);
      if (s.bad && bO > 0.2) v = 0.55 + 0.35 * Math.random();
      s.h.push(v);
      g.fillStyle = '#050608';
      g.fillRect(0, 0, 256, 64);
      g.strokeStyle = s.bad && bO > 0.2 ? '#e8652a' : '#cfe0ff';
      g.lineWidth = 3;
      g.beginPath();
      s.h.forEach((y, k) => (k ? g.lineTo(8 + k * 5, 58 - y * 52) : g.moveTo(8, 58 - y * 52)));
      g.stroke();
      g.fillStyle = g.strokeStyle;
      g.font = 'bold 16px monospace';
      g.fillText(s.bad ? 'db-01' : 'ok', 200, 20);
      s.tx.needsUpdate = true;
    }
  };
  const shaftM = new T.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: T.AdditiveBlending,
    side: T.DoubleSide,
    vertexShader: 'varying vec2 u;void main(){u=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader: 'varying vec2 u;void main(){float a=pow(u.y,2.2)*.028*(.6+.4*sin(u.x*40.));gl_FragColor=vec4(vec3(.75,.82,1.)*a,a);}',
  });
  for (const z of [7, 15, 23, 31])
    for (const x of [-1.4, 1.4]) {
      const sh = new T.Mesh(new T.CylinderGeometry(0.12, 1.5, 7, 40, 1, true), shaftM);
      sh.position.set(x, 3.6, z);
      DC.add(sh);
    }
  for (const x of [-1.7, 1.7]) box(0.025, 0.01, 34, glow(0xb9ad99), x, 0.012, 17, DC);
  const LN = 180, lanePos = new Float32Array(LN * 3), laneSp: number[] = [];
  for (let i = 0; i < LN; i++) {
    lanePos[i * 3] = i % 2 ? 1.7 : -1.7;
    lanePos[i * 3 + 1] = 0.03;
    lanePos[i * 3 + 2] = Math.random() * 34;
    laneSp.push(2 + Math.random() * 4);
  }
  const laneG = new T.BufferGeometry();
  laneG.setAttribute('position', new T.BufferAttribute(lanePos, 3));
  const lanes = new T.Points(laneG, new T.PointsMaterial({ color: 0x16130f, size: 0.07, toneMapped: false, transparent: true }));
  DC.add(lanes);
  const pulse = new T.Mesh(new T.TorusGeometry(0.55, 0.01, 8, 80), glow(ORANGE, 0));
  pulse.material.transparent = true;
  DC.add(pulse);

  /* ---------- 03 model: LSTM autoencoder ---------- */
  const MG = new T.Group();
  MG.position.set(0.6, 2.5, 0);
  scene.add(MG);
  const C = 20, F = 9, D = 5, N = C * F * D, cube = new T.BoxGeometry(0.1, 0.1, 0.1);
  const okM = std(0xffffff, 0.55, 0.35, 0.5);
  const badM = new T.MeshStandardMaterial({ color: 0x404448, emissive: ORANGE, emissiveIntensity: 0, metalness: 0.6, roughness: 0.3 });
  type Vec = InstanceType<typeof V>;
  const P0: Vec[] = [], PA: Vec[] = [], PC: Vec[] = [], PD: Vec[] = [], PE: Vec[] = [], CC: number[] = [], FF: number[] = [], DD: number[] = [];
  const badIdx: number[] = [], okIdx: number[] = [];
  const inShield = (x: number, y: number) => y <= 1 - 0.08 * x * x && (y >= 0 ? Math.abs(x) <= 1 : Math.abs(x) <= 1 - Math.pow(-y / 1.3, 1.6));
  const ckPt = (u: number): [number, number] => {
    const a = Math.hypot(0.38, 0.43), b = Math.hypot(0.64, 0.8), d = u * (a + b);
    if (d < a) return [L(-0.5, -0.12, d / a), L(0.05, -0.38, d / a)];
    const k = (d - a) / b;
    return [L(-0.12, 0.52, k), L(-0.38, 0.42, k)];
  };
  let nb = 0;
  for (let i = 0; i < N; i++) {
    const c = i % C, f = Math.floor(i / C) % F, d = Math.floor(i / (C * F));
    CC.push(c);
    FF.push(f);
    DD.push(d);
    P0.push(new V((Math.random() - 0.5) * 0.3, (Math.random() - 0.5) * 0.3, (Math.random() - 0.5) * 0.3));
    const u = Math.random() * 6.283, v = Math.acos(2 * Math.random() - 1), r = 1.2 + Math.random() * 1.9;
    PA.push(new V(r * Math.sin(v) * Math.cos(u), r * Math.cos(v) * 0.75, r * Math.sin(v) * Math.sin(u)));
    const val = Math.sin(c * 0.45 + f) * 0.32 + Math.sin(c * 0.15 + f * 2) * 0.18;
    PC.push(new V((c - C / 2) * 0.25, val + (d - 2) * 0.035, (f - 4) * 0.28));
    const an = c >= 13 && c <= 16 && (f === 2 || f === 5);
    (an ? badIdx : okIdx).push(i);
    PD.push(new V((c - C / 2) * 0.25, an ? val + 1.25 + Math.sin(c + d) * 0.25 : val * 0.9, (f - 4) * 0.28));
    if (an) {
      const [x, y] = ckPt((nb >> 1) / 19);
      PE.push(new V(x * 1.75, y * 1.75, 0.22 + (nb % 2) * 0.1));
      nb++;
    } else {
      let x: number, y: number;
      do {
        x = Math.random() * 2 - 1;
        y = Math.random() * 2.3 - 1.3;
      } while (!inShield(x, y));
      PE.push(new V(x * 1.75, y * 1.75, (d - 2) * 0.08 - 0.12));
    }
  }
  const okMesh = new T.InstancedMesh(cube, okM, okIdx.length), badMesh = new T.InstancedMesh(cube, badM, badIdx.length);
  MG.add(okMesh, badMesh);
  const okCol = new T.Color(), cA = new T.Color(0x9a8d7a), cB = new T.Color(0x1f1b17);
  for (let j = 0; j < okIdx.length; j++) okMesh.setColorAt(j, cA);
  const thr = new T.Mesh(new T.PlaneGeometry(5.4, 2.8), glow(ORANGE, 0));
  thr.material.side = T.DoubleSide;
  thr.material.depthWrite = false;
  thr.rotation.x = -PI / 2;
  thr.position.y = 0.75;
  MG.add(thr);
  const thrE = new T.LineSegments(new T.EdgesGeometry(thr.geometry), new T.LineBasicMaterial({ color: ORANGE, transparent: true, opacity: 0, toneMapped: false }));
  thr.add(thrE);
  const halo = new T.Mesh(new T.RingGeometry(2.25, 2.29, 128), glow(ORANGE, 0));
  halo.material.side = T.DoubleSide;
  MG.add(halo);
  const tmp = new V(), oo = new T.Object3D(), hp = new V(), pv = new V();
  const lblP = [new V(-2.6, 1.15, 0), new V(0, 0.55, 0), new V(2.6, 1.15, 0)];

  // Give each material the environment map directly: with scene.environment, current three.js
  // ignores the per-material envMapIntensity values the look was tuned with.
  scene.traverse((o) => {
    const m = (o as InstanceType<typeof T.Mesh>).material;
    if (m instanceof T.MeshStandardMaterial) m.envMap = envTex;
  });

  /* ---------- runtime ---------- */
  let low = false;
  const size = () => {
    const w = cv.clientWidth, h = cv.clientHeight;
    if (!w || !h) return;
    R.setSize(w, h, false);
    cam.aspect = w / h;
    // Portrait phones: a wider lens keeps the globe, rack and cubes in frame.
    cam.fov = cam.aspect < 1 ? 52 : cam.aspect < 1.4 ? 42 : 36;
    cam.updateProjectionMatrix();
  };
  const ro = new ResizeObserver(size);
  ro.observe(cv);
  size();
  const capKids = caps.map((c) => [...c.children].filter((k) => !k.hasAttribute('aria-hidden')) as HTMLElement[]);
  const prog = () => {
    const r = root.getBoundingClientRect(), s = r.height - innerHeight;
    return s > 0 ? cl(-r.top / s) : 0;
  };
  let sp = RM ? 0.02 : prog(), pt = performance.now(), px = 0, py = 0, mx = 0, my = 0, vis = true, lastHud = '', fc = 0, ft = 0, raf = 0;
  const t0 = pt;
  const onMove = (e: PointerEvent) => {
    mx = (e.clientX / innerWidth) * 2 - 1;
    my = (e.clientY / innerHeight) * 2 - 1;
  };
  addEventListener('pointermove', onMove, { passive: true });
  const io = new IntersectionObserver((e) => {
    vis = e[0].isIntersecting;
  });
  io.observe(root);
  const look = new V(), camP = new V();
  const hud = (s: string) => {
    if (s !== lastHud) {
      lastHud = s;
      hudEl.textContent = s;
    }
  };
  const setVis = (g: boolean, dc: boolean, m: boolean) => {
    G.visible = stars.visible = g;
    DC.visible = dc;
    floor.visible = floorTint.visible = dc || m;
    MG.visible = m;
    dust.visible = dc || m;
  };

  const globe = (q: number, t: number) => {
    setVis(true, false, false);
    fog.near = 10;
    fog.far = 48;
    const traffic = seg(q, 0.05, 0.3), atk = seg(q, 0.28, 0.62), zoom = seg(q, 0.62, 1), turn = seg(q, 0, 0.66);
    G.rotation.set(L(0.3, gX, turn), L(-1.1 + t * 0.04 * (1 - turn), gY, turn), 0);
    for (const a of arcs) {
      a.tube.material.opacity = a.red ? atk * 0.95 : 0.18 + 0.5 * traffic;
      a.pk.forEach((m, j) => {
        m.position.copy(a.c.getPoint((t * (a.red ? 0.42 : 0.2) + a.o + j / 3) % 1));
        m.material.opacity = a.red ? atk : traffic;
      });
    }
    srcs.forEach((s, i) => {
      s.material.opacity = atk;
      s.scale.setScalar(1 + 0.4 * Math.sin(t * 5 + i));
    });
    SV.forEach((s, i) => {
      const c = i === 0 && atk > 0.05 ? ORANGE : 0xffffff;
      s.dot.material.color.set(c);
      s.beam.material.color.set(i === 0 && atk > 0.05 ? ORANGE : 0x16130f);
      s.ring.material.color.set(c);
      const ph = (t * 0.7 + i * 0.33) % 1;
      s.ring.scale.setScalar(1 + ph * 2.2);
      s.ring.material.opacity = 1 - ph;
    });
    shield.material.opacity = atk * (0.14 + 0.08 * Math.sin(t * 4));
    scan.rotation.set(PI / 2 + Math.sin(t * 0.4) * 0.9, t * 0.25, 0);
    scan.material.opacity = 0.15 + 0.3 * traffic;
    atmM.uniforms.k.value = 1 - zoom * 0.6;
    const d = L(13, RAD + 0.5, ease(zoom)), ox = L(-2.5, 0, ease(zoom));
    camP.set(ox + px * 0.35, L(0.6, 0, zoom) - py * 0.25, d);
    look.set(L(-2.25, 0, ease(zoom)), L(0.15, 0, zoom), 0);
    hud(atk > 0.4 ? 'ssh brute force → web-01 · 47 attempts' : '3 servers · 3 regions · live');
    redL.intensity = 0;
  };

  const datacentre = (q: number, t: number) => {
    setVis(false, true, false);
    fog.near = 6;
    fog.far = 34;
    const fly = seg(q, 0, 0.32), dO = seg(q, 0.26, 0.5), bO = seg(q, 0.46, 0.74), push = seg(q, 0.78, 1);
    dl.rotation.y = -dO * 2.75;
    dr.rotation.y = dO * 2.75;
    blades.forEach((b, i) => {
      b.position.z = i === BAD ? bO * 1.1 : bO * 0.16 * Math.sin(i * 1.7 + 1) ** 2;
    });
    const by = blades[BAD].position.y, beat = 0.5 + 0.5 * Math.sin(t * 5);
    strips[BAD].color.setRGB(1, 0.23 + 0.2 * beat * bO, 0.19);
    redL.position.set(0, by + 0.25, RD / 2 + 0.5 + bO);
    redL.intensity = (0.6 + 2.2 * beat) * (0.25 + bO * 2.4) * PI;
    pulse.position.set(0, by, RD / 2 + bO * 1.1 + 0.05);
    const ph = (t * 0.8) % 1;
    pulse.scale.setScalar(1 + ph * 2.6);
    pulse.material.opacity = (1 - ph) * bO;
    ledA.material.size = 0.045 + 0.008 * Math.sin(t * 3);
    for (let i = 0; i < LN; i++) {
      let z = lanePos[i * 3 + 2] - laneSp[i] * 0.016;
      if (z < 0) z += 34;
      lanePos[i * 3 + 2] = z;
    }
    laneG.attributes.position.needsUpdate = true;
    lanes.material.color.setRGB(L(0.09, 0.85, bO), L(0.08, 0.33, bO), L(0.06, 0.12, bO));
    if (t - scrT > 0.12) {
      scrT = t;
      drawScreens(bO, t);
    }
    ledR.material.opacity = 0.5 + 0.5 * Math.sin(t * 7);
    let x = L(0, 1.1, fly), y = L(1.6, 2.4, fly), z = L(27, 8.8, fly), lx = L(0, -1.3, fly), ly = L(3.4, 2.5, fly);
    if (q > 0.32) {
      const o = seg(q, 0.32, 0.78);
      x = L(1.1, 1.6, o);
      y = L(2.4, by + 0.45, o);
      z = L(8.8, 6.6, o);
      lx = L(-1.3, -1.5, o);
      ly = L(2.5, by, o);
    }
    if (push > 0) {
      x = L(x, 0, push);
      y = L(y, by + 0.06, push);
      z = L(z, RD / 2 + bO * 1.1 + 0.45, push);
      lx = L(lx, 0, push);
      ly = L(ly, by, push);
    }
    camP.set(x + px * 0.3 * (1 - push), y - py * 0.2 * (1 - push), z);
    look.set(lx, ly, 0);
    hud(bO > 0.3 ? 'rack-2 / db-01 · anomaly 0.0841' : 'rack-2 · 10 hosts · agents reporting');
  };

  const model = (q: number, t: number) => {
    setVis(false, false, true);
    fog.near = 8;
    fog.far = 36;
    const s0 = seg(q, 0, 0.1), s1 = seg(q, 0.08, 0.2), s2 = seg(q, 0.24, 0.38), s3 = seg(q, 0.56, 0.72), s4 = seg(q, 0.82, 1);
    const flow = t * 0.06;
    const place = (i: number, mesh: InstanceType<typeof T.InstancedMesh>, j: number, bad: boolean) => {
      const c = CC[i], f = FF[i], d = DD[i];
      const uu = ((c + 0.5) / C + flow) % 1, hx = (uu - 0.5) * 5.4, w = 0.16 + Math.pow(Math.abs(hx) / 2.7, 1.5) * 1.05;
      hp.set(hx, ((f - 4) / 4) * w, ((d - 2) / 2) * w * 0.9);
      tmp.copy(P0[i]).lerp(PA[i], s0).lerp(PC[i], s1).lerp(hp, s2).lerp(PD[i], s3).lerp(PE[i], s4);
      const wob = (1 - s1) * s0;
      tmp.x += Math.sin(t * 0.7 + i) * 0.05 * wob;
      tmp.y += Math.cos(t * 0.6 + i * 1.3) * 0.05 * wob;
      if (s1 > 0 && s2 < 1) tmp.y += Math.sin(t * 1.3 + c * 0.4) * 0.025 * s1;
      oo.position.copy(tmp);
      oo.rotation.set((1 - s1) * (t * 0.4 + i), (1 - s1) * i, 0);
      oo.scale.setScalar(bad ? 1 + s3 * (1 - s4) * 0.3 + 0.08 * Math.sin(t * 6) * s3 * (1 - s4) + s4 * 0.25 : 1 - s2 * (1 - s3) * 0.25);
      oo.updateMatrix();
      mesh.setMatrixAt(j, oo.matrix);
    };
    okCol.copy(cA).lerp(cB, s1 * 0.7 + s2 * 0.3).lerp(cA, s3 * 0.35 * (1 - s4)).lerp(cB, s4 * 0.6);
    okIdx.forEach((i, j) => {
      place(i, okMesh, j, false);
      okMesh.setColorAt(j, okCol);
    });
    badIdx.forEach((i, j) => place(i, badMesh, j, true));
    const rk = s3 * (1 - s4);
    badM.emissive.setRGB(0.85, 0.33, 0.12);
    badM.emissiveIntensity = rk * (0.38 + 0.18 * Math.sin(t * 5)) + s4 * (0.22 + 0.05 * Math.sin(t * 2));
    badM.color.setRGB(L(L(0.2, 0.85, s3), 0.85, s4), L(L(0.18, 0.33, s3), 0.33, s4), L(L(0.15, 0.12, s3), 0.12, s4));
    okMesh.instanceMatrix.needsUpdate = badMesh.instanceMatrix.needsUpdate = true;
    if (okMesh.instanceColor) okMesh.instanceColor.needsUpdate = true;
    MG.position.x = L(0.6, cam.aspect < 1.5 ? -0.2 : 0.45, s2 * (1 - s3));
    MG.rotation.y = L(L(L(L(t * 0.12, -0.32, s1), -0.12, s2), -0.32, s3), 0.18 + Math.sin(t * 0.5) * 0.08, s4);
    thr.material.opacity = rk * 0.006;
    thrE.material.opacity = rk * 0.7;
    halo.material.opacity = s4 * 0.35;
    halo.scale.setScalar(1 + 0.03 * Math.sin(t * 1.5));
    redL.position.set(0.9, 4.2, 0);
    redL.intensity = rk * (2.2 + 1.4 * Math.sin(t * 5)) * PI;
    const a = seg(q, 0, 0.25), h = s2 * (1 - s3);
    let x = L(-3.6, -3.0, a), y = L(3.0, 3.5, a), z = L(10.5, 8.6, a), lx = L(-2.6, -2.1, a), ly = L(2.5, 2.7, a);
    x = L(x, -1.4, h); y = L(y, 3.3, h); z = L(z, 10.2, h); lx = L(lx, -0.9, h); ly = L(ly, 2.45, h);
    x = L(x, -1.6, s3); y = L(y, 4.4, s3); z = L(z, 8.2, s3); lx = L(lx, -0.9, s3); ly = L(ly, 3.0, s3);
    x = L(x, -2.3, s4); y = L(y, 2.9, s4); z = L(z, 9.6, s4); lx = L(lx, -1.25, s4); ly = L(ly, 2.45, s4);
    camP.set(x + px * 0.35, y - py * 0.25, z);
    look.set(lx, ly, 0);
    // The labels need this frame's camera, so they are placed after it moves (in frame()).
    labelAlpha = h;
    hud(s4 > 0.5 ? 'incident INC-1042 · explained' : s3 > 0.3 ? 'db-01 · reconstruction error 0.0841 > 0.0612' : s2 > 0.4 ? 'encoder → latent → decoder' : 'LSTM autoencoder · 20-step window');
  };
  let labelAlpha = 0;

  const CUTS = [0.27, 0.6];
  const frame = (now: number) => {
    raf = requestAnimationFrame(frame);
    if (!vis) return;
    const dt = Math.min(0.1, (now - pt) / 1000);
    pt = now;
    const t = (now - t0) / 1000;
    const p = RM ? 0.02 : prog();
    sp += (p - sp) * Math.min(1, dt * 4);
    px += (mx - px) * Math.min(1, dt * 2.5);
    py += (my - py) * Math.min(1, dt * 2.5);
    labelAlpha = 0;
    if (sp < CUTS[0]) globe(sp / CUTS[0], t);
    else if (sp < CUTS[1]) datacentre((sp - CUTS[0]) / (CUTS[1] - CUTS[0]), t);
    else model((sp - CUTS[1]) / (1 - CUTS[1]), t);
    cam.position.copy(camP);
    cam.lookAt(look);
    cam.updateMatrixWorld();
    MG.updateMatrixWorld();
    lbls.forEach((l, i) => {
      pv.copy(lblP[i]);
      MG.localToWorld(pv);
      pv.project(cam);
      l.style.opacity = (labelAlpha * (pv.z < 1 ? 1 : 0)).toFixed(2);
      l.style.transform = `translate(${((pv.x * 0.5 + 0.5) * cv.clientWidth).toFixed(0)}px,${((-pv.y * 0.5 + 0.5) * cv.clientHeight).toFixed(0)}px) translate(-50%,-100%)`;
    });
    let dd = 0, ww = 0;
    for (const c of CUTS) {
      const x = Math.abs(sp - c);
      dd = Math.max(dd, 1 - x / 0.022);
      ww = Math.max(ww, 1 - x / 0.06);
    }
    dip.style.opacity = cl(dd).toFixed(3);
    warp.position.copy(cam.position);
    warp.quaternion.copy(cam.quaternion);
    warpM.opacity = cl(ww) * 0.9;
    warp.visible = ww > 0;
    dust.rotation.y = t * 0.01;
    stars.rotation.y = t * 0.003;
    caps.forEach((c, ci) => {
      const a = +c.dataset.a!, b = +c.dataset.b!, f = 0.022;
      const o = a === 0 ? cl((b - sp) / f + 1) : Math.min(cl((sp - a) / f), cl((b - sp) / f));
      c.style.opacity = Math.min(1, o * 1.6).toFixed(3);
      c.style.transform = `translateY(${((1 - o) * 14).toFixed(1)}px)`;
      c.style.pointerEvents = o > 0.5 ? 'auto' : 'none';
      c.setAttribute('aria-hidden', o > 0.5 ? 'false' : 'true');
      capKids[ci].forEach((k, j) => {
        const kk = cl(o * 1.6 - j * 0.12);
        k.style.transform = `translateY(${((1 - kk) * (28 + j * 10)).toFixed(1)}px)`;
        k.style.opacity = kk.toFixed(2);
      });
    });
    chapters.forEach((r, i) => {
      const a = +r.dataset.a!, b = +r.dataset.b!;
      r.dataset.on = String(sp >= a && sp < b);
      bars[i].style.width = `${(cl((sp - a) / (b - a)) * 100).toFixed(1)}%`;
    });
    hint.style.opacity = cl(1 - sp * 40).toFixed(2);
    // Low-power mode: if the first 150 frames average under ~30 fps, render at 1x pixel ratio.
    if (!low && fc < 150) {
      fc++;
      ft += dt;
      if (fc === 150 && ft / 150 > 0.034) {
        low = true;
        R.setPixelRatio(1);
        size();
      }
    }
    R.render(scene, cam);
    // Reduced motion: one still frame is enough.
    if (RM && t > 0.5) cancelAnimationFrame(raf);
  };
  raf = requestAnimationFrame(frame);

  return () => {
    cancelAnimationFrame(raf);
    ro.disconnect();
    io.disconnect();
    removeEventListener('pointermove', onMove);
    scene.traverse((o) => {
      const m = o as InstanceType<typeof T.Mesh>;
      m.geometry?.dispose();
      const mats = Array.isArray(m.material) ? m.material : m.material ? [m.material] : [];
      for (const mat of mats) {
        for (const v of Object.values(mat)) if (v instanceof T.Texture) v.dispose();
        mat.dispose();
      }
    });
    floor.dispose();
    envTex.dispose();
    pm.dispose();
    R.dispose();
    T.ColorManagement.enabled = true;
  };
}
