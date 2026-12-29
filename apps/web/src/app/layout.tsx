import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/contexts/auth-context";
import { AppShell } from "@/components/app-shell";

// Downloaded at build time and served by the app itself, so the demo needs no internet.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: "InfraSentinel",
  description: "AI-Augmented Infrastructure Monitoring Platform",
};

// Runs before the page is painted, so a saved dark theme shows without a flash of the light one.
// Light is the default; "theme" in localStorage is written by components/theme-toggle.tsx.
const THEME_SCRIPT = `try{if(localStorage.getItem('theme')==='dark')document.documentElement.classList.add('dark')}catch(e){}`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    // suppressHydrationWarning: the script above may add the "dark" class before React loads.
    // data-scroll-behavior: Next.js turns the smooth scrolling in globals.css off while it
    // changes page, so a new page opens at the top at once instead of scrolling there.
    <html lang="en" className={inter.variable} suppressHydrationWarning data-scroll-behavior="smooth">
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="antialiased">
        <AuthProvider>
          <AppShell>{children}</AppShell>
        </AuthProvider>
      </body>
    </html>
  );
}
