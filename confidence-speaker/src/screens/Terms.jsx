import { Link } from "react-router-dom";
import PublicPage, { Contact } from "../components/PublicPage";

/* DRAFT. Not yet reviewed by a lawyer. */
export default function Terms() {
  return (
    <PublicPage title="Terms of use">
      <p>December 2026. By using VerboTech you agree to these terms.</p>
      <h2>What VerboTech is for</h2>
      <p>
        It helps you practise speaking and interviews. Scores and coaching are produced by software, can be wrong, and are not professional
        advice. We do not promise a job, an offer or any result.
      </p>
      <h2>Your account</h2>
      <p>You must be 18 or older. Keep your sign-in private, and use only your own voice, resume and information.</p>
      <h2>Fair use</h2>
      <ul>
        <li>Do not record other people without their permission.</li>
        <li>Do not use VerboTech during a real interview or assessment.</li>
        <li>Do not use its scores to screen, hire, reject or grade anyone.</li>
        <li>Do not try to break, overload or copy the service.</li>
      </ul>
      <h2>Groups</h2>
      <p>If you run a group, you may use what you see only to support its members, and must tell them why you are using it.</p>
      <h2>Your content</h2>
      <p>Your answers remain yours. We process them only to provide the service, as the <Link to="/privacy">privacy notice</Link> describes.</p>
      <h2>Ending use</h2>
      <p>You can delete your account at any time. We may suspend accounts that break these terms.</p>
      <h2>Contact</h2>
      <p>Questions about these terms: <Contact />.</p>
    </PublicPage>
  );
}
