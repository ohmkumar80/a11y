# push-to-admin

Pushes the epics and user stories in `docs/USER_STORIES.md` to the 9th Direction admin project-management API (epic = idea, story = task). Node 18+, no dependencies.

Run (from the repo root; needs `NINTH_BASE_URL`, `NINTH_USER`, `NINTH_PASSWORD` in `.env`):

    node scripts/push-to-admin/push-to-admin.js --parse                                   # show parsed structure, no network
    node scripts/push-to-admin/push-to-admin.js --dry-run --project-name "<name>" [--project-key KEY] [--verbose]   # login + GETs only
    node scripts/push-to-admin/push-to-admin.js --push    --project-name "<name>" [--project-key KEY] [--epic E26,E3]

Safe to re-run: ids are kept in `.push-state.json` (gitignored) and the server is checked for the same story ID before anything is created. Over-limit text stops the run instead of being cut. The script never sends DELETE.
