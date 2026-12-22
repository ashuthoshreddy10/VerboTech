import { Link } from "react-router-dom";
import { Activity } from "lucide-react";

export function PublicNav() {
  return (
    <header className="public-nav">
      <Link to="/" className="brand"><Activity size={22} color="var(--accent)" aria-hidden="true" /> VerboTech</Link>
      <Link className="btn btn-secondary" to="/app">Sign in</Link>
    </header>
  );
}

export function PublicFooter() {
  return (
    <footer className="public-footer">
      <span className="small">VerboTech</span>
      <Link to="/privacy">Privacy</Link>
      <Link to="/terms">Terms</Link>
    </footer>
  );
}

export default function PublicPage({ title, children }) {
  return (
    <>
      <PublicNav />
      <main className="page narrow prose">
        <h1 style={{ fontSize: "2rem", marginBottom: 8 }}>{title}</h1>
        {children}
      </main>
      <PublicFooter />
    </>
  );
}

/** Set VITE_SUPPORT_EMAIL before launch: the law requires a real contact. */
export function Contact() {
  const email = import.meta.env.VITE_SUPPORT_EMAIL;
  return email ? <a href={`mailto:${email}`}>{email}</a> : <mark>[contact email not set]</mark>;
}
