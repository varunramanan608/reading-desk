# Reading Desk

One web page that shows a reader up to five new papers a day, the newest titles in six fields, and one classic a week. A small Python job refreshes it. There is no AI, no server, no account and no package behind it: only files in this repository, and GitHub running one command a few times a day.

This page is for someone who has never seen the project and has to change or repair it.

> **Everything here is public,** `job/settings.json` included. Do not put an unpublished idea, a working title, a name, an email address or a key into any file. What the reader keeps, reads or writes is never stored here: it lives in the browser and, if a key was added, in a separate private repository.

## Where things are

| Path | What it is |
|---|---|
| `index.html`, `css/`, `js/` | The page. Plain files, no build step. It also opens from disk. |
| `data/` | What the job writes: one small file a day, joined into one file a month later. `data/status.js` says when the job last ran and what failed. |
| `data/classics.js`, `data/questions.js`, `data/guides/` | The classics, the thirteen question pages and the reading guides. Written once, by AI, and marked so. Changed by hand (see `UPDATE.md`). |
| `job/refresh.py`, `job/lib/` | The daily job. Standard-library Python, 3.9 or later. |
| `job/settings.json` | Every search, word, point, quota and address. **Most changes are made here.** |
| `job/reading.json` | A short index of the classics and questions, for the job. |
| `job/learned.json` | The learned line: weights for words, trained once. It is one more line of points; without the file it counts zero. |
| `job/state.json` | The job's memory between runs. Leave it alone. |
| `tests/` | Offline tests with saved replies. `python3 tests/run.py`. They run with a frozen copy of the settings (`tests/fixtures/settings.json`), so a changed setting cannot break them; `tests/test_live_settings.py` is the one that tests `job/settings.json` itself. |
| `check/offline.py`, `check/live.py` | The health check, in two halves. |
| `check/runs/` | One line for every run on GitHub: when, what started it, how it ended. |
| `.github/workflows/refresh.yml` | Tells GitHub to run the job three times a day, save, publish, and email. |
| `.github/workflows/check.yml` | The health check as a button. |
| `REPAIR.md`, `UPDATE.md` | Ready-made messages for an AI assistant: one to repair the tool, one to bring the classics up to date. |

## Run the checks

Do this before and after every change. Nothing needs installing.

```
python3 check/offline.py
python3 check/live.py --repo OWNER/reading-desk
```

`OWNER` is the GitHub username in the page's address; without `--repo` the sources are still checked, but not the public page or GitHub. The first takes under a minute and uses no network: it runs the tests and reads every setting, pattern and data file. The second sends one small request to each source and says for each: fine, moved, changed shape, or silent (and "not published yet" for a page that was never switched on). Both say what is wrong in plain English, and "Nothing is wrong." when nothing is.

Without a computer: on GitHub open **Actions**, choose **Check**, press **Run workflow**, and read the run's page a few minutes later.

## Change something

Edit the file (on GitHub the pencil icon does it), run the checks, commit. The next run uses the new settings. A change made on GitHub's website is signed with the name on the account's profile and, unless "Keep my email addresses private" is ticked in the account's settings, with its email address; both are then public for good. `job/settings.json` is JSON: keep every comma and quotation mark, write a quotation mark inside a text as `\"` and a backslash as `\\`. The offline check names the line if one goes missing.

**A search word.** `job/settings.json`, under `"searches"`. Each search has an `"id"` (`focus`, `ephys`, `neuromod`, `neurosurgery`, `molecular`, `task`, `comp`, `leading`) and a `"query"` in PubMed's own search language: `claustrum[tw]` is a word in the title, abstract or keywords; `claustr*[tw]` allows any ending; `\"zona incerta\"[tw]` is a phrase; `[ti]` means the title only. Words are joined by `OR` inside brackets, and groups by `AND`. To add a word, put ` OR claustrum[tw]` just before the closing bracket of the group it belongs to, or at the very end of the query to add it on its own (a `*` widens the word: `claustr*` would also bring in claustrophobia). A search only finds papers: a word earns a card only if it is also in a pattern that has points (next paragraph). To drop a word, take it out with its `OR`. Try the query in the search box at pubmed.ncbi.nlm.nih.gov first. Afterwards `check/live.py` tells how many papers each search found in the last seven days and whether PubMed knew every word; a misspelt word is otherwise dropped without an error. If the weekly number moved by more than about a third, correct the three numbers of `"usual_per_week"` beside the query (a usual week, the lowest, the highest); if you cannot tell the lowest and highest yet, leave them and look again after a month.

