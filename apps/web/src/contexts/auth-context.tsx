'use client';

import { createContext, useContext, useState, useEffect, ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { apiClient } from '@/lib/api-client';

interface User {
  userId: string;
  email: string;
  role: string;
  organizationId: string;
}

interface AuthContextType {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (email: string, password: string, organizationName: string) => Promise<void>;
  acceptInvitation: (token: string, password: string) => Promise<void>;
  verifyEmail: (token: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const router = useRouter();

  useEffect(() => {
    const token = localStorage.getItem('accessToken');
    if (token) {
      try {
        const payload = JSON.parse(atob(token.split('.')[1]));
        // eslint-disable-next-line react-hooks/set-state-in-effect -- reading localStorage (browser-only, unavailable during SSR) to hydrate initial auth state; this is the correct pattern here, not a derivable-during-render case.
        setUser({ userId: payload.sub, email: payload.email, role: payload.role, organizationId: payload.organizationId });
      } catch {
        localStorage.removeItem('accessToken');
      }
    }
    setLoading(false);
  }, []);

  // Saves the tokens, marks the user as signed in and opens the dashboard. Every way of signing
  // in goes through here, so the app knows about the new session without a page reload.
  function startSession(data: { accessToken: string; refreshToken: string }) {
    localStorage.setItem('accessToken', data.accessToken);
    localStorage.setItem('refreshToken', data.refreshToken);
    const payload = JSON.parse(atob(data.accessToken.split('.')[1]));
    setUser({ userId: payload.sub, email: payload.email, role: payload.role, organizationId: payload.organizationId });
    router.push('/dashboard');
  }

  async function login(email: string, password: string) {
    startSession(await apiClient.post<{ accessToken: string; refreshToken: string }>('/auth/login', { email, password }));
  }

  async function signup(email: string, password: string, organizationName: string) {
    const data = await apiClient.post<
      { accessToken: string; refreshToken: string } | { verificationRequired: true; email: string }
    >('/auth/signup', { email, password, organizationName });
    // With email verification switched on, the API sends a link instead of signing the user in.
    if ('verificationRequired' in data) {
      router.push(`/check-email?email=${encodeURIComponent(data.email)}`);
      return;
    }
    startSession(data);
  }

  async function acceptInvitation(token: string, password: string) {
    startSession(await apiClient.post<{ accessToken: string; refreshToken: string }>('/auth/accept-invitation', { token, password }));
  }

  /** Opens an email verification link: the API confirms the address and signs the user in. */
  async function verifyEmail(token: string) {
    startSession(await apiClient.post<{ accessToken: string; refreshToken: string }>('/auth/verify-email', { token }));
  }

  function logout() {
    localStorage.removeItem('accessToken');
    localStorage.removeItem('refreshToken');
    setUser(null);
    router.push('/login');
  }

  return (
    <AuthContext.Provider value={{ user, loading, login, signup, acceptInvitation, verifyEmail, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within AuthProvider');
  return context;
}