import { CloudLightning, EyeOff, Languages, Layers, Shuffle } from "lucide-react";

/** The guided exercises, as the hub and the run screen describe them. */
export const EXERCISES = {
  recovery: {
    icon: CloudLightning, title: "Recover from surprises", time: "5 to 8 minutes",
    text: "Get challenged, asked to clarify, or have the facts change, and practise getting back on track.",
    before: "The interviewer will push back. Pausing is fine and is never counted against you.",
  },
  ladder: {
    icon: Layers, title: "Climb the challenge ladder", time: "6 to 12 minutes",
    text: "Pick a topic. Questions get harder or easier with every answer, from explaining it to defending it against an expert.",
    before: "Each question depends on your last answer.",
  },
  transfer: {
    icon: Shuffle, title: "Use what you know somewhere new", time: "6 minutes",
    text: "Tell one story, then solve problems in fields you have never worked in, using the same thinking.",
    before: "First your own experience, then two unfamiliar situations.",
  },
  zero_cue: {
    icon: EyeOff, title: "Interviewer with no reactions", time: "4 minutes",
    text: "Silence, no hints and some deliberately vague questions. Decide for yourself when to ask and when to assume.",
    before: "The screen will not react to you. This is deliberate. You can stop at any time.",
  },
  bilingual: {
    icon: Languages, title: "From your language to English", time: "4 minutes",
    text: "Answer in the language you think in, then in English, and see which ideas got lost on the way.",
    before: "Mix in English words as you normally would. Your thinking is judged from your own language only.",
  },
};

export const LEVEL_NAMES = ["Explain", "Justify", "Compare", "Adapt", "Defend"];
