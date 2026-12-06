"""WealthStack calculator and guide pages (M-07, M-08, M-09, M-10).

Five page families (hysa, dividend, property, saas, pod), one section hub per family plus the apps hub
(plan 3.3 subnav, M-08), the home page and the legal pages. Copy follows plan 4.2-4.4: task-first H1,
numbers with a source or an "example assumption" label, 'Live' only when the FX feed really was live.
"""
from __future__ import annotations

import html
from typing import Any

from .calculators import (
    calc_capital_for_income,
    calc_drip_projection,
    calc_hysa_comparison,
    calc_microsaas_mrr,
    calc_pod_economics,
    calc_property_comparison,
)
from .config import SiteConfig
from .public_domain_db import PUBLIC_DOMAIN_CATALOG
from .templates import base_path, esc, note, render_page, template_pack_html

HERO_H1 = "See how much your savings, dividends, and rentals earn after tax"
HYSA_TAX = 22.0       # example assumption: a common US federal bracket
DIV_TAX = 15.0        # example assumption: qualified dividend rate for many US filers
SAAS_CHURN = 4.0      # example assumption: monthly churn

Page = tuple[str, str, str]


def _usd(v: float) -> str:
    sign = "-" if v < 0 else ""
    return f"{sign}${abs(v):,.0f}"


def _usd2(v: float) -> str:
    sign = "-" if v < 0 else ""
    return f"{sign}${abs(v):,.2f}"


def _num(v: float) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v != int(v) else f"{int(v):,}"


def is_live(market: dict[str, Any]) -> bool:
    return market.get("fx_source") == "live_frankfurter_ecb_api"


def fx_note(market: dict[str, Any]) -> str:
    """M-07: 'Live' wording only with the live ECB feed; the fallback is labeled as example rates."""
    if is_live(market):
        return (f"Exchange rates: European Central Bank reference rates for {esc(market['fx_date'])}, "
                'via the <a href="https://www.frankfurter.app/">Frankfurter open API</a>.')
    return "Exchange rates: example values, not today's rates (the live feed was not used for this build)."


def source_note(text_html: str) -> str:
    return f'<p class="source-note">{text_html}</p>'


def link_list(items: list[tuple[str, str]], label: str) -> str:
    lis = "".join(f'<li><a href="{esc(u)}">{esc(t)}</a></li>' for t, u in items)
    return f'<ul class="link-list" aria-label="{esc(label)}">{lis}</ul>'


def table(caption: str, head: list[str], rows: list[list[str]], num_cols: tuple[int, ...] = ()) -> str:
    th = "".join(f'<th scope="col"{" class=\"num\"" if i in num_cols else ""}>{esc(h)}</th>' for i, h in enumerate(head))
    body = ""
    for r in rows:
        cells = f'<th scope="row">{r[0]}</th>' + "".join(
            f'<td{" class=\"num\"" if i in num_cols else ""}>{c}</td>' for i, c in enumerate(r[1:], 1))
        body += f"<tr>{cells}</tr>"
    return (f'<div class="table-wrap" tabindex="0" role="region" aria-label="{esc(caption)}"><table>'
            f"<caption>{esc(caption)}</caption><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>")


def field(fid: str, label: str, key: str, value: str, mode: str, hint: str, err: str,
          chips: list[tuple[str, str]] | None = None, max_v: str = "1e12", allow_zero: bool = False) -> str:
    chip_html = ""
    if chips:
        chip_html = '<div class="chips">' + "".join(
            f'<button type="button" class="chip" data-for="{fid}" data-set="{esc(v)}">{esc(t)}</button>' for t, v in chips
        ) + "</div>"
    zero = " data-allow-zero" if allow_zero else ""
    return (
        f'<div class="field"><label for="{fid}">{esc(label)}</label>'
        f'<input id="{fid}" data-k="{key}" type="text" inputmode="{mode}" enterkeyhint="done" autocomplete="off" '
        f'value="{esc(value)}" data-max="{max_v}"{zero} aria-describedby="{fid}-hint">'
        f'<span class="hint" id="{fid}-hint">{esc(hint)}</span>'
        f'<span class="err" id="{fid}-err" hidden>{esc(err)}</span>{chip_html}</div>'
    )


def calc_block(kind: str, section: str, fields_html: str, main_label: str, main_value: str,
               rows: list[tuple[str, str]], caption: str) -> str:
    rid = f"{kind}-res"
    body_rows = "".join(f'<tr><th scope="row">{esc(a)}</th><td class="num">{esc(b)}</td></tr>' for a, b in rows)
    return (
        '<div class="calc-wrap">'
        f'<form class="calc panel" data-calc="{kind}" data-section="{section}" data-main="{rid}-main" '
        f'data-rows="{rid}-rows" data-live="{rid}-live" novalidate aria-label="Calculator">{fields_html}</form>'
        f'<section class="result" aria-labelledby="{rid}-label">'
        f'<p class="result__label" id="{rid}-label">{esc(main_label)}</p>'
        f'<p class="result__main" id="{rid}-main">{esc(main_value)}</p>'
        f'<div class="table-wrap" tabindex="0" role="region" aria-label="{esc(caption)}"><table>'
        f'<caption>{esc(caption)}</caption><tbody id="{rid}-rows">{body_rows}</tbody></table></div>'
        f'<p class="sr-only" aria-live="polite" id="{rid}-live"></p>'
        "</section></div>"
    )


