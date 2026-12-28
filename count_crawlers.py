#!/usr/bin/env python3
"""Count who requests pages from a web server, from nginx access logs in the combined format.

  python count_crawlers.py --logs DIR --own own_addresses.txt --ranges ip-lists --out DIR

--logs    folder with the unpacked logs. Files starting "demo-access" are the demo stores,
          "m-media-live" is www.mconnectmedia.com. Other files are ignored. Plain and .gz both work.
--own     text file with one IP address per line: your server, office, monitors and own crawlers.
          Requests from these addresses are removed before anything is counted. Never publish this file.
--ranges  folder with the IP lists the crawler owners publish (JSON with a "prefixes" array).

The output holds counts only: no IP addresses, no URLs, no query strings, no full user agents.
"""
import argparse, bisect, csv, gzip, ipaddress, json, multiprocessing, os, re, statistics
from collections import Counter, defaultdict
from urllib.parse import urlsplit

# Order matters: the first token found in the lower-case user agent wins.
# (name, owner, group, purpose, tokens)
BOTS = [
    ("GPTBot", "OpenAI", "AI crawler", "training", ["gptbot"]),
    ("OAI-SearchBot", "OpenAI", "AI crawler", "AI search", ["oai-searchbot"]),
    ("ChatGPT-User", "OpenAI", "AI crawler", "user request", ["chatgpt-user"]),
    ("ClaudeBot", "Anthropic", "AI crawler", "training", ["claudebot"]),
    ("Claude-SearchBot", "Anthropic", "AI crawler", "AI search", ["claude-searchbot"]),
    ("Claude-User", "Anthropic", "AI crawler", "user request", ["claude-user"]),
    ("PerplexityBot", "Perplexity", "AI crawler", "AI search", ["perplexitybot"]),
    ("Perplexity-User", "Perplexity", "AI crawler", "user request", ["perplexity-user"]),
    ("Meta-ExternalAgent", "Meta", "AI crawler", "training", ["meta-externalagent"]),
    ("Meta-WebIndexer", "Meta", "AI crawler", "AI search", ["meta-webindexer"]),
    ("Meta-ExternalFetcher", "Meta", "AI crawler", "user request", ["meta-externalfetcher"]),
    ("Amzn-SearchBot", "Amazon", "AI crawler", "AI search", ["amzn-searchbot"]),
    ("Amzn-User", "Amazon", "AI crawler", "user request", ["amzn-user"]),
    ("Amazonbot", "Amazon", "AI crawler", "mixed", ["amazonbot"]),
    ("Applebot", "Apple", "AI crawler", "mixed", ["applebot"]),
    ("Bytespider", "ByteDance", "AI crawler", "training", ["bytespider"]),
    ("CCBot", "Common Crawl", "AI crawler", "training", ["ccbot"]),
    ("ElevenlabsCrawler", "ElevenLabs", "AI crawler", "training", ["elevenlabscrawler"]),
    ("DuckAssistBot", "DuckDuckGo", "AI crawler", "user request", ["duckassistbot"]),
    ("MistralAI-User", "Mistral", "AI crawler", "user request", ["mistralai-user"]),
    ("Googlebot", "Google", "Search engine", "web search", ["googlebot"]),
    ("Other Google fetchers", "Google", "Search engine", "other Google", ["googleother", "google-inspectiontool", "storebot-google", "adsbot-google", "feedfetcher-google", "mediapartners-google"]),
    ("Bingbot", "Microsoft", "Search engine", "web search", ["bingbot", "bingpreview"]),
    ("PetalBot", "Huawei", "Search engine", "web search", ["petalbot"]),
    ("Baiduspider", "Baidu", "Search engine", "web search", ["baiduspider"]),
    ("Sogou", "Sogou", "Search engine", "web search", ["sogou"]),
    ("YandexBot", "Yandex", "Search engine", "web search", ["yandex"]),
    ("DuckDuckBot", "DuckDuckGo", "Search engine", "web search", ["duckduckbot"]),
    ("SemrushBot", "Semrush", "SEO tool", "SEO tool", ["semrush", "siteauditbot"]),
    ("AhrefsBot", "Ahrefs", "SEO tool", "SEO tool", ["ahrefs"]),
    ("MJ12bot", "Majestic", "SEO tool", "SEO tool", ["mj12bot"]),
    ("DotBot", "Moz", "SEO tool", "SEO tool", ["dotbot"]),
    ("DataForSeoBot", "DataForSEO", "SEO tool", "SEO tool", ["dataforseo"]),
    ("facebookexternalhit", "Meta", "Link preview", "link preview", ["facebookexternalhit"]),
]
GENERIC = re.compile(r"bot|crawl|spider|slurp|scan|headless|scrap|fetch|monitor|inspect|check|archiver"
                     r"|python|curl/|wget|go-http|httpx|axios|okhttp|java/|libwww|http-?client"
                     r"|finder|feedburner|https?://|compatible; (?!msie)")
