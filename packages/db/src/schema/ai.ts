import { index, integer, jsonb, pgTable, serial, text, timestamp } from "drizzle-orm/pg-core";

/**
 * Written analyses from `ai-service`, the only writer of these two tables.
 * `subject_id` is a match, team or player id of this database, or the website's
 * article id for news, so it has no foreign key.
 */
export const aiAnalyses = pgTable(
  "ai_analyses",
  {
    id: serial("id").primaryKey(),
    kind: text("kind").notNull(), // match | team | player | news
    subjectId: integer("subject_id").notNull(),
    status: text("status").notNull(), // ok | rejected | dry_run
    /** Unchanged inputs give the same value, so the same text is not paid for twice. */
    inputHash: text("input_hash").notNull(),
    promptVersion: text("prompt_version").notNull(),
    /** The whole result, including the probabilities it was written about. */
    body: jsonb("body").$type<Record<string, unknown>>().notNull(),
    /** The prediction model's version, for match analyses. */
    modelVersion: text("model_version"),
    llmProvider: text("llm_provider"),
    llmModel: text("llm_model"),
    dataAsOf: timestamp("data_as_of", { withTimezone: true }).notNull(),
    generatedAt: timestamp("generated_at", { withTimezone: true }).notNull(),
    /** Set by an admin; only an approved analysis may be shown to buyers. */
    approvedAt: timestamp("approved_at", { withTimezone: true }),
    approvedBy: text("approved_by"),
  },
  (t) => [index("ai_analyses_subject_idx").on(t.kind, t.subjectId, t.generatedAt)],
);

/** One row per request to generate: cost, outcome and failures. */
export const aiAnalysisLogs = pgTable(
  "ai_analysis_logs",
  {
    id: serial("id").primaryKey(),
    kind: text("kind").notNull(),
    subjectId: integer("subject_id").notNull(),
    status: text("status").notNull(), // ok | rejected | insufficient_data | dry_run | cached | error
    attempts: integer("attempts").notNull().default(0),
    inputTokens: integer("input_tokens"),
    outputTokens: integer("output_tokens"),
    durationMs: integer("duration_ms").notNull(),
    llmProvider: text("llm_provider"),
    llmModel: text("llm_model"),
    error: text("error"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("ai_analysis_logs_created_idx").on(t.createdAt)],
);
