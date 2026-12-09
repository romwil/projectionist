import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { embeddingCoverageLabel } from "./knowledgeCoverage.ts";

const root = dirname(fileURLToPath(import.meta.url));

test("hash-fallback is labeled on coverage strip and Admin panel, not Explore", () => {
  const card = readFileSync(join(root, "../components/KnowledgeCoverageCard.tsx"), "utf8");
  const explore = readFileSync(join(root, "../pages/ExplorePage.tsx"), "utf8");
  const knowledgeOps = readFileSync(join(root, "../pages/StagedAugmentationsPage.tsx"), "utf8");
  assert.match(card, /variant === "strip"/);
  assert.match(card, /embeddingCoverageLabel/);
  assert.match(card, /knowledge-coverage-embedding/);
  // PRD-011: Explore does not mount owner indexing telemetry; it lives in Admin.
  assert.doesNotMatch(explore, /KnowledgeCoverageCard/);
  assert.match(knowledgeOps, /embeddingCoverageLabel/);
  assert.match(knowledgeOps, /knowledge-ops-coverage-embedding/);
  assert.equal(
    embeddingCoverageLabel({ embedding_is_hash_fallback: true, embedding_model: "hash-fallback" }),
    "Vectors: local hash embeddings (no embedding API)",
  );
});