# Phones whose model name contains "bot", so they are not taken for robots.
NOT_BOT = re.compile(r"cubot")
LISTS = {  # crawler: (file in --ranges, where it is published)
    "Googlebot": ("googlebot.json", "https://developers.google.com/static/crawling/ipranges/common-crawlers.json"),
    "Bingbot": ("bingbot.json", "https://www.bing.com/toolbox/bingbot.json"),
    "GPTBot": ("gptbot.json", "https://openai.com/gptbot.json"),
    "OAI-SearchBot": ("searchbot.json", "https://openai.com/searchbot.json"),
    "ChatGPT-User": ("chatgpt-user.json", "https://openai.com/chatgpt-user.json"),
    "ClaudeBot": ("claudebot.json", "https://claude.com/crawling/bots.json"),
    "PerplexityBot": ("perplexitybot.json", "https://www.perplexity.ai/perplexitybot.json"),
    "Applebot": ("applebot.json", "https://search.developer.apple.com/applebot.json"),
    "Amazonbot": ("amazonbot.json", "https://amzndevresources.com/amazonbot/amazonbot-ip-addresses.json"),
    "CCBot": ("ccbot.json", "https://index.commoncrawl.org/ccbot.json"),
    "AhrefsBot": ("ahrefsbot.json", "https://api.ahrefs.com/v3/public/crawler-ip-ranges"),
}
# Files that hold passwords or keys. Nobody links to them; only someone looking for a leak asks for them.
SECRET = re.compile(r"/\.(?!well-known)[a-z]|wp-config|/config\.(json|ya?ml)|secret|credential|backup|\.sql|\.bak")
AI_REFERRERS = {"chatgpt.com": "OpenAI", "chat.openai.com": "OpenAI", "perplexity.ai": "Perplexity", "claude.ai": "Anthropic",
                "gemini.google.com": "Google Gemini", "copilot.microsoft.com": "Microsoft Copilot"}
STATIC = re.compile(r"\.(css|js|mjs|map|png|jpe?g|gif|webp|avif|svg|ico|woff2?|ttf|eot|mp4|webm|json|xml|txt|pdf)$")
MONTHS = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
META = {n: (o, g, p) for n, o, g, p, _ in BOTS}
_cache = {}


def classify(ua):
    """(name, group) for a user agent string."""
    r = _cache.get(ua)
    if r:
        return r
    u = ua.lower()
    r = None
    if u in ("", "-"):
        r = ("Empty user agent", "Empty user agent")
    else:
        for name, _o, group, _p, tokens in BOTS:
            if any(t in u for t in tokens):
                r = (name, group)
                break
        if not r:
            if GENERIC.search(NOT_BOT.sub("", u)):
                r = ("Other declared bots and scripts", "Other declared bots and scripts")
            elif u.startswith(("mozilla/", "opera/")):
                r = ("Browser user agent", "Browser user agent")
            else:
                r = ("Other software", "Other declared bots and scripts")
    if len(_cache) < 300000:
        _cache[ua] = r
    return r


