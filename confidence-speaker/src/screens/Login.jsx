import { useState, useEffect } from "react";
import { 
  signInWithPopup, 
  signInWithEmailAndPassword, 
  createUserWithEmailAndPassword,
  sendEmailVerification,
  sendPasswordResetEmail,
  onAuthStateChanged
} from "firebase/auth";
import { auth, googleProvider } from "../utils/firebase";
import { Notice } from "../components/ui";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion as Motion } from "framer-motion";
import { Activity, AlertCircle, Loader2 } from "lucide-react";

export default function Login() {
  const navigate = useNavigate();
  const requested = useLocation().state?.from;
  // Only ever a path inside this app.
  const destination = /^\/(?!\/)/.test(requested || "") ? requested : "/app";
  const [notice, setNotice] = useState("");
  const [isLogin, setIsLogin] = useState(true);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [googleLoading, setGoogleLoading] = useState(false);
  const [pageLoading, setPageLoading] = useState(true);

  useEffect(() => {
    const unsub = onAuthStateChanged(auth, (user) => {
      if (user) {
        navigate(destination, { replace: true });
      } else {
        setPageLoading(false);
      }
    });
    return unsub;
  }, [navigate, destination]);

  const getFriendlyError = (code) => {
    switch (code) {
      case "auth/invalid-credential":
      case "auth/user-not-found":
      case "auth/wrong-password":
        return "That email and password do not match.";
      case "auth/email-already-in-use":
        return "An account with this email already exists.";
      case "auth/weak-password":
        return "Use a password of at least 6 characters.";
      case "auth/invalid-email":
        return "Please enter a valid email address.";
      case "auth/too-many-requests":
        return "Too many attempts. Wait a few minutes or reset your password.";
      case "auth/network-request-failed":
        return "No connection. Check your internet and try again.";
      default:
        return "An unexpected error occurred. Please try again.";
    }
  };

  const handleEmailAuth = async (e) => {
    e.preventDefault();
    if (!email || !password) {
      setError("Please fill in all fields.");
      return;
    }

    setLoading(true);
    setError("");

    try {
      if (isLogin) {
        await signInWithEmailAndPassword(auth, email, password);
      } else {
        const { user } = await createUserWithEmailAndPassword(auth, email, password);
        // Not required to continue, and can be resent from the account page.
        sendEmailVerification(user).catch((err) => console.warn("Verification email failed", err));
      }
      navigate(destination, { replace: true }); 
    } catch (err) {
      console.error(err);
      setError(getFriendlyError(err.code));
    } finally {
      setLoading(false);
    }
  };

  const handleReset = async () => {
    setNotice("");
    if (!email) {
      setError("Enter your email above, then choose Forgot password.");
      return;
    }
    setError("");
    try {
      await sendPasswordResetEmail(auth, email);
    } catch (err) {
      if (err.code !== "auth/user-not-found") {
        setError(getFriendlyError(err.code));
        return;
      }
    }
    // Worded the same either way, so it does not reveal who has an account.
    setNotice("If that email has an account, a reset link is on its way.");
  };

  const handleGoogleLogin = async () => {
    setGoogleLoading(true);
    setError("");
    try {
      await signInWithPopup(auth, googleProvider);
      navigate(destination, { replace: true });
    } catch (err) {
      console.error("Google sign-in error", err);
      const code = err?.code || "unknown-error";
      if (code === "auth/popup-closed-by-user") {
        return;
      }
      if (code === "auth/popup-blocked") {
        setError("Google sign-in popup was blocked. Allow popups and try again.");
      } else if (code === "auth/cancelled-popup-request") {
        setError("Google sign-in was canceled. Please try again.");
      } else if (code === "auth/operation-not-supported-in-this-environment") {
        setError("Google sign-in is not supported in this browser environment.");
      } else {
        setError("Google sign-in did not work. Please try again.");
      }
    } finally {
      setGoogleLoading(false);
    }
  };

  if (pageLoading) {
    return (
      <div className="auth-page" style={{ display: "flex", justifyContent: "center", alignItems: "center" }}>
        <Loader2 size={32} className="spin" color="var(--text-secondary)" />
      </div>
    );
  }

  return (
    <main className="auth-page">
      <Motion.div 
        className="auth-glass"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
      >
        <div className="auth-header">
          <Link to="/" className="brand"><Activity size={24} color="var(--accent)" /> VerboTech</Link>
          <h1 style={{ fontSize: "1.25rem" }}>{isLogin ? "Sign in" : "Create your account"}</h1>
          {!isLogin && <p className="muted" style={{ marginTop: 8 }}>VerboTech is in an invited trial. Use the email address you were invited with.</p>}
        </div>

        <AnimatePresence mode="wait">
          {error && (
            <Motion.div 
              initial={{ opacity: 0, height: 0, scale: 0.95 }}
              animate={{ opacity: 1, height: "auto", scale: 1 }}
              exit={{ opacity: 0, height: 0, scale: 0.95 }}
              className="auth-error"
              role="alert"
            >
              <AlertCircle size={16} />
              {error}
            </Motion.div>
          )}
        </AnimatePresence>

        {notice && <Notice kind="good" role="status" style={{ marginBottom: 16 }}>{notice}</Notice>}

        <form className="auth-form" onSubmit={handleEmailAuth}>
          <div className="input-group">
            <label htmlFor="email">Email</label>
            <input 
              id="email"
              type="email" 
              className="auth-input" 
              placeholder="name@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={loading || googleLoading}
              autoComplete="email"
            />
          </div>

          <div className="input-group">
            <label htmlFor="password">Password</label>
            <input 
              id="password"
              type="password" 
              className="auth-input" 
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={loading || googleLoading}
              autoComplete={isLogin ? "current-password" : "new-password"}
            />
          </div>

          <button 
            type="submit" 
            className="btn btn-primary"
            style={{ width: "100%", marginTop: "8px" }}
            disabled={loading || googleLoading}
          >
            {loading ? <Loader2 size={18} className="spin" /> : (isLogin ? "Sign in" : "Create account")}
          </button>
          {isLogin && (
            <button type="button" className="link" onClick={handleReset} disabled={loading || googleLoading} style={{ fontSize: "0.9rem" }}>
              Forgot password?
            </button>
          )}
        </form>

        <div className="auth-separator">
          <span>or</span>
        </div>

        <button 
          className="google-btn" 
          onClick={handleGoogleLogin}
          disabled={loading || googleLoading}
        >
          {googleLoading ? (
            <Loader2 size={18} className="spin" />
          ) : (
            <>
              <svg width="18" height="18" viewBox="0 0 24 24">
                <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/>
                <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/>
                <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/>
                <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/>
              </svg>
              Continue with Google
            </>
          )}
        </button>

        <p className="auth-toggle-text">
          {isLogin ? "Don't have an account?" : "Already have an account?"}
          <button 
            className="auth-toggle-link"
            onClick={() => {
              setIsLogin(!isLogin);
              setError("");
            }}
            disabled={loading || googleLoading}
          >
            {isLogin ? "Sign up" : "Sign in"}
          </button>
        </p>
      </Motion.div>
    </main>
  );
}