def head(h1: str, lead: str) -> str:
    return f'<header class="page-head"><h1>{esc(h1)}</h1><p class="lead">{lead}</p></header>'


# ---------------------------------------------------------------- HYSA


def hysa_after_tax(amount: float, apy: float, tax: float) -> dict[str, float]:
    gross = amount * apy / 100
    net = gross * (1 - tax / 100)
    bal5 = amount * (1 + (apy / 100) * (1 - tax / 100)) ** 5
    return {"gross": gross, "net": net, "tax": gross - net, "monthly": net / 12, "bal5": bal5}


def build_hysa_pages(cfg: SiteConfig, market: dict[str, Any]) -> list[Page]:
    """24 savings interest pages ($5k..$250k x 4.0%..5.0% APY)."""
    amounts = [5_000, 10_000, 25_000, 50_000, 100_000, 250_000]
    apys = [4.0, 4.2, 4.5, 5.0]
    base = market["benchmarks"]["us_avg_savings_apy"]
    bp = base_path(cfg)
    pages: list[Page] = []
    for amt in amounts:
        amt_slug = f"{amt // 1000}k"
        for apy in apys:
            apy_slug = str(apy).replace(".", "_")
            rel = f"hysa/hysa-{amt_slug}-{apy_slug}-apy.html"
            r1 = calc_hysa_comparison(amt, apy, base, years=1)
            r5 = calc_hysa_comparison(amt, apy, base, years=5)
            t = hysa_after_tax(amt, apy, HYSA_TAX)
            cap_100wk = calc_capital_for_income(5_200, apy)
            title = f"{_usd(amt)} at {apy:.1f}% APY interest calculator"
            desc = (f"Enter a balance, APY and tax rate to see interest after tax. {_usd(amt)} at {apy:.1f}% APY pays "
                    f"{_usd2(r1['hysa_interest'])} a year before tax, versus {_usd2(r1['base_interest'])} at {base:.2f}%.")
            fields = (
                field("h-amt", "Balance (USD)", "amount", f"{amt:,}", "numeric", "Amount kept in the account for a year.",
                      "Enter a balance greater than $0.", [("$10,000", "10000"), ("$50,000", "50000"), ("$100,000", "100000")])
                + field("h-apy", "APY (%)", "apy", _num(apy), "decimal", "Annual percentage yield the bank quotes.",
                        "Enter an APY between 0.01 and 20.", max_v="20")
                + field("h-tax", "Tax rate on interest (%)", "tax", _num(HYSA_TAX), "decimal",
                        "Example assumption: 22% federal bracket. Use your own rate.", "Enter a tax rate from 0 to 60.",
                        max_v="60", allow_zero=True)
            )
            calc = calc_block("hysa", "hysa", fields, "After-tax interest in year 1", _usd2(t["net"]),
                              [("Interest before tax, year 1", _usd2(t["gross"])), (f"Tax at {HYSA_TAX:.0f}%", _usd2(t["tax"])),
                               ("After-tax interest per month", _usd2(t["monthly"])),
                               ("Balance after 5 years, after tax", _usd(t["bal5"]))],
                              "After-tax interest breakdown")
            fdic = (note("ok", "Done: this balance fits within the standard FDIC limit of $250,000 per depositor, per bank.")
                    if amt <= 250_000 else
                    note("warn", "Warning: this balance is above the $250,000 FDIC limit. Split it across insured banks."))
            fx = ""
            if is_live(market):
                gbp = market["fx_rates"].get("GBP", 0)
                krw = market["fx_rates"].get("KRW", 0)
                fx = (f"<p>At the European Central Bank reference rate for {esc(market['fx_date'])}, {_usd(amt)} is about "
                      f"£{amt * gbp:,.0f} or ₩{amt * krw:,.0f}.</p>")
            others = [(f"{_usd(a)} at {apy:.1f}%", f"{bp}/hysa/hysa-{a // 1000}k-{apy_slug}-apy.html") for a in amounts if a != amt]
            same_amt = [(f"{_usd(amt)} at {x:.1f}%", f"{bp}/hysa/hysa-{amt_slug}-{str(x).replace('.', '_')}-apy.html")
                        for x in apys if x != apy]
            body = f"""
{head(f"How much interest {_usd(amt)} earns at {apy:.1f}% APY", f"At {apy:.1f}% APY, {_usd(amt)} earns {_usd2(r1['hysa_interest'])} in the first year before tax, {_usd2(r1['extra_gain'])} more than an account paying {base:.2f}%. Change the balance, APY or tax rate to see your own result.")}
{calc}
{fdic}
<section class="sec" aria-labelledby="cmp-t"><h2 id="cmp-t">Savings account vs average account</h2>
{table("Interest over one and five years", ["Account", "Year 1 interest", "5-year balance"],
       [[f"Savings account ({apy:.2f}% APY)", _usd2(r1['hysa_interest']), _usd(r5['hysa_final'])],
        [f"Average account ({base:.2f}%)", _usd2(r1['base_interest']), _usd(r5['base_final'])]], (1, 2))}
<p>To earn $100 a week ($5,200 a year) from interest alone at {apy:.1f}% APY, you need about {_usd(cap_100wk)} before tax.</p>
{fx}
</section>
<section class="sec prose" id="method" aria-labelledby="method-t"><h2 id="method-t">How this is calculated</h2>
<p>Year 1 interest is balance × APY. The tax rate is applied to that interest, and the 5-year balance compounds once a year at the after-tax rate. Introductory bonus rates, monthly fees and state tax are not included, so check the account terms before you move money.</p>
</section>
{source_note(f"Benchmarks: average savings rate {base:.2f}% is an example value based on the FDIC national rate for savings (fdic.gov). APYs on this page are example assumptions, not offers.")}
<section class="sec" aria-labelledby="oth-t"><h2 id="oth-t">Other balances at {apy:.1f}% APY</h2>
{link_list(others, "Other balances")}
<h3>{_usd(amt)} at other rates</h3>
{link_list(same_amt, "Other rates")}
</section>"""
            related = [("Dividend income calculator", f"{bp}/dividend/"), ("DiviFlow income planner", f"{bp}/apps/passive-income-planner.html"),
                       ("SaaS subscriber calculator", f"{bp}/saas/")]
            pages.append((rel, title, render_page(cfg, rel, title, desc, body, kind="tool", related=related,
                                                   app={"name": title, "category": "FinanceApplication"},
                                                   crumb_title=f"{_usd(amt)} at {apy:.1f}%")))
    return pages