def url_type(target):
    path, _, query = target.lower().partition("?")
    if "/stores/store/" in path:
        return "store switch"
    if "/catalogsearch/" in path:
        return "search"
    if path.endswith("/robots.txt"):
        return "robots.txt"
    if path.startswith(("/static/", "/media/", "/_next/")) or STATIC.search(path):
        return "static file"
    if query:
        return "query string"
    return "plain page"


def site_of(fn):
    return "demo stores" if fn.startswith("demo-access") else "company website" if fn.startswith("m-media-live") else None


def count_file(args):
    path, own = args
    fn = os.path.basename(path)
    site = site_of(fn)
    c = {k: Counter() for k in ("skip", "req", "bytes", "status", "url", "day", "claimed", "ref", "utm", "secret", "hour", "browser_ip")}
    with (gzip.open(path, "rb") if fn.endswith(".gz") else open(path, "rb")) as f:
        for raw in f:
            a = raw.decode("utf-8", "replace").rstrip("\r\n").split('"')
            head = a[0].split()
            rq = a[1].split(" ") if len(a) > 1 else []
            if head[0] in own:
                c["skip"][site, "own"] += 1
                continue
            if len(a) != 7 or len(rq) < 2:      # TLS noise, empty and broken request lines
                c["skip"][site, "no valid request line"] += 1
                continue
            ip, ts, target = head[0], head[3][1:], rq[1]
            status, size = a[2].split()[:2]
            date = "%s-%02d-%s" % (ts[7:11], MONTHS[ts[3:6]], ts[:2])
            name, group = classify(a[5])
            kind = url_type(target)
            size = int(size) if size.isdigit() else 0
            c["req"][site, name] += 1
            c["bytes"][site, name] += size
            c["status"][site, name, status[0] + "xx"] += 1
            c["url"][site, name, kind] += 1
            c["day"][site, date, name] += 1
            c["hour"][site, date, ts[12:14]] += 1
            if name in LISTS:
                c["claimed"][site, name, ip] += 1
                if SECRET.search(target.lower().partition("?")[0]):
                    c["secret"][site, name, ip] += 1
            if group == "Browser user agent":
                c["browser_ip"][site, ip, kind == "static file"] += 1
                ref = (urlsplit(a[3]).hostname or "") if a[3].startswith("http") else ""
                ref = ref[4:] if ref.startswith("www.") else ref
                if ref in AI_REFERRERS and kind != "static file" and rq[0] == "GET":
                    c["ref"][site, AI_REFERRERS[ref], status[0] + "xx"] += 1
                elif "utm_source=chatgpt.com" in target.lower() and kind != "static file" and rq[0] == "GET":
                    c["utm"][site, "OpenAI", status[0] + "xx"] += 1
    return c


def load_list(path):
    d = json.load(open(path, encoding="utf-8"))
    iv = {4: [], 6: []}
    for p in d["prefixes"]:
        n = ipaddress.ip_network(p.get("ipv4Prefix") or p.get("ipv6Prefix"), strict=False)
        iv[n.version].append((int(n[0]), int(n[-1])))
    out = {v: sorted(x) for v, x in iv.items()}
    return out, d.get("creationTime", ""), len(d["prefixes"])


def inside(ip, iv):
    a = ipaddress.ip_address(ip)
    v = int(a)
    return any(lo <= v <= hi for lo, hi in iv[a.version])


def pct(a, b, nd=2):
    return round(100 * a / b, nd) if b else None


