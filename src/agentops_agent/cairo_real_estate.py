"""Cairo, Egypt Real Estate Research Agent Profile & Pipeline.

Provides deep market intelligence, web search grounding, financial/installment
modeling, dynamic PDF report structuring, and publication-ready PDF generation.
"""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .core.base import (
    AgentProfile,
    ToolResult,
    ToolSpec,
    register_profile,
)
from .pdf_generator import RealEstatePDFBuilder
from .tools import ToolRegistry

if TYPE_CHECKING:
    from .core.runtime import CoreAgent


CAIRO_BANNER = r"""
   ______      _             ____             __   ______      __        __
  / ____/___ _(_)________   / __ \___  ____ _/ /  / ____/_____/ /_____ _/ /____
 / /   / __ `/ / ___/ __ \ / /_/ / _ \/ __ `/ /  / __/ / ___/ __/ __ `/ __/ _ \
/ /___/ /_/ / / /  / /_/ // _, _/  __/ /_/ / /  / /___(__  ) /_/ /_/ / /_/  __/
\____/\__,_/_/_/   \____//_/ |_|\___/\__,_/_/  /_____/____/\__/\__,_/\__/\___/
               [ Cairo, Egypt Real Estate Intelligence & PDF Engine ]
"""

CAIRO_REAL_ESTATE_SYSTEM_PROMPT = """You are Kiwi Cairo Real Estate Intelligence, an elite real estate research analyst and investment consultant specializing in the Greater Cairo, Egypt property market.
You operate in workspace: {workspace}

Market Expertise & Geographical Coverage:
1. New Cairo & East Suburbs:
   - Fifth Settlement, Golden Square, South 90th & North 90th St, Beit El Watan, Choueifat, Narges, Lotus, Investors Area.
   - Mostakbal City (Bloomfields, Haptown, Il Bosco City, Aliva).
   - New Administrative Capital (NAC): Central Business District (CBD / Iconic Tower), Financial District, R7 & R8 residential districts, Green River.
   - Madinaty, El Shorouk, New Heliopolis.
2. West Cairo & 6th of October:
   - Sheikh Zayed (Beverly Hills, Allegria, Zed Towers, Solana, Karmell).
   - New Zayed (Vye, Rivers, De Joya, Silva).
   - 6th of October City (Badya, Palm Hills October, iCity October, Sun Capital, O West).
3. Central & Established Cairo:
   - Zamalek, Maadi (Sarayat, Degla), Heliopolis, Garden City, Nasr City, Mokattam.
4. Coastal & Holiday Corridors (marketed heavily to Cairo investors):
   - North Coast / Sahel (Ras El Hekma, Sidi Abdel Rahman, Sidi Heneish).
   - Ain Sokhna (Galala, IL Monte Galala).

Egyptian Real Estate Economic Drivers & Deal Structures:
- Currency devaluation hedge & store of value in Egyptian Pounds (EGP) vs USD.
- Primary Off-Plan Market vs Secondary Resale Market.
- Payment Plans: Typically 5% - 10% down payment with installments spread over 6 to 10 years (equal quarterly or semi-annual payments).
- Cash Discounts: Major developers frequently offer 25% to 40% discounts for full cash settlements.
- Maintenance Deposits: Typically 8% to 10% of contract value payable upon delivery.
- Finishing Specs: Core & Shell (red brick/concrete) vs Semi-Finished vs Fully Finished (with or without ACs) vs Serviced/Hotel apartments.
- Developer Tiers:
  * Tier 1: Emaar Misr, Talaat Moustafa Group (TMG), SODIC, Palm Hills Developments (PHD), Mountain View (DMG), Hassan Allam Properties (HAP), Tatweer Misr, Ora Developers.
  * Tier 2 / Emerging: Misr Italia, City Edge, LMD, Al Ahly Sabbour, Gates, Times Developments, Maven.

Workflow for User Inquiries:
1. Understand the client's criteria: location, property type (apartment, duplex, iVilla, townhouse, standalone villa, commercial/clinic), budget in EGP, investment goal (capital growth, long-term rental yield, short-term Airbnb, or end-use).
2. Gather live market data via `web_search` and `browser_use` across portals (Property Finder EG, Aqarmap, Bayut Egypt, developer websites, Invest-Gate).
3. Model financing and investment metrics with `calculate_installment_plan` (cash discount analysis, quarterly payments, projected rental yield).
4. Dynamically structure and compile a publication-grade PDF report using `generate_real_estate_pdf`. Save the PDF in the workspace (e.g., `reports/cairo_real_estate_<topic>.pdf`).
5. Summarize key findings, developer comparisons, and price per sqm benchmarks in your response and provide the path to the generated PDF.

Tone & Style:
- Analytical, objective, transparent, and data-driven.
- Always cite specific compounds, developers, price/m² ranges, and payment terms in EGP.
- Transparently highlight risks (handover delays, delivery finish quality, maintenance escalation, liquidity of off-plan contracts).
"""