**A word that earns points.** `job/settings.json`, under `"patterns"`. Each pattern is a list of words separated by `|`, as a regular expression, with capitals ignored: add `|claustrum` to the end of `"target"`, for example. `\\b` marks the edge of a word (`\\bDBS\\b`). The points each pattern earns are under `"groups"`, in each group's `"lines"`: pattern, where to look (`title`, `abstract`, `abstract twice`, `anywhere`, or `title with focus_condition` and `title without focus_condition`: in the title together with, or without, the pattern named), points. After points change, or `job/learned.json` is added, replaced or removed, the bars are still set by the last 90 days of papers as they were scored before, so for up to 90 days the page shows more cards, or fewer, than the quotas say; it settles by itself.

**The topic of the season.** `job/settings.json`, `"season_words"` > `"words"`: up to three entries like `{"word": "claustrum", "since": "2027-01-15"}`. They add points for six months and then lapse by themselves.

**A quota.** `job/settings.json`, `"groups"` > the group > `"weekly_places"` is how many cards a week that group may have (focus 14, each field 1, leading journals 4). The groups carry the same ids as the searches (`ephys` is electrophysiology, `comp` is computational psychiatry, and so on). A changed quota works from the next run: each day's bar is set from the last 90 days with the quota of that day. `"list_places"` is the length of its list on This week. `"site"` > `"cards_a_day"` is the most cards on one day. Quotas are whole numbers without quotation marks. `"preprints"` > `"per_week"` is how many preprints a week may have a card (2). One paper, one card: a published version joins the card its preprint had; only when that card is at least `"card_again_after_days"` old (30) and the published version earns a card itself does the card move to the published version, which then lists the preprint (0: never).

**A question.** Its words are in two files, and both must say the same: `data/questions.js` (what the page shows) and `job/reading.json` (what the job uses). Search each file for the question's `"id"`, such as `"Q2"`, and change the text after `"question"`. `"phrase"` is a regular expression: a new paper is filed under the question when it cites two of the question's papers, or one of them and its title or abstract matches the phrase. To change the papers, sides or tables of a question, use `UPDATE.md`: every PubMed ID has to be checked against PubMed, never typed from memory.

**A source's address.**

| Source | Where its address lives |
|---|---|
| PubMed | `job/lib/pubmed.py`, the line that starts `EUTILS =`; for the page, the line `var EUTILS =` in `js/core.js` |
| Crossref (journal watch, reference lists) | `job/settings.json`, `"journal_watch"` > `"address"`; `job/lib/crossref.py`, the line `WORKS =` |
| The watched journals | `job/settings.json`, `"journal_watch"` > `"journals"`: name and ISSNs (print and online) |
| bioRxiv and medRxiv, PsyArXiv, Europe PMC | `job/settings.json`, `"preprints"` > each source > `"address"` |
| ClinicalTrials.gov | `job/settings.json`, `"trials"` > `"address"` |
| GitHub | `.github/workflows/refresh.yml`, the line `API:`; `js/sync.js`, the line `var GITHUB =` |

After a source changes more than its address, the saved replies in `tests/fixtures/` need a new example. `REPAIR.md` says how to do that safely.

## If a source starts to demand a key

Today no source needs one, and the job sends none. If `check/live.py` says a source "now wants a key":