# ---------------------------------------------------------------- dividends


def build_dividend_pages(cfg: SiteConfig, market: dict[str, Any]) -> list[Page]:
    """24 dividend income target pages."""
    targets = [
        ("100-week", "$100 a week", 5_200),
        ("250-week", "$250 a week", 13_000),
        ("500-month", "$500 a month", 6_000),
        ("1000-month", "$1,000 a month", 12_000),
        ("2500-month", "$2,500 a month", 30_000),
        ("5000-month", "$5,000 a month", 60_000),
    ]
    yields = [2.97, 4.0, 5.0, 6.0]
    bp = base_path(cfg)
    pages: list[Page] = []
    for slug_t, label_t, annual_usd in targets:
        for yld in yields:
            y_slug = str(yld).replace(".", "_")
            rel = f"dividend/invest-for-{slug_t}-at-{y_slug}-yield.html"
            cap = calc_capital_for_income(annual_usd, yld)
            cap_net = annual_usd / ((yld / 100) * (1 - DIV_TAX / 100))
            drip10 = calc_drip_projection(25_000, 500, yld, price_growth_pct=4.0, years=10)
            yname = f"{yld:.2f}%"
            title = f"{label_t} dividends at {yname} calculator"  # R-15 {Task} calculator
            desc = (f"Enter a monthly income goal, yield and tax rate to see the portfolio you need. {label_t} at a {yname} "
                    f"yield takes about {_usd(cap)} before tax.")
            bench = ("2.97% is an example yield close to a global high-dividend index fund."
                     if yld == 2.97 else f"{yname} is an example yield; high-dividend funds and REITs vary a lot.")
            monthly = round(annual_usd / 12, 2)
            fields = (
                field("d-inc", "Income goal after tax (USD per month)", "income", _num(monthly), "numeric",
                      "What you want to receive each month after tax.", "Enter an income goal greater than $0.",
                      [("$500", "500"), ("$1,000", "1000"), ("$2,500", "2500")])
                + field("d-yld", "Dividend yield (%)", "yld", _num(yld), "decimal", bench, "Enter a yield between 0.01 and 20.", max_v="20")
                + field("d-tax", "Tax rate on dividends (%)", "tax", _num(DIV_TAX), "decimal",
                        "Example assumption: 15% qualified dividend rate.", "Enter a tax rate from 0 to 60.", max_v="60", allow_zero=True)
            )
            calc = calc_block("dividend", "dividend", fields, "Portfolio needed", _usd(cap_net),
                              [("After-tax income per year", _usd(annual_usd)), ("Dividends before tax", _usd(cap_net * yld / 100)),
                               ("After-tax income per week", _usd2(annual_usd / 52))], "Portfolio needed breakdown")
            others = [(f"{lt} at {yname}", f"{bp}/dividend/invest-for-{st}-at-{y_slug}-yield.html") for st, lt, _ in targets if st != slug_t]
            body = f"""
{head(f"How much to invest for {label_t} in dividends at a {yname} yield", f"Before tax, {label_t} ({_usd(annual_usd)} a year) at a {yname} yield needs about {_usd(cap)} invested. After a {DIV_TAX:.0f}% tax on dividends the figure rises to {_usd(cap_net)}.")}
{calc}
<section class="sec" aria-labelledby="drip-t"><h2 id="drip-t">Reinvesting for 10 years</h2>
<p>Example: $25,000 to start, $500 added each month, dividends reinvested at {yname} and prices growing 4.0% a year (example assumptions, before tax).</p>
{table("10-year reinvestment example", ["Item", "After 10 years"],
       [["Cash you put in", _usd(drip10['total_contributed'])], ["Portfolio value", _usd(drip10['ending_balance'])],
        ["Dividends in year 10", f"{_usd2(drip10['annual_dividend'])} a year"]], (1,))}
</section>
<section class="sec prose" id="method" aria-labelledby="method-t"><h2 id="method-t">How this is calculated</h2>
<p>Portfolio needed = yearly income ÷ (yield × (1 − tax rate)). Yields change with prices and payouts, and funds can cut dividends, so treat the result as a range, not a promise. Fund fees and foreign withholding tax are not included.</p>
</section>
{source_note("Yields and tax rates on this page are example assumptions, not quotes for any fund.")}
<section class="sec" aria-labelledby="oth-t"><h2 id="oth-t">Other income goals at {yname}</h2>
{link_list(others, "Other income goals")}
</section>"""
            related = [("Savings interest calculator", f"{bp}/hysa/"), ("DiviFlow income planner", f"{bp}/apps/passive-income-planner.html"),
                       ("Property cash flow", f"{bp}/property/")]
            pages.append((rel, title, render_page(cfg, rel, title, desc, body, kind="tool", related=related,
                                                   app={"name": title, "category": "FinanceApplication"},
                                                   crumb_title=f"{label_t} at {yname}")))
    return pages