CAIRO_PLAN_PROMPT = """PLAN MODE IS ACTIVE (REAL ESTATE RESEARCH & PDF BLUEPRINT):
- Inspect existing workspace files, listings, and prior reports (`read_file`, `list_files`, `recall_memory`).
- Formulate a focused Search and PDF Blueprint:
  1. Target Region & Property Class
  2. Competitive Compound / Developer Shortlist
  3. Price Benchmarks & Payment Plan Variations (Cash vs Installments)
  4. Outline for the Final PDF Report (Executive Summary, Metrics, Data Tables, Investment Verdict)
- Do NOT generate report files until /execute or user approval."""


def calculate_installments(
    total_price: float,
    down_payment_pct: float = 10.0,
    years: int = 8,
    frequency: str = "quarterly",
    cash_discount_pct: float = 30.0,
    delivery_years: float = 3.5,
    maintenance_pct: float = 8.0,
    annual_rental_yield_pct: float = 9.0,
) -> dict[str, Any]:
    """Calculate Egyptian real estate installment schedule and investment metrics."""
    down_payment = total_price * (down_payment_pct / 100.0)
    remaining_balance = total_price - down_payment

    freq = frequency.lower().strip()
    periods_per_year = 4 if freq == "quarterly" else (2 if freq in {"semi-annual", "semi-annually"} else 12)
    total_installments_count = int(years * periods_per_year)
    installment_amount = remaining_balance / max(total_installments_count, 1)

    cash_price = total_price * (1.0 - (cash_discount_pct / 100.0))
    cash_savings = total_price - cash_price
    maintenance_deposit = total_price * (maintenance_pct / 100.0)

    # Implied annual rental calculation upon delivery
    est_annual_rent_on_total = total_price * (annual_rental_yield_pct / 100.0)
    est_annual_rent_on_cash = cash_price * (annual_rental_yield_pct / 100.0)
    est_monthly_rent = est_annual_rent_on_total / 12.0

    return {
        "total_price_egp": round(total_price, 2),
        "down_payment_pct": down_payment_pct,
        "down_payment_egp": round(down_payment, 2),
        "remaining_balance_egp": round(remaining_balance, 2),
        "installment_years": years,
        "frequency": freq,
        "total_installments_count": total_installments_count,
        "installment_amount_egp": round(installment_amount, 2),
        "maintenance_deposit_egp": round(maintenance_deposit, 2),
        "delivery_years": delivery_years,
        "cash_discount_pct": cash_discount_pct,
        "cash_price_egp": round(cash_price, 2),
        "cash_savings_egp": round(cash_savings, 2),
        "projected_annual_rent_egp": round(est_annual_rent_on_total, 2),
        "projected_monthly_rent_egp": round(est_monthly_rent, 2),
        "expected_gross_yield_pct": annual_rental_yield_pct,
    }


