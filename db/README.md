# Database

Schema, migrations and seed data for NutriFi, using Drizzle ORM with PostgreSQL
(Supabase in production).

## Files

- **`schema.tsx`** – table definitions (Drizzle). The source of truth for the
  table structure.
- **`index.tsx`** – connection setup; exports a configured Drizzle instance as `db`.
- **`drizzle.config.ts`** – drizzle-kit configuration; migrations are written to `./drizzle`.
- **`drizzle/`** – committed SQL migrations, applied in order:
  - `0000`–`0006`, `0008` – generated from `schema.tsx`
  - `0007` – row-level security for `weekly_goal` (hand-written)
  - `0009` – row-level security for every other table (hand-written)
  - `0010` – exercise seed data (hand-written)
- **`init/`** – used only by the Docker stack: a minimal `auth.uid()` stand-in so
  the RLS policies apply on plain PostgreSQL, which has no Supabase `auth` schema.

## Setup

```bash
npm install
cp .env.example .env     # DATABASE_URL="postgresql://postgres.[REF]:[PASSWORD]@[REGION].pooler.supabase.com:6543/postgres"
npx drizzle-kit migrate
```

## Changing the schema

```bash
# 1. edit schema.tsx, then:
npx drizzle-kit generate
# 2. review the generated SQL in drizzle/, then:
npx drizzle-kit migrate
```

For things drizzle-kit does not generate (policies, seed data), create an empty
migration and write the SQL yourself:

```bash
npx drizzle-kit generate --custom --name=describe_the_change
```

**Every new table needs row-level security.** Add `ENABLE ROW LEVEL SECURITY` and
a policy in a migration. CI applies all migrations to a real Postgres and fails if
any public table is left without RLS.

## Using the client

```typescript
import { db } from './index';
import { profile } from './schema';

const rows = await db.select().from(profile);
```

Note that `db` connects as the database owner and bypasses RLS. The mobile app
talks to Supabase through its anon key, where the policies apply.
