# KNOWN ISSUES — Sage

**Status:** open, logged 2026-07-18. **Updated 2026-12-15:**

- §1 No CI: **fixed.** `.github/workflows/ci.yml` runs backend pytest, frontend tests and a CI build.
- §2 `.gitattributes`: **fixed** earlier (commit "LF normalization via .gitattributes").
- §3 Public demo credentials: **fixed.** Production never seeds `owner123`; demo logins only show
  and work in `DEMO_MODE`, where password/email changes, user deletion and the data wipe are blocked.
- §4 `data/seed_students.csv`: synthetic (seeded RNG). Aadhaar values now start with `0`, which UIDAI
  never issues, so they can't collide with a real person's ID. Tests no longer rewrite this file.

- Rate limiting: **added.** Failed logins and reset-code guesses are limited; demo-mode AI calls
  are capped per visitor (10/hour) and per instance (100/day), all env-configurable.

Still open: rate-limit counters are in-memory (one worker/replica only), no scheduled reset of
demo data, most UI pages untested.

Sage is the strongest repo in the portfolio by the scan's own measures: 31 commits,
156 tracked files, **17 test files**, **16 of 16 dependencies pinned**, no junk
tracked. The issues below are refinements, not problems.

---

## 1. No CI — the biggest missed opportunity

`.github/workflows/` is absent.

This repo already has 17 test files and fully pinned dependencies. It is the one
project where CI would be nearly free to add and would immediately pay off: a green
badge on the README of your strongest project is the cheapest credibility signal
available.

Copy `Rippl-Predict/.github/workflows/ci.yml` as a starting point — it is the only
repo in the portfolio that has one.

---

## 2. No `.gitattributes`

Sage is FastAPI + React. Without `.gitattributes`, GitHub's linguist may report the
primary language as JavaScript or HTML rather than Python, based on the frontend
bundle size. Verify what GitHub currently shows, and if it misrepresents the project:

```
frontend/dist/**   linguist-generated
frontend/build/**  linguist-generated
*.html             linguist-detectable=false
```

---

## 3. Demo credentials are public by design — confirm the deployment is safe

`frontend/src/components/CredentialsCard.jsx` is tracked and contains seeded demo
logins:

```
owner@sage.school     / owner123
staff@sage.school     / staff123
teacher1@sage.school  / teacher123
student1@sage.school  / student123
parent1@sage.school   / parent123
```

**This is not a code problem.** The domain is fake, the accounts only exist when
`SEED_DEMO=true`, and the component explicitly tells users to change the password
and distinguishes seeded accounts from custom ones. That is correct design for a
self-hosted demo.

**The risk is deployment, not source.** If a publicly reachable Sage instance is
running with `SEED_DEMO=true`, anyone can sign in as owner with `owner123`.

Check the live deployment (`sageai.up.railway.app` per the profile README) and
confirm either:
- `SEED_DEMO=false` in production, or
- the demo instance holds no real data and that is intentional

---

## 4. `data/seed_students.csv` is tracked — confirm it is synthetic

A tracked CSV of student data in a public school-ERP repo. Almost certainly seeded
fake data, but confirm — student records are a sensitive category, and this session
already found real client data in another repo that was assumed to be sample data.

```powershell
git show "HEAD:data/seed_students.csv" | Select-Object -First 3
```

---

## 5. `D:\Projects\Sage` is a different project with the same name

Not a copy. The B folder is a separate 4-commit repo with **0 shared commits** with
the A repo — two independent `git init` operations, not a fork.

- B: branch `master`, 4 commits, HEAD `39d2fd7`, 106 tracked files
- A: branch `main`, 31 commits, HEAD `dab2a08`, 156 tracked files
- Content: 50 files only in A, 4 only in B (`backend/school.db`, `school_v2.db`,
  `school_v3.db`, `school_v4.db` — untracked SQLite snapshots), 53 differing files
  **all newer on A**

B's code is fully superseded. Its history is preserved on GitHub as the
**`legacy-initial-code`** branch (pushed 2026-07-18). Its `origin` remote was then
removed so a stray push from that folder cannot reach the real repo.

The B folder's only unique content is those four `school*.db` snapshots, which are
gitignored and were not preserved by the branch push. If they matter, copy them out
separately.

---

## 6. Other

- 1 file contains a TODO/FIXME/HACK marker.
- LICENSE is MIT, GitHub reports `mit` — correct and consistent.
- README is 112 lines and leads with a clear differentiator (AI layer with
  human-approval cards, audit trail). Good.
- Public, 617 KB, actively worked.

---

## Verify these claims

```powershell
git log --oneline | Measure-Object -Line
git ls-files | Select-String -Pattern "(^|/)tests?/|test_.*\.py$" | Measure-Object
git show "HEAD:backend/requirements.txt" | Select-String -Pattern "=="
git ls-files | Select-String -Pattern "\.github/workflows/"
gh api repos/Gaurav-0704/Sage/branches --jq ".[].name"
```