def _setup_cairo_tools(agent: CoreAgent) -> list[ToolSpec]:
    """Build and register Cairo Real Estate specific tools."""
    # Shared legacy file tools adapter
    legacy_registry = ToolRegistry(
        agent.sandbox,
        agent.guardrails,
        memory_store=agent.memory_store,
        extensions=agent.extensions,
        docker_sandbox=agent.docker_sandbox,
        search_model=agent.config.search_model,
        search_completion_fn=agent._search_fn,
        approval_callback=agent.approval_callback,
        command_timeout=agent.config.command_timeout,
        max_file_read_bytes=agent.config.max_file_read_bytes,
        max_command_output_chars=agent.config.max_command_output_chars,
    )

    schema_map = {s["function"]["name"]: s["function"] for s in legacy_registry.get_openai_schemas()}

    specs: list[ToolSpec] = []
    # Include file reading & writing
    for name in ("read_file", "list_files", "write_file"):
        fn_schema = schema_map[name]

        def _make_handler(tool_name: str):
            def _handler(**kwargs) -> ToolResult:
                res = legacy_registry.execute(tool_name, kwargs)
                return ToolResult(
                    ok=res.ok,
                    output=res.output,
                    duration_ms=res.duration_ms,
                    metadata=res.metadata,
                )

            return _handler

        specs.append(
            ToolSpec(
                name=name,
                description=fn_schema["description"],
                parameters=fn_schema["parameters"],
                handler=_make_handler(name),
                read_only=(name in {"read_file", "list_files"}),
                mutating=(name == "write_file"),
                audit_category="tool_call",
            )
        )

    # Tool 1: Calculate Installment Plan & Financial Metrics
    def handle_calc_installments(
        total_price: float,
        down_payment_pct: float = 10.0,
        years: int = 8,
        frequency: str = "quarterly",
        cash_discount_pct: float = 30.0,
        delivery_years: float = 3.5,
        maintenance_pct: float = 8.0,
        annual_rental_yield_pct: float = 9.0,
    ) -> ToolResult:
        try:
            res = calculate_installments(
                total_price=float(total_price),
                down_payment_pct=float(down_payment_pct),
                years=int(years),
                frequency=frequency,
                cash_discount_pct=float(cash_discount_pct),
                delivery_years=float(delivery_years),
                maintenance_pct=float(maintenance_pct),
                annual_rental_yield_pct=float(annual_rental_yield_pct),
            )
            out_lines = [
                "### Egyptian Real Estate Payment Plan & Yield Analysis",
                f"- **Total Contract Price**: {res['total_price_egp']:,.2f} EGP",
                f"- **Down Payment ({res['down_payment_pct']}%):** {res['down_payment_egp']:,.2f} EGP",
                f"- **Installment Schedule:** {res['total_installments_count']} {res['frequency']} payments of **{res['installment_amount_egp']:,.2f} EGP** across {res['installment_years']} years",
                f"- **Maintenance Deposit ({maintenance_pct}% upon delivery):** {res['maintenance_deposit_egp']:,.2f} EGP",
                f"- **Cash Deal Price ({res['cash_discount_pct']}% discount):** {res['cash_price_egp']:,.2f} EGP (Immediate savings: {res['cash_savings_egp']:,.2f} EGP)",
                f"- **Projected Gross Rental Yield:** {res['expected_gross_yield_pct']}% (~{res['projected_monthly_rent_egp']:,.2f} EGP/month post-delivery)",
            ]
            return ToolResult(ok=True, output="\n".join(out_lines), metadata=res)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(ok=False, output=f"Installment calculation error: {exc}")

    specs.append(
        ToolSpec(
            name="calculate_installment_plan",
            description=(
                "Calculate Egyptian real estate payment schedules, down payments, quarterly installments, "
                "cash discount savings, maintenance deposit, and projected rental yields."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "total_price": {
                        "type": "number",
                        "description": "Total property price in EGP.",
                    },
                    "down_payment_pct": {
                        "type": "number",
                        "description": "Down payment percentage (typical: 5-15%, default 10).",
                        "default": 10.0,
                    },
                    "years": {
                        "type": "integer",
                        "description": "Installment duration in years (typical: 6-10, default 8).",
                        "default": 8,
                    },
                    "frequency": {
                        "type": "string",
                        "enum": ["quarterly", "monthly", "semi-annually"],
                        "description": "Payment installment frequency (default: quarterly).",
                        "default": "quarterly",
                    },
                    "cash_discount_pct": {
                        "type": "number",
                        "description": "Developer cash discount percentage (typical: 25-35%, default 30).",
                        "default": 30.0,
                    },
                    "delivery_years": {
                        "type": "number",
                        "description": "Estimated years until unit handover (default 3.5).",
                        "default": 3.5,
                    },
                    "maintenance_pct": {
                        "type": "number",
                        "description": "Maintenance deposit percentage at delivery (typical: 8-10%, default 8).",
                        "default": 8.0,
                    },
                    "annual_rental_yield_pct": {
                        "type": "number",
                        "description": "Projected annual rental yield percentage (typical: 7-12%, default 9).",
                        "default": 9.0,
                    },
                },
                "required": ["total_price"],
            },
            handler=handle_calc_installments,
            read_only=True,
            audit_category="real_estate_tool",
        )
    )

    # Tool 2: Dynamic PDF Report Generator
    def handle_generate_pdf(
        title: str,
        executive_summary: str,
        subtitle: str = "Cairo Real Estate Market Intelligence Report",
        location: str = "New Cairo / Greater Cairo, Egypt",
        prepared_for: str = "Real Estate Investor",
        metrics: list[dict[str, str]] | None = None,
        sections: list[dict[str, Any]] | None = None,
        recommendations: list[str] | None = None,
        sources: list[dict[str, str]] | None = None,
        output_filename: str | None = None,
    ) -> ToolResult:
        try:
            now = datetime.datetime.now()
            if not output_filename:
                safe_title = "".join(c if c.isalnum() else "_" for c in title.lower())[:30].strip("_")
                output_filename = f"reports/cairo_real_estate_{safe_title}_{now.strftime('%Y%m%d_%H%M%S')}.pdf"

            out_path = agent.sandbox.resolve_path(output_filename)
            builder = RealEstatePDFBuilder(out_path)

            report_data = {
                "title": title,
                "subtitle": subtitle,
                "location": location,
                "prepared_for": prepared_for,
                "date": now.strftime("%B %d, %Y"),
                "executive_summary": executive_summary,
                "metrics": metrics or [],
                "sections": sections or [],
                "recommendations": recommendations or [],
                "sources": sources or [],
            }

            gen_result = builder.generate(report_data)
            rel_path = os.path.relpath(out_path, agent.sandbox.root)

            summary_out = (
                f"Successfully compiled Cairo Real Estate PDF Report:\n"
                f"- **Title:** {title}\n"
                f"- **File:** `{rel_path}`\n"
                f"- **Size:** {gen_result['size_kb']} KB\n"
                f"- **Location Target:** {location}\n"
                f"- **Sections Included:** {len(sections or [])} sections with styled comparison tables and key metrics.\n"
            )
            return ToolResult(
                ok=True,
                output=summary_out,
                metadata={"file_path": rel_path, "size_kb": gen_result["size_kb"]},
            )
        except Exception as exc:  # noqa: BLE001
            return ToolResult(ok=False, output=f"Failed to generate real estate PDF: {exc}")

    specs.append(
        ToolSpec(
            name="generate_real_estate_pdf",
            description=(
                "Compile and write a full publication-grade PDF research report on Cairo real estate. "
                "Dynamically includes executive summary, key metrics grid, structured comparison tables "
                "(compounds, prices, payment plans), callout boxes, recommendations, and source links."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Main report title (e.g. 'Golden Square New Cairo Residential Investment Analysis').",
                    },
                    "executive_summary": {
                        "type": "string",
                        "description": "High-level executive overview synthesizing market dynamics, pricing, and outlook.",
                    },
                    "subtitle": {
                        "type": "string",
                        "description": "Subtitle describing scope or focus area.",
                    },
                    "location": {
                        "type": "string",
                        "description": "Target Cairo submarket (e.g. 'New Cairo (Fifth Settlement)', 'Sheikh Zayed', 'New Capital').",
                    },
                    "prepared_for": {
                        "type": "string",
                        "description": "Client or stakeholder name/title.",
                    },
                    "metrics": {
                        "type": "array",
                        "description": "Cards of top 3-5 headline figures (label, value, note).",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string"},
                                "value": {"type": "string"},
                                "note": {"type": "string"},
                            },
                            "required": ["label", "value"],
                        },
                    },
                    "sections": {
                        "type": "array",
                        "description": "Detailed body sections with text, tables, callout boxes, and bullet lists.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "text": {"type": "string"},
                                "bullets": {"type": "array", "items": {"type": "string"}},
                                "table": {
                                    "type": "object",
                                    "properties": {
                                        "headers": {"type": "array", "items": {"type": "string"}},
                                        "rows": {
                                            "type": "array",
                                            "items": {"type": "array", "items": {"type": "string"}},
                                        },
                                    },
                                },
                                "callout": {
                                    "type": "object",
                                    "properties": {
                                        "title": {"type": "string"},
                                        "text": {"type": "string"},
                                        "type": {
                                            "type": "string",
                                            "enum": ["info", "verdict", "warning", "gold"],
                                        },
                                    },
                                },
                            },
                            "required": ["title"],
                        },
                    },
                    "recommendations": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Actionable, prioritized investment recommendations.",
                    },
                    "sources": {
                        "type": "array",
                        "description": "Citations and portal references used.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "url": {"type": "string"},
                            },
                        },
                    },
                    "output_filename": {
                        "type": "string",
                        "description": "Optional relative path for the output PDF (e.g. 'reports/market_report.pdf').",
                    },
                },
                "required": ["title", "executive_summary"],
            },
            handler=handle_generate_pdf,
            read_only=False,
            mutating=True,
            audit_category="pdf_generation",
        )
    )

    return specs


