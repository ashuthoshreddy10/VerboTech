import { NavLink } from "react-router-dom";

const PAGES = [
  ["/readiness", "Readiness"],
  ["/history", "History"],
  ["/trends", "Trends"],
  ["/habits", "Speaking habits"],
  ["/claims", "What you have said"],
];

export default function ProgressNav() {
  return (
    <nav className="subnav" aria-label="Progress">
      {PAGES.map(([to, text]) => <NavLink key={to} to={to}>{text}</NavLink>)}
    </nav>
  );
}
