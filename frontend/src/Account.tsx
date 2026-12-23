import { useEffect, useState, type FormEvent } from 'react';
import { createAuthClient } from '@neon/auth';
import { BetterAuthReactAdapter } from '@neon/auth/react/adapters';

const url = import.meta.env.VITE_NEON_AUTH_URL;
const client = url ? createAuthClient(url, { adapter: BetterAuthReactAdapter() }) : null;

export default function Account() {
  const [mode, setMode] = useState<'signup' | 'login' | 'verify'>('signup');
  const [email, setEmail] = useState('');
  const [current, setCurrent] = useState('');
  const [pending, setPending] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!client) return;
    let live = true;
    client.getSession().then(({ data, error }) => {
      if (!live) return;
      if (error) setError('Could not check the current session.');
      setCurrent(data?.user?.email ?? '');
    }).catch(() => {
      if (live) setError('Could not reach the sign-in service.');
    }).finally(() => { if (live) setPending(false); });
    return () => { live = false; };
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!client || pending) return;
    const form = new FormData(event.currentTarget);
    const password = String(form.get('password') ?? '');
    setError('');
    setPending(true);
    try {
      if (current) {
        const result = await client.signOut();
        if (result.error) throw new Error();
        setCurrent('');
        setEmail('');
        setMode('login');
        return;
      }
      const result = mode === 'signup'
        ? await client.signUp.email({ name: String(form.get('name')).trim(), email, password })
        : mode === 'verify'
          ? await client.emailOtp.verifyEmail({ email, otp: String(form.get('otp')).trim() })
          : await client.signIn.email({ email, password });
      if (result.error) {
        setError(mode === 'verify' ? 'Check the verification code and try again.' :
          'Check your details and try again. If you already have an account, sign in.');
        return;
      }
      const session = await client.getSession();
      if (session.error) throw new Error();
      if (session.data?.user) setCurrent(session.data.user.email);
      else if (mode === 'signup') setMode('verify');
      else setMode('login');
    } catch {
      setError('Could not confirm your session. Please try again.');
    } finally {
      setPending(false);
    }
  }

  const title = current ? 'Your account' : mode === 'signup' ? 'Create an account' :
    mode === 'verify' ? 'Verify your email' : 'Sign in';
  return <main style={{ maxWidth: 440, margin: '8vh auto', padding: 24 }}>
    <strong>Dealer</strong><h1>{title}</h1>
    {!client ? <p>Account registration is unavailable on this deployment.</p> :
      <form onSubmit={submit} style={{ display: 'grid', gap: 16 }}>
        {current ? <p>Signed in as {current}</p> : <>
          {mode === 'signup' && <label>Name<br/><input name="name" autoComplete="name" required pattern=".*\S.*" /></label>}
          <label>Email<br/><input name="email" autoComplete="email" type="email" required value={email}
            readOnly={mode === 'verify'} onChange={e => setEmail(e.target.value)} /></label>
          {mode === 'verify' ?
            <label>Enter the code sent to your email<br/><input name="otp" autoComplete="one-time-code" required /></label> :
            <label>Password<br/><input name="password" type="password" minLength={8} required
              autoComplete={mode === 'signup' ? 'new-password' : 'current-password'} /></label>}
        </>}
        {error && <p role="alert">{error}</p>}
        <button disabled={pending}>{pending ? 'Please wait…' : current ? 'Sign out' : title}</button>
        {!current && <button type="button" disabled={pending} onClick={() => {
          setMode(mode === 'login' ? 'signup' : 'login'); setError('');
        }}>{mode === 'login' ? 'Create an account' : 'Already registered? Sign in'}</button>}
      </form>}
    <p>Access to financial documents requires separate reviewer authorization.</p>
    <a href="/">Open reviewer workspace</a>
  </main>;
}