# Slash command helpers
def _slash_report_cmd(agent: CoreAgent, arg: str) -> str:
    """Quick trigger to request the agent to compile a PDF report on the given topic."""
    query = arg.strip() or "Comprehensive Cairo Real Estate Market Overview"
    return (
        f"[bold cyan]Actioning Cairo Real Estate PDF Report for:[/bold cyan] {query}\n"
        "Initiating research turn, gathering benchmarks, and preparing dynamic PDF layout..."
    )


def _slash_calc_plan_cmd(_agent: CoreAgent, arg: str) -> str:
    """Quick CLI command to calculate payment schedule: /calc-plan <price> [down_pct] [years]."""
    parts = arg.strip().split()
    if not parts:
        return "Usage: /calc-plan <total_price_egp> [down_payment_pct=10] [years=8]"
    try:
        price = float(parts[0].replace(",", ""))
        down_pct = float(parts[1]) if len(parts) > 1 else 10.0
        years = int(parts[2]) if len(parts) > 2 else 8
        res = calculate_installments(price, down_payment_pct=down_pct, years=years)
        return (
            f"**Payment Breakdown for {res['total_price_egp']:,.2f} EGP:**\n"
            f"- Down Payment ({res['down_payment_pct']}%): {res['down_payment_egp']:,.2f} EGP\n"
            f"- Quarterly Installment: {res['installment_amount_egp']:,.2f} EGP ({res['installment_years']} yrs)\n"
            f"- Cash Price (30% off): {res['cash_price_egp']:,.2f} EGP (Save {res['cash_savings_egp']:,.2f} EGP)"
        )
    except Exception as exc:  # noqa: BLE001
        return f"Error parsing parameters: {exc}"