# ---------------------------------------------------------------- property


def build_property_pages(cfg: SiteConfig, market: dict[str, Any]) -> list[Page]:
    """24 triple-net (NNN) lease vs mortgaged rental pages."""
    prices = [150_000, 200_000, 300_000, 370_000, 500_000, 1_000_000]
    caps = [6.5, 7.5, 8.5, 9.5]
    bp = base_path(cfg)
    pages: list[Page] = []
    for price in prices:
        p_slug = f"{price // 1000}k"
        for cap in caps:
            c_slug = str(cap).replace(".", "_")
            rel = f"property/nnn-vs-residential-{p_slug}-{c_slug}-cap.html"
            res = calc_property_comparison(price, commercial_cap_rate_pct=cap)
            title = f"{_usd(price)} NNN vs rental {cap:.1f}% cap calculator"  # R-15, <= 60 with the brand
            desc = (f"Enter a price and cap rate to compare a mortgaged rental with a triple-net lease. At {_usd(price)} and "
                    f"{cap:.1f}%: rental {_usd(res['res_net_cashflow_mo'])} a month, NNN lease {_usd(res['comm_net_cashflow_mo'])}.")
            verdict = (note("warn", f"Warning: the mortgaged rental loses {_usd(-res['res_net_cashflow_mo'])} a month before vacancies and repairs.")
                       if res["res_net_cashflow_mo"] < 0 else
                       note("ok", f"Done: the mortgaged rental keeps {_usd(res['res_net_cashflow_mo'])} a month after costs."))
            others = [(f"{_usd(p)} at {cap:.1f}% cap", f"{bp}/property/nnn-vs-residential-{p // 1000}k-{c_slug}-cap.html") for p in prices if p != price]
            body = f"""
{head(f"Cash flow of a {_usd(price)} property: NNN lease or mortgaged rental", f"With 20% down ({_usd(res['down_payment'])}) and a 7.0% mortgage, the rental pays {_usd(res['mortgage_mo'])} a month in debt and {_usd(res['res_expenses_mo'])} in upkeep and management. A triple-net (NNN) lease bought with cash at a {cap:.1f}% cap rate brings in {_usd(res['comm_net_cashflow_mo'])} a month, because the tenant pays upkeep.")}
<div class="kpi-grid" role="list">
<div class="kpi" role="listitem"><span class="kpi-label">Rental net per month</span><span class="kpi-val">{_usd(res['res_net_cashflow_mo'])}</span></div>
<div class="kpi" role="listitem"><span class="kpi-label">NNN net per month</span><span class="kpi-val">{_usd(res['comm_net_cashflow_mo'])}</span></div>
<div class="kpi" role="listitem"><span class="kpi-label">Value in 10 years</span><span class="kpi-val">{_usd(res['future_value_10y'])}</span></div>
<div class="kpi" role="listitem"><span class="kpi-label">Gain in 10 years</span><span class="kpi-val">{_usd(res['equity_gain_10y'])}</span></div>
</div>
{verdict}
<section class="sec" aria-labelledby="cmp-t"><h2 id="cmp-t">Side by side</h2>
{table("Monthly cash flow", ["Item", "Rental", "NNN lease"],
       [["Cash up front", _usd(res['down_payment']), _usd(price)],
        ["Mortgage per month", _usd(res['mortgage_mo']), "$0"],
        ["Upkeep and management", _usd(res['res_expenses_mo']), "$0 (tenant pays)"],
        ["Net per month", _usd(res['res_net_cashflow_mo']), _usd(res['comm_net_cashflow_mo'])]], (1, 2))}
<p><a class="btn btn-secondary" href="{bp}/apps/commercial-nnn-analyzer.html">Change the numbers in PropYield</a></p>
</section>
<section class="sec prose" id="method" aria-labelledby="method-t"><h2 id="method-t">How this is calculated</h2>
<p>The rental uses a 30-year mortgage at 7.0%, 1% of the price a year for upkeep and 8% of rent for management. The NNN figure is price × cap rate ÷ 12. Vacancies, insurance, property tax on the rental side and income tax are left out, so both numbers are before tax.</p>
</section>
{source_note("Mortgage rate, rent and 4.5% yearly growth are example assumptions, not market quotes.")}
<section class="sec" aria-labelledby="oth-t"><h2 id="oth-t">Other prices at {cap:.1f}% cap</h2>
{link_list(others, "Other prices")}
</section>"""
            related = [("PropYield cash flow app", f"{bp}/apps/commercial-nnn-analyzer.html"), ("Savings interest calculator", f"{bp}/hysa/"),
                       ("Dividend income calculator", f"{bp}/dividend/")]
            pages.append((rel, title, render_page(cfg, rel, title, desc, body, kind="tool", related=related,
                                                   app={"name": title, "category": "FinanceApplication"},
                                                   crumb_title=f"{_usd(price)} at {cap:.1f}% cap")))
    return pages