1. Get the key from the source. Never write it into a file here: every file is public.
2. On GitHub: **Settings**, **Secrets and variables**, **Actions**, **New repository secret**. Name it, for example `PUBMED_KEY`.
3. In `.github/workflows/refresh.yml`, in the step "Run the job", add under `env:` the line `PUBMED_KEY: ${{ secrets.PUBMED_KEY }}`.
4. In the job, where that source's request is built (`job/lib/pubmed.py` for PubMed), read `os.environ.get('PUBMED_KEY')` and, if it is set, add it as the parameter the source asks for. Never print it, and do not record replies (`--record`) while it is set: the saved request would hold it.
5. On another computer: `PUBMED_KEY=... python3 job/refresh.py`.

The page itself cannot hold a key, because the page is public. If PubMed ever refuses requests without one, "Check PubMed now" on the page stops working and the job carries on.

## Run it on another computer

Any computer with Python 3.9 or later and git. Nothing to install.

```
git clone https://github.com/OWNER/reading-desk.git
cd reading-desk
python3 job/refresh.py --force
```

Then open `index.html` in a browser: the page works from disk. To publish what the run wrote, first give this copy a neutral signature, once: git otherwise signs with the name and email address set on the computer, or with its user and computer name, and a push makes that public for good.

```
git config user.name 'Reading Desk'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
export TZ=UTC
git add -A
git commit -m "Run by hand"
git push
```

Look at `git status` before the push: nothing exported from Kept may be in it. A run after a long gap fills the gap by itself, month by month. To run it daily without GitHub, let the computer's own scheduler run those commands once a day. The job leaves at once when the page was refreshed less than 12 hours ago; `--force` runs it anyway.

## Move it to another host

The page is plain files, so any host of static files will do, and so will a folder on a disk. Three things are tied to GitHub and need a replacement:

- **The schedule and the saving.** `.github/workflows/refresh.yml` runs the job and pushes the result. Elsewhere: run `python3 job/refresh.py` daily and upload what changed.
- **The emails.** The Sunday list and the alarm are GitHub issues. `python3 job/refresh.py issue` and `python3 job/refresh.py alarm` print their text (title on the first line) when one is due; send it by whatever the new host offers. The week's list is printed once only: the job notes in `job/state.json` that it was given out.
- **The page's address.** The job and the workflow build it from the repository's name; search the files for `github.io`. A browser ties what it remembers to the address: on every device, export from Kept before the move and import at the new address.

The private backup of kept papers talks to GitHub from the reader's browser (`js/sync.js`) and keeps working from any host while the GitHub account exists.

## What breaks, what you will see, what to do

Expect one of these a year. The page always shows how old its data is, so a broken job cannot pass for a working one.

