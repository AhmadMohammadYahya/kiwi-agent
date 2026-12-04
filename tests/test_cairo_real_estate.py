"""Tests for Cairo Real Estate Agent Profile and Dynamic PDF Generator."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agentops_agent.cairo_real_estate import (
    CAIRO_REAL_ESTATE_PROFILE,
    calculate_installments,
)
from agentops_agent.config import AgentConfig
from agentops_agent.core.base import get_profile, list_profiles
from agentops_agent.core.runtime import CoreAgent
from agentops_agent.pdf_generator import RealEstatePDFBuilder


def test_calculate_installments_math():
    """Verify Egyptian real estate installment schedule and yield calculations."""
    res = calculate_installments(
        total_price=10_000_000,
        down_payment_pct=10.0,
        years=8,
        frequency="quarterly",
        cash_discount_pct=30.0,
        maintenance_pct=8.0,
        annual_rental_yield_pct=10.0,
    )
    assert res["total_price_egp"] == 10_000_000.0
    assert res["down_payment_egp"] == 1_000_000.0
    assert res["remaining_balance_egp"] == 9_000_000.0
    # 8 years * 4 quarters = 32 installments
    assert res["total_installments_count"] == 32
    assert res["installment_amount_egp"] == pytest.approx(9_000_000 / 32)
    assert res["cash_price_egp"] == 7_000_000.0
    assert res["cash_savings_egp"] == 3_000_000.0
    assert res["maintenance_deposit_egp"] == 800_000.0
    assert res["projected_annual_rent_egp"] == 1_000_000.0
    assert res["projected_monthly_rent_egp"] == pytest.approx(1_000_000 / 12)


def test_calculate_installments_frequencies():
    """Test monthly and semi-annual installment schedules."""
    monthly_res = calculate_installments(total_price=6_000_000, down_payment_pct=5.0, years=5, frequency="monthly")
    assert monthly_res["total_installments_count"] == 60

    semiannual_res = calculate_installments(total_price=6_000_000, down_payment_pct=15.0, years=7, frequency="semi-annual")
    assert semiannual_res["total_installments_count"] == 14


def test_pdf_builder_creates_valid_pdf(tmp_path: Path):
    """Test RealEstatePDFBuilder end-to-end report generation."""
    out_file = tmp_path / "test_cairo_report.pdf"
    builder = RealEstatePDFBuilder(out_file)

    report_data = {
        "title": "Fifth Settlement Real Estate Market Report",
        "subtitle": "Golden Square Villa & Apartment Price Index",
        "location": "New Cairo, Egypt",
        "prepared_for": "Private Family Office",
        "date": "March 2025",
        "executive_summary": (
            "Fifth Settlement represents the focal point of East Cairo's luxury residential market. "
            "Sustained domestic demand for inflation-hedging real estate assets has driven primary off-plan "
            "price appreciation of 38% year-over-year."
        ),
        "metrics": [
            {"label": "Avg Price / sqm", "value": "68,000 EGP", "note": "Semi-finished prime"},
            {"label": "Standard Term", "value": "8 Years", "note": "Equal quarterly payments"},
            {"label": "Cash Discount", "value": "32%", "note": "Primary market avg"},
            {"label": "Gross Yield", "value": "9.2%", "note": "Long-term residential"},
        ],
        "sections": [
            {
                "title": "Prime Compound Benchmarks",
                "text": "Comparative pricing and payment schedules across top Golden Square master-planned communities.",
                "bullets": [
                    "Delivery dates range from Q4 2026 to Q2 2028.",
                    "Tier-1 developers command a 15-20% price premium over emerging developers.",
                ],
                "table": {
                    "headers": ["Compound", "Developer", "Unit Type", "Avg Price (EGP)", "Plan"],
                    "rows": [
                        ["Villette", "SODIC", "Townhouse 260m²", "24,500,000", "5% down, 8 yrs"],
                        ["Mivida", "Emaar Misr", "Apartment 170m²", "14,800,000", "Resale / Cash"],
                        ["Palm Hills New Cairo", "PHD", "Twin House 285m²", "28,000,000", "10% down, 7 yrs"],
                    ],
                },
                "callout": {
                    "title": "Market Advisory",
                    "text": "Resale units in delivered phases offer immediate rental returns, while off-plan provides leverage.",
                    "type": "verdict",
                },
            },
            {
                "title": "Macroeconomic Drivers & EGP Hedge",
                "text": "Property in Greater Cairo continues to serve as the benchmark store of value against domestic inflation.",
                "callout": {
                    "title": "Currency Hedge Note",
                    "text": "Historical capital appreciation in Tier-1 Cairo compounds has outpaced bank certificate yields.",
                    "type": "gold",
                },
            },
        ],
        "recommendations": [
            "Focus acquisitions in Tier-1 developers with proven track record of timely delivery and escrow backing.",
            "Utilize maximum tenor (8-10 years) installment contracts to maximize leverage against currency devaluation.",
            "Negotiate cash discounts on select secondary resale units for immediate rental yield in delivered compounds.",
        ],
        "sources": [
            {"title": "Aqarmap Egypt Price Index", "url": "https://aqarmap.com.eg"},
            {"title": "Property Finder Egypt Market Intelligence", "url": "https://propertyfinder.eg"},
        ],
    }

    result = builder.generate(report_data)
    assert os.path.exists(out_file)
    assert os.path.getsize(out_file) > 1000
    assert result["size_kb"] > 1.0


def test_profile_registration():
    """Verify that cairo_real_estate and real_estate profiles are registered in Kiwi."""
    profiles = [p.name for p in list_profiles()]
    assert "cairo_real_estate" in profiles
    assert "real_estate" in profiles

    p = get_profile("cairo_real_estate")
    assert p.display_name == "Kiwi Cairo Real Estate"
    assert "/report" in p.slash_commands
    assert "/calc-plan" in p.slash_commands
    assert p.allowed_core_tools is not None
    assert "web_search" in p.allowed_core_tools
    assert "browser_use" in p.allowed_core_tools


def test_cairo_real_estate_core_agent_integration(tmp_path: Path):
    """Test that CoreAgent initializes with cairo_real_estate profile and tools work."""
    cfg = AgentConfig(workspace=tmp_path)
    profile = get_profile("cairo_real_estate")
    agent = CoreAgent(cfg, profile=profile)

    # Check tools available
    tool_names = agent.tools.list_tool_names()
    assert "calculate_installment_plan" in tool_names
    assert "generate_real_estate_pdf" in tool_names
    assert "read_file" in tool_names
    assert "write_file" in tool_names
    assert "web_search" in tool_names

    # Test calculate_installment_plan tool execution
    calc_res = agent.tools.execute(
        "calculate_installment_plan",
        {"total_price": 12_000_000, "down_payment_pct": 10, "years": 8, "frequency": "quarterly"},
    )
    assert calc_res.ok
    assert "12,000,000" in calc_res.output
    assert "Down Payment (10" in calc_res.output

    # Test generate_real_estate_pdf tool execution
    pdf_res = agent.tools.execute(
        "generate_real_estate_pdf",
        {
            "title": "New Administrative Capital Investment Brief",
            "executive_summary": "Comprehensive overview of the CBD and R7 residential sectors.",
            "location": "New Administrative Capital (NAC)",
            "output_filename": "reports/nac_brief.pdf",
            "metrics": [{"label": "CBD Occupancy Target", "value": "85%"}],
            "sections": [
                {
                    "title": "Commercial & Residential Landscape",
                    "text": "The Iconic Tower and Financial District anchor commercial demand.",
                }
            ],
            "recommendations": ["Prioritize mixed-use towers with direct Green River views."],
        },
    )
    assert pdf_res.ok
    assert "reports/nac_brief.pdf" in pdf_res.output
    generated_pdf = tmp_path / "reports" / "nac_brief.pdf"
    assert generated_pdf.exists()
    assert generated_pdf.stat().st_size > 1000


def test_slash_commands(tmp_path: Path):
    """Verify that slash commands return formatted output."""
    cfg = AgentConfig(workspace=tmp_path)
    profile = get_profile("cairo_real_estate")
    agent = CoreAgent(cfg, profile=profile)

    # Test /calc-plan slash command
    _, _, calc_fn = profile.slash_commands["/calc-plan"]
    calc_out = calc_fn(agent, "8000000 10 7")
    assert "8,000,000" in calc_out
    assert "Down Payment (10.0%)" in calc_out

    # Test /report slash command
    _, _, report_fn = profile.slash_commands["/report"]
    report_out = report_fn(agent, "Sheikh Zayed Solana compound")
    assert "Solana" in report_out
