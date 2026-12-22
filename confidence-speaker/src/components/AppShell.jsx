import { Suspense, useEffect } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { Activity, History, Home, Mic, UserRound, UsersRound } from "lucide-react";
import { Loading } from "./ui";

const LINKS = [
  ["/app", "Home", Home],
  ["/practice", "Practise", Mic],
  ["/history", "History", History],
  ["/cohorts", "Groups", UsersRound],
  ["/account", "Account", UserRound],
];

/** Navigation around every signed-in page. */
export default function AppShell() {
  const { pathname } = useLocation();
  useEffect(() => {
    // Braces matter: newer browsers return a promise from scrollTo, which
    // React would try to call as this effect's cleanup.
    window.scrollTo(0, 0);
  }, [pathname]);

  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <header className="shell-nav">
        <NavLink to="/app" className="brand" aria-label="VerboTech home">
          <Activity size={21} color="var(--accent)" aria-hidden="true" /> <span>VerboTech</span>
        </NavLink>
        <nav className="shell-links" aria-label="Main">
          {LINKS.map(([to, text, Icon]) => (
            <NavLink key={to} to={to}>
              <Icon size={17} aria-hidden="true" /> {text}
            </NavLink>
          ))}
        </nav>
      </header>
      <main id="main">
        <Suspense fallback={<Loading />}>
          <Outlet />
        </Suspense>
      </main>
    </>
  );
}