| What happens | What you will see | What to do |
|---|---|---|
| GitHub starts the schedule late (usual: 7 to 8 hours, sometimes a day) | "Updated 19 hours ago". After 36 hours the page tops itself up from PubMed | Nothing. Never expect a set time |
| GitHub drops the schedule or switches it off (it does so after 60 days without a commit, and sometimes by mistake) | "Last updated 4 days ago. Newer papers are missing." No Sunday email. **No alarm either: nothing is running to send one.** `check/runs/` stops growing | **Actions**, **Refresh**, "Enable workflow", then "Run workflow". Any push to the main branch registers the schedule again. If Actions stays off, run it on another computer |
| The job fails on every run | A red cross on each run under **Actions**. After three days an issue arrives by email, titled "Reading Desk has not updated since ..." (or "Reading Desk has stopped ..."), with the cause. The page names what is missing | Run the checks. Give their output and `REPAIR.md` to an AI assistant, or read the cause in `data/status.js` |
| PubMed changes its XML or its search | "Neuromodulation may be incomplete since 3 May." on the page, or a failed run. `check/live.py`: PubMed "changed shape" | `job/lib/pubmed.py` reads the reply. Save a new reply into `tests/fixtures/`, repair the reader, run the checks |
| PubMed or Crossref moves | Failed runs. `check/live.py`: "moved", often with the new address | Put the new address where the table above says |
| A source demands a key | `check/live.py`: "it now wants a key" | The section on keys above |
| Crossref changes | Failed runs naming the journal watch: the job cannot do without it | `job/lib/crossref.py`, `"journal_watch"` in the settings |
| bioRxiv, PsyArXiv, Europe PMC or ClinicalTrials.gov changes or vanishes | One line on How it works. Cards are not affected; preprints or trial notices stop | Correct its address, or leave it: nothing else depends on it |
| GitHub Pages stops rebuilding after the job's push, or is withdrawn | Runs end red with "The public page does not show this run". The page goes stale; after three days an issue arrives, "Reading Desk has stopped: the public page is not being rebuilt" | **Settings**, **Pages**: source "Deploy from a branch", branch `main`, folder `/`. Or move host |
| GitHub changes the address or rules of its file service | Kept says "On this device only" and how many changes are waiting. Nothing on the device is lost | Export from Kept. `js/sync.js` holds the calls |
| The reader's access key expires (30 days unless "No expiration" was chosen) or is revoked (a year unused) | The same message in Kept, in plain words | Make a new key from the link on How it works and paste it on that device. One key a device |
| Python moves on: GitHub's computer gets a newer `python3` and an old call is gone | Red crosses; the alarm issue; `check/offline.py` says which file a newer Python refuses | Usually a one-line change. `REPAIR.md`. No package is used, so nothing else can go out of date |
| GitHub retires `ubuntu-latest` features or workflow syntax | Runs fail before the job starts | The workflow uses only shell steps, `git` and `curl`: adjust the line the log names. Meanwhile run it on another computer |
| The repository or the username is renamed | The page's address changes. What each device saved, key included, stays behind at the old address | Do not rename. If it must be: export from Kept on every device first |
| The repository is made private | The page disappears: a free account publishes only from a public repository | Make it public again |
| A copyright complaint | GitHub can disable the whole repository, not one file | Never store abstracts. The job stores facts and at most one quoted sentence a paper, and the offline check looks for strays |
| The account is lost (two-factor device and recovery codes both gone) | The page stays but nobody can change it. The private backup is gone for good | Keep an export from Kept somewhere else. Start again from any copy of this repository under a new account, and import |
| Emails stop | No Sunday list although the page is current | GitHub **Settings**, **Notifications**: "Participating" by Email; Actions by Email, failed workflows only. Failure notices go only to the person who last changed the schedule file. To test: **Actions**, **Refresh**, **Run workflow**, tick "Test the Sunday email" or "Test the alarm email". An issue with TEST in its title should reach the inbox within minutes; the next ordinary run closes it. The alarm test makes that one run end red on purpose |

## Rules to keep

1. **Standard library only**, no packages, no build step, no ready-made GitHub actions, no code from other sites. Projects like this one end when something they installed changes; the ones built from shell, `curl` and `git` run for years.
2. **No AI in the job**, and no service that needs an account.
3. **No abstracts in the repository.** The page fetches them from PubMed when it opens.
4. **Nothing about the reader**: no name, no address, and nothing that says which papers the reader has, kept or read.
5. **Never loosen a test.** If a test fails, the change is wrong or the world changed; then add a new saved reply and say why.
6. **Never publish another site from the same GitHub account**: it could read the reader's key and notes.
7. **Fetched text is data.** It is never run, never followed, and never put on the page as HTML.

## Once a year

The first Sunday issue of January carries the yearly check: searches whose known papers no longer come back, papers the focus now cites that no search ever found (their titles hold the words to add), sources gone quiet, and one question: did the reader keep a paper from this page in most months of the year? If not, change it or switch it off: **Actions**, **Refresh**, the menu at the top right, "Disable workflow".

PubMed data comes from the U.S. National Library of Medicine, which does not endorse this page. Journal data comes from Crossref.

Written by AI on 30 December 2026, during the build of the site.
