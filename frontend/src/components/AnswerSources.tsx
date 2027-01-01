import { Fragment } from "react";
import { answerSources } from "../lib/curatorPanel";
import type { JsParam } from "../api/types";

/** The pages an answer was read from. Wikipedia's text may be used only with this credit. */
export default function AnswerSources({ blocks }: { blocks: JsParam }) {
  const sources = answerSources(blocks);
  if (!sources.length) return null;
  return (
    <p className="answer-sources" data-testid="answer-sources">
      Read on Wikipedia:{" "}
      {sources.map((source, index) => (
        <Fragment key={source.url}>
          {index ? ", " : ""}
          <a href={source.url} target="_blank" rel="noreferrer">
            {source.title}
          </a>
        </Fragment>
      ))}{" "}
      ({sources[0].license})
    </p>
  );
}
