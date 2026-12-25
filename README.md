# NutriFi

[![CI](https://github.com/Rene-km/NutriFi/actions/workflows/ci.yml/badge.svg)](https://github.com/Rene-km/NutriFi/actions/workflows/ci.yml)

A cross-platform mobile app for nutrition and fitness tracking. NutriFi combines
recipe discovery and AI-generated meal plans with a workout tracker that uses
on-device pose estimation to count reps and check form, backed by a personal
dashboard for progress over time.

## Features

- **Home dashboard** – daily calorie / macro summary and progress charts.
- **Workout** – guided exercise sessions with real-time pose tracking
  (MediaPipe), automatic rep counting, weekly goals, streaks, and per-exercise
  history.
- **Recipes** – search recipes, view full nutrition and instructions, and
  generate multi-day meal plans from a natural-language prompt.
- **Profile** – user details, goals, BMI calculator, and weekly stats.
- **Auth** – email/password sign-up and login via Supabase.

## Tech stack

| Layer      | Technology |
|------------|------------|
| App        | Expo (SDK 54), React Native 0.81, React 19, TypeScript, expo-router, Zustand, React Hook Form |
| Charts     | react-native-gifted-charts |
| Pose       | @thinksys/react-native-mediapipe, @mediapipe/tasks-vision |
| Backend    | FastAPI (Python 3.13), Uvicorn |
| AI / data  | OpenAI API, Spoonacular API, ExerciseDB (RapidAPI) |
| Database   | PostgreSQL (Supabase), Drizzle ORM + drizzle-kit |
| Auth       | Supabase Auth |
| Testing    | Jest + Testing Library (app), pytest (server), Maestro (E2E) |
| CI         | GitHub Actions |

## Architecture and security

```
Expo app ──(Supabase JWT)──▶ FastAPI ──▶ OpenAI / Spoonacular / ExerciseDB
    │                           │
    └──────(anon key + RLS)─────┴──▶ Supabase (Postgres, Auth, Storage)
```

- **Third-party keys stay on the server.** OpenAI, Spoonacular and RapidAPI keys
  are only ever used by the backend; the app never ships them.
- **The backend requires a signed-in user.** Every route except the health check
  validates the caller's Supabase access token.
- **Rate limiting.** Per-IP and per-user sliding-window limits, with a much
  tighter limit on meal-plan generation (the expensive OpenAI call). Limits are
  in-process, so they apply per worker.
- **CORS** is an explicit allow-list (`CORS_ALLOWED_ORIGINS`), never `*`.
- **Upstream failures are handled.** Timeouts and provider errors map to clear
  `502`/`503`/`504` responses, and provider keys are never logged or returned.
- **Row-level security on every table.** Users can only read and write their own
  data; shared reference data (`exercise`, `recipe_data`) is read-only for
  signed-in users. The policies live in the migrations, and CI fails if a table
  is added without RLS.

## Repository structure

```
.
├── app/nutriFi/        Expo / React Native application
│   ├── app/            expo-router routes — (auth) and (tabs) groups
│   ├── components/     UI components grouped by feature (Auth, Dashboard, Profile, Recipe, Workout)
│   ├── hooks/          feature hooks
│   ├── stores/         Zustand stores
│   ├── lib/            api client (api.ts) and Supabase client (supabase.ts)
│   ├── utils/          shared helpers and pose-based rep detectors
│   ├── .maestro/       end-to-end flows
│   └── __tests__/      unit, component, and integration tests
├── server/             FastAPI backend (auth, rate limiting, recipes, meal plans, exercises)
│   └── tests/          pytest suite
├── db/                 Drizzle ORM schema and SQL migrations (schema, RLS policies, seed data)
└── .github/workflows/  CI
```

## Prerequisites

- Node.js 20+ and npm
- Python 3.13+
- A [Supabase](https://supabase.com) project
- API keys: OpenAI, Spoonacular, and (optionally) RapidAPI for exercise demos

## Setup

### 1. Supabase project

1. Create a project and note the **Project URL**, the **anon** key, and the
   **service_role** key (Project Settings → API). The service key is a secret and
   only belongs in `server/.env`.
2. Copy the pooler connection string (Project Settings → Database) for step 2
   below.
3. Under **Authentication → Providers → Email**, turn **off** "Confirm email".
   Sign-up signs the user in straight away, which fails while confirmation is on.
4. Create a **public** Storage bucket named `avatars` (2 MB limit; jpeg, png,
   webp), then restrict writes to each user's own folder in the SQL editor:

   ```sql
   create policy "avatars own folder insert" on storage.objects for insert to authenticated
     with check (bucket_id = 'avatars' and (storage.foldername(name))[1] = auth.uid()::text);
   create policy "avatars own folder select" on storage.objects for select to authenticated
     using (bucket_id = 'avatars' and (storage.foldername(name))[1] = auth.uid()::text);
   create policy "avatars own folder update" on storage.objects for update to authenticated
     using (bucket_id = 'avatars' and (storage.foldername(name))[1] = auth.uid()::text);
   ```

### 2. Database (`db/`)

```bash
cd db
npm install
cp .env.example .env              # set DATABASE_URL
npx drizzle-kit migrate           # tables + RLS policies + exercise seed data
```

The migrations in `db/drizzle/` are committed and applied in order. To change the
schema, edit `schema.tsx`, run `npx drizzle-kit generate`, and review the SQL.
Policies and seed data are hand-written migrations
(`npx drizzle-kit generate --custom --name=<name>`).

### 3. Backend (`server/`)

```bash
cd server
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # then fill in the values
uvicorn main:app --reload         # serves on http://localhost:8000
```

### 4. App (`app/nutriFi/`)

```bash
cd app/nutriFi
npm install
cp .env.example .env              # then fill in the values
npx expo start
```

Press `i` / `a` in the Expo CLI for the iOS / Android simulator, or scan the QR
code with a dev client. Pose tracking requires a physical device or a dev build
(`npx expo run:ios` / `npx expo run:android`). On a physical device, set
`EXPO_PUBLIC_SERVER_URL` to your computer's LAN IP, not `localhost`.

## Environment variables

### `app/nutriFi/.env`

| Variable | Description |
|----------|-------------|
| `EXPO_PUBLIC_SERVER_URL` | Base URL of the FastAPI backend |
| `EXPO_PUBLIC_SUPABASE_URL` | Supabase project URL |
| `EXPO_PUBLIC_SUPABASE_ANON_KEY` | Supabase anon/public key |

Everything prefixed `EXPO_PUBLIC_` is bundled into the app. Never put a secret
there.

### `server/.env`

| Variable | Description |
|----------|-------------|
| `OPENAI_API_KEY` | OpenAI API key (read automatically by the OpenAI SDK) |
| `API_KEY` | Spoonacular API key |
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_KEY` | Supabase **service_role** key |
| `RAPIDAPI_KEY` | Optional. ExerciseDB key; `/exercises/{id}` returns `503` without it |
| `CORS_ALLOWED_ORIGINS` | Comma-separated browser origins (Expo web). No `*` |
| `RATE_LIMIT_IP_PER_MINUTE` | Optional, default `120` |
| `RATE_LIMIT_RECIPES_PER_MINUTE` | Optional, per user, default `60` |
| `RATE_LIMIT_MEAL_PLAN_PER_HOUR` | Optional, per user, default `10` |
| `RATE_LIMIT_EXERCISES_PER_MINUTE` | Optional, per user, default `60` |
| `UPSTREAM_TIMEOUT_SECONDS` / `OPENAI_TIMEOUT_SECONDS` | Optional, defaults `10` / `60` |

### `db/.env`

| Variable | Description |
|----------|-------------|
| `DATABASE_URL` | PostgreSQL connection string (Supabase pooler) |

## Backend API

Interactive docs are served at `/docs`. Every route except `/` needs an
`Authorization: Bearer <supabase access token>` header.

| Method | Route | Auth | Purpose |
|--------|-------|------|---------|
| `GET`  | `/` | – | Health check |
| `POST` | `/recipes/search` | ✓ | Search recipes by query |
| `GET`  | `/recipes/{recipe_id}/information` | ✓ | Full recipe information (cached in Supabase) |
| `POST` | `/mealPlan` | ✓ | Generate a meal plan from a prompt |
| `GET`  | `/exercises/{exercise_id}` | ✓ | Exercise demo details from ExerciseDB (cached) |

Error responses: `401` missing/invalid token, `422` invalid input, `429` rate
limited (with `Retry-After`), `502`/`503`/`504` upstream provider problems.

## Run with Docker

A Compose stack is provided for the backend:

```bash
cp server/.env.example server/.env   # fill in SUPABASE_* and the API keys
docker compose up --build
```

This starts three services:

| Service | Description |
|---------|-------------|
| `postgres` | Local PostgreSQL 16, exposed on host port `5433` |
| `migrate` | One-shot job that applies the Drizzle migrations to `postgres` |
| `server` | FastAPI backend on [http://localhost:8000](http://localhost:8000) |

The app itself uses Supabase for auth and data, so the `server` service still
needs valid `SUPABASE_*` values in `server/.env`. The `postgres` service is there
so the Drizzle schema, RLS policies and seed data can be run and tested locally
without Supabase. Because the migrations were authored against Supabase,
`db/init/` adds a minimal `auth.uid()` stand-in so they apply cleanly on a plain
PostgreSQL image.

Verify it is up:

```bash
curl localhost:8000/          # -> {"Hello":"World"}
open http://localhost:8000/docs
```

The Expo app is not containerised — mobile apps run on a simulator or device.

## Testing

```bash
# App (from app/nutriFi/)
npm test                          # watch mode
npm run test:ci                   # unit + component/integration with coverage
npx expo lint && npx tsc --noEmit

# Server (from server/)
pip install -r requirements-dev.txt
pytest
```

The server suite mocks Supabase, OpenAI and Spoonacular, so it needs no keys. It
covers auth, input validation, upstream error mapping, rate limiting, CORS and
that provider keys never leak into responses. End-to-end flows for the app live in
`app/nutriFi/.maestro/`.

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main` and every pull request:

| Job | What it checks |
|-----|----------------|
| App | ESLint, TypeScript, Jest (unit, component, integration) |
| Server | pytest |
| Database | Applies every migration to a real Postgres 16, then asserts every public table has RLS enabled and the exercise seed is present |
| Docker | The server and migration images build |

## License

This project is provided for educational purposes.