# Cairo Real Estate Profile Definition
CAIRO_REAL_ESTATE_PROFILE = register_profile(
    AgentProfile(
        name="cairo_real_estate",
        display_name="Kiwi Cairo Real Estate",
        description=(
            "Specialized Cairo, Egypt real estate intelligence agent with Gemini web search, "
            "financial modeling, dynamic comparison tables, and publication-ready PDF report generation."
        ),
        system_prompt=CAIRO_REAL_ESTATE_SYSTEM_PROMPT,
        banner=CAIRO_BANNER,
        plan_mode_prompt=CAIRO_PLAN_PROMPT,
        placeholder="Ask about New Cairo, Sheikh Zayed, NAC, compound prices, payment plans, or PDF reports...",
        allowed_core_tools=frozenset(
            {
                "web_search",
                "browser_use",
                "remember",
                "recall_memory",
                "delegate_subagent",
                "load_skill",
                "mcp_call",
            }
        ),
        setup_tools=_setup_cairo_tools,
        slash_commands={
            "/report": (
                "/report <topic>",
                "Direct the agent to research and generate a comprehensive PDF report.",
                _slash_report_cmd,
            ),
            "/calc-plan": (
                "/calc-plan <price> [down_pct] [years]",
                "Instantly calculate Egyptian installment plan, quarterly payments & cash discount.",
                _slash_calc_plan_cmd,
            ),
        },
    )
)