def write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for a in ("logs", "own", "ranges", "out"):
        ap.add_argument("--" + a, required=True)
    ap.add_argument("--retrieved", default="", help="date the IP lists were downloaded, for the CSV")
    ap.add_argument("--first-day", default="2026-12-08")
    ap.add_argument("--last-day", default="2026-12-20")
    o = ap.parse_args()
    own = {l.split("#")[0].strip() for l in open(o.own)} - {""}
    files = [(os.path.join(o.logs, f), own) for f in sorted(os.listdir(o.logs)) if site_of(f)]
    T = defaultdict(Counter)
    with multiprocessing.Pool() as pool:
        for c in pool.imap_unordered(count_file, files):
            for k, v in c.items():
                T[k].update(v)
    os.makedirs(o.out, exist_ok=True)
    sites = ["demo stores", "company website"]
    names = [b[0] for b in BOTS] + ["Other declared bots and scripts", "Other software", "Browser user agent", "Empty user agent"]
    group = {n: META[n][1] if n in META else ("Other declared bots and scripts" if n == "Other software" else n) for n in names}
    KINDS = ["plain page", "query string", "search", "store switch", "static file", "robots.txt"]
    ST = ["2xx", "3xx", "4xx", "5xx"]
    total = {s: sum(v for (x, _), v in T["req"].items() if x == s) for s in sites}
    tbytes = {s: sum(v for (x, _), v in T["bytes"].items() if x == s) for s in sites}
    no_switch = {s: total[s] - sum(v for (x, _, k), v in T["url"].items() if x == s and k == "store switch") for s in sites}
    R = {"files": len(files), "removed": {s: {k: T["skip"][s, k] for k in ("own", "no valid request line")} for s in sites}, "total": total, "bytes": tbytes, "total_without_store_switch": no_switch}

    rows = []
    for s in sites:
        for n in names:
            r = T["req"][s, n]
            if r:
                rows.append([s, n, META.get(n, ("",))[0], group[n], META[n][2] if n in META else "", r, pct(r, total[s], 3), T["bytes"][s, n]]
                            + [T["status"][s, n, x] for x in ST] + [T["url"][s, n, k] for k in KINDS])
    write(os.path.join(o.out, "requests_by_bot.csv"), ["site", "client", "owner", "group", "purpose", "requests", "share_of_requests_pct", "response_bytes"]
          + ["status_" + x for x in ST] + ["url_" + k.replace(" ", "_").replace(".", "_") for k in KINDS], rows)

    def agg(s, pick):
        ns = [n for n in names if pick(n)]
        r = sum(T["req"][s, n] for n in ns)
        u = {k: sum(T["url"][s, n, k] for n in ns) for k in KINDS}
        st = {x: sum(T["status"][s, n, x] for n in ns) for x in ST}
        b = sum(T["bytes"][s, n] for n in ns)
        return {"requests": r, "share_pct": pct(r, total[s]), "bytes": b, "share_bytes_pct": pct(b, tbytes[s]), "gb": round(b / 1e9, 2),
                "filter_search_switch_pct": pct(u["query string"] + u["search"] + u["store switch"], r), "error_pct": pct(st["4xx"] + st["5xx"], r),
                "requests_without_store_switch": r - u["store switch"], "share_without_store_switch_pct": pct(r - u["store switch"], no_switch[s])}
    G = ["AI crawler", "Search engine", "SEO tool", "Link preview", "Other declared bots and scripts", "Browser user agent", "Empty user agent"]
    R["groups"] = {s: {g: agg(s, lambda n: group[n] == g) for g in G} for s in sites}
    R["googlebot"] = {s: agg(s, lambda n: n == "Googlebot") for s in sites}
    R["semrush"] = {s: agg(s, lambda n: n == "SemrushBot") for s in sites}
    R["declared_bots_all"] = {s: agg(s, lambda n: group[n] not in ("Browser user agent", "Empty user agent")) for s in sites}
    R["ai_purpose"] = {s: {p: agg(s, lambda n: group[n] == "AI crawler" and META[n][2] == p) for p in ("training", "AI search", "mixed", "user request")} for s in sites}
    owners = sorted({b[1] for b in BOTS if b[2] == "AI crawler"})
    R["ai_owner"] = {s: {w: agg(s, lambda n: group[n] == "AI crawler" and META[n][0] == w) for w in owners} for s in sites}
    cols = ["requests", "share_pct", "bytes", "share_bytes_pct", "filter_search_switch_pct", "error_pct", "requests_without_store_switch", "share_without_store_switch_pct"]
    write(os.path.join(o.out, "requests_by_group.csv"), ["site", "group"] + cols,
          [[s, g] + [v[k] for k in cols] for s in sites for g, v in list(R["groups"][s].items()) + [("Googlebot only", R["googlebot"][s]), ("All declared bots", R["declared_bots_all"][s])]])
    write(os.path.join(o.out, "ai_crawlers_by_purpose.csv"), ["site", "purpose", "requests", "share_of_ai_requests_pct"],
          [[s, p, v["requests"], pct(v["requests"], R["groups"][s]["AI crawler"]["requests"])] for s in sites for p, v in R["ai_purpose"][s].items()])

    # days
    dates = sorted({d for (_, d, _) in T["day"]})
    rows, R["days"] = [], {}
    for s in sites:
        per = {}
        for d in dates:
            g = {x: sum(T["day"][s, d, n] for n in names if group[n] == x) for x in G}
            hours = len([1 for (x, dd, h) in T["hour"] if x == s and dd == d])
            per[d] = {"total": sum(g.values()), **g}
            rows.append([s, d, int(o.first_day <= d <= o.last_day), hours, per[d]["total"]] + [g[x] for x in G] + [T["day"][s, d, "Googlebot"]])
        full = {d: v for d, v in per.items() if o.first_day <= d <= o.last_day}
        hi, lo = max(full, key=lambda d: full[d]["total"]), min(full, key=lambda d: full[d]["total"])
        R["days"][s] = {"full_days": len(full), "busiest": [hi, full[hi]["total"]], "quietest": [lo, full[lo]["total"]], "ratio": round(full[hi]["total"] / full[lo]["total"], 2),
                        "median_total": statistics.median(v["total"] for v in full.values()), "median_ai": statistics.median(v["AI crawler"] for v in full.values()),
                        "min_ai": min(v["AI crawler"] for v in full.values()), "max_ai": max(v["AI crawler"] for v in full.values())}
    write(os.path.join(o.out, "requests_by_day.csv"), ["site", "date", "used_for_per_day_figures", "hours_with_requests", "all_requests"] + G + ["Googlebot only"], rows)

    write(os.path.join(o.out, "requests_by_bot_and_day.csv"), ["site", "date", "client", "requests"],
          [[s, d, n, T["day"][s, d, n]] for s in sites for d in dates for n in names if T["day"][s, d, n]])

    # address check
    rows, R["verified"] = [], {}
    for n, (fn, url) in LISTS.items():
        iv, created, np = load_list(os.path.join(o.ranges, fn))
        R["verified"][n] = {}
        for s in sites + ["both"]:
            hits = Counter()
            for (x, b, ip), v in T["claimed"].items():
                if b == n and s in (x, "both"):
                    hits[ip] += v
            ok = {ip: v for ip, v in hits.items() if inside(ip, iv)}
            t, y = sum(hits.values()), sum(ok.values())
            sec = Counter()
            for (x, b, ip), v in T["secret"].items():
                if b == n and s in (x, "both"):
                    sec[inside(ip, iv)] += v
            R["verified"][n][s] = {"claimed": t, "secret_files_asked_inside": sec[True], "secret_files_asked_outside": sec[False], "inside": y, "outside": t - y, "inside_pct": pct(y, t), "addresses": len(hits), "addresses_inside": len(ok)}
            rows.append([n, s, t, y, t - y, pct(y, t), sec[True], sec[False], len(hits), len(ok), url, np, created[:10], o.retrieved])
    write(os.path.join(o.out, "address_check.csv"), ["crawler", "site", "requests_claiming_the_name", "from_published_addresses", "from_other_addresses", "from_published_pct", "secret_file_requests_from_published", "secret_file_requests_from_other",
          "addresses_seen", "addresses_seen_on_list", "list_url", "prefixes_in_list", "list_dated", "list_downloaded"], rows)

    ai = {s: R["groups"][s]["AI crawler"]["requests"] for s in sites}
    R["ai_requests_with_a_published_list"] = {s: {"requests": (q := sum(R["verified"][n][s]["claimed"] for n in LISTS if META[n][1] == "AI crawler")), "pct": pct(q, ai[s])} for s in sites}
    R["ai_per_googlebot"] = {s: round(ai[s] / R["googlebot"][s]["requests"], 1) for s in sites}
    R["ai_per_googlebot_without_meta"] = {s: round((ai[s] - R["ai_owner"][s]["Meta"]["requests"]) / R["googlebot"][s]["requests"], 1) for s in sites}
    R["store_switch"] = {s: {"requests": total[s] - no_switch[s], "pct": pct(total[s] - no_switch[s], total[s])} for s in sites}
    R["ai_url_types"] = {s: {w: {k: [(v := sum(T["url"][s, n, k] for n in ns)), pct(v, sum(T["req"][s, n] for n in ns))] for k in KINDS}
                             for w, ns in (("AI crawlers", [n for n in names if group[n] == "AI crawler"]), ("Googlebot", ["Googlebot"]), ("SemrushBot", ["SemrushBot"]), ("Browser user agent", ["Browser user agent"]))} for s in sites}
    write(os.path.join(o.out, "url_types.csv"), ["site", "client"] + [x for k in KINDS for x in (k.replace(" ", "_").replace(".", "_"), k.replace(" ", "_").replace(".", "_") + "_pct")],
          [[s, w] + [y for k in KINDS for y in d[k]] for s in sites for w, d in R["ai_url_types"][s].items()])

    # robots.txt
    rows = [[n, META[n][0], group[n]] + [T["req"][s, n] for s in sites] + [T["url"][s, n, "robots.txt"] for s in sites] for n in META if any(T["req"][s, n] for s in sites)]
    write(os.path.join(o.out, "robots_txt.csv"), ["client", "owner", "group", "requests_demo_stores", "requests_content_site", "robots_txt_demo_stores", "robots_txt_content_site"], rows)
    R["robots_never"] = [r[0] for r in rows if r[5] + r[6] == 0]
    R["robots_named"] = len(rows)
    R["robots_ai_seen"] = len([r for r in rows if r[2] == "AI crawler"])
    R["robots_ai_never"] = [r[0] for r in rows if r[2] == "AI crawler" and r[5] + r[6] == 0]

    # AI referrals
    rows, R["referrals"] = [], {}
    for s in sites:
        for w in ("OpenAI", "Perplexity", "Anthropic", "Google Gemini", "Microsoft Copilot"):
            v = sum(T["ref"][s, w, x] for x in ("2xx", "3xx"))
            cr = R["ai_owner"][s].get(w, {}).get("requests")
            u = sum(T["utm"][s, w, x] for x in ("2xx", "3xx"))
            rows.append([s, w, v, u, cr if cr is not None else ""])
            R["referrals"].setdefault(s, {})[w] = {"visits": v, "tagged_without_referrer": u, "crawler_requests": cr}
    write(os.path.join(o.out, "ai_referrals.csv"), ["site", "ai_company", "page_requests_with_its_referrer", "more_tagged_utm_source_chatgpt_without_referrer", "crawler_requests"], rows)

    # browser user agents: how many addresses, how many asked once, how many ever loaded a static file
    R["browser_addresses"] = {}
    for s in sites:
        n, st = Counter(), Counter()
        for (x, ip, is_static), v in T["browser_ip"].items():
            if x == s:
                n[ip] += v
                if is_static:
                    st[ip] += v
        never = [ip for ip in n if ip not in st]
        R["browser_addresses"][s] = {"addresses": len(n), "one_request_only": sum(1 for v in n.values() if v == 1), "one_request_pct": pct(sum(1 for v in n.values() if v == 1), len(n)),
                                     "never_static": len(never), "never_static_pct": pct(len(never), len(n)), "requests_from_never_static": sum(n[i] for i in never),
                                     "requests_from_never_static_pct": pct(sum(n[i] for i in never), sum(n.values()))}
    write(os.path.join(o.out, "browser_user_agents.csv"), ["site"] + list(R["browser_addresses"]["demo stores"]), [[s] + list(v.values()) for s, v in R["browser_addresses"].items()])
    json.dump(R, open(os.path.join(o.out, "results.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
