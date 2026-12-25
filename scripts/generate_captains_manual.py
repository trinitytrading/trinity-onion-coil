#!/usr/bin/env python3
"""Deterministic generator for docs/Captains_Manual.pdf.

  python scripts/generate_captains_manual.py

Uses reportlab drawings (no network). Not financial advice.
"""
from __future__ import annotations

from pathlib import Path

from reportlab.lib.colors import Color, HexColor, white, black
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, PageBreak, Flowable, ListFlowable, ListItem,
)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "Captains_Manual.pdf"

NAVY = HexColor("#071018")
SEA = HexColor("#1b6f82")
TEAL = HexColor("#3ec6d8")
GOLD = HexColor("#c4923a")
SAIL = HexColor("#f4efe4")
INK = HexColor("#1a2430")
MUTED = HexColor("#4d6270")
OK = HexColor("#1f8a58")
CARD = HexColor("#e8f2f6")


class Diagram(Flowable):
    def __init__(self, kind: str, width=7.2 * inch, height=2.6 * inch):
        super().__init__()
        self.kind = kind
        self.width = width
        self.height = height

    def draw(self):
        c = self.canv
        c.setFillColor(CARD)
        c.roundRect(0, 0, self.width, self.height, 8, fill=1, stroke=0)
        if self.kind == "twosided":
            self._twosided(c)
        elif self.kind == "ladder":
            self._ladder(c)
        elif self.kind == "nested":
            self._nested(c)
        elif self.kind == "reserve":
            self._reserve(c)
        elif self.kind == "command":
            self._command(c)
        elif self.kind == "onboard":
            self._onboard(c)
        elif self.kind == "scaling":
            self._scaling(c)

    def _twosided(self, c):
        w, h = self.width, self.height
        c.setFillColor(SEA)
        c.roundRect(18, 28, w / 2 - 30, h - 50, 8, fill=1, stroke=0)
        c.setFillColor(GOLD)
        c.roundRect(w / 2 + 12, 28, w / 2 - 30, h - 50, 8, fill=1, stroke=0)
        c.setFillColor(white)
        c.setFont("Times-Bold", 12)
        c.drawString(32, h - 48, "LONG COIL")
        c.drawString(w / 2 + 26, h - 48, "SHORT_V2 COIL")
        c.setFont("Times-Roman", 10)
        c.drawString(32, h - 70, "Buy dips with USDC")
        c.drawString(32, h - 86, "sell to close at +1.25% gross")
        c.drawString(32, h - 102, "(~+1.0% net after fees)")
        c.drawString(w / 2 + 26, h - 70, "sell to open on rips")
        c.drawString(w / 2 + 26, h - 86, "buy to close on dips")
        c.drawString(w / 2 + 26, h - 102, "needs spot inventory")
        c.setFillColor(INK)
        c.setFont("Times-Bold", 11)
        c.drawCentredString(w / 2, 12, "Every ship runs BOTH sides at once")

    def _ladder(self, c):
        labels = ["0.5x", "1x", "2x", "4x", "8x"]
        heights = [28, 42, 64, 92, 128]
        base_y = 36
        x = 40
        for i, (lab, ht) in enumerate(zip(labels, heights)):
            c.setFillColor(TEAL if i % 2 == 0 else SEA)
            c.rect(x, base_y, 48, ht, fill=1, stroke=0)
            c.setFillColor(INK)
            c.setFont("Times-Bold", 10)
            c.drawCentredString(x + 24, 18, lab)
            x += 70
        c.setFillColor(INK)
        c.setFont("Times-Roman", 10)
        c.drawString(400, 150, "15% span")
        c.drawString(400, 134, "50/50 funding")
        c.drawString(400, 118, "~$3 USDC Long")
        c.drawString(400, 102, "~$3 spot Short")
        c.drawString(400, 86, "+ SOL gas")

    def _nested(self, c):
        c.setStrokeColor(SEA)
        c.setLineWidth(2)
        boxes = [(30, 40, 150, 140, "Outer #1 parked"), (200, 55, 130, 120, "Inner #2"),
                 (350, 70, 110, 100, "Inner #3"), (480, 85, 90, 80, "#4 .. #9")]
        for x, y, w, h, lab in boxes:
            c.setFillColor(SAIL)
            c.roundRect(x, y, w, h, 6, fill=1, stroke=1)
            c.setFillColor(INK)
            c.setFont("Times-Bold", 9)
            c.drawCentredString(x + w / 2, y + h / 2, lab)
        c.setFillColor(MUTED)
        c.setFont("Times-Roman", 9)
        c.drawString(30, 18, "Inner coils harvest volatility and feed realized profit back to heal the outer position.")

    def _reserve(self, c):
        c.setFillColor(SEA)
        c.roundRect(30, 50, 200, 110, 8, fill=1, stroke=0)
        c.setFillColor(GOLD)
        c.roundRect(260, 50, 220, 110, 8, fill=1, stroke=0)
        c.setFillColor(white)
        c.setFont("Times-Bold", 12)
        c.drawString(48, 130, "LIQUID USDC")
        c.drawString(278, 130, "TIER-2 STRCx")
        c.setFont("Times-Roman", 10)
        c.drawString(48, 108, "6 decimals")
        c.drawString(48, 92, "working cash")
        c.drawString(278, 108, "8 raw decimals")
        c.drawString(278, 92, "unlevered only")
        c.setFillColor(INK)
        c.setFont("Times-Bold", 10)
        c.drawString(30, 24, "Phase 1: 3-Ship Vanguard (~$18)   ->   Phase 2: 30-Ship Armada (verified mints only)")

    def _command(self, c):
        c.setFillColor(NAVY)
        c.roundRect(24, 30, self.width - 48, self.height - 50, 8, fill=1, stroke=0)
        c.setFillColor(TEAL)
        c.setFont("Times-Bold", 12)
        c.drawString(40, self.height - 50, "http://127.0.0.1:8787")
        c.setFillColor(SAIL)
        c.setFont("Times-Roman", 10)
        c.drawString(40, self.height - 72, "Tabbed coils  |  Spawn Nested Onion  |  Trade tape  |  Captain's Manual")
        c.drawString(40, self.height - 90, "Laptop: buttons run local Python.  Cloud agent: same accessible DOM.")
        c.drawString(40, self.height - 108, "Desktop app: Trinity Fleet Command  (custom sailboat icon)")
        c.setFillColor(GOLD)
        c.drawString(40, 48, "Dry-run ON by default. --live refuses unless unlocked and confirmed.")

    def _onboard(self, c):
        w, h = self.width, self.height
        steps = [("1 FUND", "Show addresses\n+ target + balance"),
                 ("2 DEPLOY", "Click Deploy Fleet\nallocate 50/50"),
                 ("3 RUN", "Coils activate\ndry-run default"),
                 ("4 +1%", "Vanguard unlocks\nArmada banner")]
        x = 18
        for title, body in steps:
            c.setFillColor(SEA)
            c.roundRect(x, 40, 120, h - 70, 8, fill=1, stroke=0)
            c.setFillColor(white)
            c.setFont("Times-Bold", 11)
            c.drawString(x + 10, h - 58, title)
            c.setFont("Times-Roman", 9)
            for i, line in enumerate(body.split("\n")):
                c.drawString(x + 10, h - 80 - i * 14, line)
            x += 128
        c.setFillColor(INK)
        c.setFont("Times-Bold", 10)
        c.drawCentredString(w / 2, 16, "Fund → Deploy → Auto-Allocate   ·   ~$20 Vanguard or ~$90 Armada")

    def _scaling(self, c):
        c.setFillColor(SEA)
        c.roundRect(24, 50, 200, 110, 8, fill=1, stroke=0)
        c.setFillColor(GOLD)
        c.roundRect(250, 50, 230, 110, 8, fill=1, stroke=0)
        c.setFillColor(white)
        c.setFont("Times-Bold", 12)
        c.drawString(40, 130, "HORIZONTAL FIRST")
        c.drawString(266, 130, "PROPORTIONAL SCALE")
        c.setFont("Times-Roman", 10)
        c.drawString(40, 108, "Extra capital → Fleet #2")
        c.drawString(40, 92, "then Fleet #3, and so on")
        c.drawString(266, 108, ">$20 on 3-ship or >$90 on 30-ship")
        c.drawString(266, 92, "every ship + ladder scales")
        c.setFillColor(INK)
        c.setFont("Times-Bold", 10)
        c.drawString(24, 24, "Ratios stay exact: 50/50 USDC+spot, SOL gas, optional STRCx")


