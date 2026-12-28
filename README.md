# Lead research bot

A scheduled job that finds small companies worth contacting, checks them, and puts them in a review queue. **It never contacts anyone.** I read each lead and send every message by hand.

I built it to find customers for my own products. Right now it looks for freight forwarders in the UAE and accounting firms in the UK.

## How it works

```
6am UTC -> search Google Maps -> read each website -> filter -> remove duplicates -> draft -> review queue
                                                                                                  |
                                                                                       I approve and send
```

1. **Trigger.** An outside scheduler starts the GitHub Actions workflow each morning. GitHub's own cron was skipping runs or starting hours late.
2. **Search.** Playwright searches Google Maps by business type and area. The list rotates, so each day covers different places.
3. **Read.** It opens each company's website and looks for contact details, a quote form and signs of size.
4. **Filter.** It drops companies that are too big, too small or in the wrong trade.
5. **Remove duplicates.** Name, phone, WhatsApp number and website are compared with every lead already in the sheet.
6. **Draft and queue.** The rest go to a Google Sheet with a draft message, marked `REVIEW`. Leads with no usable number are marked `NEED EMAIL`.

## No model in the daily run

An LLM wrote the first drafts. I replaced it with fixed templates and plain rules, because I wanted the same result every time. The model code is still in [`v2/draft.py`](v2/draft.py) for other industries that are paused.

A run takes about an hour and costs close to nothing.

## How I know when it is wrong

- A run that crashes shows as failed in GitHub Actions.
- Each search logs how many new leads it found, so a search that stops working is visible.
- I review every lead. That is where the quiet mistakes show up, and many of them become rules:

| What I caught | What changed |
|---|---|
| A Google listing linked to another company's website, so a message was addressed to the wrong business | If the website address doesn't match the business name, the mobile number on the Google listing is used first |
| House movers and document typing centres appeared as freight companies | Those trades are filtered by name |
| The same company came back under a slightly different name | Names are cleaned before comparing, and phone and website are compared too |

## Known limits

- **The quiet mistakes still depend on me.** Nothing scores the leads automatically yet. That is what I would build next.
- **A search can run dry without telling me.** The accounting searches added nothing from 20 December, because every firm they found was already in the sheet. The runs still showed as successful, and it only came to light on the 28th, in the logs. An alert for this is next on the list.
- If a website doesn't match the business and the listing has no mobile number, the website's number is still used. My review is the only check there.
- A crash in the freight step is logged but doesn't fail the whole run, so it is easy to miss.
- The rules have no automated tests.

## The version I switched off

The first version, in the main folder (`main.py`, `run_*.py`, `emailer.py`), found businesses across many industries and emailed them automatically three times a day. Its workflows are disabled.

It sent plenty of emails, but nobody looked at them first and they had no personal touch. I wanted quality over quantity, so I rebuilt it in [`v2/`](v2/) to do the research and stop before the send. The old code is here for reference.

## Layout

| Path | What it does |
|---|---|
| `v2/freight.py` | Freight searches, filters, duplicate checks and drafts |
| `v2/pipeline.py`, `v2/accounting.py` | The same for accounting firms |
| `v2/enrich.py` | Reads a company's website |
| `scraper.py` | Searches Google Maps with Playwright |
| `.github/workflows/v2_pipeline.yml` | The daily run |

## Run it

```bash
pip install -r requirements.txt
playwright install chromium
python -m v2.freight --limit 5
```

It needs a Google service account in `credentials.json` and a Google Sheet shared with it.

Built with AI coding agents.
