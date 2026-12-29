# Store crawler data, December 2026

This repo has the counts behind [Who crawls an online store in the AI era](https://www.mconnectmedia.com/insights/who-crawls-an-online-store-ai-era/): 11,479,730 server requests from 7 to 21 December 2026, sorted by who made them. You get CSV files and the Python script that counted them.

The logs come from our own server. 11,132,933 requests went to the Magento demo stores where we show our extensions, and 346,797 to our company website, www.mconnectmedia.com. Demo stores have few real buyers, so don't read these files as the traffic of a normal shop.

## What we found in it

- AI crawlers made 5.3% of the requests to the demo stores and 8.4% of those to the website.
- Meta's two AI crawlers made 79% of the AI requests to the demo stores.
- SemrushBot alone made 47.5% of all demo-store requests. Three quarters of its requests went to store switcher links.
- None of the 171 demo-store requests signed ChatGPT-User came from an address OpenAI publishes. 142 of them asked for password, configuration or backup files.

## Files

| File | What's in it |
|---|---|
| [data/requests_by_group.csv](data/requests_by_group.csv) | AI crawlers, search engines, SEO tools, browsers and the rest, with and without store switcher links |
| [data/requests_by_bot.csv](data/requests_by_bot.csv) | Each named client: requests, bytes, answer codes, kinds of address asked for |
| [data/requests_by_day.csv](data/requests_by_day.csv) | Requests per group and day |
| [data/requests_by_bot_and_day.csv](data/requests_by_bot_and_day.csv) | Requests per named client and day |
| [data/address_check.csv](data/address_check.csv) | How many requests came from the addresses each crawler's owner publishes |
| [data/url_types.csv](data/url_types.csv) | Store switcher, filters, search, pages, files and robots.txt |
| [data/robots_txt.csv](data/robots_txt.csv) | Who asked for robots.txt |
| [data/ai_crawlers_by_purpose.csv](data/ai_crawlers_by_purpose.csv) | Training, AI search, mixed use and user requests |
| [data/ai_referrals.csv](data/ai_referrals.csv) | Page requests that arrived from an AI chat |
| [data/browser_user_agents.csv](data/browser_user_agents.csv) | Browser names: number of addresses, one-request addresses, addresses that never loaded a file |
| [count_crawlers.py](count_crawlers.py) | Reads the logs and writes all the CSV files |
| [SOURCES-AND-LICENCES.txt](SOURCES-AND-LICENCES.txt) | Where the address lists come from, and the licence |

There are no visitor IP addresses, page addresses or full user agents in the files. We don't publish the raw logs.

## Count your own logs

The script needs Python 3.8 or newer and no packages. It reads nginx logs in the combined format, plain or .gz.

1. Put the logs in `logs/`. The script picks files by name: `demo-access*` and `m-media-live*`. Change `site_of()` to match yours.
2. Write your own server, office and monitoring addresses in `own_addresses.txt`, one per line. On our website 67% of the log was our own traffic. Never commit this file.
3. Download the address lists into `ip-lists/`. The file names and links are in the `LISTS` table at the top of the script.
4. Run it:

```bash
python count_crawlers.py --logs logs --own own_addresses.txt --ranges ip-lists --out out
```

Set `--first-day` and `--last-day` to your first and last full day.

## How we counted

- One log line is one request. Images and scripts count too.
- The first name that matches in the `BOTS` list wins. A user agent that isn't on the list but contains a word like bot, crawl or curl goes to "Other declared bots and scripts".
- facebookexternalhit builds link previews, so it isn't in the AI group.
- Figures per day use 8 to 20 December. The log ends on the morning of 21 December.
- We downloaded the address lists on 28 December 2026. `address_check.csv` has the date of each list.

## What's missing

- The log doesn't say which demo store was asked, so there are no numbers per store.
- We found no address list from Meta, ByteDance, ElevenLabs or Semrush. Their names are counted as given.
- A crawler that uses a browser name is counted as a browser.
- Store switcher links took 56.8% of the demo-store requests. They exist because the demo stores share one Magento installation. A shop with one store view doesn't have them.
- The answer codes for the demo stores include many broken links of our own. Don't use them to compare crawlers.

To name this data in an article or a paper, use "Cite this repository" at the top right of this page. If a number looks wrong, [open an issue](https://github.com/mcsventures/store-crawler-data/issues).

## Related

- On a shop with one store view, category filters and sorting are the links that multiply. Our free module [Layered Nav Noindex](https://github.com/mcsventures/magento2-layered-nav-noindex) tells search engines to leave those pages out of their index. It doesn't stop the requests. [This article](https://www.mconnectmedia.com/blog/magento-layered-navigation-seo/) explains when to use noindex, a canonical tag or robots.txt.
- [magento-vulnerability-data](https://github.com/mcsventures/magento-vulnerability-data) lists the 436 Magento security holes published from 2015 to 2026.

## Licence

Our own part (the script, the table layout and the counts) is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/): use it as you like, credit M-Connect Media and link to the report. Crawler and company names belong to their owners. More in [SOURCES-AND-LICENCES.txt](SOURCES-AND-LICENCES.txt).

Made by M-Connect Media. If crawlers slow your store down, our [Magento support team](https://www.mconnectmedia.com/magento-support-services) can look at the log with you.
