CREATE TABLE "ai_analyses" (
	"id" serial PRIMARY KEY NOT NULL,
	"kind" text NOT NULL,
	"subject_id" integer NOT NULL,
	"status" text NOT NULL,
	"input_hash" text NOT NULL,
	"prompt_version" text NOT NULL,
	"body" jsonb NOT NULL,
	"model_version" text,
	"llm_provider" text,
	"llm_model" text,
	"data_as_of" timestamp with time zone NOT NULL,
	"generated_at" timestamp with time zone NOT NULL,
	"approved_at" timestamp with time zone,
	"approved_by" text
);
--> statement-breakpoint
CREATE TABLE "ai_analysis_logs" (
	"id" serial PRIMARY KEY NOT NULL,
	"kind" text NOT NULL,
	"subject_id" integer NOT NULL,
	"status" text NOT NULL,
	"attempts" integer DEFAULT 0 NOT NULL,
	"input_tokens" integer,
	"output_tokens" integer,
	"duration_ms" integer NOT NULL,
	"llm_provider" text,
	"llm_model" text,
	"error" text,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
CREATE INDEX "ai_analyses_subject_idx" ON "ai_analyses" USING btree ("kind","subject_id","generated_at");--> statement-breakpoint
CREATE INDEX "ai_analysis_logs_created_idx" ON "ai_analysis_logs" USING btree ("created_at");