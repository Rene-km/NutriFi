-- Seed the exercise catalogue the app needs for the Workout tab.
--
-- These are the four exercises that have pose detectors in
-- app/nutriFi/utils (see getDetector.ts). `api_id` is the ExerciseDB id used to
-- load demo images/videos through RapidAPI.
--
-- Ids are fixed so existing references stay valid; the insert is idempotent, so
-- re-running it or applying it to a database that already has these rows is safe.

INSERT INTO "exercise" ("id", "name", "description", "image_url", "video_url", "api_id", "created_at")
VALUES
  ('bef80c74-b3a2-4b15-8aaa-1d3b3d4d36ab', 'Pushups', 'Pushups are a fundamental bodyweight exercise performed in a prone position, strengthening the chest (pectoralis major), shoulders (anterior deltoids), triceps, and core', 'https://cdn.exercisedb.dev/media/w/images/cuG10rd4ea.jpg', 'https://cdn.exercisedb.dev/w/videos/G8ZH9KB/41n2hNXJadYcfjnd__Push-up-m_Chest.mp4', 'exr_41n2hNXJadYcfjnd', '2026-02-17 13:58:09.481792+00'),
  ('0b6d2521-6aea-4f08-b251-69af966bb576', 'jumping jacks', 'Jumping jacks are a full-body cardiovascular exercise performed by jumping from a standing position (feet together, arms at sides) to a wide-legged stance while simultaneously clapping hands overhead, then returning to the start.', 'https://cdn.exercisedb.dev/media/w/images/DCy2U9crCW.jpg', 'https://cdn.exercisedb.dev/w/videos/liwOehn/41n2hupxPcdnktBC__Jumping-Jack-(female)_Cardio.mp4', 'exr_41n2hupxPcdnktBC', '2026-03-12 08:47:44.143138+00'),
  ('9853f8cc-f858-43b0-918e-42f9dd598d70', 'squats', 'Squats are a lower-body exercise that strengthens the legs and glutes', 'https://cdn.exercisedb.dev/media/w/images/QBL8IYGdYK.jpg', 'https://cdn.exercisedb.dev/w/videos/OCSQUGO/41n2hmGR8WuVfe1U__Bodyweight-Squat-(male)_Thighs-SIDE-POV_.mp4', 'exr_41n2hmGR8WuVfe1U', '2026-04-01 14:32:35.31508+00'),
  ('075b0157-f4b7-40e7-a798-355c2725f9ea', 'sit ups', 'Core exercise targeting the abdominal muscles. Lie on your back with knees bent and feet flat on the floor, then curl your torso up toward your knees and lower back down with control.', 'https://cdn.exercisedb.dev/media/w/images/vCL0Cgs8A4.jpg', NULL, 'exr_41n2hskeb9dXgBoC', '2026-04-28 13:38:03.139235+00')
ON CONFLICT ("id") DO NOTHING;
