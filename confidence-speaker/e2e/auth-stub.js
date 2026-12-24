// Stands in for Firebase in browser tests: one fixed, signed-in person.
const user = {
  uid: "u1", email: "person@example.com", displayName: "Test Person", emailVerified: true,
  getIdToken: async () => "stand-in", reload: async () => {},
};
const auth = { currentUser: user };
export const initializeApp = () => ({});
export const getAuth = () => auth;
export class GoogleAuthProvider {}
export const onAuthStateChanged = (_auth, tell) => {
  const timer = setTimeout(() => tell(auth.currentUser), 0);
  return () => clearTimeout(timer);
};
export const signOut = async () => {};
export const signInWithEmailAndPassword = async () => ({ user });
export const createUserWithEmailAndPassword = async () => ({ user });
export const signInWithPopup = async () => ({ user });
export const sendEmailVerification = async () => { window.verificationSent = true; };
export const sendPasswordResetEmail = async () => {};
export const deleteUser = async () => {};
