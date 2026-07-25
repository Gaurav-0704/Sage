# Sage — Read-Only Deep Verification (DO NOT MODIFY ANYTHING)

> **How to run in Claude Code:**
> `Read VERIFY_READONLY_PROMPT.md and execute it. READ-ONLY — do not edit, commit, push, or create files except the single report at the end.`

**Hard rule:** This is a diagnosis, not a fix. You may ONLY read, run read-only
git/build commands, and write ONE report file (`VERIFICATION_READONLY_REPORT.md`).
Do NOT run `git add/commit/push/restore/checkout/reset`, do NOT edit source, do
NOT change config. If you think a fix is needed, describe it in the report — do
not apply it.

Answer every question below with the exact command output as evidence, then a
one-line verdict (PASS / FAIL / NOTE).

---

## Q1 — Is the working tree "modified" state real, or just line-endings?
- `git diff --name-only`
- For each file: `git diff --ignore-cr-at-eol -- <file>` and count real +/- lines.
- Verdict: if all show 0 real diffs → the dirty tree is CRLF/LF noise, NOT lost work.

## Q2 — Which direction is the line-ending mismatch, and why?
- For 3 sample files: `git show HEAD:<file> | grep -c $'\r'` (committed) vs
  `grep -c $'\r' <file>` (working).
- `git config --get core.autocrlf` ; `git config --get core.eol`
- `test -f .gitattributes && cat .gitattributes || echo NO`
- Verdict: root cause = editing on a different OS with no `.gitattributes` /
  autocrlf normalization. State it plainly.

## Q3 — Is the remote actually in sync? (the "pushes not correct" question)
- `git fetch origin`
- `git rev-list --count origin/main..HEAD` (ahead) and
  `git rev-list --count HEAD..origin/main` (behind)
- `git log --oneline -5` vs `git log --oneline -5 origin/main`
- Verdict: 0 ahead / 0 behind → GitHub has 100% of the real code.

## Q4 — Is anything that should NOT be in git tracked?
- `git ls-files | grep -iE '\.db$|node_modules/|__pycache__/|\.env$'`
- Check `.gitignore` covers: `*.db`, `*.db-journal`, `node_modules`, `__pycache__`,
  `.env`, `frontend/build`, `.claude/`.
- Verdict: list anything tracked-but-shouldn't-be, and anything untracked-but-should-be-ignored.

## Q5 — Untracked local-only files (never pushed)
- `git status --porcelain | grep '^??'`
- Classify each: keep+commit (e.g. docs), or ignore (e.g. `.claude/`, test DBs).

## Q6 — Does the BACKEND actually run? (read-only smoke)
- `pip install -r backend/requirements.txt` (into a venv or --break-system-packages)
- `cd backend && DATABASE_URL=sqlite:////tmp/verify.db SECRET_KEY=test python -c "import main; print('routes', len([r for r in main.app.routes if getattr(r,'path','')]))"`
- Verdict: imports clean + route count printed → backend loads.

## Q7 — Does the FRONTEND compile? (read-only)
- `cd frontend` (ensure `node_modules` present; if not, `npm ci`)
- Compile-check all source without a full build:
  `NODE_ENV=production BABEL_ENV=production node -e "const b=require('@babel/core'),g=require('glob');let bad=[];for(const f of g.sync('src/**/*.{js,jsx}')){try{b.transformFileSync(f,{presets:[require('babel-preset-react-app')]})}catch(e){bad.push(f+' :: '+e.message.split('\n')[0])}}console.log('checked',g.sync('src/**/*.{js,jsx}').length,'failures',bad.length);bad.forEach(x=>console.log(x))"`
- Optional full build (may be slow): `CI=false npm run build`.
- Verdict: 0 failures → all frontend source compiles.

## Q8 — Were the work-order features actually implemented?
- `ls backend/agents/` — confirm: attendance_agent, timetable_agent,
  parents_agent, announcements_agent.
- `grep -oE 'class [A-Za-z]+' backend/models.py | grep -iE 'attend|time|parent|announce|submiss'`
- Confirm xlsx (openpyxl), razorpay, PWA service worker, Alembic, railway config
  exist. Report present/missing per feature.

## Q9 — Deploy-readiness sanity (read-only)
- `api.js` uses `REACT_APP_API_BASE` (not hardcoded localhost)?
- `main.py` CORS reads env (not hardcoded)?
- `database.py` reads `DATABASE_URL` with fallback?
- `.env.example` documents all keys? `railway.json`/`Procfile` present?
- Report each PASS/FAIL.

---

## Final output
Write `VERIFICATION_READONLY_REPORT.md` containing, for each Q: the evidence
(command + key output) and a one-line verdict. End with a **ROOT CAUSE** section
(one paragraph) and a **RECOMMENDED FIX (do not apply)** section listing the exact
safe commands the human should run. Then STOP. Do not commit or push.
