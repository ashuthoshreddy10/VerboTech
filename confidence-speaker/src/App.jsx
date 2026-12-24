import { lazy, Suspense } from "react";
import { Link, Route, Routes } from "react-router-dom";

import Landing from "./screens/Landing";
import ServerNotice from "./components/ServerNotice";
import { Loading } from "./components/ui";

// Loaded on demand, so a first visit does not download Firebase, the charts
// and the camera code just to read the landing page.
const Privacy = lazy(() => import("./screens/Privacy"));
const Terms = lazy(() => import("./screens/Terms"));
const Login = lazy(() => import("./screens/Login"));
const AuthGate = lazy(() => import("./utils/AuthGate"));
const Dashboard = lazy(() => import("./screens/Dashboard"));
const PracticeFlow = lazy(() => import("./screens/PracticeFlow"));
const History = lazy(() => import("./screens/History"));
const ConfidenceTrends = lazy(() => import("./screens/ConfidenceTrends"));
const ReportPage = lazy(() => import("./screens/ReportPage"));
const Cohorts = lazy(() => import("./screens/Cohorts"));
const CohortDashboard = lazy(() => import("./screens/CohortDashboard"));
const Account = lazy(() => import("./screens/Account"));
const Train = lazy(() => import("./screens/Train"));
const TrainingRun = lazy(() => import("./screens/TrainingRun"));
const Readiness = lazy(() => import("./screens/Readiness"));
const Habits = lazy(() => import("./screens/Habits"));
const Claims = lazy(() => import("./screens/Claims"));
const Benchmark = lazy(() => import("./screens/Benchmark"));
const Pilot = lazy(() => import("./screens/Pilot"));
const SendFeedback = lazy(() => import("./screens/SendFeedback"));

function NotFound() {
  return (
    <main className="center-screen">
      <div>
        <h1 style={{ fontSize: "1.6rem", marginBottom: 10 }}>There is no page here</h1>
        <Link className="btn btn-primary" to="/">Go to the home page</Link>
      </div>
    </main>
  );
}

export default function App() {
  return (
    <Suspense fallback={<Loading />}>
      <ServerNotice />
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/privacy" element={<Privacy />} />
        <Route path="/terms" element={<Terms />} />
        <Route path="/login" element={<Login />} />

        <Route element={<AuthGate />}>
          <Route path="/app" element={<Dashboard />} />
          <Route path="/practice" element={<PracticeFlow key="library" setup="library" />} />
          <Route path="/interview/new" element={<PracticeFlow key="tailored" setup="tailored" />} />
          <Route path="/train" element={<Train />} />
          <Route path="/train/:id" element={<TrainingRun />} />
          <Route path="/readiness" element={<Readiness />} />
          <Route path="/habits" element={<Habits />} />
          <Route path="/claims" element={<Claims />} />
          <Route path="/benchmark" element={<Benchmark />} />
          <Route path="/pilot" element={<Pilot />} />
          <Route path="/tell-us" element={<SendFeedback />} />
          <Route path="/history" element={<History />} />
          <Route path="/trends" element={<ConfidenceTrends />} />
          <Route path="/report/:id" element={<ReportPage />} />
          <Route path="/cohorts" element={<Cohorts />} />
          <Route path="/cohorts/:id" element={<CohortDashboard />} />
          <Route path="/account" element={<Account />} />
        </Route>

        <Route path="*" element={<NotFound />} />
      </Routes>
    </Suspense>
  );
}
