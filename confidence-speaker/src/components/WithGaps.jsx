import { Fragment } from "react";

/** Gaps the candidate must fill, like [how many users], stand out. */
export default function WithGaps({ text }) {
  return text.split(/(\[[^\]]+\])/).map((part, i) =>
    part.startsWith("[") ? <mark key={i}>{part}</mark> : <Fragment key={i}>{part}</Fragment>
  );
}