# ---------------------------------------------------------------- POD


def short_name(name: str) -> str:
    return name.split(" (")[0]


def build_pod_pages(cfg: SiteConfig, market: dict[str, Any]) -> list[Page]:
    """12 public-domain status guides (not legal advice)."""
    econ = calc_pod_economics(24.0, 30.0, 100.0)
    bp = base_path(cfg)
    pages: list[Page] = []
    for item in PUBLIC_DOMAIN_CATALOG:
        rel = f"pod/{item.slug}-public-domain-pod-guide.html"
        name = short_name(item.name)
        title = f"{name} public-domain status guide"
        desc = (f"Is {name} in the US public domain? Status {item.pd_year}, what you can print, what to avoid, "
                f"slogan ideas and tags. Not legal advice.")
        slogans = "".join(f"<li>{esc(s)}</li>" for s in item.slogans)
        tags = "".join(f"<li>{esc(t)}</li>" for t in item.etsy_tags)
        others = [(short_name(x.name), f"{bp}/pod/{x.slug}-public-domain-pod-guide.html") for x in PUBLIC_DOMAIN_CATALOG if x.slug != item.slug]
        body = f"""
{head(f"{name}: public-domain status guide (not legal advice)", f"Use this page to check what you may print from {esc(name)} before you list a product, then confirm trademarks yourself. Creator: {esc(item.creator)}. US status: {esc(item.pd_year)}.")}
{note("ok", f"Done: {esc(item.safe_scope)}")}
{note("warn", f"Warning: {esc(item.caution)}")}
<section class="sec" aria-labelledby="sl-t"><h2 id="sl-t">Slogan ideas</h2>
<ul class="prose">{slogans}</ul>
<h3>Search tags</h3>
<ul class="tag-list" aria-label="Search tags">{tags}</ul>
<p><a class="btn btn-secondary" href="{bp}/apps/public-domain-pod-studio.html">Make a print file in PD-POD Studio</a></p>
</section>
<section class="sec" aria-labelledby="m-t"><h2 id="m-t">Margin example</h2>
{table("Print-on-demand margin example", ["Item", "Amount"],
       [["Retail price", _usd2(econ['retail_price'])], ["Profit per sale at 30% margin", _usd2(econ['profit_per_sale'])],
        ["Sales a week for $100 profit", str(econ['sales_per_week'])]], (1,))}
</section>
<section class="sec prose" id="method" aria-labelledby="method-t"><h2 id="method-t">How to use this guide</h2>
<p>Copyright and trademark are separate. An expired copyright lets you use the original text or drawing, but a company may still hold a trademark on the name or a later design. Check the USPTO trademark search and the marketplace's own rules before you sell.</p>
</section>
{source_note("US status follows the term rules in U.S. Copyright Office Circular 15a: as of 2026-01-01, works published in 1930 or earlier are in the US public domain. Status notes are a summary for education, not legal advice. Margin figures are example assumptions.")}
<section class="sec" aria-labelledby="oth-t"><h2 id="oth-t">Other public-domain works</h2>
{link_list(others, "Other works")}
</section>"""
        related = [("PD-POD Studio", f"{bp}/apps/public-domain-pod-studio.html"), ("SaaS subscriber calculator", f"{bp}/saas/"),
                   ("Savings interest calculator", f"{bp}/hysa/")]
        pages.append((rel, title, render_page(cfg, rel, title, desc, body, kind="article", related=related, crumb_title=name)))
    return pages


# ---------------------------------------------------------------- SaaS


