# NutriFi app

The Expo / React Native client. See the [root README](../../README.md) for the
full setup, architecture and environment variables.

## Run

```bash
npm install
cp .env.example .env     # EXPO_PUBLIC_SERVER_URL, EXPO_PUBLIC_SUPABASE_URL, EXPO_PUBLIC_SUPABASE_ANON_KEY
npx expo start
```

Pose tracking needs a physical device or a dev build (`npx expo run:ios` or
`npx expo run:android`); Expo Go cannot load the MediaPipe native module.

## Scripts

| Command | What it does |
|---------|--------------|
| `npm test` | Jest in watch mode |
| `npm run test:ci` | Unit, component and integration tests with coverage |
| `npx expo lint` | ESLint |
| `npx tsc --noEmit` | Type-check |

## Structure

- `app/` – expo-router routes (`(auth)` and `(tabs)` groups)
- `components/` – UI, grouped by feature
- `hooks/` – feature logic, one hook per screen or concern
- `stores/` – Zustand stores
- `lib/api.ts` – Supabase queries and the authenticated backend client
- `utils/` – shared helpers and the rep-counting detectors (`pushupDetector`,
  `squatDetector`, `jumpingJacksDetector`, `situpDetector`)
- `.maestro/` – end-to-end flows
