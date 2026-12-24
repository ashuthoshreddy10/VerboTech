import { Link } from "react-router-dom";
import PublicPage, { Contact } from "../components/PublicPage";

/*
 * DRAFT. Written to match what the code does, not yet reviewed by a lawyer.
 * When this changes materially, bump CONSENT_VERSION in the backend's
 * routes/account.py so everyone is asked again.
 */
export default function Privacy() {
  return (
    <PublicPage title="Privacy notice">
      <p>December 2026. This explains what VerboTech collects when you practise, why, and how to remove it.</p>

      <h2>What we collect</h2>
      <ul>
        <li><b>Your voice.</b> Sent to our server while you record and used to score your answer. It is held only while it is being processed, for at most about an hour, and never saved as a recording. The replay you hear stays in your browser and disappears when you leave the page.</li>
        <li><b>Your camera, in video mode only.</b> Pictures are analysed on your own device and never sent. We receive numbers describing face movement and gaze direction. We treat these as sensitive: they are used once to describe what was visible, are not used to recognise you, do not affect your score, and only their averages are kept in the report. You can switch camera analysis off in Account.</li>
        <li><b>Transcripts, scores and coaching.</b> Kept so you can reopen reports and see progress. Transcripts and detailed reports are deleted automatically after a period set by us, normally 365 days, or sooner if you choose that in Account. Scores stay until you delete them.</li>
        <li><b>Facts you state about your work and studies.</b> Projects, roles, numbers and decisions are picked out of your answers with the words you used, so that later answers can be compared with them. Health, religion, caste, politics and family are not meant to be picked out. You can delete any of these, or switch this off, which erases them all.</li>
        <li><b>How you speak.</b> For each answer we keep averages such as pace, pauses and answer length, to show your own habits over time. These stay after a transcript expires, until you delete the report or your account.</li>
        <li><b>Exercises.</b> Your answers and results, for as long as transcripts are kept. If you answer in another language, the words are translated by the AI.</li>
        <li><b>Your resume and job post, if you add them.</b> Used once to write your questions, then discarded. The questions themselves are kept and may mention details from them.</li>
        <li><b>Account details.</b> Your email address and sign-in, handled by Google Firebase.</li>
        <li><b>Crash reports.</b> If a page breaks, we receive the technical error and which page it was, not who you are.</li>
        <li><b>How the app is doing.</b> For each answer, whether it could be scored, how long that took, and when. Kept for 90 days.</li>
        <li><b>Feedback you send us.</b> What you write, and the page it is about.</li>
        <li><b>Practice dates, reminders and group memberships</b>, if you use those features.</li>
      </ul>

      <h2>Who else processes it</h2>
      <p>
        Speech recognition, scoring and coaching may use an outside AI provider, which receives your audio, transcript, or the resume and job post
        you supply, and handles it under its own terms. We do not sell your data or use it for advertising. We do not use your answers to train AI models.
      </p>

      <h2>While VerboTech is an invited trial</h2>
      <p>
        We keep the email address you were invited with. The people running the trial can see that address, whether you have joined, when you were
        last active, and the feedback you send. The page they use for this does not show transcripts, recordings, questions or scores. If your access ends you can still
        sign in to download or delete your data.
      </p>

      <h2>If you join a group</h2>
      <p>
        The person running it sees the name you enter, how often and when you practise, your scores, and your skill averages, from the day you
        join. They never see your transcripts, questions, coaching or recordings. Leaving the group stops this at once.
      </p>

      <h2>What scores are, and are not</h2>
      <p>
        Scores describe what could be heard, seen and read in one practice answer. They do not measure emotion, personality or ability, and
        must not be used to decide whether to hire, reject or grade someone. They come from an AI and have not yet been checked against human interviewers. A difference between two of your answers is shown as a question, never as a judgement about honesty.
      </p>

      <h2>Your choices</h2>
      <p>
        You can delete any report from its page. From <Link to="/account">Account</Link> you can download everything we hold, or delete it all.
        Deleted data stays in our protected backups until they expire, normally within 14 days.
        You can withdraw consent by deleting your account. For anything else, including a complaint, write to <Contact />.
      </p>

      <h2>Age</h2>
      <p>VerboTech is for people aged 18 and over.</p>
    </PublicPage>
  );
}
