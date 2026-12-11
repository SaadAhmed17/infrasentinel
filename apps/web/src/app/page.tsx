import { redirect } from 'next/navigation';

// The app has no landing page of its own: "/" opens the dashboard, which sends signed-out
// visitors on to /login (see ProtectedRoute).
export default function Home() {
  redirect('/dashboard');
}