def build_saas_pages(cfg: SiteConfig, market: dict[str, Any]) -> list[Page]:
    """20 subscription revenue pages."""
    prices = [19, 29, 49, 79, 99]
    targets = [
        ("100-week", "$100 a week", 434),
        ("1000-month", "$1,000 a month", 1_000),
        ("5000-month", "$5,000 a month", 5_000),
        ("10000-month", "$10,000 a month", 10_000),
    ]
    bp = base_path(cfg)
    pages: list[Page] = []
    for price in prices:
        for t_slug, t_label, t_mo in targets:
            rel = f"saas/micro-saas-{price}-mo-for-{t_slug}.html"
            m = calc_microsaas_mrr(price, t_mo, monthly_churn_pct=SAAS_CHURN)
            title = f"Subscribers for {t_label.replace(' a month', '/mo').replace(' a week', '/wk')} at ${price} calculator"  # R-15
            desc = (f"Enter a price, revenue goal and churn to see how many paying customers you need. At ${price} a month, "
                    f"{t_label} takes {m['subs_needed']} subscribers.")
            fields = (
                field("s-price", "Price per customer (USD per month)", "price", str(price), "numeric",
                      "What one customer pays each month.", "Enter a price greater than $0.", [("$19", "19"), ("$49", "49"), ("$99", "99")])
                + field("s-target", "Revenue goal (USD per month)", "target", f"{t_mo:,}", "numeric",
                        "Monthly recurring revenue you want.", "Enter a goal greater than $0.")
                + field("s-churn", "Monthly churn (%)", "churn", _num(SAAS_CHURN), "decimal",
                        "Example assumption: 4% of customers leave each month.", "Enter churn between 0.1 and 50.", max_v="50")
            )
            subs = m["subs_needed"]
            calc = calc_block("saas", "saas", fields, "Paying subscribers needed", str(subs),
                              [("Monthly revenue at that count", _usd(subs * price)), ("Revenue per year", _usd(subs * price * 12)),
                               ("New subscribers each month to replace churn", str(max(1, -(-subs * 4 // 100)))),
                               ("Average revenue per customer (lifetime)", _usd(price / (SAAS_CHURN / 100)))],
                              "Subscriber breakdown")
            others = [(f"${p} a month for {t_label}", f"{bp}/saas/micro-saas-{p}-mo-for-{t_slug}.html") for p in prices if p != price]
            body = f"""
{head(f"How many subscribers you need for {t_label} at ${price} a month", f"At ${price} a month, {subs} paying customers bring in {_usd(m['actual_mrr'])} a month ({_usd(m['actual_arr'])} a year). Churn decides how many new customers you need just to stay there.")}
{calc}
<section class="sec" aria-labelledby="ch-t"><h2 id="ch-t">How churn changes the picture</h2>
{table(f"Churn at ${price} a month", ["Monthly churn", "Average lifetime", "Revenue per customer"],
       [["2%", "50 months", _usd(price * 50)], ["4%", "25 months", _usd(price * 25)], ["8%", "12.5 months", _usd(price * 12.5)]], (1, 2))}
</section>
<section class="sec prose" id="method" aria-labelledby="method-t"><h2 id="method-t">How this is calculated</h2>
<p>Subscribers needed = revenue goal ÷ price, rounded up. Average lifetime = 1 ÷ churn. Payment fees, refunds, taxes and the cost of finding customers are not included.</p>
</section>
{source_note("Churn rates on this page are example assumptions for small business software, not measured data.")}
<section class="sec" aria-labelledby="oth-t"><h2 id="oth-t">Other prices for {t_label}</h2>
{link_list(others, "Other prices")}
</section>"""
            related = [("Clutch lesson manager", f"{bp}/apps/clutch-driving-instructor.html"), ("Savings interest calculator", f"{bp}/hysa/"),
                       ("Dividend income calculator", f"{bp}/dividend/")]
            pages.append((rel, title, render_page(cfg, rel, title, desc, body, kind="tool", related=related,
                                                   app={"name": title, "category": "BusinessApplication"},
                                                   crumb_title=f"${price} for {t_label}")))
    return pages


# ---------------------------------------------------------------- section hubs (M-08)


HUBS: dict[str, dict[str, str]] = {
    "hysa": {
        "title": "Savings interest calculators",
        "h1": "Savings account interest after tax",
        "lead": "Pick a balance and an APY to see what a high-yield savings account pays after tax.",
        "intro": ("If you are deciding where to keep an emergency fund or cash you will need within a year or two, start "
                  "here. Compare the APY with what your current bank pays and check that the balance stays under the "
                  "FDIC limit at each bank. The average rate used for comparison is an example value based on the FDIC "
                  "national rate for savings; bonus rates, fees and state tax are not included, so read the account terms."),
    },
    "dividend": {
        "title": "Dividend income calculators",
        "h1": "How much to invest for a dividend income goal",
        "lead": "Pick an income goal and a yield to see the portfolio you need before and after tax.",
        "intro": ("Use these pages when you want regular income from funds or stocks and need a rough size for the "
                  "portfolio. A higher yield means less money up front but usually more risk of cuts, so compare a broad "
                  "index yield with higher-yield options. Yields here are example assumptions and the tax rate is an "
                  "example qualified dividend rate; fund fees and withholding tax are not included."),
    },
    "property": {
        "title": "Rental vs NNN lease cash flow",
        "h1": "Cash flow of a rental vs a triple-net lease",
        "lead": "Pick a price and a cap rate to compare a mortgaged rental with a triple-net (NNN) lease.",
        "intro": ("These pages are for people weighing a first rental against a small commercial unit leased on triple-net "
                  "terms. Look at monthly cash flow first, then at how much cash each option ties up. Mortgage rate, rent, "
                  "upkeep and growth are example assumptions; vacancies, insurance and income tax are not included."),
    },
    "saas": {
        "title": "SaaS subscriber calculators",
        "h1": "How many subscribers a small software product needs",
        "lead": "Pick a price and a revenue goal to see the subscribers and churn you have to plan for.",
        "intro": ("If you sell a small subscription product, these pages turn a revenue goal into a customer count. Compare "
                  "prices side by side, then check the churn table: at higher churn you need many more sign-ups every "
                  "month. Churn values are example assumptions; payment fees, refunds and taxes are not included."),
    },
    "pod": {
        "title": "Public-domain status guides",
        "h1": "Public-domain status guide (not legal advice)",
        "lead": "Check what you may print from classic works before you list a print-on-demand product.",
        "intro": ("Use these guides before you design a shirt or poster from an old book, film or cartoon. For each work "
                  "you get the US status, the parts that are safe to use and the later versions that are still protected. "
                  "Status notes are a summary for education and trademarks are checked separately, so confirm with the "
                  "USPTO search and the marketplace rules."),
    },
}


def _group_links(pages: list[Page], key) -> list[tuple[str, list[tuple[str, str]]]]:
    groups: dict[str, list[tuple[str, str]]] = {}
    for rel, title, _ in pages:
        groups.setdefault(key(rel, title), []).append((title, rel))
    return list(groups.items())


def build_section_hubs(cfg: SiteConfig, market: dict[str, Any], families: dict[str, list[Page]],
                       apps: list[tuple[str, str, str]]) -> list[tuple[str, str]]:
    """Five family hubs + the apps hub (M-08). apps = [(rel, name, description)]."""
    bp = base_path(cfg)
    out: list[tuple[str, str]] = []
    group_key = {
        "hysa": lambda rel, t: t.split(" at ")[1].replace(" interest calculator", "") if " at " in t else "Other",
        "dividend": lambda rel, t: t.split(" at ")[1] if " at " in t else "Other",
        "property": lambda rel, t: "Cap rate " + t.rsplit(" at ", 1)[1].replace(" cap", "") if " at " in t else "Other",
        "saas": lambda rel, t: "Price " + t.rsplit(" at ", 1)[1] if " at " in t else "Other",
        "pod": lambda rel, t: "Works",
    }
    for fam, meta in HUBS.items():
        rel = f"{fam}/index.html"
        groups = _group_links(families[fam], group_key[fam])
        sections = ""
        for i, (gname, items) in enumerate(groups):
            links = [(t.replace(" calculator", "").replace(" public-domain status guide", ""), f"{bp}/{r}") for t, r in items]
            sections += f'<h3 id="g{i}">{esc(gname)}</h3>{link_list(links, gname)}'
        body = f"""
{head(meta["h1"], meta["lead"])}
<section class="sec prose" aria-labelledby="about-t"><h2 id="about-t">Before you start</h2><p>{esc(meta["intro"])}</p></section>
<section class="sec" aria-labelledby="list-t"><h2 id="list-t">All pages</h2>{sections}</section>
{source_note("Figures on these pages use example assumptions unless a source and date are shown.")}"""
        out.append((rel, render_page(cfg, rel, meta["title"], f"{meta['lead']} {meta['intro']}", body, kind="hub")))
    # apps hub
    rel = "apps/index.html"
    cards = "".join(
        f'<a class="card card--tool" href="{bp}/{r}">'
        f'<span class="card__title" id="ap{i}-t">{esc(n)}</span><span class="card__desc" id="ap{i}-d">{esc(d)}</span></a>'
        for i, (r, n, d) in enumerate(apps)
    )
    body = f"""
{head("Apps that run in your browser", "Each app keeps your data on this device. Nothing is sent to a server, and you can export a backup file.")}
<div class="card-grid">{cards}</div>
<section class="sec prose" aria-labelledby="about-t"><h2 id="about-t">Before you start</h2><p>Clutch stores learners and lessons for a driving instructor, PropYield compares a rental with a triple-net lease, DiviFlow sizes savings and dividend goals, and PD-POD Studio makes a print file from a public-domain work. Data stays in your browser storage, so clearing site data removes it; use the export buttons to keep a copy. Figures inside the apps are example assumptions you can change.</p></section>"""
    out.append((rel, render_page(cfg, rel, "Browser apps for savers and small businesses",
                                 "Four free browser apps: a lesson manager for driving instructors, a rental vs NNN cash flow tool, "
                                 "a savings and dividend planner, and a public-domain print studio.", body, kind="hub")))
    return out


# ---------------------------------------------------------------- home + legal


def build_core_pages(
    cfg: SiteConfig,
    market: dict[str, Any],
    hysa_pages: list[Page],
    div_pages: list[Page],
    prop_pages: list[Page],
    pod_pages: list[Page],
    saas_pages: list[Page],
) -> list[tuple[str, str]]:
    """Build index.html, about.html, privacy.html, disclaimer.html, terms.html."""
    bp = base_path(cfg)
    cards_def = [
        ("hysa", "Savings", "Interest after tax"),
        ("dividend", "Dividends", "Income portfolios"),
        ("property", "Property", "Rental vs NNN"),
        ("saas", "SaaS", "Subscribers needed"),
    ]
    cards = "".join(
        f'<a class="card card--tool" href="{bp}/{s}/">'
        f'<span class="tag">Section</span><span class="card__title" id="c-{s}-t">{esc(t)}</span>'
        f'<span class="card__desc" id="c-{s}-d">{esc(d)}</span></a>'
        for s, t, d in cards_def
    )
    popular = [
        ("$10,000 at 4.2% APY: interest after tax", f"{bp}/hysa/hysa-10k-4_2-apy.html"),
        ("Dividends for $1,000 a month at 4.00%", f"{bp}/dividend/invest-for-1000-month-at-4_0-yield.html"),
        ("$370,000 rental vs NNN lease at 7.5% cap", f"{bp}/property/nnn-vs-residential-370k-7_5-cap.html"),
        ("Subscribers for $1,000 a month at $29", f"{bp}/saas/micro-saas-29-mo-for-1000-month.html"),
        ("Public-domain status guides", f"{bp}/pod/"),
        ("Browser apps: Clutch, PropYield, DiviFlow", f"{bp}/apps/"),
    ]
    index_body = f"""
{head(HERO_H1, "Enter a balance, a yield or a price and get the result right away. Every page shows its assumptions, and tax is included where it applies.")}
<div class="card-grid card-grid--compact">{cards}</div>
<section class="sec" aria-labelledby="pop-t"><h2 id="pop-t">Popular calculators</h2>{link_list(popular, "Popular calculators")}</section>
{template_pack_html(cfg)}
{source_note(fx_note(market))}"""

    about_body = f"""
{head("About WealthStack", "WealthStack is a set of savings, dividend, rental and subscription calculators in English.")}
<section class="sec prose"><h2>What you will find here</h2>
<p>Each calculator shows the formula it uses and labels example assumptions. The browser apps keep your data on your own device. Exchange rates come from the European Central Bank reference rates when the daily update succeeds; otherwise pages say that example values are shown.</p></section>
<section class="sec prose" id="contact" aria-labelledby="contact-t"><h2 id="contact-t">Contact</h2>
<p>Questions or corrections: email <a href="mailto:{esc(cfg.contact_email)}">{esc(cfg.contact_email)}</a>.</p></section>"""

    privacy_body = f"""
{head("Privacy policy", "This page explains what data WealthStack stores and which third parties may set cookies.")}
<section class="sec prose"><h2>Data in the apps</h2>
<p>The apps save what you type only in your browser's local storage. We do not send learner lists, financial inputs or other records to a server.</p>
<h2>Advertising and analytics</h2>
<p>This site may show Google AdSense ads ({esc(cfg.adsense_client_id) or "not configured"}). Google and its partners may use cookies to show ads based on earlier visits. You can turn off personalized ads in Google's ad settings.</p>
<p>Contact: <a href="{bp}/about.html#contact">contact section</a>.</p></section>"""

    disclaimer_body = f"""
{head("Financial and legal disclaimer", "WealthStack pages are for education and do not give financial, tax or legal advice.")}
<section class="sec prose"><h2>Calculators</h2>
<p>Results depend on the assumptions shown on each page. When you invest in funds, stocks or property, your money is at risk and past returns do not predict future ones. Public-domain guides summarize copyright status and do not replace a trademark search.</p></section>
<section class="sec prose" id="affiliate"><h2>Affiliate Disclosure</h2>
<p>Some links on this site may be affiliate links. If you buy through them, we may earn a commission at no extra cost to you. Affiliate links always carry this disclosure right above the link, and a partner never changes how a calculator works or what it shows.</p>
<p>The CSV template download is a free file published from this site's own repository. It is not an affiliate offer.</p></section>"""

    terms_body = f"""
{head("Terms of use", "Use the calculators and apps as they are, and check results before you act on them.")}
<section class="sec prose"><h2>Using the apps</h2>
<p>The apps and calculators are provided without warranty. You are responsible for backing up browser data with the export buttons and for checking financial or legal results before you make a decision.</p></section>"""

    return [
        ("index.html", render_page(cfg, "index.html", "Savings, dividend and rental calculators",
                                   "See how much your savings, dividends and rentals earn after tax. Enter a balance, yield or price; "
                                   "each page shows its assumptions.", index_body, kind="home")),
        ("about.html", render_page(cfg, "about.html", "About WealthStack", "Who runs WealthStack and how the calculators and apps work.",
                                   about_body, kind="legal")),
        ("privacy.html", render_page(cfg, "privacy.html", "Privacy policy", "What WealthStack stores in your browser and which cookies ads may set.",
                                     privacy_body, kind="legal")),
        ("disclaimer.html", render_page(cfg, "disclaimer.html", "Financial and legal disclaimer",
                                        "WealthStack calculators are for education, not financial, tax or legal advice. Affiliate disclosure.",
                                        disclaimer_body, kind="legal")),
        ("terms.html", render_page(cfg, "terms.html", "Terms of use", "Terms for using the WealthStack calculators and browser apps.",
                                   terms_body, kind="legal")),
    ]
