-- Row-level security for every table that did not have it yet
-- (weekly_goal is already covered by 0007).
--
-- Model:
--   * User-owned data is visible/writable only to its owner (auth.uid()).
--   * Reference data (exercise) and the shared recipe cache (recipe_data) are
--     readable by any signed-in user and not writable from the client at all.
--   * The FastAPI backend uses the Supabase service key, which bypasses RLS, so
--     it can still populate recipe_data. Migrations run as the table owner, which
--     also bypasses RLS.
--   * No policy => no access, so anything not granted below is denied.
--
-- Policies deliberately avoid `TO authenticated`: auth.uid() is NULL for
-- unauthenticated callers, so they match nothing. That keeps the migration
-- portable to the plain-Postgres Docker stack (see db/init/).
-- `(select auth.uid())` lets Postgres evaluate the function once per query
-- instead of once per row.

-- profile: one row per user, keyed by the auth user id ---------------------------
ALTER TABLE "profile" ENABLE ROW LEVEL SECURITY;--> statement-breakpoint
CREATE POLICY "Users manage their own profile"
  ON "profile"
  FOR ALL
  USING ("id" = (select auth.uid()))
  WITH CHECK ("id" = (select auth.uid()));--> statement-breakpoint

-- workout_session ---------------------------------------------------------------
ALTER TABLE "workout_session" ENABLE ROW LEVEL SECURITY;--> statement-breakpoint
CREATE POLICY "Users manage their own workout sessions"
  ON "workout_session"
  FOR ALL
  USING ("profile_id" = (select auth.uid()))
  WITH CHECK ("profile_id" = (select auth.uid()));--> statement-breakpoint

-- saved_recipe ------------------------------------------------------------------
ALTER TABLE "saved_recipe" ENABLE ROW LEVEL SECURITY;--> statement-breakpoint
CREATE POLICY "Users manage their own saved recipes"
  ON "saved_recipe"
  FOR ALL
  USING ("profile_id" = (select auth.uid()))
  WITH CHECK ("profile_id" = (select auth.uid()));--> statement-breakpoint

-- meal_plan and its children (ownership flows through the parent plan) ----------
ALTER TABLE "meal_plan" ENABLE ROW LEVEL SECURITY;--> statement-breakpoint
CREATE POLICY "Users manage their own meal plans"
  ON "meal_plan"
  FOR ALL
  USING ("profile_id" = (select auth.uid()))
  WITH CHECK ("profile_id" = (select auth.uid()));--> statement-breakpoint

ALTER TABLE "meal_plan_day" ENABLE ROW LEVEL SECURITY;--> statement-breakpoint
CREATE POLICY "Users manage days of their own meal plans"
  ON "meal_plan_day"
  FOR ALL
  USING (EXISTS (
    SELECT 1 FROM "meal_plan" mp
    WHERE mp."id" = "meal_plan_day"."meal_plan_id"
      AND mp."profile_id" = (select auth.uid())
  ))
  WITH CHECK (EXISTS (
    SELECT 1 FROM "meal_plan" mp
    WHERE mp."id" = "meal_plan_day"."meal_plan_id"
      AND mp."profile_id" = (select auth.uid())
  ));--> statement-breakpoint

ALTER TABLE "meal_plan_meal" ENABLE ROW LEVEL SECURITY;--> statement-breakpoint
CREATE POLICY "Users manage meals of their own meal plans"
  ON "meal_plan_meal"
  FOR ALL
  USING (EXISTS (
    SELECT 1 FROM "meal_plan_day" d
    JOIN "meal_plan" mp ON mp."id" = d."meal_plan_id"
    WHERE d."id" = "meal_plan_meal"."meal_plan_day_id"
      AND mp."profile_id" = (select auth.uid())
  ))
  WITH CHECK (EXISTS (
    SELECT 1 FROM "meal_plan_day" d
    JOIN "meal_plan" mp ON mp."id" = d."meal_plan_id"
    WHERE d."id" = "meal_plan_meal"."meal_plan_day_id"
      AND mp."profile_id" = (select auth.uid())
  ));--> statement-breakpoint

-- user_stats: read-only for the owner; written server-side only -----------------
ALTER TABLE "user_stats" ENABLE ROW LEVEL SECURITY;--> statement-breakpoint
CREATE POLICY "Users read their own stats"
  ON "user_stats"
  FOR SELECT
  USING ("profile_id" = (select auth.uid()));--> statement-breakpoint

-- exercise: shared reference data, read-only for signed-in users ----------------
ALTER TABLE "exercise" ENABLE ROW LEVEL SECURITY;--> statement-breakpoint
CREATE POLICY "Signed-in users can read exercises"
  ON "exercise"
  FOR SELECT
  USING ((select auth.uid()) IS NOT NULL);--> statement-breakpoint

-- recipe_data: shared Spoonacular cache, read-only for signed-in users ----------
ALTER TABLE "recipe_data" ENABLE ROW LEVEL SECURITY;--> statement-breakpoint
CREATE POLICY "Signed-in users can read cached recipes"
  ON "recipe_data"
  FOR SELECT
  USING ((select auth.uid()) IS NOT NULL);