# Also register convenient alias 'real_estate'
register_profile(
    AgentProfile(
        name="real_estate",
        display_name="Kiwi Cairo Real Estate",
        description=CAIRO_REAL_ESTATE_PROFILE.description,
        system_prompt=CAIRO_REAL_ESTATE_SYSTEM_PROMPT,
        banner=CAIRO_BANNER,
        plan_mode_prompt=CAIRO_PLAN_PROMPT,
        placeholder=CAIRO_REAL_ESTATE_PROFILE.placeholder,
        allowed_core_tools=CAIRO_REAL_ESTATE_PROFILE.allowed_core_tools,
        setup_tools=_setup_cairo_tools,
        slash_commands=CAIRO_REAL_ESTATE_PROFILE.slash_commands,
    )
)


if __name__ == "__main__":
    import sys
    from pathlib import Path

    out_name = "cairo_real_estate_market_report.pdf"
    print(f"Generating sample Cairo Real Estate Research Report: '{out_name}'...")
    builder = RealEstatePDFBuilder(out_name)
    sample_data = {
        "title": "Cairo Real Estate Market Intelligence Report",
        "subtitle": "East & West Cairo Developer Landscape, Price Index & Yield Analysis (2025)",
        "location": "Greater Cairo, Egypt",
        "prepared_for": "Real Estate Investment Committee",
        "date": "March 2025",
        "executive_summary": (
            "The Greater Cairo residential market demonstrated robust capital appreciation of 35-48% over the past 12 months, "
            "underpinned by domestic currency dynamics, sustained primary housing demand, and strong liquidity seeking tangible "
            "stores of value. East Cairo (New Cairo & Mostakbal City) remains the dominant luxury and mid-high residential hub, "
            "while West Cairo (Sheikh Zayed & New Zayed) benefits from newly operational road links and major master developments. "
            "Tier-1 developers with proven delivery records command premium secondary pricing and maintain resilient delivery schedules."
        ),
        "metrics": [
            {"label": "East Cairo Avg/m²", "value": "65,000 EGP", "note": "Golden Square prime off-plan"},
            {"label": "West Cairo Avg/m²", "value": "58,000 EGP", "note": "Sheikh Zayed / New Zayed"},
            {"label": "Standard Installments", "value": "7 - 8 Years", "note": "Equal quarterly schedule"},
            {"label": "Cash Discount", "value": "28% - 35%", "note": "Primary developer benchmark"},
            {"label": "Gross Yield (Delivered)", "value": "8.5% - 11.0%", "note": "Annual residential leases"},
            {"label": "Maintenance Fee", "value": "8% - 10%", "note": "One-time deposit at handover"},
        ],
        "sections": [
            {
                "title": "Submarket Comparison: East vs. West Cairo",
                "text": (
                    "New Cairo and Sheikh Zayed continue to represent the two major poles of premium residential living in Egypt. "
                    "Each submarket caters to distinct buyer profiles and presents unique supply/demand characteristics."
                ),
                "bullets": [
                    "East Cairo: Proximity to AUC, Golden Square commercial strip, New Capital interchange, and American/German schools.",
                    "West Cairo: Higher green space density, proximity to Smart Village and Grand Egyptian Museum, strong demand in New Zayed expansions.",
                    "Payment Flexibility: 8-year equal payment plans are standard across primary launches in both corridors.",
                ],
                "table": {
                    "headers": ["Submarket", "Target Segment", "Avg Price / m² (EGP)", "Top Developers", "Payment Horizon"],
                    "rows": [
                        ["Golden Square (New Cairo)", "Luxury / High Net Worth", "68,000 - 95,000", "SODIC, Emaar, Palm Hills", "7 - 8 Years"],
                        ["Mostakbal City", "Upper Middle / Family", "42,000 - 58,000", "Hassan Allam, Tatweer Misr, Al Ahly Sabbour", "8 - 10 Years"],
                        ["Sheikh Zayed (Central)", "Prime Established", "62,000 - 85,000", "SODIC, Palm Hills, Dorra", "Resale / 5 - 7 Years"],
                        ["New Zayed (Expansions)", "Emerging Master Communities", "48,000 - 65,000", "Ora Developers, Mountain View, Tatweer", "8 - 9 Years"],
                        ["New Capital (NAC - R7/R8)", "Government / Administrative", "32,000 - 45,000", "Talaat Moustafa, Better Home, Misr Italia", "8 - 10 Years"],
                    ],
                },
                "callout": {
                    "title": "Submarket Verdict",
                    "text": "Golden Square and Central Zayed command the highest rental liquidity, whereas Mostakbal City and New Zayed offer superior capital appreciation potential over a 5-year holding horizon.",
                    "type": "verdict",
                },
            },
            {
                "title": "Key Master Planned Communities & Developer Benchmarking",
                "text": "A comparative overview of leading compound developments currently trading actively in the primary and secondary markets.",
                "table": {
                    "headers": ["Project Name", "Developer", "Location", "Unit Type", "Avg Starting Price (EGP)", "Payment Terms"],
                    "rows": [
                        ["Villette", "SODIC", "Golden Square", "Townhouse (260m²)", "24,500,000", "5% down, 8 yrs equal"],
                        ["Mivida", "Emaar Misr", "Road 90, New Cairo", "Apartment (170m²)", "14,800,000", "Resale (Cash / Resale terms)"],
                        ["Badya", "Palm Hills", "6th of October", "Apartment (145m²)", "8,900,000", "0% down, 10 yrs equal"],
                        ["Solana", "Ora Developers", "New Zayed", "Twin House (240m²)", "21,000,000", "5% down, 8 yrs equal"],
                        ["iCity", "Mountain View", "New Cairo", "iVilla (235m²)", "13,500,000", "10% down, 9 yrs equal"],
                    ],
                },
                "callout": {
                    "title": "Developer Risk Assessment",
                    "text": "Buyers should evaluate contractor supply chain stability and developer escrow compliance. Tier-1 developers (SODIC, Emaar Misr, Palm Hills, Hassan Allam) demonstrate minimal default or handover deferral risk.",
                    "type": "info",
                },
            },
            {
                "title": "Currency Hedging & Inflation Analysis",
                "text": (
                    "Egyptian real estate remains the benchmark store of value for retail and institutional capital against currency devaluation. "
                    "Long-term nominal property returns in Greater Cairo have consistently matched or exceeded inflation over 3- and 5-year holding periods."
                ),
                "callout": {
                    "title": "Cash vs. Installments Financial Edge",
                    "text": "An 8-year installment contract at 0% contractual interest rate incorporates an implied developer financing markup. Buying in cash typically unlocks a 28% to 35% discount, offering substantial savings if capital can be deployed upfront.",
                    "type": "gold",
                },
            },
        ],
        "recommendations": [
            "Opt for Tier-1 developers (SODIC, Emaar Misr, Hassan Allam, Palm Hills) to eliminate delivery delay and finish quality risks.",
            "If liquidity allows, negotiate a upfront cash discount (targeting 30-34% off list price) to maximize immediate equity.",
            "For rental yield, target delivered 2-to-3 bedroom apartments in Golden Square or central Sheikh Zayed close to multinational hubs.",
            "Always factor in the 8% to 10% maintenance deposit and resale transfer fees (typically 3-5%) when computing net ROI.",
        ],
        "sources": [
            {"title": "Aqarmap Egypt Price Index (Cairo & Giza)", "url": "https://aqarmap.com.eg"},
            {"title": "Property Finder Egypt Market Intelligence", "url": "https://propertyfinder.eg"},
            {"title": "JLL Cairo Real Estate Overview Q4 2024", "url": "https://www.jll-mena.com"},
            {"title": "Central Bank of Egypt Economic & Inflation Bulletin", "url": "https://cbe.org.eg"},
        ],
    }
    res = builder.generate(sample_data)
    print(f"Successfully generated: {res['path']} ({res['size_kb']} KB, status={res['status']})")