def header_footer(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(NAVY)
    canvas.rect(0, letter[1] - 36, letter[0], 36, fill=1, stroke=0)
    canvas.setFillColor(TEAL)
    canvas.setFont("Times-Bold", 10)
    canvas.drawString(54, letter[1] - 22, "Trinity Fleet Command  ·  Captain's Manual")
    canvas.setFillColor(MUTED)
    canvas.setFont("Times-Roman", 9)
    canvas.drawString(54, 28, "Not financial advice. Hobby software. You can lose everything.")
    canvas.drawRightString(letter[0] - 54, 28, f"Page {doc.page}")
    canvas.restoreState()


def build():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    title = ParagraphStyle("T", parent=styles["Title"], textColor=NAVY, fontName="Times-Bold", fontSize=22, leading=26)
    h = ParagraphStyle("H", parent=styles["Heading2"], textColor=SEA, fontName="Times-Bold", fontSize=14, leading=18, spaceBefore=10)
    body = ParagraphStyle("B", parent=styles["BodyText"], textColor=INK, fontName="Times-Roman", fontSize=11, leading=15)
    warn = ParagraphStyle("W", parent=body, textColor=HexColor("#8a2b2b"), fontName="Times-Bold")

    story = []
    story.append(Paragraph("Captain's Manual", title))
    story.append(Paragraph("Solana Sailors Fleet Kit", h))
    story.append(Paragraph(
        "This manual is for captains who clone the public repository or paste the 1-Prompt Blueprint. "
        "Each ship is a Solana wallet. Dry-run stays ON until you unlock live trading yourself. "
        "Private keys stay on your computer and are never printed or logged.", body))
    story.append(Spacer(1, 8))
    story.append(Paragraph("Not financial advice.", warn))
    story.append(Paragraph(
        "This software is a local helper, not a broker, not a promise of profit, and not a recommendation to buy or sell any token. "
        "Use a fresh wallet and tiny sizes. You can lose everything.", body))

    story.append(Paragraph("1. Two-sided onion coil", h))
    story.append(Paragraph(
        "Every ship runs a Long coil and a short_v2 coil at the same time. "
        "The Long coil buys dips and takes profit with <b>sell to close</b> at +1.25% gross (~+1.0% net). "
        "The short_v2 coil enters with <b>sell to open</b> on rips and exits with <b>buy to close</b> on dips. "
        "USDC alone cannot sell to open: the ship must already hold spot token inventory.", body))
    story.append(Spacer(1, 8))
    story.append(Diagram("twosided"))

    story.append(Paragraph("2. Geometric ladder and 50/50 funding", h))
    story.append(Paragraph(
        "Layer sizes follow 0.5x → 1x → 2x → 4x → 8x inside a 15% price span. "
        "Fund each ship 50/50: USDC for Long layers plus spot token so short_v2 can sell to open immediately, "
        "plus a small SOL gas reserve. The recommended starter is the ~$20 3-Ship Vanguard "
        "(~$18 trading capital plus gas/STRCx buffer).", body))
    story.append(Spacer(1, 8))
    story.append(Diagram("ladder"))
    story.append(Paragraph(
        "Per-mint decimals are mandatory. JUP = 6, USDC = 6, SOL = 9, STRCx = 8. "
        "Never hardcode 9 for an SPL token. Sizing a 6-decimal mint as 9 drifts by 1,000×. "
        "The kit queries getTokenSupply or the mint account and refuses a mismatch. "
        "A cost/slippage guard rejects quotes that walk too far from the mark.", body))

    story.append(Paragraph("3. Nested self-healing onions", h))
    story.append(Paragraph(
        "When an outer coil parks or gets stretched, spawn a nested inner onion (#2 through #9) "
        "in the same wallet and symbol. The inner coil keeps harvesting volatility. "
        "Realized inner profit feeds back to heal the outer position. "
        "CLI: <font face='Courier'>python fleet_runner.py --spawn-nested S1 --side long</font>. "
        "The Command Center has a one-click <b>+ Spawn Nested Onion</b> button.", body))
    story.append(Spacer(1, 8))
    story.append(Diagram("nested"))

    story.append(Paragraph("4. STRCx Tier-2 reserve and fleet phases", h))
    story.append(Paragraph(
        "Alongside liquid USDC, the fleet can hold an unlevered STRCx reserve "
        "(mint Xs78JED6PFZxWc2wCEPspZW9kL3Se5J7L5TChKgsidH, 8 raw decimals). "
        "No borrow, no leverage loop. Dry-run simulation shows the accounting before any move. "
        "Phase 1 is three JUP ships. Phase 2 is a 30-Ship Armada scaffold: config-driven symbols, "
        "each mint and decimal verified. Unverified mints are never invented.", body))
    story.append(Spacer(1, 8))
    story.append(Diagram("reserve"))

    story.append(Paragraph("5. Command Center and desktop app", h))
    story.append(Paragraph(
        "Start the local server with <font face='Courier'>python command_center/server.py</font> "
        "or double-click <b>Trinity Fleet Command</b> after running the installer for your OS. "
        "The dashboard binds 127.0.0.1:8787. Tab across active ships and nested coils #1–#9. "
        "The closed trade tape shows $SYMBOL, side (sell to close / buy to close), profit, fees, "
        "and a Solscan link — or <b>dry-run — no tx</b> when nothing was sent. "
        "The header opens this PDF. Laptop Standalone Mode runs local Python with no AI agent in between. "
        "Cloud Linux Agent Mode uses the same labeled buttons and status cards.", body))
    story.append(Spacer(1, 8))
    story.append(Diagram("command"))

    story.append(Paragraph("6. Fund → Deploy → Auto-Allocate and scaling", h))
    story.append(Paragraph(
        "When setup completes, the Command Center and <font face='Courier'>python fleet_runner.py --onboard</font> "
        "show each ship’s public funding address, the target amount, and a live or observed balance check. "
        "Fund the wallets, then click <b>Deploy Fleet</b>. Deploy computes the exact strategy ratios "
        "(50/50 USDC + spot per ship, SOL gas reserve, optional STRCx Tier-2) and activates the coils. "
        "Dry-run stays ON. Live still needs an explicit unlock and a typed LIVE.", body))
    story.append(Spacer(1, 8))
    story.append(Diagram("onboard", height=2.8 * inch))
    story.append(Paragraph(
        "<b>Recommended starter:</b> fund ~$20 and deploy the 3-Ship Vanguard. "
        "Once that fleet reaches <b>+1% realized profit</b>, the Command Center shows a banner recommending "
        "the 30-Ship Armada (~$90) whenever you are ready. "
        "<b>Direct Armada:</b> you may instead fund ~$90 and deploy 30 ships immediately.", body))
    story.append(Paragraph(
        "<b>Capital scaling:</b> additional capital should spawn additional fleets "
        "(Fleet #2, Fleet #3, and so on) rather than crowding more into one fleet. "
        "If you deposit more than the baseline — more than $20 into the 3-ship or more than $90 into the 30-ship — "
        "the allocator automatically scales every ship and geometric layer proportionally so all strategy ratios stay exact.", body))
    story.append(Spacer(1, 8))
    story.append(Diagram("scaling"))

    story.append(Paragraph("7. Your Keys, Your Control", h))
    story.append(Paragraph(
        "On day one, open the Command Center and click <b>Generate Fresh Wallets</b> "
        "(3 ships for the Vanguard, 30 for the Armada) or <b>Use Existing Public Addresses</b>. "
        "The same job is <font face='Courier'>python fleet_runner.py --generate-wallets --path vanguard</font>. "
        "Keypairs are created on your computer. Secrets are stored in gitignored <font face='Courier'>keys/&lt;ship&gt;.json</font> "
        "with owner-only permissions. Only public addresses are written to config and state. "
        "Private keys are never logged and never leave 127.0.0.1.", body))
    story.append(Paragraph(
        "Each ship row stays masked. <b>Reveal / Copy Base58 Private Key</b> shows the Phantom/Solflare format "
        "for 30 seconds, then hides it again. <b>Download Local Backup Bundle</b> saves the keys to your computer. "
        "Store that file offline. Check <b>I have backed up my wallet keys offline</b> before Deploy Fleet unlocks.", body))
    story.append(Paragraph(
        "Two day-one guards: if a ship’s SOL falls below <b>0.005 SOL</b>, new coil layers pause and a banner names the ship. "
        "Settings accepts a custom Helius or QuickNode RPC URL. If that endpoint rate-limits, the kit falls back to the public Solana RPC "
        "and retries with exponential backoff.", body))

    story.append(Paragraph("8. Simulator, Walk-Forward &amp; Backtest Lab", h))
    story.append(Paragraph(
        "Before funding, open the Command Center <b>Simulator &amp; Lab</b> tab. "
        "Choose Bull, Bear, Sideways Chop, or Crash &amp; Self-Heal, set volatility to 1×, 2×, or 3×, "
        "and pick $20 Vanguard, $90 Armada, or custom capital. "
        "<b>Run Backtest</b>, <b>Run Walk-Forward</b>, and <b>Step / Play Live Simulator</b> show trades "
        "(sell to close and buy to close), realized P/L, fees, max drawdown, nested layers, and a transparent +100% ETA. "
        "CLI: <font face='Courier'>python fleet_runner.py --backtest --regime sideways --days 90</font>.", body))
    story.append(Paragraph(
        "<b>Strategy Control Center:</b> run Trinity Default or edit gross take-profit % (default 1.25), "
        "drawdown span % (default 15), geometric multipliers (default 0.5, 1, 2, 4, 8), max nested layers (default 9), "
        "fee/slippage bps (default 25), optional STRCx reserve %, and fleet capital. "
        "Reset to Trinity Default, compare custom vs default on the same dates, and Save to Local Fleet Config. "
        "Saving keeps dry-run ON. Every lab number is Simulated / Example Data — Not financial advice. "
        "Simulated rows use tx_signature null.", body))
    story.append(Paragraph(
        "<b>Optimize on Recent Days:</b> scans the selected recent window for ATR and range, then proposes "
        "add-level spacing (drawdown span %) and gross take-profit % suited to that slice. "
        "The candidate is previewed side by side against Trinity Default. Apply loads the values; Save writes them. "
        "CLI: <font face='Courier'>python fleet_runner.py --optimize-recent --regime sideways --days 90</font>.", body))
    story.append(Paragraph(
        "<b>Anti-add-loop floors (always on):</b> consecutive add levels stay at least <b>1.5%</b> apart, "
        "total drawdown span stays at least <b>8%</b>, and gross take-profit stays at least "
        "<b>max(0.75%, 3× fee/slippage)</b> so a closed cycle remains net positive. "
        "A 1-day cooldown and 1.5% price-separation guard stop stacked adds. "
        "The Command Center shows these floors. Manual or optimized inputs that violate them are rejected or clamped.", body))

    story.append(Paragraph("Safety checklist", h))
    items = [
        "Dry-run is the default. --live refuses unless --unlock-live and you type LIVE.",
        "Never paste a private key into chat, a website, or a log.",
        "Back up wallet keys offline before Deploy Fleet.",
        "Top up SOL if a ship drops below 0.005 SOL.",
        "Confirm mint decimals on-chain before enabling a new symbol.",
        "Keep 50/50 USDC + spot on every two-sided ship.",
        "Prefer spawning Fleet #2 over crowding extra capital into one fleet.",
        "Not financial advice.",
    ]
    story.append(ListFlowable([ListItem(Paragraph(x, body)) for x in items], bulletType="bullet"))

    doc = SimpleDocTemplate(str(OUT), pagesize=letter, leftMargin=54, rightMargin=54, topMargin=54, bottomMargin=48,
                            title="Captain's Manual — Solana Sailors Fleet Kit", author="Trinity Sailors")
    doc.build(story, onFirstPage=header_footer, onLaterPages=header_footer)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    build()
